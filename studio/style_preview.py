"""Five-second style checks, rendered only when requested; no downloads or AI service calls."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from . import config, ctx, media, templates
from .clip_editor import number, _stop

MAX_BYTES = 60 * 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ITEMS = 3
PREVIEW_SECONDS = 5
TOKEN = re.compile(r"[a-f0-9]{64}")
_encoder = threading.Lock()
_secret = os.urandom(32)


def _folder(create=False):
    folder = config.user_dir(ctx.uid()) / "style-checks"
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Папка проверки стилей недоступна.")
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def _entries():
    folder = _folder()
    return [p for p in folder.iterdir() if re.fullmatch(r"[a-f0-9]{64}\.(mp4|jpg)", p.name)
            and not p.is_symlink() and p.is_file()] if folder.is_dir() else []


def media_path(token, ext):
    if not TOKEN.fullmatch(token) or ext not in ("mp4", "jpg"):
        return None
    path = _folder() / f"{token}.{ext}"
    return path if path.is_file() and not path.is_symlink() else None


def _remove(path):
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _clean(keep=None, reserve=0):
    """Only exact disposable filenames, never footage or arbitrary user files."""
    entries = _entries()
    videos = sorted((p for p in entries if p.suffix == ".mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    retained = [keep] if keep else []
    for path in videos:
        if path == keep:
            continue
        if len(retained) < MAX_ITEMS - bool(reserve):
            retained.append(path)
        else:
            _remove(path)
            _remove(path.with_suffix(".jpg"))
    entries = _entries()
    total = sum(p.stat().st_size for p in entries)
    for path in sorted(entries, key=lambda p: p.stat().st_mtime):
        if total <= MAX_BYTES - reserve:
            break
        size = path.stat().st_size
        if path != keep and (not keep or path != keep.with_suffix(".jpg")) and _remove(path):
            total -= size
    entries = _entries()
    if reserve and (sum(p.stat().st_size for p in entries) > MAX_BYTES - reserve or
                    len([p for p in entries if p.suffix == ".mp4"]) >= MAX_ITEMS):
        raise RuntimeError("Закройте старые проверки стиля: кэш ещё занят проигрывателем.")


def _response(token, start, duration, cached):
    return {"url": f"/api/templates/preview/{token}.mp4", "cover_url": f"/api/templates/preview/{token}.jpg",
            "cached": cached, "start": start, "duration": duration, "width": 1080, "height": 1920,
            "expires_in": 0, "note": "Проверка без звука. Геометрия совпадает с экспортом MP4; исходник не изменён."}


def preview(body):
    if not isinstance(body.get("look"), dict):
        raise ValueError("Выберите стиль для проверки.")
    look = templates.clean_look(body["look"])
    look["cap"]["show"] = look["hook"]["show"] = False
    try:
        with templates._sample_lock:
            source, _ = templates.sample()
            info = templates.sample_info()
            stat = source.stat()
            camera = look.get("cam_src") or templates._sample_cam_quiet()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise RuntimeError("Не удалось подготовить исходник для проверки. Выберите другое видео и повторите попытку.") from None
    duration = min(PREVIEW_SECONDS, info["duration"])
    start = round(max(0., min(number(body.get("start", 0)), max(0., info["duration"] - duration))), 3)
    if look.get("cam") and not camera:
        raise ValueError("Выделите камеру стримера на исходном кадре перед проверкой этого стиля.")
    if look["layout"] == "gameplay" and not look.get("cam"):
        raise ValueError("Для камеры в углу выберите стиль «Игра и камера в углу» и выделите камеру на исходнике.")
    signature = [ctx.uid(), str(source.resolve()), stat.st_mtime_ns, stat.st_size, look, camera, start, duration, 1]
    token = hashlib.sha256(_secret + json.dumps(signature, sort_keys=True).encode()).hexdigest()
    if media_path(token, "mp4") and media_path(token, "jpg"):
        return _response(token, start, duration, True)
    if not _encoder.acquire(blocking=False):
        raise RuntimeError("Другая проверка стиля ещё готовится. Повторите через несколько секунд.")
    work = None
    try:
        folder = _folder(create=True)
        from . import load
        if shutil.disk_usage(folder).free < (load.MIN_FREE_DISK_GB * 1024**3 + MAX_FILE_BYTES):
            raise RuntimeError("Недостаточно свободного места для проверки стиля.")
        _clean(reserve=MAX_FILE_BYTES)
        work = Path(tempfile.mkdtemp(prefix="style-check-", dir=config.TMP_DIR))
        with templates._sample_lock:
            source, _ = templates.sample()
            current = source.stat()
            if (current.st_mtime_ns, current.st_size) != (stat.st_mtime_ns, stat.st_size):
                raise RuntimeError("Пример видео изменился. Нажмите проверку ещё раз.")
            snapshot = work / "source.mp4"
            shutil.copyfile(source, snapshot)
        payload = {"source": str(snapshot.resolve()), "out": str(work.resolve()), "look": look,
                   "camera": camera, "start": start, "duration": duration, "width": info["width"], "height": info["height"]}
        environment = dict(os.environ, PEAKCUT_PROFILE="ru", PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0")
        process = subprocess.Popen([sys.executable, "-m", "studio.style_preview", "--worker"], cwd=config.ROOT,
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=environment, creationflags=media.NO_WINDOW, start_new_session=os.name != "nt")
        try:
            process.communicate(json.dumps(payload).encode(), timeout=75)
        except BaseException:
            _stop(process)
            raise
        video, cover = work / "check.mp4", work / "check.jpg"
        if process.returncode or not video.is_file() or not cover.is_file() or not 100 < video.stat().st_size < MAX_FILE_BYTES:
            raise RuntimeError("Не удалось собрать проверку стиля. Исходник сохранён; попробуйте другую компоновку.")
        target = folder / f"{token}.mp4"
        video.replace(target)
        cover.replace(target.with_suffix(".jpg"))
        _clean(keep=target)
        ctx.bump()
        return _response(token, start, duration, False)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Проверка стиля не уложилась в 75 секунд. Попробуйте более простую компоновку.") from None
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        _encoder.release()


def _worker():
    from . import render
    data = json.loads(sys.stdin.buffer.read(32768))
    render.RENDER_SECONDS = 30
    if data["look"].get("layout") == "podcast":
        try:
            import cv2
            cv2.setNumThreads(2)
        except ImportError:
            pass
    real_run = subprocess.run

    def bounded_run(command, *args, **kwargs):
        if isinstance(command, list) and command and Path(command[0]).name.lower() in ("ffmpeg", "ffmpeg.exe"):
            command = [*command[:-1], "-threads", "2", "-filter_complex_threads", "1", command[-1]]
        return real_run(command, *args, **kwargs)

    subprocess.run = bounded_run
    render.render_clip(Path(data["source"]), Path(data["out"]), "check",
                       {"start": data["start"], "end": data["start"] + data["duration"], "look": data["look"], "captions": False},
                       [], data["width"], data["height"], {"cam": data["camera"]})


if __name__ == "__main__":
    if sys.argv[1:] != ["--worker"]:
        raise SystemExit(2)
    _worker()
