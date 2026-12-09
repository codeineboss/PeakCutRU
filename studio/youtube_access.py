"""An explicitly imported YouTube session, private to one PeakCut user."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from urllib.parse import urlparse

from . import config, ctx

MAX_BYTES = 200 * 1024
_lock = threading.RLock()
_active = set()
_required = {}


def needed(url):
    """Only use a login for URLs that have actually asked for one recently."""
    with _lock:
        return _required.get((ctx.uid_or_none(), url), 0) > time.monotonic()


def remember(url):
    with _lock:
        if len(_required) >= 256:
            _required.pop(next(iter(_required)))
        _required[(ctx.uid(), url)] = time.monotonic() + 600


def _path():
    folder = config.user_dir(ctx.uid()) / 'secrets'
    target = folder / 'youtube-cookies.txt'
    if folder.is_symlink() or target.is_symlink():
        raise ValueError('Папка авторизации YouTube недоступна.')
    return target


def _read(path):
    with path.open('rb') as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Сохранённый файл cookies слишком большой. Подключите экспорт только для YouTube.')
    return data


def _clean(data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError('Выберите cookies.txt размером до 200 КиБ, экспортированный только для YouTube.')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeError:
        raise ValueError('Нужен текстовый cookies.txt в формате Netscape, а не JSON или архив.') from None
    if not text.startswith(('# Netscape HTTP Cookie File', '# HTTP Cookie File')) or '\0' in text:
        raise ValueError('Нужен cookies.txt в формате Netscape. Как получить файл: Настройки → Загрузка видео.')
    rows, ignored, expired = [], 0, 0
    for line in text.splitlines():
        httponly = line.startswith('#HttpOnly_')
        if not line.strip() or (line.startswith('#') and not httponly):
            continue
        parts = line.removeprefix('#HttpOnly_').split('\t')
        if len(parts) != 7:
            raise ValueError('Не удалось прочитать cookies.txt. Экспортируйте файл в формате Netscape заново.')
        domain, subdomains, path, secure, expires, name, value = parts
        host = domain.lstrip('.').lower()
        if host != 'youtube.com' and not host.endswith('.youtube.com'):
            ignored += 1
            continue
        if (not re.fullmatch(r'(?:[a-z0-9-]+\.)*youtube\.com', host) or
                subdomains not in ('TRUE', 'FALSE') or secure not in ('TRUE', 'FALSE') or
                not path.startswith('/') or not name or len(name) > 256 or len(value) > 16384 or
                len(expires) > 19 or not expires.isascii() or not expires.isdigit() or
                any(ord(c) < 32 or ord(c) == 127 for c in ''.join(parts))):
            raise ValueError('Файл cookies повреждён. Экспортируйте cookies YouTube заново.')
        if int(expires) and int(expires) < time.time():
            expired += 1
            continue
        domain = ('.' if subdomains == 'TRUE' else '') + host
        rows.append('\t'.join([('#HttpOnly_' if httponly else '') + domain, subdomains, path,
                               secure, expires, name, value]))
        if len(rows) > 500:
            raise ValueError('Слишком много cookies. Экспортируйте файл только для YouTube.')
    if not rows:
        raise ValueError('В файле нет действующих cookies YouTube. Войдите в свой аккаунт и экспортируйте файл заново.')
    clean = ('# Netscape HTTP Cookie File\n# Private YouTube session; do not share.\n' + '\n'.join(rows) + '\n').encode('utf-8')
    return clean, len(rows), ignored + expired


def status():
    with _lock:
        path = _path()
        if not path.is_file():
            return {'configured': False, 'cookies': 0}
        data = _read(path)
        return {'configured': True, 'cookies': sum(bool(x) and not x.startswith(b'#') or x.startswith(b'#HttpOnly_')
                                                  for x in data.splitlines()), 'saved_at': path.stat().st_mtime}


def save(data):
    clean, count, ignored = _clean(data)
    with _lock:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != 'nt':
            path.parent.chmod(0o700)
        fd, name = tempfile.mkstemp(prefix='yt-import-', suffix='.tmp', dir=path.parent)
        temp = Path(name)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(clean)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    ctx.bump()
    return {**status(), 'ignored': ignored}


def remove():
    with _lock:
        path = _path()
        path.unlink(missing_ok=True)
        for key in list(_required):
            if key[0] == ctx.uid():
                _required.pop(key, None)
        # Only inactive copies made by this module, never arbitrary user files.
        for item in path.parent.glob('yt-session-*.txt'):
            if (re.fullmatch(r'yt-session-[a-z0-9_]{8}\.txt', item.name) and
                    item not in _active and not item.is_symlink() and item.is_file()):
                try:
                    item.unlink()
                except OSError:
                    pass
    ctx.bump()
    return {'configured': False, 'cookies': 0}


@contextmanager
def snapshot(url):
    host = (urlparse(url).hostname or '').lower()
    if ctx.uid_or_none() is None or not (host == 'youtu.be' or host == 'youtube.com' or host.endswith('.youtube.com')):
        yield None
        return
    temp = None
    completed = False
    try:
        with _lock:
            path = _path()
            if path.is_file():
                # yt-dlp can rewrite its cookie jar when closing it. Give it a
                # disposable copy, so it cannot recreate a removed login file.
                original = _read(path)
                revision = hashlib.sha256(original).digest()
                generation = (path.stat().st_mtime_ns, path.stat().st_ino)
                clean, _, _ = _clean(original)
                fd, name = tempfile.mkstemp(prefix='yt-session-', suffix='.txt', dir=path.parent)
                temp = Path(name)
                with os.fdopen(fd, 'wb') as out:
                    out.write(clean)
                _active.add(temp)
        yield str(temp) if temp else None
        completed = True
    finally:
        if temp:
            with _lock:
                if completed:
                    try:
                        # Keep legitimate session refreshes, but never recreate a
                        # removed login or overwrite a file the user has replaced.
                        current = _read(_path())
                        updated, _, _ = _clean(_read(temp))
                        stat = _path().stat()
                        if ((stat.st_mtime_ns, stat.st_ino) == generation and
                                hashlib.sha256(current).digest() == revision and updated != current):
                            save(updated)
                    except (OSError, ValueError):
                        pass
                _active.discard(temp)
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    # Kept in the same private folder, never in a public cache.
                    # The Remove button can clean it once its reader releases it.
                    pass
