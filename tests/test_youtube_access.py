"""Explicit YouTube login files remain private, scoped and disposable. No real account or network."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, '.')
COUNT = 0


def check(name, condition):
    global COUNT
    assert condition, name
    COUNT += 1
    print('PASS ' + name)


def main(folder):
    os.environ.update(PEAKCUT_DATA=str(folder / 'data'), DATABASE_URL='', PEAKCUT_PROFILE='ru',
                      PEAKCUT_ACCOUNTS='0', PEAKCUT_FETCH_MODEL='0', PEAKCUT_UPDATE_CHECK='0')
    from fastapi.testclient import TestClient
    from studio import auth, config, ctx, db, media, preview, safe, server, youtube_access as access
    db.init()
    owner = auth.local_user()
    client = TestClient(server.app, base_url=config.PUBLIC_URL, headers={'Origin': config.PUBLIC_URL})
    url = 'https://www.youtube.com/watch?v=testfixture'
    token = 'synthetic-session-value'
    raw = ('# Netscape HTTP Cookie File\n'
           '#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t9999999999\tSID\t' + token + '\n'
           '.unrelated.example\tTRUE\t/\tTRUE\t9999999999\tOTHER\tunrelated-private-marker\n').encode()
    try:
        initial = client.get('/api/youtube/access')
        check('status starts disconnected and never returns a cookie value', initial.status_code == 200 and initial.json()['configured'] is False and token not in initial.text)
        saved = client.put('/api/youtube/access', content=raw, headers={'Content-Type': 'application/octet-stream'})
        check('explicit upload stores a YouTube cookie file', saved.status_code == 200 and saved.json()['configured'] and saved.json()['cookies'] == 1)
        check('unrelated browser sites are removed', saved.json()['ignored'] == 1)
        check('status is private no-store and has no values or filesystem paths', token not in saved.text and str(folder) not in saved.text and 'no-store' in saved.headers['cache-control'])
        with ctx.as_user(owner.id):
            source = access._path()
            stored = source.read_bytes()
            digest = hashlib.sha256(stored).hexdigest()
            check('only YouTube session data is persisted', token.encode() in stored and b'unrelated-private-marker' not in stored)
            if os.name != 'nt':
                check('private files have owner-only permissions on POSIX', source.stat().st_mode & 0o777 == 0o600)
            with access.snapshot(url) as cookie:
                copy = Path(cookie)
                check('downloader receives a separate private snapshot', copy != source and copy.read_bytes() == stored)
                # Exercise the real yt-dlp Netscape reader without contacting YouTube.
                with media._ydl({'cookiefile': cookie}) as downloader:
                    loaded = list(downloader.cookiejar)
                    check('real yt-dlp cookie parser accepts the imported HttpOnly session', any(c.name == 'SID' and c.value == token for c in loaded))
            check('snapshot is removed and the session remains usable after yt-dlp normalizes it', not copy.exists() and token.encode() in source.read_bytes() and b'unrelated-private-marker' not in source.read_bytes())
            stored = source.read_bytes()
            with access.snapshot(url) as cookie:
                Path(cookie).write_bytes(stored.replace(token.encode(), b'rotated-synthetic-session'))
            check('legitimate downloader cookie refreshes are retained', b'rotated-synthetic-session' in source.read_bytes())
            access.save(raw)
            with access.snapshot(url) as cookie:
                access.save(raw.replace(token.encode(), b'new-upload-session'))
                Path(cookie).write_bytes(stored.replace(token.encode(), b'old-download-session'))
            check('an older download cannot overwrite newly uploaded credentials', b'new-upload-session' in source.read_bytes())
            access.save(raw)
            stored = source.read_bytes()
            digest = hashlib.sha256(stored).hexdigest()
        for value in (b'not cookies', b'\0', b'x' * (access.MAX_BYTES + 1), raw.replace(b'.youtube.com', b'.youtube.com.evil.invalid')):
            result = client.put('/api/youtube/access', content=value)
            check('malformed, oversized or unrelated files cannot replace a login', result.status_code == 400)
        blocked = client.put('/api/youtube/access', content=raw, headers={'Origin': 'https://untrusted.example'})
        check('cross-site uploads are denied', blocked.status_code == 403)
        with ctx.as_user(owner.id):
            check('rejected uploads preserve the original file byte for byte', hashlib.sha256(source.read_bytes()).hexdigest() == digest)
        other, _ = auth._create('youtube-other@example.com', 'Other owner', password_hash='x')
        auth.mark_verified(other.id)
        with patch.object(auth, '_local', other):
            check('another owner cannot see or remove the session', client.get('/api/youtube/access').json()['configured'] is False and client.delete('/api/youtube/access').status_code == 200)
        with ctx.as_user(owner.id):
            check('another owner deletion leaves this owner unchanged', source.read_bytes() == stored)
            def details(link):
                return {'title': ctx.uid(), 'uploader': 'fixture', 'duration': 10, 'kind': 'video', 'is_live': False}
            with patch.object(media, '_oembed', return_value={}), patch.object(media, 'info', side_effect=details):
                own_preview = media.preview(url)
                with ctx.as_user(other.id):
                    other_preview = media.preview(url)
                check('private video titles cannot leak through the shared preview cache', own_preview['title'] == owner.id and other_preview['title'] == other.id)
            seen = []
            check('ordinary public videos remain anonymous', media._yt(url, lambda options: seen.append(options) or 'public') == 'public' and seen == [{}])
            attempts = []

            def work(options):
                attempts.append(dict(options))
                if not options.get('cookiefile'):
                    raise RuntimeError('ERROR: [youtube] fixture: Sign in to confirm your age. This video may be inappropriate for some users.')
                path = Path(options['cookiefile'])
                check('authenticated download gets only a local cookie file, no proxy or alternate client', set(options) == {'cookiefile'} and token in path.read_text())
                return 'authenticated'

            media._yt_refused_until = 0
            check('a real login requirement triggers one owner-scoped retry', media._yt(url, work) == 'authenticated' and len(attempts) == 2)
            check('completed auth attempt leaves no cookie snapshot', not Path(attempts[-1]['cookiefile']).exists())
            attempts.clear()
            media._yt_refused_until = 10**12
            check('known protected video uses its session without anonymous route cooldown', media._yt(url, work) == 'authenticated' and len(attempts) == 1)
            check('cookies never go to other platforms', media._yt('https://kick.com/example', lambda options: options) == {})

            def failed(options):
                raise RuntimeError('Cookie: ' + token + ' Sign in to confirm your age. D:\\private\\cookies.txt')

            try:
                media._yt(url, failed)
            except RuntimeError as error:
                text = str(error)
                trace = traceback.format_exc()
            check('authenticated downloader failures never expose cookie contents or original diagnostics', token not in text and token not in trace and 'D:\\private' not in text and 'Загрузка видео' in text)
            directory = folder / 'preview'
            directory.mkdir()
            (directory / 'preview.mp4').write_bytes(b'test-video')
            proc = SimpleNamespace(returncode=0, stderr=io.BytesIO())

            def communicate(timeout):
                cookie_path = Path(command[command.index('--cookies') + 1])
                check('visual preview receives the same owner-scoped session', cookie_path.exists() and token in cookie_path.read_text())
                return None, b''

            proc.communicate = communicate
            command = []

            def launch(args, **kwargs):
                command.extend(args)
                return proc

            with patch.object(preview.subprocess, 'Popen', side_effect=launch):
                result = preview.download(url, directory, 0, 10)
            check('visual preview cleans its private cookie copy', result.name == 'preview.mp4' and not Path(command[command.index('--cookies') + 1]).exists())

            def finish_after_remove(options):
                path = Path(options['cookiefile'])
                access.remove()
                path.write_bytes(stored)  # yt-dlp may save its own jar at the end
                return 'done'

            check('an in-flight request cannot resurrect a removed login', media._yt(url, finish_after_remove) == 'done' and not source.exists())
            check('all disposable copies are gone after removal', not list(source.parent.glob('yt-session-*.txt')))
            media._yt_refused_until = 0
            calls = []
            check('after removal ordinary downloads remain anonymous', media._yt(url, lambda options: calls.append(options) or True) and calls == [{}])
        plain = safe.friendly('ERROR: [youtube] fixture: Sign in to confirm your age. Use --cookies-from-browser or --cookies. See https://example.com/export')
        check('age restriction becomes Russian instructions, not masked developer links', 'подтверждения возраста' in plain and 'Загрузка видео' in plain and '[file]' not in plain and '--cookies' not in plain)
        check('age requirement does not count as a bot refusal', not media.note_refusal(url, 'Sign in to confirm your age'))
        check('other platforms are not mislabelled as a YouTube age error', 'YouTube' not in safe.friendly('ERROR: [twitch] fixture: This video is age-restricted'))
        check('removing an already absent session is idempotent', client.delete('/api/youtube/access').json()['configured'] is False)
        print(f'{COUNT} checks passed')
    finally:
        client.close()
        db.engine.dispose()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-youtube-access-') as folder:
        main(Path(folder))
