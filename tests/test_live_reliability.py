"""Slow AI, manual clip preservation, and discarding late automatic decisions after Stop."""
import os,sys,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,'.')
os.environ['PEAKCUT_DATA']=tempfile.mkdtemp(prefix='pc-live-reliable-')
from studio import ai,config,live,brain,jobs,creators

def session():
    root=tempfile.mkdtemp(prefix='pc-live-session-')
    job={'id':'testrecord01','dir':root,'creator':'','title':'Русский эфир','uploader':'Проверка',
         'clips':[],'options':dict(jobs.DEFAULTS),'source':{'url':'','name':'Test'},'ai':{}}
    s=live.Session(job,{**creators.DEFAULTS,'min_score':0,'live_per_hour':10,'min_gap_min':0})
    s.samples=60*16000;s.t_done=60
    s.words=[{'w':w,'s':i*.5,'e':i*.5+.4} for i,w in enumerate(('Это реальный законченный момент проверки записи ' * 15).split())]
    return s

class LiveReliability(unittest.TestCase):
    def test_live_checks_receive_effective_saved_or_environment_budget(self):
        for saved, environment, expected in ((None, 180, 180), (None, 90, 90), (240, 90, 240)):
            with self.subTest(saved=saved, environment=environment):
                s=session();s.settings['vision_mode']='off'
                candidate={'start':0,'end':30,'score':95,'reason':'test'}
                with patch.object(ai, 'current', return_value={'live_timeout':saved}), \
                        patch.object(config, 'LIVE_AI_TIMEOUT', environment), \
                        patch.object(brain, 'judge_transcript', return_value=([candidate],0)) as transcript, \
                        patch.object(brain, 'judge_signals', return_value=([],0)) as signals, \
                        patch.object(live.scouting, 'standalone_without_reaction', return_value=False), \
                        patch.object(s, '_visual_check', return_value=([], {'status':'off'})), \
                        patch.object(s, '_add_clip'), patch.object(s, '_verdict'):
                    s._ai_check()
                self.assertEqual(transcript.call_args.kwargs['timeout'],expected)
                self.assertEqual(signals.call_args.kwargs['timeout'],expected)

    def test_manual_queue_does_not_call_ai(self):
        s=session();s.manual=[{'start':10,'end':40}]
        with patch.object(s,'_add_clip') as add,patch.object(brain,'describe') as describe:
            start=time.monotonic();s._manual_step()
        self.assertLess(time.monotonic()-start,.5);describe.assert_not_called();add.assert_called_once()
        self.assertTrue(add.call_args.args[0]['asked']);self.assertFalse(s.manual)
    def test_video_is_copied_before_optional_metadata(self):
        s=session();order=[];c={'asked':True,'version':0,'layout':'blur'}
        with patch.object(s,'_cut',side_effect=lambda _c:order.append('copy') or True), \
                patch.object(s,'_name_manual',side_effect=lambda _c:order.append('metadata')), \
                patch.object(jobs,'render_one',side_effect=lambda *_:order.append('render')):
            s._render(c)
        self.assertEqual(order,['copy','metadata','render'])
    def test_late_manual_metadata_cannot_change_a_rendered_clip(self):
        s=session();release=threading.Event();finished=threading.Event()
        def slow(*a,**k):
            release.wait(2);finished.set();return {'title':'Late result'}
        c={'start':0,'end':10,'title':'Saved title'}
        try:
            with patch.dict(os.environ,{'PEAKCUT_MANUAL_AI_TIMEOUT':'0.02'}),patch.object(brain,'describe',side_effect=slow):
                started=time.monotonic();s._name_manual(c)
                self.assertLess(time.monotonic()-started,.5)
                self.assertEqual(c['title'],'Saved title')
                release.set();self.assertTrue(finished.wait(1))
                self.assertEqual(c['title'],'Saved title')
        finally:release.set()
    def test_only_one_automatic_check_runs(self):
        s=session();entered=threading.Event();release=threading.Event();calls=[]
        def slow(*a):calls.append(1);entered.set();release.wait(2)
        try:
            with patch.object(s,'_ai_check',side_effect=slow):
                s._ask_ai();self.assertTrue(entered.wait(1));s._ask_ai()
                self.assertEqual(len(calls),1)
        finally:release.set()
    def test_stopped_session_ignores_a_pending_transcript_answer(self):
        s=session()
        def answer(*a,**k):s.user_stopped=True;return [{'start':0,'end':30,'score':95,'reason':'test'}],10
        with patch.object(brain,'judge_transcript',side_effect=answer),patch.object(s,'_add_clip') as add:
            s._ai_check()
        add.assert_not_called()
    def test_stopped_session_ignores_a_pending_signal_answer(self):
        s=session()
        def signals(*a,**k):s.user_stopped=True;return [{'start':0,'end':30,'score':95}],10
        with patch.object(brain,'judge_transcript',return_value=([{'start':0,'end':30,'score':95,'reason':'test'}],10)), \
                patch.object(brain,'judge_signals',side_effect=signals),patch.object(s,'_add_clip') as add:
            s._ai_check()
        add.assert_not_called()
    def test_add_clip_rejects_new_automatic_candidates_after_stop(self):
        s=session();s.user_stopped=True
        with patch.object(jobs,'save'),patch.object(jobs,'submit_live') as submit:
            self.assertFalse(s._add_clip({'start':0,'end':30,'title':'Late automatic'}))
        submit.assert_not_called();self.assertEqual(s.job['clips'],[])

if __name__=='__main__':unittest.main()
