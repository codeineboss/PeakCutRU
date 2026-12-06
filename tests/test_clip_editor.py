"""Manual timeline uses the retained source clock, owner checks and bounded local previews."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, '.')


def check(name, ok):
    assert ok, name
    print('PASS ' + name)


def rejected(call):
    try:
        call()
    except ValueError:
        return True
    return False


def main(folder):
    os.environ.update(PEAKCUT_DATA=str(folder / 'data'), DATABASE_URL='', PEAKCUT_ACCOUNTS='0', PEAKCUT_VERIFY_EMAIL='0',
                      PEAKCUT_FETCH_MODEL='0', PEAKCUT_UPDATE_CHECK='0')
    from fastapi.testclient import TestClient
    from studio import auth, clip_editor as editor, config, ctx, db, jobs, render, server
    db.init()
    client = TestClient(server.app, base_url=config.PUBLIC_URL, headers={'Origin': config.PUBLIC_URL})
    owner = auth.local_user().id
    with ctx.as_user(owner):
        job = jobs.create({'type': 'file', 'name': 'Локальное видео'}, {}, enqueue=False)
        source = Path(job['dir']) / 'source.mp4'
        subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=15',
                        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000', '-t', '40', '-c:v', 'libx264',
                        '-preset', 'ultrafast', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)], check=True)
        piece = Path(job['dir']) / 'retained.ts'
        subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-i', str(source), '-c', 'copy', '-f', 'mpegts', str(piece)], check=True)
        clip = {'id': 'manual1', 'status': 'done', 'start': 10., 'end': 20., 'score': 93, 'version': 0,
                'selection': {'quote': 'Старая цитата'}, 'vision': {'checked': True}, 'reason': 'Старые границы',
                'requires_review': True, 'style': 'bounce', 'layout': 'blur', 'captions': False,
                'hook': 'Момент', 'title': 'Клип', 'description': '', 'hashtags': []}
        job.update(status='done', source_path=str(source), clips=[clip], width=320, height=180, creator='')
        job.pop('duration', None)
        (Path(job['dir']) / 'words.json').write_text(json.dumps([{'w': 'Начало', 's': 9, 'e': 10}, {'w': 'Момент', 's': 12, 'e': 13}]))
        jobs.save(job)
    base = f"/api/jobs/{job['id']}/clips/{clip['id']}/editor"
    try:
        before = deepcopy(job)
        with patch.object(editor.subprocess, 'Popen', wraps=editor.subprocess.Popen) as launch:
            info = client.get(base)
        check('opening the timeline reads metadata without launching ffmpeg', info.status_code == 200 and all(call.args[0][0] != 'ffmpeg' for call in launch.call_args_list))
        data = info.json()
        check('missing whole-video duration is probed instead of becoming a zero bound', 39.9 <= data['available_end'] <= 40.2 and data['available_start'] == 0)
        job['duration'] = 4000
        check('a stale longer job duration cannot advertise footage beyond the actual file', client.get(base).json()['available_end'] == data['available_end'])
        job.pop('duration')
        check('metadata contains transcript and no private source or cache paths', data['words'][1]['w'] == 'Момент' and str(folder) not in info.text and 'source_path' not in info.text)
        check('opening the editor leaves job and clip metadata unchanged', job == before and data['status'] == 'needs_preview')
        made = client.post(base + '/preview', json={'start': 10, 'end': 20})
        check('a local preview returns a ready URL with mapped source times', made.status_code == 200 and made.json()['status'] == 'ready' and made.json()['preview_start'] == 0)
        url = made.json()['preview_url']
        content = client.get(url, headers={'Range': 'bytes=0-99'})
        check('owned preview URLs support browser byte ranges', content.status_code == 206 and len(content.content) == 100 and content.headers['content-range'].startswith('bytes 0-99/'))
        check('preview has private cache headers and browser-compatible MP4 bytes', 'private' in content.headers['cache-control'] and 'no-store' in content.headers['cache-control'] and b'ftyp' in content.content)
        check('preview creation never changes the selected clip or its original source', job == before and source.is_file())
        token = url.rsplit('/', 1)[-1][:-4]
        cached = editor.media_path(job, clip, token)
        tracks = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(cached)], capture_output=True, check=True).stdout)['streams']
        video = next(s for s in tracks if s['codec_type'] == 'video')
        check('browser preview has bounded dimensions, H264 video and AAC audio', video['width'] <= 640 and video['height'] <= 360 and video['codec_name'] == 'h264' and any(s.get('codec_name') == 'aac' for s in tracks))
        for invalid in ('not-a-token', '0' * 64, '..%2fsource'):
            check('unlisted media token cannot expose a file ' + invalid[:12], client.get(base + '/media/' + invalid + '.mp4').status_code == 404)
        # FileResponse may only read exact owned cache files, including after a symlink is inserted.
        target = editor.media_path(job, clip, token)
        link = target.with_name(editor._prefix(clip) + '-' + 'f' * 64 + '.mp4')
        link.symlink_to(source)
        check('a symlink is never served as editor media', client.get(base + '/media/' + 'f' * 64 + '.mp4').status_code == 404)
        with patch.object(auth, '_local', SimpleNamespace(id='another-owner', is_admin=False)):
            check('another account cannot open editor metadata', client.get(base).status_code == 404)
            check('another account cannot generate a preview', client.post(base + '/preview', json={'start': 10, 'end': 20}).status_code == 404)
            check('another account cannot read a preview token', client.get(url).status_code == 404)
        check('decimal time fields accept an exact three-second range without rounding it',
              editor.checked_bounds(1.004, 4.004) == (1.004, 4.004))
        for start, end in [(0, 2.9), (0, 181), (-.001, 10), (30, 41), (True, 10), ('NaN', 10), (0, 'Infinity')]:
            before = deepcopy(job)
            with ctx.as_user(owner), patch.object(jobs._q, 'put') as put:
                check('invalid manual timing is rejected ' + repr((start, end)), rejected(lambda: jobs.request_render(job['id'], clip['id'], {'start': start, 'end': end})))
                check('invalid timing changes neither original metadata nor queue', job == before and not put.called)
        with ctx.as_user(owner), patch.object(jobs._q, 'put'):
            jobs.request_render(job['id'], clip['id'], {'start': 8.123, 'end': 23.456})
        check('manual boundaries keep exact precision and invalidate old evidence', clip['start'] == 8.123 and clip['end'] == 23.456 and clip['score'] == 0 and not any(k in clip for k in ('selection', 'vision', 'reason')))
        check('manual edit preserves the publishing review guard', clip['requires_review'] and clip['selection_source'] == 'manual' and clip['boundary_quality'] == 'manual')
        captured = []
        (Path(job['dir']) / 'clips').mkdir(exist_ok=True)
        def rendered(src, out, cid, local, *args, **kwargs):
            captured.append((src, local['start'], local['end']))
            return {'file': cid + '.mp4'}
        with ctx.as_user(owner), patch.object(jobs, 'can_listen', return_value=True), patch.object(jobs, '_listen') as listen, \
                patch.object(jobs, 'save'), patch.object(jobs, '_notify_live_clip'), patch.object(jobs.creators, 'log'), \
                patch.object(render, 'render_clip', side_effect=rendered):
            jobs.render_one(job, clip, [])
        check('the first manual render skips AI retiming and renders exact user bounds', not listen.called and captured == [(source, 8.123, 23.456)] and clip['status'] == 'done')
        # A 40-second retained TS starts at second 100 on the live clock.
        clip.update(src=str(piece), src_offset=100., src_end=140., start=108., end=125., status='done')
        job.update(kind='live', duration=9999)
        live = client.get(base).json()
        check('live availability uses the saved segment clock rather than job duration', live['available_start'] == 100 and 139.9 <= live['available_end'] <= 140 and live['source_start'] == 100)
        made = client.post(base + '/preview', json={'start': 108, 'end': 125})
        check('retained TS footage becomes seekable MP4 at the correct offset', made.status_code == 200 and made.json()['preview_start'] == 100 and client.get(made.json()['preview_url'], headers={'Range': 'bytes=0-9'}).status_code == 206)
        with ctx.as_user(owner), patch.object(jobs._q, 'put'):
            before = deepcopy(job)
            check('live cannot extend into a full VOD with an unrelated clock', rejected(lambda: jobs.request_render(job['id'], clip['id'], {'start': 90, 'end': 120})) and job == before)
        # Full VOD can be selected explicitly when a saved piece is too narrow.
        job.update(kind='video', duration=40)
        clip.update(src_offset=10., src_end=30., start=12., end=24.)
        before = deepcopy(job)
        with ctx.as_user(owner), patch.object(jobs._q, 'put'):
            check('invalid template prevents source promotion and all mutations', rejected(lambda: jobs.request_render(job['id'], clip['id'], {'start': 2, 'end': 35, 'template': 'missing'})) and job == before)
            jobs.request_render(job['id'], clip['id'], {'start': 2, 'end': 35})
        check('extending VOD explicitly promotes full source and removes stale offsets', clip['start'] == 2 and clip['end'] == 35 and not any(k in clip for k in ('src', 'src_offset', 'src_end')) and job['source_path'] == str(source) and piece.exists())
        # Cache size/count and cleanup apply only to exact owned names.
        cache = editor._folder(job, create=True)
        protected = cache / 'user-notes.txt'
        protected.write_text('keep')
        stale = cache / (editor._prefix(clip) + '-' + 'a' * 64 + '-' + 'b' * 32 + '.part.mp4')
        stale.write_bytes(b'partial')
        for i in range(4):
            (cache / (editor._prefix(clip) + '-' + f'{i:064x}' + '.mp4')).write_bytes(b'x' * 100)
        with patch.object(editor, 'MAX_BYTES', 150):
            editor._clean(job, clip)
        check('cache cleanup bounds file count and total bytes without touching user files', len(editor._entries(job)) <= 1 and sum(p.stat().st_size for p in editor._entries(job)) <= 150 and protected.read_text() == 'keep' and not stale.exists() and source.exists() and piece.exists())
        for i in (6, 7):
            (cache / (editor._prefix(clip) + '-' + f'{i:064x}' + '.mp4')).write_bytes(b'x' * 100)
        with patch.object(Path, 'unlink', side_effect=PermissionError('browser holds cache open')), \
                patch.object(editor, 'MAX_BYTES', 200), patch.object(editor, 'MAX_FILE_BYTES', 100), \
                patch.object(editor.subprocess, 'Popen') as launch:
            locked = client.post(base + '/preview', json={'start': 5, 'end': 12})
        check('locked Windows cache files are skipped and a full budget prevents encoding', locked.status_code == 503 and not launch.called and protected.exists() and source.exists())
        editor._clean(job, clip)
        # A lock is returned immediately, and failed encodes leave no partial files.
        editor._encoder.acquire()
        try:
            busy = client.post(base + '/preview', json={'start': 3, 'end': 9})
        finally:
            editor._encoder.release()
        check('a busy preview encoder returns promptly with 503', busy.status_code == 503)
        real_launch = editor.subprocess.Popen
        owned = []
        def failed(command, **kwargs):
            Path(command[-1]).write_bytes(b'partial')
            process = real_launch([sys.executable, '-c', 'import time; time.sleep(30)'], **kwargs)
            owned.append(process)
            return process
        real_wait = subprocess.Popen.wait
        def wait_deadline(process, timeout=None):
            if timeout == 75:
                raise subprocess.TimeoutExpired('owned-encoder', timeout)
            return real_wait(process, timeout=timeout)
        with patch.object(editor.subprocess, 'Popen', side_effect=failed), patch.object(real_launch, 'wait', wait_deadline):
            failed_response = client.post(base + '/preview', json={'start': 4, 'end': 10})
        check('a timed-out encoder is stopped and removes only its own partial file', failed_response.status_code == 503 and owned[0].poll() is not None and not list(cache.glob('*.part.mp4')) and protected.exists() and source.exists())
        check('encoder semaphore is released after failure', editor._encoder.acquire(blocking=False))
        editor._encoder.release()
    finally:
        client.close()
        db.engine.dispose()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-clip-editor-') as folder:
        main(Path(folder))
