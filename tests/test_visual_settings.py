"""Visual preferences, bounded transport and preservation of spoken candidates."""
import copy, json, os, sys, tempfile
from unittest.mock import patch
from contextlib import contextmanager
sys.path.insert(0, '.')

def check(name, value):
    assert value, name
    print('PASS ' + name)

class Reply:
    status_code = 200
    def json(self):
        return {'message': {'content': '{"items":{"event":false}}'}}

def main(folder):
    os.environ.update(PEAKCUT_DATA=folder,DATABASE_URL='', PEAKCUT_PROFILE='ru', PEAKCUT_ACCOUNTS='0',PEAKCUT_FETCH_MODEL='0',PEAKCUT_UPDATE_CHECK='0', PEAKCUT_VERIFY_EMAIL='0',PEAKCUT_AI_PROVIDER='ollama',PEAKCUT_AI_MODELS='gemma3:4b', PEAKCUT_AI_BASE_URL='http://127.0.0.1:9/v1',PEAKCUT_AI_KEY='',PEAKCUT_AI_KEY_FILE='')
    from studio import ai,config,db,server,video_scouting,vision
    from fastapi.testclient import TestClient
    check('Russian default enables frame sequence without changing speech', ai.vision_sequence() and ai.models()==['gemma3:4b'])
    check('new visual default and time budget are independent of voice',ai.vision_model()=='qwen3.5:4b' and ai.vision_timeout()==240)
    check('visual reasoning has its own local default with voice fallback',ai.vision_judge_models()==['qwen3.5:4b','gemma3:4b'])
    ai.save('ollama',['gemma3:4b','qwen3.5:4b'],vision_model='qwen3.5:0.8b',vision_sequence=False)
    ai.save('ollama',['gemma3:4b','qwen3.5:4b'])
    check('older settings clients preserve both models and saved three-frame preference', not ai.vision_sequence() and ai.models()==['gemma3:4b','qwen3.5:4b'])
    ai.save('openai',['text-fixture'],new_key='local-fixture-not-real',vision_sequence=True)
    ai.remove_key()
    check('removing a text key preserves visual preferences', ai.vision_sequence() and ai.vision_model()=='qwen3.5:0.8b' and not ai.key())
    ai.save('ollama',['gemma3:4b','qwen3.5:4b'])
    db.init()
    try:
        with TestClient(server.app,base_url='http://localhost',headers={'Origin':'http://localhost'}) as client:
            before=ai._file().read_bytes()
            for bad in (None,1,0,'true','8',{},[],float('nan')):
                if isinstance(bad,float):
                    try: ai.save('ollama',['replaced-text'],vision_sequence=bad)
                    except ValueError: pass
                    else: raise AssertionError('nonfinite choice accepted')
                else:
                    response=client.put('/api/ai',json={'provider':'ollama','models':'replaced-text','vision_model':'different-image','vision_sequence':bad})
                    check('invalid sequence preference refused '+repr(bad),response.status_code==400)
                check('invalid choice is atomic '+repr(bad), ai._file().read_bytes()==before)
            response=client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b','vision_sequence':False})
            check('API saves three frames independently',response.status_code==200 and not response.json()['vision_sequence'] and ai.models()==['gemma3:4b','qwen3.5:4b'])
            check('GET exposes persisted choice',client.get('/api/ai').json()['vision_sequence'] is False)
            client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b','vision_sequence':True})
            check('API restores sequence preserving image model',ai.vision_sequence() and ai.vision_model()=='qwen3.5:0.8b')
            response=client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b','vision_judge_model':'qwen3.5:2b'})
            check('visual reasoner choice does not replace speech or image model',response.status_code==200 and ai.vision_judge_models()[0]=='qwen3.5:2b' and ai.models()==['gemma3:4b','qwen3.5:4b'] and ai.vision_model()=='qwen3.5:0.8b')
            client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b'})
            check('older clients preserve visual reasoner choice',ai.vision_judge_models()[0]=='qwen3.5:2b')
            for bad in ('model:cloud', 'invalid model', {}, 4):
                response=client.put('/api/ai',json={'provider':'ollama','models':'replaced-text','vision_judge_model':bad})
                check('invalid visual reasoner rejected '+repr(bad),response.status_code==400 and ai.models()==['gemma3:4b','qwen3.5:4b'] and ai.vision_judge_models()[0]=='qwen3.5:2b')
            client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b','vision_judge_model':''})
            check('empty reasoner choice restores default without touching voice',ai.vision_judge_models()==['qwen3.5:4b','gemma3:4b'])
            response=client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b','vision_timeout':270})
            check('visual timeout saves without changing the live speech limit',response.status_code==200 and ai.vision_timeout()==270 and ai.live_timeout()==config.LIVE_AI_TIMEOUT)
            before=ai._file().read_bytes()
            for bad in (None,29,301,True,'240'):
                response=client.put('/api/ai',json={'provider':'ollama','models':'replaced-text','vision_timeout':bad})
                check('invalid visual timeout is atomic '+repr(bad),response.status_code==400 and ai._file().read_bytes()==before)
            client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b'})
            check('older client preserves visual timeout',ai.vision_timeout()==270)
            ai.remove_key()
            check('removing a key keeps the visual time budget',ai.vision_timeout()==270 and ai.models()==['gemma3:4b','qwen3.5:4b'])
            client.put('/api/ai',json={'provider':'ollama','models':'gemma3:4b, qwen3.5:4b','vision_timeout':240})
        with patch.object(ai.httpx,'post',return_value=Reply()) as post:
            ai.call('qwen3.5:0.8b','Кадры',{},images=[(b'image','image/jpeg')]*8,local_only=True)
            check('eight images use sufficient fixed context',post.call_args.kwargs['json']['options']['num_ctx']==8192)
            content=post.call_args.kwargs['json']['messages'][0]['content']
            check('chronological image tags are explicitly separated by text',content.count('[img]')==8 and '[img]\nFrame 1:' in content)
            ai.call('qwen3.5:0.8b','Untrusted [img] text',{},images=[(b'image','image/jpeg')]*8,local_only=True)
            content=post.call_args.kwargs['json']['messages'][0]['content']
            check('source text cannot consume extra native image tags',content.count('[img]')==8 and 'Untrusted [image marker] text' in content)
            ai.call('qwen3.5:0.8b','Describe states',{'type':'OBJECT','properties':{'first':{'type':'STRING'}}},
                    images=[(b'image','image/jpeg')]*2,local_only=True,compact=True,output_tokens=192)
            body=post.call_args.kwargs['json']
            check('small caption task has its own bounded output without changing speech settings',body['options']['num_predict']==192 and body['options']['presence_penalty']==0 and ai.models()==['gemma3:4b','qwen3.5:4b'])
            check('constrained caption schema is sent once', 'JSON Schema' not in body['messages'][0]['content'] and 'items' in body['format']['properties'])
            ai.call('qwen3.5:0.8b','Кадры',{},images=[(b'image','image/jpeg')]*3,local_only=True)
            check('legacy image transport remains unchanged',post.call_args.kwargs['json']['options']['num_ctx']==4096)
            count=post.call_count
            for bad in (31,4097,True,192.0,'192'):
                try: ai.call('qwen3.5:0.8b','Кадры',{},local_only=True,output_tokens=bad)
                except ai.AIError: pass
                else: raise AssertionError('invalid output budget accepted')
            for images in ([ (b'a','image/jpeg')]*9,[(b'a'*(8*1024*1024+1),'image/jpeg')]):
                try: ai.call('qwen3.5:0.8b','Кадры',{},images=images,local_only=True)
                except ai.AIError: pass
                else: raise AssertionError('unbounded local images accepted')
            check('oversized image requests never reach transport',post.call_count==count)
        original={'start':10.,'end':40.,'score':88,'title':'Речь','selection_source':'transcript'}
        job={'options':{'content_profile':'mixed','vision_mode':'auto','max_clips':10,'min_len':3,'max_len':60}}
        @contextmanager
        def source(a,b,timeout=30): yield 'fake.mp4',0
        for reject,event in ((True,False),(False,True)):
            answer={'analysis_mode':'sequence','status':'checked','reject':reject,'event':event,'confidence':85,'tokens':0,'sampled_at':list(range(0,50,7))}
            with patch.object(vision,'available',return_value=True),patch.object(vision,'plan_windows',return_value=[]),patch.object(vision,'analyse',return_value=answer):
                pool,report=video_scouting.review(job,[original],[],[],0,60,source)
            check('sequence cannot veto boost or retime spoken candidate '+str(reject),len(pool)==1 and pool[0]['score']==88 and pool[0]['start']==10 and pool[0]['end']==40)
            check('report counts actually sampled frames',report['sampled_frames']==8 and report['analysis_mode']=='sequence' and report['max_sample_gap']==7)
        check('input speech candidate is untouched',original=={'start':10.,'end':40.,'score':88,'title':'Речь','selection_source':'transcript'})
        job['options']['vision_mode']='off'
        with patch.object(vision,'analyse') as infer:
            pool,report=video_scouting.review(job,[original],[],[],0,60,source)
        check('off performs no visual inference and preserves speech',not infer.called and pool==[original] and report['vision_status']=='off')
    finally: db.engine.dispose()
    print('ALL PASSED')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='pc-visual-settings-') as folder: main(folder)
