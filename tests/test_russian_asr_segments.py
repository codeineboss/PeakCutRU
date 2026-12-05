"""Russian Zipformer accepts only about20s. Keep all audio and absolute word clocks when splitting."""
import os
import sys
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory(prefix='pc-ru-segments-') as data:
    os.environ.update(PEAKCUT_DATA=data, PEAKCUT_FETCH_MODEL='0')
    from studio import transcribe as tr
    import numpy as np

    class Recognizer:
        def __init__(self, limit=True):
            self.calls, self.streams, self.limit = [], [], limit
            self.fail = False

        def create_stream(self):
            st = SimpleNamespace()
            def accept(sr, samples):
                assert sr ==16000
                st.samples = samples.copy()
            st.accept_waveform = accept
            self.streams.append(st)
            return st

        def decode_streams(self, streams):
            self.calls.append([s.samples for s in streams])
            if self.fail:
                raise RuntimeError('deliberate decoder failure')
            for s in streams:
                if self.limit and len(s.samples)>320000:
                    raise RuntimeError('Reshape: Russian model input exceeds20s')
                s.result = SimpleNamespace(tokens=['▁часть'], timestamps=[0.1])

    def decode(pieces, lang='ru'):
        rec = Recognizer(limit=lang=='ru')
        returned = []
        def give(rec, lang):
            returned.append((rec,lang))
            # Results must be copied while this recognizer is still exclusively held.
            for st in rec.streams:
                st.result = None
        with patch.object(tr, '_take', return_value=rec), patch.object(tr, '_give_back', side_effect=give):
            got = tr.decode_pieces(pieces,lang=lang)
        assert returned ==[(rec,lang)]
        assert len(got)==len(pieces)
        return got,rec

    # The reported24s input, cap+one sample, two caps+one sample, a worker's40s request,
    # silence and the short last piece must all survive. Every original sample appears exactly once.
    for n in [int(20.09*16000),24*16000,19*16000+1,38*16000+1,40*16000,16000//2,4800]:
        audio=np.arange(n,dtype=np.float32)
        got,rec=decode([audio])
        segments=[seg for batch in rec.calls for seg in batch]
        assert all(len(s)<=19*16000 for s in segments)
        assert all(len(s)>=8000 for s in segments) if n>19*16000 else True
        assert np.array_equal(np.concatenate(segments),audio)
        offsets=np.cumsum([0]+[len(x) for x in segments[:-1]])/16000
        assert np.allclose(got[0][1], offsets+0.1)
        assert got[0][0]==['▁часть']*len(segments)

    # Mixed input sizes retain order, grouping and per-input clocks in a bounded batch.
    pieces=[np.ones(24*16000,dtype=np.float32),np.full(4800,2,dtype=np.float32),np.full(40*16000,3,dtype=np.float32)]
    got,rec=decode(pieces)
    assert len(got[1][0])==1 and got[1][1]==[0.1]
    assert all(len(batch)<=len(pieces) for batch in rec.calls)
    for value,original in enumerate(pieces,1):
        actual=[s for batch in rec.calls for s in batch if s[0]==value]
        assert np.array_equal(np.concatenate(actual),original)
        assert got[value-1][1][0]==0.1

    # Other languages keep their original context size.
    got,rec=decode([np.ones(24*16000,dtype=np.float32)],lang='en')
    assert len(rec.calls)==1 and len(rec.calls[0][0])==24*16000

    # Borrowed recognizers are returned once, including decoder errors; the error is not hidden.
    rec=Recognizer(); rec.fail=True
    with patch.object(tr,'_take',side_effect=AssertionError('already borrowed')), patch.object(tr,'_give_back') as give:
        try:
            tr.decode_pieces([np.ones(24*16000,dtype=np.float32)],rec=rec,lang='ru')
            raise AssertionError('decoder failure was hidden')
        except RuntimeError as e:
            assert str(e)=='deliberate decoder failure'
        give.assert_called_once_with(rec,'ru')

    with patch.object(tr, '_speech_chunks', side_effect=MemoryError('test split failure')), \
            patch.object(tr, '_give_back') as give:
        try:
            tr.decode_pieces([np.ones(24*16000, dtype=np.float32)], rec=rec, lang='ru')
            raise AssertionError('split failure was hidden')
        except MemoryError:
            pass
        give.assert_called_once_with(rec, 'ru')

    # Exercise the public path used by both video jobs and live recordings, including two model copies.
    for copies in [1,2]:
        heard=[]
        def take(*args,**kwargs):
            rec=Recognizer(); heard.append(rec); return rec
        progress=[]
        with patch.object(tr,'_take',side_effect=take), patch.object(tr,'_give_back'), \
                patch.object(tr,'REMOTE',''), patch.object(tr,'COPIES',copies), patch.object(tr,'BATCH',2):
            words=tr.transcribe(np.full(65*16000,1000,dtype=np.int16),progress.append,lang='ru')
        assert words and words[0]['s']==0.1
        assert [w['s'] for w in words]==sorted(w['s'] for w in words)
        assert all(0<=w['s']<w['e']<=65 for w in words)
        assert sum(len(s) for r in heard for batch in r.calls for s in batch)==65*16000
        assert max(len(s) for r in heard for batch in r.calls for s in batch)<=19*16000
        assert progress[-1]==1.0
    # The optional ASR worker accepts up to40s per original piece and must use the same protection.
    from fastapi.testclient import TestClient
    from studio import asr_worker
    rec = Recognizer()
    with patch.object(asr_worker, 'TOKEN', 'test-only'), patch.object(asr_worker, 'LANGS', ['ru']), \
            patch.object(asr_worker.fetch_model, 'ready', return_value=True), \
            patch.object(asr_worker, '_card_share', return_value=None), \
            patch.object(tr, '_take', return_value=rec), patch.object(tr, '_give_back'):
        response = TestClient(asr_worker.app).post('/decode',
            content=np.full(40*16000,1000,dtype='<i2').tobytes(),
            headers={'Authorization':'Bearer test-only', 'X-Lang':'ru', 'X-Lens':str(40*16000)})
    assert response.status_code==200, response.text
    assert response.json()['lang']=='ru' and len(response.json()['pieces'])==1
    assert len(response.json()['pieces'][0]['tokens'])>=3
    assert sum(len(s) for batch in rec.calls for s in batch)==40*16000
    print('ALL PASSED: Russian ASR length limit, complete audio, clocks, batch bounds, pool ownership and worker')
