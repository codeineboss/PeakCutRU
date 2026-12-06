"""Russian video minimums inherit safely without changing live recording controls."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(data):
    os.environ.update(PEAKCUT_PROFILE='ru', PEAKCUT_DATA=data, DATABASE_URL='',
                      PEAKCUT_ACCOUNTS='0', PEAKCUT_FETCH_MODEL='0')
    from studio import auth, creators, ctx, db, jobs
    db.init()
    try:
        with ctx.as_user(auth.local_user().id):
            c = creators.create({'name': 'Минимум для видео'})
            assert (c['min_clips'], c['max_clips']) == (10, 20)
            live_controls = {k: c[k] for k in ('buffer_min', 'live_per_hour', 'ai_every_min', 'auto_watch', 'must_clip_min')}
            job = jobs.create({'type': 'file', 'name': 'Видео'}, {}, creator=c['id'], enqueue=False)
            assert (job['options']['min_clips'], job['options']['max_clips']) == (10, 20)
            c = creators.update(c['id'], {'min_clips': 15})
            assert c['max_clips'] >= 15
            c = creators.update(c['id'], {'max_clips': 4})
            assert (c['min_clips'], c['max_clips']) == (4, 4)
            assert all(c[k] == v for k, v in live_controls.items())
            saved = (creators.root(c['id']) / 'creator.json').read_bytes()
            previous = copy.deepcopy(c)
            for invalid in (True, float('nan'), float('inf')):
                try:
                    creators.update(c['id'], {'min_clips': invalid})
                    raise AssertionError('invalid count was accepted')
                except ValueError:
                    pass
            try:
                creators.update(c['id'], {'min_clips': 12, 'max_clips': 8})
                raise AssertionError('contradictory video limits were accepted')
            except ValueError:
                pass
            assert c == previous
            assert creators.get(c['id']) == previous
            assert (creators.root(c['id']) / 'creator.json').read_bytes() == saved
            old = json.loads(saved)
            old.pop('min_clips')
            old['max_clips'] = 6
            (creators.root(c['id']) / 'creator.json').write_text(json.dumps(old), encoding='utf-8')
            creators.forget(ctx.uid())
            restored = creators.get(c['id'])
            assert (restored['min_clips'], restored['max_clips']) == (10, 10)
            assert all(restored[k] == v for k, v in live_controls.items())
            inherited = jobs.create({'type': 'file', 'name': 'Старый стример'}, {}, creator=c['id'], enqueue=False)
            assert inherited['options']['min_clips'] == 10
            explicit = jobs.create({'type': 'file', 'name': 'Свой лимит'}, {'max_clips': 3}, creator=c['id'], enqueue=False)
            assert (explicit['options']['min_clips'], explicit['options']['max_clips']) == (3, 3)
            rules = creators._rules({'min_clips': 10, 'max_clips': 6}, restored)
            assert (rules['min_clips'], rules['max_clips']) == (10, 10)
            print('PASS Russian video minimum, creator inheritance, old ceilings, atomic validation and unchanged live controls')
    finally:
        db.engine.dispose()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-min-settings-') as temporary:
        main(temporary)
