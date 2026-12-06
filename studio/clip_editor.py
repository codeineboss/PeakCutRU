"""Local clip timing and small, disposable browser previews. Never downloads footage."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import uuid
from dataclasses import dataclass
from urllib.parse import quote

from . import media

MAX_BYTES = 150 * 1024 * 1024
MAX_FILE_BYTES = 35 * 1024 * 1024
TOKEN = re.compile(r"[a-f0-9]{64}")
_encoder = threading.Lock()
_token_secret = os.urandom(32)
_durations = {}
_duration_lock = threading.Lock()


class Busy(RuntimeError):
    pass


@dataclass(frozen=True)
class Source:
    path: Path
    start: float
    end: float


def number(value):
    if isinstance(value, bool):
        raise ValueError("Укажите корректное время фрагмента.")
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Укажите корректное время фрагмента.") from None
    if not math.isfinite(value):
        raise ValueError("Укажите корректное время фрагмента.")
    return value


def duration(path):
    """Probe once per unchanged file; a broken input cannot tie up a request indefinitely."""
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    with _duration_lock:
        if key in _durations:
            return _durations[key]
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                                capture_output=True, timeout=8, creationflags=media.NO_WINDOW)
        value = number(json.loads(result.stdout)["format"]["duration"])
        if result.returncode or value <= 0:
            raise ValueError()
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        raise ValueError("Не удалось определить длительность сохранённого видео.") from None
    with _duration_lock:
        if len(_durations) >= 128:
            _durations.pop(next(iter(_durations)))
        _durations[key] = value
    return value


def sources(job, clip):
    """Retained pieces use the stream clock; only a whole VOD can extend beyond them."""
    piece = full = None
    if clip.get("src") and Path(clip["src"]).is_file():
        path = Path(clip["src"])
        start = number(clip.get("src_offset", 0))
        end = start + duration(path)
        if clip.get("src_end") is not None:
            end = min(end, number(clip["src_end"]))
        if start >= 0 and end > start:
            piece = Source(path, start, end)
    if job.get("kind") != "live":
        candidates = [job.get("source_path"), (job.get("source") or {}).get("path")]
        folder = Path(job["dir"])
        candidates += sorted(folder.glob("source.*"))
        for candidate in candidates:
            if not candidate:
                continue
            path = Path(candidate)
            if path.suffix.lower() not in (".mp4", ".mov", ".mkv", ".webm", ".m4v", ".ts", ".flv") or not path.is_file():
                continue
            if piece and path.resolve() == piece.path.resolve():
                continue
            # Saved metadata may describe an earlier, longer file. Only the file
            # that is actually on disk defines the editable range.
            value = duration(path)
            full = Source(path, 0., value)
            break
    if not piece and not full:
        raise ValueError("Исходное видео не сохранено. Загрузите его снова для изменения границ.")
    return piece, full


def checked_bounds(start, end):
    start, end = number(start), number(end)
    # Decimal time fields can subtract to 2.9999999999999996 for an exact three-second cut.
    if start < 0 or end - start < 3 - 1e-6 or end - start > 180 + 1e-6:
        raise ValueError("Длина клипа должна быть от 3 до 180 секунд.")
    return start, end


def choose_source(job, clip, start, end):
    """Validate before mutating a clip; prefer its saved piece when it contains the request."""
    start, end = checked_bounds(start, end)
    piece, full = sources(job, clip)
    for source in (piece, full):
        if source and start >= source.start and end <= source.end:
            return source
    raise ValueError("Эти границы выходят за сохранённый фрагмент видео.")


def _folder(job, create=False):
    parent = Path(job["dir"]).resolve()
    folder = parent / "editor-preview"
    # A user-created symlink must never turn cache maintenance into arbitrary deletion.
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Папка предпросмотра недоступна.")
    if create:
        folder.mkdir(exist_ok=True)
    return folder


def _entries(job):
    folder = _folder(job)
    if not folder.is_dir():
        return []
    return [p for p in folder.iterdir() if re.fullmatch(r"[a-f0-9]{16}-[a-f0-9]{64}\.mp4", p.name)
            and not p.is_symlink() and p.is_file()]


def _parts(job):
    folder = _folder(job)
    if not folder.is_dir():
        return []
    return [p for p in folder.iterdir() if re.fullmatch(r"[a-f0-9]{16}-[a-f0-9]{64}-[a-f0-9]{32}\.part\.mp4", p.name)
            and not p.is_symlink() and p.is_file()]


def _prefix(clip):
    return hashlib.sha256(str(clip["id"]).encode()).hexdigest()[:16]


def media_path(job, clip, token):
    if not TOKEN.fullmatch(token):
        return None
    path = _folder(job) / f"{_prefix(clip)}-{token}.mp4"
    return path if not path.is_symlink() and path.is_file() else None


def _window(source, start, end):
    return max(source.start, start - 15), min(source.end, end + 15)


def _token(source, start, end):
    stat = source.path.stat()
    signature = [str(source.path.resolve()), stat.st_size, stat.st_mtime_ns, source.start, start, end]
    return hashlib.sha256(_token_secret + json.dumps(signature).encode()).hexdigest()


def _words(job, start, end):
    try:
        rows = json.loads((Path(job["dir"]) / "words.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            a, b = number(row.get("s")), number(row.get("e"))
        except ValueError:
            continue
        if start <= b and a <= end and a <= b:
            out.append({"w": str(row.get("w", ""))[:200], "s": a, "e": b})
        if len(out) >= 1000:
            break
    return out


def metadata(job, clip, start=None, end=None):
    start = number(clip["start"] if start is None else start)
    end = number(clip["end"] if end is None else end)
    source = choose_source(job, clip, start, end)
    piece, full = sources(job, clip)
    available = full or piece
    a, b = _window(source, start, end)
    token = _token(source, a, b)
    path = media_path(job, clip, token)
    prefix = f"/api/jobs/{quote(str(job['id']), safe='')}/clips/{quote(str(clip['id']), safe='')}/editor/media/"
    return {"start": start, "end": end, "available_start": available.start, "available_end": available.end,
            "source_start": source.start, "source_end": source.end, "preview_start": a, "preview_end": b,
            "suggested_start": number(clip["start"]), "suggested_end": number(clip["end"]),
            "preview_url": prefix + token + ".mp4" if path else None,
            "words": _words(job, a, b), "can_extend": available.start < start or available.end > end,
            "note": ("Доступно сохранённое исходное видео." if full else
                     "Доступен только сохранённый фрагмент. Расширить клип за его пределы нельзя."),
            "status": "ready" if path else "needs_preview"}


def _remove(path):
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        # A browser can still hold a cached MP4 open on Windows.
        return False


def _clean(job, clip, keep=None, reserve=0, limit=2):
    """Delete only our exact cache filenames, with a global budget across loaded jobs."""
    from . import jobs
    local = sorted((p for p in _entries(job) if p.name.startswith(_prefix(clip) + "-")), key=lambda p: p.stat().st_mtime, reverse=True)
    retained = [keep] if keep else []
    for path in local:
        if path == keep:
            continue
        if len(retained) < limit:
            retained.append(path)
        else:
            _remove(path)
    entries = []
    seen = set()
    for item in [job] + jobs.all_jobs():
        try:
            # There is only one encoder. A partial file left before this encode
            # belongs to an interrupted request, including one before a restart.
            for partial in _parts(item):
                _remove(partial)
            for path in _entries(item) + _parts(item):
                if path not in seen:
                    seen.add(path)
                    entries.append((path.stat().st_mtime, path, path.stat().st_size))
        except (OSError, ValueError):
            continue
    total = sum(size for _, _, size in entries)
    for _, path, size in sorted(entries):
        if total <= MAX_BYTES - reserve:
            break
        if path != keep and _remove(path):
            total -= size
    if reserve and (total > MAX_BYTES - reserve or len([p for p in _entries(job) if p.name.startswith(_prefix(clip) + "-")]) > limit):
        raise Busy("Закройте старые предпросмотры и повторите попытку: место в кэше ещё занято.")


def _stop(process):
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, creationflags=media.NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()


def preview(job, clip, start, end):
    source = choose_source(job, clip, start, end)
    start, end = checked_bounds(start, end)
    a, b = _window(source, start, end)
    if b - a > 240:
        raise ValueError("Предпросмотр ограничен четырьмя минутами.")
    token = _token(source, a, b)
    if media_path(job, clip, token):
        return metadata(job, clip, start, end)
    if not _encoder.acquire(blocking=False):
        raise Busy("Другой предпросмотр ещё готовится. Повторите через несколько секунд.")
    part = None
    try:
        folder = _folder(job, create=True)
        _clean(job, clip, reserve=MAX_FILE_BYTES, limit=1)
        target = folder / f"{_prefix(clip)}-{token}.mp4"
        part = folder / f"{target.stem}-{uuid.uuid4().hex}.part.mp4"
        command = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{a - source.start:.6f}", "-i", str(source.path),
                   "-t", f"{b - a:.6f}", "-map", "0:v:0", "-map", "0:a:0?", "-vf",
                   "scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=15",
                   "-c:v", "libx264", "-preset", "ultrafast", "-crf", "29", "-threads", "1", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "64k", "-ac", "2", "-movflags", "+faststart", "-fs", str(MAX_FILE_BYTES), str(part)]
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=media.NO_WINDOW, start_new_session=os.name != "nt")
        try:
            process.wait(timeout=75)
        except BaseException:
            _stop(process)
            raise
        if process.returncode or not part.is_file() or part.stat().st_size < 100 or part.stat().st_size >= MAX_FILE_BYTES:
            raise RuntimeError("Не удалось подготовить предпросмотр. Попробуйте ещё раз.")
        part.replace(target)
        _clean(job, clip, keep=target)
        return metadata(job, clip, start, end)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Предпросмотр не успел подготовиться. Попробуйте более короткий фрагмент.") from None
    finally:
        if part:
            _remove(part)
        _encoder.release()
