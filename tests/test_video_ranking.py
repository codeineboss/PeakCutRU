"""Later strong moments must not lose to an already spent early-video quota."""
import json
import os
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


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL='', PEAKCUT_PROFILE='ru', PEAKCUT_AI_PROVIDER='ollama')
    from studio import auth, brain, config, ctx, db, jobs, media, transcribe
    db.init()
    try:
        source=Path(folder)/'input.mp4';source.write_bytes(b'fixture')
        words=[{'w':f'слово{i}', 's':float(i), 'e':i+.8} for i in range(60)]
        calls=[];rendered=[]
        def find(*args, **kwargs):
            block=len(calls);calls.append(args[5])
            return [{'start':5.,'end':25.,'score':50+block*8,'title':f'Эпизод {block}','hook':'Результат',
                     'description':'', 'hashtags':[], 'category':'clutch'}], {'model':'stand-in','tokens':2}
        def render(job, clip, words):
            rendered.append(clip['start']);clip['status']='done'
        user=auth.local_user().id
        with ctx.as_user(user), patch.object(jobs,'BLOCK',60),patch.object(jobs,'PROGRESSIVE_FROM',0), \
             patch.object(transcribe,'model_ready',return_value=True),patch.object(transcribe,'transcribe',return_value=words), \
             patch.object(media,'probe',return_value={'duration':360.,'width':1280,'height':720}), \
             patch.object(media,'save_thumb',return_value=False),patch.object(media,'extract_audio'), \
             patch.object(media,'load_audio',return_value=np.zeros(360*16000,dtype=np.int16)), \
             patch.object(media,'loudness_per_second',return_value=np.zeros(360)), \
             patch.object(brain,'find_clips',side_effect=find),patch.object(jobs,'render_one',side_effect=render), \
             patch.object(jobs,'slim',return_value=0):
            job=jobs.create({'type':'file','path':str(source),'name':'Видео'}, {'max_clips':2},enqueue=False)
            jobs._run_job(job)
            check('all six parts are compared despite a two-clip budget',len(calls)==6)
            check('strong later moments replace weak early candidates',[c['start'] for c in job['clips']]==[245.,305.])
            check('only final selected moments are rendered', sorted(rendered)==[245.,305.])
            check('candidate cache is internal and cleaned after completion','selection_candidates' not in jobs.public(job) and 'selection_candidates' not in job)
            check('all transcript words retain the full recording clock',len(json.loads((Path(job['dir'])/'words.json').read_text()))==360)
            # A resumed analysis retains earlier decisions and only asks about the unfinished parts.
            calls.clear();rendered.clear()
            resume=jobs.create({'type':'file','path':str(source),'name':'Продолжение'}, {'max_clips':2},enqueue=False)
            resume.update(resume=True, done_blocks=5,selection_candidates=[{'start':5.,'end':25.,'score':95,'title':'Ранний сильный','hook':'Результат','description':'','hashtags':[]}])
            (Path(resume['dir'])/'words.json').write_text(json.dumps([dict(w,s=w['s']+n*60,e=w['e']+n*60) for n in range(5) for w in words]))
            jobs._run_job(resume)
            check('restart does not ask the model about finished parts again',len(calls)==1)
            check('restart keeps a strong earlier candidate and the later part',[c['start'] for c in resume['clips']]==[5.,305.])
        selected=jobs._best_video_candidates([{'start':0,'end':30,'score':70},{'start':2,'end':31,'score':95},{'start':50,'end':70,'score':80}],2)
        check('global ranking retains non-overlapping stronger candidates',[c['score'] for c in selected]==[95,80])
    finally:
        db.engine.dispose()


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='pc-ranking-') as folder:
        main(folder)
