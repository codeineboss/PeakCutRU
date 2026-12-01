"""Verify the real local app, model and optional Twitch recording. Never reads bot secrets."""
import argparse
import json
from pathlib import Path
import time
from urllib.parse import urlparse
import httpx


def main(args):
    parsed=urlparse(args.url)
    if parsed.hostname not in {'127.0.0.1','localhost','::1'}:
        raise SystemExit('Use the local PeakCut URL; this check never sends credentials to a remote server.')
    output=Path(args.output).resolve();output.parent.mkdir(parents=True,exist_ok=True)
    result={'url':args.url,'checks':{},'limitations':[]};client=httpx.Client(base_url=args.url,timeout=180,trust_env=False)
    def save():output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    def request(method,path,**kwargs):
        reply=client.request(method,path,**kwargs)
        reply.raise_for_status()
        return reply.json()
    jid=None
    try:
        health=request('GET','/healthz');result['checks']['health']=health.get('ok') is True
        status=request('GET','/api/status')
        result['checks']['ru_model']=status['speech']['ru']['state']=='ready' and status['speech']['ru']['default'] is True
        chosen=request('GET','/api/ai')
        if chosen['provider']!='ollama':raise RuntimeError('Choose local Ollama on the AI settings page first.')
        started=time.monotonic();answer=request('POST','/api/ai/test')
        result['model']={'models':chosen['models'],'seconds':round(time.monotonic()-started,3),'reply':answer}
        result['checks']['local_model']=answer.get('ok') is True and not answer.get('busy')
        tg=request('GET','/api/alerts/status')['telegram']
        result['telegram_configured']=tg['configured']
        if args.telegram:
            result['telegram_test']=request('POST','/api/alerts/telegram/test')
        else:result['limitations'].append('Real Telegram delivery was not requested by this invocation.')
        save()
        if args.stream:
            source=urlparse(args.stream)
            if source.scheme!='https' or source.hostname not in {'twitch.tv','www.twitch.tv'}:
                raise RuntimeError('--stream must name an HTTPS Twitch channel.')
            # Ordinary scheduled automatic mode, with both existing judges and no forced frequency floor.
            creator=request('POST','/api/creators',json={'name':'Проверка RU '+time.strftime('%H%M%S'),
                'channel':args.stream,'lang':'ru','autopost':False,'auto_watch':False,'ai_every_min':1,
                'ai_only_on_spike':False,'must_clip_min':0,'min_score':80,'decide_mode':args.mode})
            job=request('POST','/api/creators/'+creator['id']+'/live',json={});jid=job['id']
            result['stream']={'channel':args.stream,'job':jid,'mode':args.mode,'forced_floor':False,'samples':[]}
            deadline=time.monotonic()+args.seconds+150
            manual_requested=False;chat_messages=0
            while time.monotonic()<deadline:
                job=request('GET','/api/jobs/'+jid);live=job.get('live') or {};chat=live.get('chat_state') or {}
                elapsed=live.get('elapsed') or 0;chat_messages=max(chat_messages,chat.get('messages') or 0)
                row={'elapsed':elapsed,'buffer_sec':live.get('buffer_sec'),'words':live.get('words'),
                     'chat_messages':chat_messages,'chat_connected':chat.get('connected'),
                     'ai_checks':live.get('checks'),'clips':[{k:c.get(k) for k in ('id','status','asked','start','end','judges')} for c in job.get('clips',[])]}
                result['stream']['samples'].append(row)
                if job['status']=='error':raise RuntimeError('Twitch recording failed: '+str(job.get('error',''))[:200])
                if elapsed>=35 and not manual_requested:
                    request('POST','/api/live/'+jid+'/clip',json={'seconds':30});manual_requested=True
                manual=[c for c in job['clips'] if c.get('asked') and c['status']=='done']
                automatic=[c for c in job['clips'] if not c.get('asked') and c['status']=='done']
                if elapsed>=args.seconds and manual:break
                if len(result['stream']['samples'])%10==0:
                    print(f"Recorded {elapsed}s; chat {chat_messages}; manual {len(manual)}; automatic {len(automatic)}",flush=True)
                save();time.sleep(2)
            request('POST','/api/live/'+jid+'/stop',json={'auto':'off'});jid=None
            result['checks']['recording']=elapsed>=35
            result['checks']['chat']=chat_messages>0
            result['checks']['manual_clip']=bool(manual)
            result['automatic_clip_observed']=bool(automatic)
            result['automatic_clip_count']=len(automatic)
            result['stream']['last_verdicts']=live.get('verdicts',[])
            if manual:
                clip=manual[0];name=clip['file']
                reply=client.get(f"/media/{job['id']}/{name}",params={'download':1});reply.raise_for_status()
                file=output.parent/'manual-30s.mp4';file.write_bytes(reply.content)
                result['download']={'path':str(file),'bytes':len(reply.content),'content_type':reply.headers.get('content-type')}
                result['checks']['mp4_download']=reply.headers.get('content-type','').startswith('video/mp4') and len(reply.content)>1000
            if not automatic:result['limitations'].append('No automatic clip was observed during this real stream; no forced selection was enabled.')
        result['ok']=all(result['checks'].values())
    except Exception as exc:
        result['ok']=False;result['error']=str(exc)[:400]
    finally:
        if jid:
            try:request('POST','/api/live/'+jid+'/stop',json={'auto':'off'})
            except Exception:pass
        save();client.close()
    print('Verification saved:',output,flush=True)
    return 0 if result.get('ok') else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',default='http://127.0.0.1:8765')
    parser.add_argument('--stream')
    parser.add_argument('--seconds',type=int,default=180)
    parser.add_argument('--mode',choices=('both','either'),default='both')
    parser.add_argument('--telegram',action='store_true')
    parser.add_argument('--output',default='data/diagnostics/verification.json')
    args=parser.parse_args()
    if not 40<=args.seconds<=1800:parser.error('--seconds must be between 40 and 1800')
    raise SystemExit(main(args))
