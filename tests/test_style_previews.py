"""Styles use visible owned demo footage, preserve real source frames, and explicitly render private checks."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, '.')
checks = 0


def check(name, ok):
    global checks
    assert ok, name
    checks += 1
    print('PASS ' + name)


def pixel(path, x, y):
    from PIL import Image
    with Image.open(path) as image:
        return image.convert('RGB').getpixel((x, y))


def main(folder):
    os.environ.update(PEAKCUT_DATA=str(folder / 'data'), DATABASE_URL='', PEAKCUT_PROFILE='ru', PEAKCUT_ACCOUNTS='0',
                      PEAKCUT_FETCH_MODEL='0', PEAKCUT_UPDATE_CHECK='0', PEAKCUT_MIN_FREE_DISK_GB='0')
    from fastapi.testclient import TestClient
    from studio import auth, config, ctx, db, facecam, jobs, render, server, style_preview as preview, templates
    db.init()
    client = TestClient(server.app, base_url=config.PUBLIC_URL, headers={'Origin': config.PUBLIC_URL})
    owner = auth.local_user().id
    try:
        with ctx.as_user(owner), patch.object(facecam, 'find', side_effect=AssertionError('No AI discovery')):
            root = config.user_dir(owner)
            root.mkdir(parents=True, exist_ok=True)
            # A previous brown fallback is the only disposable content replaced.
            (root / 'style-sample.txt').write_text('colours')
            source, picture = templates.sample()
            info = templates.sample_info()
            check('fallback is explicitly labelled as a silent illustrative demo', info['kind'] == 'demo' and 'Учебный' in info['label'] and info['width'] == 640 and info['height'] == 360)
            left, right = pixel(picture, 40, 90), pixel(picture, 590, 90)
            check('demo has visibly different left and right edges instead of one brown gradient', left[1] > left[0] + 80 and right[0] > right[1] + 50)
            check('demo supplies a known illustrated camera without running face detection', templates._sample_cam_quiet()['x'] == 16 / 640)
            stamp = source.stat().st_mtime_ns
            check('unchanged demo is reused', templates.sample()[0].stat().st_mtime_ns == stamp)
            catalog = templates.all_templates()
            curated = [x for x in catalog['builtin'] if x['curated']]
            check('curated styles explain their purpose and camera requirements', len(curated) == 7 and all(x['description'] and x['purpose'] for x in curated) and sum(x['manual_camera'] for x in curated) == 3)
            check('old builtins and defaults remain available', templates.get('b-hype') and templates.get('b-cam') and templates.default_id() == 'b-black')
        with patch.object(facecam, 'find', side_effect=AssertionError('No AI discovery')):
            image_response = client.get('/api/templates/sample.jpg')
        check('opening a RU sample image never calls face discovery', image_response.status_code == 200)
        look = templates.get('b-black')['look']
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        result = client.post('/api/templates/preview', json={'look': look, 'start': 0})
        check('explicit button renders a five-second MP4 using the real renderer', result.status_code == 200 and result.json()['duration'] == 5 and not result.json()['cached'])
        data = result.json()
        check('preview API contains no filesystem paths', str(folder) not in result.text and not any(k in data for k in ('path', 'source_path')))
        content = client.get(data['url'], headers={'Range': 'bytes=0-99'})
        check('owned preview supports byte ranges and private no-store caching', content.status_code == 206 and len(content.content) == 100 and 'private' in content.headers['cache-control'] and 'no-store' in content.headers['cache-control'])
        check('preview cover is available privately', client.get(data['cover_url']).status_code == 200)
        with ctx.as_user(owner):
            token = data['url'].rsplit('/', 1)[-1][:-4]
            rendered = preview.media_path(token, 'mp4')
            video_info = templates._sample_probe(rendered)
            cover = preview.media_path(token, 'jpg')
            check('style check is a real full-resolution vertical file', video_info['width'] == 1080 and video_info['height'] == 1920 and 4.9 < video_info['duration'] < 5.2)
            check('fit exports black bars and an unchanged full source frame', max(pixel(cover, 540, 100)) < 8 and pixel(cover, 65, 800)[1] > pixel(cover, 65, 800)[0] + 50)
        with patch.object(preview.subprocess, 'Popen', side_effect=AssertionError('No duplicate render')):
            cached = client.post('/api/templates/preview', json={'look': look, 'start': 0})
        check('an unchanged request uses the cached exact render', cached.status_code == 200 and cached.json()['cached'] and cached.json()['url'] == data['url'])
        check('style checking never modifies source footage', hashlib.sha256(source.read_bytes()).hexdigest() == before)

        with ctx.as_user(owner):
            # Replacing the selected sample while the encoder starts cannot change its copied input.
            original_bytes = source.read_bytes()
            launch = preview.subprocess.Popen
            snapshots = []
            def replace_sample(command, *args, **kwargs):
                if len(command) > 2 and command[1:3] == ['-m', 'studio.style_preview']:
                    snapshots.extend(config.TMP_DIR.glob('style-check-*/source.mp4'))
                    source.write_bytes(b'changed in another tab')
                return launch(command, *args, **kwargs)
            try:
                with patch.object(preview.subprocess, 'Popen', side_effect=replace_sample):
                    race = preview.preview({'look': look, 'start': 1})
                check('a source change during encoding cannot replace the immutable render snapshot', snapshots and not race['cached'] and preview.media_path(race['url'].rsplit('/', 1)[-1][:-4], 'mp4').is_file())
            finally:
                source.write_bytes(original_bytes)
            version = templates.sample_v()
            stamp = source.stat().st_mtime_ns
            os.utime(source, ns=(stamp + 2_000_000, stamp + 2_000_000))
            check('sample cache versions distinguish changes within the same second', templates.sample_v() > version)
            def timeout(*args, **kwargs):
                raise subprocess.TimeoutExpired('owned-worker', 75)
            fake = SimpleNamespace(communicate=timeout)
            with patch.object(preview.subprocess, 'Popen', return_value=fake), patch.object(preview, '_stop') as stop:
                try:
                    preview.preview({'look': look, 'start': 2})
                    failed = False
                except RuntimeError:
                    failed = True
            check('timed-out workers are stopped and their temporary source copies removed', failed and stop.call_args.args == (fake,) and not list(config.TMP_DIR.glob('style-check-*')))
            check('preview encoder lock is released after timeout', preview._encoder.acquire(blocking=False))
            preview._encoder.release()

        other, _ = auth._create('style-other@example.com', 'Other style owner', password_hash='x')
        auth.mark_verified(other.id)
        with patch.object(auth, '_local', other):
            check('another account cannot read the private video token', client.get(data['url']).status_code == 404)
            check('another account cannot read the private cover token', client.get(data['cover_url']).status_code == 404)
        check('arbitrary media names cannot expose files', client.get('/api/templates/preview/not-a-token.mp4').status_code == 404)
        with ctx.as_user(owner):
            cache = preview._folder()
            link = cache / ('f' * 64 + '.mp4')
            try:
                link.symlink_to(source)
            except OSError as error:
                if os.name != 'nt' or getattr(error, 'winerror', None) != 1314:
                    raise
                print('SKIP symlink check: Windows does not allow this account to create links')
            else:
                check('symlink cache entries are never served', preview.media_path('f' * 64, 'mp4') is None)
            protected = cache / 'keep-user-note.txt'
            protected.write_text('keep')
            for n in range(5):
                (cache / (f'{n:064x}' + '.mp4')).write_bytes(b'x' * 100)
            preview._clean()
            check('cache retains at most three checks and preserves unrelated files', len([p for p in preview._entries() if p.suffix == '.mp4']) <= 3 and protected.read_text() == 'keep' and source.exists())
            (root / 'style-sample-cam.json').unlink()
        missing_cam = client.post('/api/templates/preview', json={'look': templates.get('b-game-top')['look']})
        check('camera styles require explicit selected source when no cached camera exists', missing_cam.status_code == 400 and 'Выделите камеру' in missing_cam.text)
        with ctx.as_user(owner):
            job = jobs.create({'type': 'file', 'name': 'Vertical source'}, {}, enqueue=False)
            original = Path(job['dir']) / 'source.mp4'
            subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=180x320:rate=24', '-t', '4',
                            '-c:v', 'libx264', '-threads', '1', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(original)], check=True)
            job.update(status='done', source_path=str(original), clips=[])
            jobs.save(job)
            original_hash = hashlib.sha256(original.read_bytes()).hexdigest()
            with patch.object(facecam, 'find', side_effect=AssertionError('No AI discovery')):
                templates.pick_sample(job['id'])
            actual = templates.sample_info()
            check('choosing vertical footage retains the full original aspect ratio', actual['kind'] == 'video' and actual['width'] == 360 and actual['height'] == 640)
            check('choosing a sample never alters the source or saved pick', hashlib.sha256(original.read_bytes()).hexdigest() == original_hash and templates._picked() == job['id'])
            check('square and tall black-background styles retain fit geometry', render.geometry(320, 320, 'fit')[0] == 'fit' and render.geometry(180, 640, 'fit')[0] == 'fit')
            # Render two small real checks: the square circle keeps its shape; tall footage gets side bars.
            for label, width, height in [('square', 240, 240), ('tall', 120, 480)]:
                image_source = folder / f'{label}.mp4'
                subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'color=c=lime:s={width}x{height}:r=5',
                                '-t', '0.4', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', str(image_source)], check=True)
                out = folder / label
                render._qsv_ok = False
                got = render.render_clip(image_source, out, 'shape', {'start': 0, 'end': .4, 'look': look}, [], width, height)
                jpg = out / got['cover']
                check(label + ' fit has black padding and undistorted green image', max(pixel(jpg, 10, 10)) < 10 and pixel(jpg, 540, 960)[1] > 180)
                check(label + ' fit preserves exact source aspect ratio',
                      (max(pixel(jpg, 540, 400)) < 10 and pixel(jpg, 540, 430)[1] > 180 and pixel(jpg, 540, 1490)[1] > 180 and max(pixel(jpg, 540, 1510)) < 10) if label == 'square' else
                      (max(pixel(jpg, 290, 960)) < 10 and pixel(jpg, 310, 960)[1] > 180 and pixel(jpg, 770, 960)[1] > 180 and max(pixel(jpg, 790, 960)) < 10))
        print(f'{checks} checks passed')
    finally:
        client.close()
        db.engine.dispose()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-styles-preview-') as temp:
        main(Path(temp))
