"""Compare real local models on disclosed Russian clip-quality fixtures, not just JSON syntax."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run_cases(model, target, fixture):
    from studio import ai, brain, db, auth, ctx
    db.init()
    context=ctx.as_user(auth.local_user().id)
    context.__enter__()
    cases = json.loads(Path(fixture).read_text())
    rows = []
    for case in cases:
        words = []
        for start, end, text in case['lines']:
            chunks = text.split()
            step = (end - start) / len(chunks)
            words += [{'w': w, 's': round(start + i * step, 2), 'e': round(start + (i + 1) * step - .03, 2)} for i, w in enumerate(chunks)]
        lines = brain.make_lines(words)
        prompt = (brain.HEAD.format(title='Вечерний игровой эфир', uploader='Проверочный канал', n=1)
                  + brain.LIVE_NOTE.format(now=60))
        started = time.perf_counter()
        row = {'case': case['id'], 'expected': case['expected'], 'passed': False}
        try:
            audit={}
            out, used_model, tokens = brain._ask_selection(prompt, lines, 15, 45, 'Quality evaluation', timeout=120, audit=audit, limit=1)
            items = brain._items(out)
            clips = []
            for c in items:
                s,e = brain._snap(c, lines, words, 15, 45, 60)
                clips.append(brain._tidy(c,s,e))
            if case['expected'] == 'none':
                checks = {'no_false_clip': not items}
            else:
                c = clips[0] if len(clips) == 1 else {}
                metadata = ' '.join(str(c.get(k,'')) for k in ('hook','title','description'))
                checks = {
                    'one_clip': len(clips)==1,
                    'russian': all(brain.roman.CYRILLIC.search(str(c.get(k,''))) is not None for k in ('hook','title','description')),
                    'complete': bool(c) and c['start']<=case['setup_end'] and c['end']>=case['payoff_end'],
                    'duration': bool(c) and 14<=c['end']-c['start']<=46,
                    'grounded_terms': any(t in metadata.lower() for t in case['required_terms']),
                    'no_unstated_result': not any(t in metadata.lower() for t in case.get('forbidden_terms',[])),
                }
            row.update(raw=audit.get('raw',out), accepted=out, clips=clips, checks=checks, passed=all(checks.values()), tokens=tokens)
        except Exception as exc:
            row['error'] = str(exc)[:300]
        row['seconds'] = round(time.perf_counter()-started,3)
        rows.append(row)
        Path(target).write_text(json.dumps({'model':model,'cases':rows},ensure_ascii=False,indent=2))
        print(model,case['id'],row['passed'],row['seconds'],flush=True)
    return rows


def main(args):
    target=Path(args.output).resolve(); target.parent.mkdir(parents=True,exist_ok=True)
    results=[]
    code_sha=hashlib.sha256((ROOT/'studio/brain.py').read_bytes()).hexdigest()
    fixture_sha=hashlib.sha256(Path(args.fixtures).read_bytes()).hexdigest()
    for model in args.models:
        with tempfile.TemporaryDirectory(prefix='pc-quality-') as data:
            file=target.with_name(model.replace(':','-').replace('/','-')+'-quality.json')
            env={**os.environ,'PEAKCUT_DATA':data,'DATABASE_URL':'','PEAKCUT_PROFILE':'ru',
                 'PEAKCUT_AI_PROVIDER':'ollama','PEAKCUT_AI_MODELS':model,
                 'PEAKCUT_AI_BASE_URL':args.address,'PEAKCUT_AI_KEY':'','PEAKCUT_AI_KEY_FILE':'',
                 'PEAKCUT_AI_MAX_TOKENS':'640','PEAKCUT_UPDATE_CHECK':'0'}
            subprocess.run([sys.executable,__file__,'--worker',model,'--output',str(file),'--fixtures',str(Path(args.fixtures).resolve())],env=env,check=True,timeout=600)
            result=json.loads(file.read_text())
            result['passed']=sum(c['passed'] for c in result['cases'])
            result['seconds']=round(sum(c['seconds'] for c in result['cases']),3)
            results.append(result)
    if hashlib.sha256((ROOT/'studio/brain.py').read_bytes()).hexdigest()!=code_sha:
        raise SystemExit('Scouting code changed during comparison; rerun both models before using this report.')
    # Prefer the owner's initial Gemma choice in a quality tie. Speed is reported separately.
    best=max(results,key=lambda r:(r['passed'],r['model']=='gemma3:4b',-r['seconds']))
    report={'code_sha256':code_sha,'fixture_sha256':fixture_sha,'fixtures':'scripted Russian scenarios, not Twitch recordings','rubric':'JSON, Russian metadata, completed payoff, duration, topic terms; negative false positives',
            'recommended':best['model'],'results':results,'limitations':'Four disclosed cases are a smoke check, not a general quality ranking.'}
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print('Quality recommendation:',best['model'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--models',nargs='+',default=['gemma3:4b','qwen2.5:1.5b'])
    p.add_argument('--address',default='http://127.0.0.1:11434/v1')
    p.add_argument('--output',required=True)
    p.add_argument('--fixtures',default=str(ROOT/'tests/fixtures/ru_model_quality.json'))
    p.add_argument('--worker')
    a=p.parse_args()
    run_cases(a.worker,a.output,a.fixtures) if a.worker else main(a)
