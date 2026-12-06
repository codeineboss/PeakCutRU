"""Count targets keep grounded selection, review gates, budgets and honest shortfalls."""
import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, '.')


def check(name, ok):
    if not ok:
        raise AssertionError(name)
    print('PASS ' + name)


def rejected(call):
    try:
        call()
    except ValueError:
        return True
    return False


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL='', PEAKCUT_PROFILE='ru', PEAKCUT_AI_PROVIDER='ollama')
    from studio import auth, brain, ctx, db, jobs, media, minimum_selection as minimum, transcribe

    check('Russian video defaults search for at least ten within twenty', jobs.DEFAULTS['min_clips'] == 10 and jobs.DEFAULTS['max_clips'] == 20)
    check('count settings are bounded', jobs.clean_options({'min_clips': -9, 'max_clips': 900}) == {'min_clips': 0, 'max_clips': 20})
    check('an explicit contradictory count range is rejected', rejected(lambda: jobs.clean_options({'min_clips': 10, 'max_clips': 5})))
    check('counts reject non-finite, boolean and malformed values', all(rejected(lambda value=v: jobs.clean_options({'min_clips': value})) for v in (float('nan'), float('inf'), True, [], {})))
    outside = subprocess.run([sys.executable, '-c', 'import json; from studio.jobs import DEFAULTS; print(json.dumps([DEFAULTS["min_clips"], DEFAULTS["max_clips"]]))'],
                             env={**os.environ, 'PEAKCUT_PROFILE': ''}, capture_output=True, text=True, check=True)
    check('other profiles retain no minimum and their six-clip maximum', json.loads(outside.stdout) == [0, 6])

    words = [{'w': f'разбор{i}', 's': float(i), 'e': i + .8} for i in range(900)]

    def choose(chunk, tier='good'):
        first, last = chunk[0], chunk[1]
        return {'start': first['s'], 'end': last['e'], 'score': 80 if tier == 'good' else 60,
                'title': 'Разбор эпизода', 'hook': 'Законченная мысль', 'description': 'Итог обсуждения.',
                'reason': 'Подтверждённый вывод', 'category': 'take', 'hashtags': [],
                'selection': {'profile': 'talk', 'lane': 'talk', 'complete': True, 'verified': True,
                              'semantic_state': 'finished_idea', 'quality_tier': tier,
                              'quote': last['text'], 'setup_quote': first['text'], 'ending_quote': last['text']}}

    strong_calls = []

    def strong(intro, chunk, *args, **kwargs):
        strong_calls.append(kwargs['force'])
        return [choose(chunk)], 'stand-in', 2

    with patch.object(brain, '_ask_selection', side_effect=strong):
        pool, info = minimum.supplement([], words, 0, 900, 10, 20, 15, 60, profile='talk')
    check('a long recording gets ten separate grounded proposals', len(pool) == 10 and all(a['end'] <= b['start'] for a, b in zip(pool, pool[1:])))
    check('additional strong search runs before and can avoid weak fallback', strong_calls == [False] * 10 and info['tokens'] == 20)

    phases = []

    def weaker(intro, chunk, *args, **kwargs):
        phases.append(kwargs['force'])
        return ([choose(chunk, 'weak')] if kwargs['force'] else []), 'stand-in', 1

    with patch.object(brain, '_ask_selection', side_effect=weaker):
        pool, info = minimum.supplement([], words, 0, 900, 10, 20, 15, 60, profile='talk')
    check('zero-result strong windows do not prevent later bounded fallback', len(pool) == 10 and phases[:10] == [False] * 10 and any(phases))
    check('weak supplements keep truthful scores and mandatory review', all(c['score'] <= 60 and c['requires_review'] and c['minimum_supplement'] for c in pool))

    def advert(intro, chunk, *args, **kwargs):
        candidate = choose(chunk, 'weak')
        candidate['selection']['semantic_state'] = 'advert'
        return [candidate], 'stand-in', 1

    with patch.object(brain, '_ask_selection', side_effect=advert):
        rejected_pool, _ = minimum.supplement([], words, 0, 900, 10, 20, 15, 60)
    check('advertising never fills a count target even in fallback', rejected_pool == [])
    forged = choose(brain.make_lines(words))
    forged['selection']['quote'] = 'Выдуманная победа которой не было'
    check('supplement proof must occur in its actual transcript span', not minimum._grounded(forged, words, 0, 900, 15, 60))
    with patch.object(brain, '_ask_selection', side_effect=strong):
        vetoed, _ = minimum.supplement([], words, 0, 900, 10, 20, 15, 60, accept=lambda _: False)
    check('static and ad-screen exclusions still apply to supplements', vetoed == [])

    clock = [0.]
    state = {}

    def slow(intro, chunk, *args, **kwargs):
        clock[0] += kwargs['timeout']
        return [], 'stand-in', 0

    with patch.object(minimum.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(brain, '_ask_selection', side_effect=slow) as ask:
        _, timed = minimum.supplement([], words, 0, 900, 10, 20, 15, 60, state=state)
        before = ask.call_count
        _, resumed = minimum.supplement([], words, 0, 900, 10, 20, 15, 60, state=state)
        check('all supplemental calls share one 240-second budget, including resume', before == 2 and ask.call_count == before and state['elapsed'] == 240 and timed['search_budget_exhausted'] and resumed['search_budget_exhausted'])
    with patch.object(brain, '_ask_selection') as ask:
        interrupted = {'elapsed': 180., 'pending_seconds': 60., 'calls': 3, 'attempted': []}
        _, stopped = minimum.supplement([], words, 0, 900, 10, 20, 15, 60, state=interrupted)
        check('a restart charges interrupted calls against the shared budget', not ask.called and stopped['search_budget_exhausted'] and interrupted['elapsed'] == 240)
    with patch.object(brain, '_ask_selection') as ask:
        silent, report = minimum.supplement([], [], 0, 900, 10, 20, 15, 60)
        check('silence makes no fabricated clips and consumes no AI calls', not silent and not ask.called and report['reason'] == 'no_speech')
    with patch.object(brain, '_ask_selection', side_effect=RuntimeError('offline')) as ask:
        _, offline = minimum.supplement([], words, 0, 900, 10, 20, 15, 60)
        check('unavailable models stop after two errors instead of consuming every slot', ask.call_count == 2 and offline['reason'] == 'model_unavailable')
    with patch.object(brain, '_ask_selection') as ask:
        try:
            minimum.supplement([], words, 0, 900, 10, 20, 15, 60, on_progress=lambda _: (_ for _ in ()).throw(jobs.Cancelled()))
        except jobs.Cancelled:
            pass
        else:
            raise AssertionError('cancel did not propagate')
        check('cancellation propagates before the next model request', not ask.called)

    failed = minimum.count_report(10, [{'status': 'done'}] * 9 + [{'status': 'error'}], words, 900, 15)
    check('failed renders are reported as a real shortfall', failed['achieved'] == 9 and failed['shortfall'] == 1 and failed['reason'] == 'render_failed')
    short = minimum.count_report(10, [], words[:30], 30, 15)
    check('short sources explain why ten separate clips were not achievable', short['shortfall'] == 10 and short['reason'] == 'source_too_short')

    drafts = minimum.editor_drafts([], words, 0, 180, 10, 20, 15, 60, profile='talk')
    check('three minutes of continuous speech can supply ten distinct fifteen-to-eighteen-second drafts',
          len(drafts) == 10 and all(15 <= c['end'] - c['start'] <= 19 for c in drafts)
          and all(a['end'] <= b['start'] for a, b in zip(drafts, drafts[1:])))
    check('drafts disclose their unverified status and contain actual transcript words', all(
        c['score'] == 0 and c['requires_review'] and c['selection_source'] == 'editor_draft'
        and c['boundary_quality'] == 'needs_review' and not c['selection']['complete']
        and not c['selection']['verified'] and 'semantic_state' not in c['selection']
        and c['selection']['quote'].split()[0] == f"разбор{int(c['start'])}" for c in drafts))
    from studio import posting
    with patch.object(posting.creators, 'get', return_value={'autopost': True, 'accounts': ['stand-in'], 'post_min_score': 0}), \
            patch.object(posting, 'enqueue') as enqueue:
        for candidate in drafts + pool:
            posting.on_clip_ready({'creator': None, 'campaign': ''}, dict(candidate, status='done'))
        check('drafts and verified weak supplements cannot auto-post even at a zero score threshold', not enqueue.called)
    existing = [{'start': float(i * 20), 'end': float(i * 20 + 16), 'score': 90, 'title': 'Подтверждённый момент'} for i in range(4)]
    filled = minimum.editor_drafts(existing, words, 0, 240, 10, 20, 15, 60)
    check('four good moments keep their evidence and only six draft slots are filled',
          filled[:4] == existing and len(filled) == 10 and sum(c.get('selection_source') == 'editor_draft' for c in filled) == 6
          and all(not (d['start'] < good['end'] and d['end'] > good['start']) for d in filled[4:] for good in existing))
    advert_words = [dict(w, w='Промокод') for w in words]
    check('ad speech and its surrounding context cannot become editor drafts', not minimum.editor_drafts([], advert_words, 0, 900, 10, 20, 15, 60))
    sparse = [dict(w, s=i * 20., e=i * 20. + .5) for i, w in enumerate(words[:20])]
    check('isolated words amid silence cannot become filler drafts', not minimum.editor_drafts([], sparse, 0, 900, 10, 20, 15, 60))
    repeating = [dict(w, w=('одна и та же обычная фраза '.split())[i % 6]) for i, w in enumerate(words)]
    repeated = minimum.editor_drafts([], repeating, 0, 900, 10, 20, 15, 60)
    check('repeated speech does not manufacture ten duplicate review drafts', len(repeated) <= 1)
    excluded = minimum.editor_drafts([], words, 0, 900, 10, 20, 15, 60, excluded=[(0, 600), (650, 700)])
    check('known static or blackout spans stay out of every draft', excluded and all(c['start'] >= 600 and not (c['start'] < 700 and c['end'] > 650) for c in excluded))
    reported = minimum.count_report(10, [dict(c, status='done') for c in drafts], words, 180, 15)
    check('the result reports drafts separately without inventing ten proven highlights', reported['achieved'] == 10 and reported['drafts'] == 10 and reported['supplements'] == 0 and 'черновики' in reported['note'])

    db.init()
    try:
        source = Path(folder) / 'source.mp4'
        source.write_bytes(b'fixture')
        rendered = []

        def render(job, clip, transcript):
            rendered.append(copy.deepcopy(clip))
            clip['status'] = 'done'

        with ctx.as_user(auth.local_user().id):
            initial = jobs.create({'type': 'file', 'path': str(source), 'name': 'Запись'}, {}, enqueue=False)
            limited = jobs.create({'type': 'file', 'name': 'Маленькая подборка'}, {'max_clips': 2}, enqueue=False)
            check('an explicit old maximum keeps the requested limit', limited['options']['max_clips'] == 2 and limited['options']['min_clips'] == 2)
            with patch.object(transcribe, 'model_ready', return_value=True), patch.object(transcribe, 'transcribe', return_value=words), \
                    patch.object(media, 'probe', return_value={'duration': 900., 'width': 1280, 'height': 720}), \
                    patch.object(media, 'save_thumb', return_value=False), patch.object(media, 'extract_audio'), \
                    patch.object(media, 'load_audio', return_value=np.zeros(900 * 16000, dtype=np.int16)), \
                    patch.object(media, 'loudness_per_second', return_value=np.zeros(900)), \
                    patch.object(brain, 'find_clips', return_value=([], {'model': 'stand-in', 'tokens': 1})), \
                    patch.object(brain, '_ask_selection', side_effect=strong), patch.object(jobs, 'render_one', side_effect=render), \
                    patch.object(jobs, 'slim', return_value=0):
                initial['options']['vision_mode'] = 'off'
                jobs._run_job(initial)
            check('the full VOD pipeline delivers ten editable renders when grounded moments exist', len(rendered) == 10 and initial['clip_count']['achieved'] == 10 and initial['clip_count']['shortfall'] == 0)
            check('search resume state is private and candidate cache is cleaned', 'minimum_search' not in jobs.public(initial) and 'selection_candidates' not in initial)
            rendered.clear()
            draft_job = jobs.create({'type': 'file', 'path': str(source), 'name': 'Три минуты для отбора'}, {'vision_mode': 'off'}, enqueue=False)
            with patch.object(transcribe, 'model_ready', return_value=True), patch.object(transcribe, 'transcribe', return_value=words[:180]), \
                    patch.object(media, 'probe', return_value={'duration': 180., 'width': 1280, 'height': 720}), \
                    patch.object(media, 'save_thumb', return_value=False), patch.object(media, 'extract_audio'), \
                    patch.object(media, 'load_audio', return_value=np.zeros(180 * 16000, dtype=np.int16)), \
                    patch.object(media, 'loudness_per_second', return_value=np.zeros(180)), \
                    patch.object(brain, 'find_clips', return_value=([], {'model': 'stand-in', 'tokens': 1})), \
                    patch.object(brain, '_ask_selection', return_value=([], 'stand-in', 1)), patch.object(jobs, 'render_one', side_effect=render), \
                    patch.object(jobs, 'slim', return_value=0):
                jobs._run_job(draft_job)
                check('a video with fewer highlights still renders ten clearly labeled editable drafts',
                      len(rendered) == 10 and draft_job['clip_count']['achieved'] == 10 and draft_job['clip_count']['drafts'] == 10
                      and all(c.get('selection_source') == 'editor_draft' and c['requires_review'] for c in rendered))
                rendered.clear()
                busy_job = jobs.create({'type': 'file', 'path': str(source), 'name': 'Дополнительная модель занята'}, {'vision_mode': 'off'}, enqueue=False)
                with patch.object(brain, 'find_clips', return_value=(existing, {'model': 'stand-in', 'tokens': 1})), \
                        patch.object(brain, '_ask_selection', side_effect=RuntimeError('busy')):
                    jobs._run_job(busy_job)
                check('a busy extra pass keeps four good moments and supplies six disclosed editor drafts',
                      len(rendered) == 10 and busy_job['clip_count']['drafts'] == 6 and busy_job['clip_count']['shortfall'] == 0
                      and busy_job['clip_count']['additional_search_unavailable'] and 'недоступна' in busy_job['clip_count']['note'])
                unavailable = jobs.create({'type': 'file', 'path': str(source), 'name': 'Модель недоступна'}, {'vision_mode': 'off'}, enqueue=False)
                with patch.object(brain, 'find_clips', side_effect=brain.NoAI('offline')):
                    try:
                        jobs._run_job(unavailable)
                    except RuntimeError:
                        pass
                    else:
                        raise AssertionError('wholly unavailable AI did not report its failure')
                check('wholly unavailable models report zero achievable clips without inventing drafts',
                      not unavailable['clips'] and unavailable['clip_count']['achieved'] == 0 and unavailable['clip_count']['shortfall'] == 10
                      and unavailable['clip_count']['reason'] == 'model_unavailable')
    finally:
        db.engine.dispose()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-minimum-') as folder:
        main(folder)
