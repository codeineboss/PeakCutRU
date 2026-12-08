"""The original video's clock and retained footage, without copying or downloading it."""
import json
from pathlib import Path
import subprocess
import threading
from urllib.parse import quote

from . import clip_editor, media

VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".ts", ".flv"}
MIME_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm",
              ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".ts": "video/mp2t", ".flv": "video/x-flv"}
_probes = {}
_probe_lock = threading.Lock()


def _probe(path):
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    with _probe_lock:
        if key in _probes:
            return _probes[key]
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                 "format=duration:stream=codec_type,codec_name,pix_fmt,width,height:stream_disposition=attached_pic",
                                 "-of", "json", str(path)], capture_output=True, timeout=8, creationflags=media.NO_WINDOW)
        if result.returncode:
            raise ValueError()
        value = json.loads(result.stdout)
        seconds = clip_editor.number(value["format"]["duration"])
        streams = value.get("streams") or []
        video = next((row for row in streams if row.get("codec_type") == "video" and row.get("width", 0) > 0
                      and row.get("height", 0) > 0 and not (row.get("disposition") or {}).get("attached_pic")), None)
        if not video or seconds <= 0:
            raise ValueError()
        codecs = {row.get("codec_name") for row in streams if row.get("codec_type") == "audio"}
        browser = (video.get("pix_fmt") in ("yuv420p", "yuvj420p") and
                   ((path.suffix.lower() in (".mp4", ".m4v") and video.get("codec_name") == "h264" and codecs <= {"aac", "mp3"}) or
                    (path.suffix.lower() == ".webm" and video.get("codec_name") in ("vp8", "vp9", "av1") and codecs <= {"opus", "vorbis"})))
        info = {"duration": seconds, "browser": bool(browser)}
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        raise ValueError("Не удалось прочитать сохранённое исходное видео.") from None
    with _probe_lock:
        if len(_probes) >= 128:
            _probes.pop(next(iter(_probes)))
        _probes[key] = info
    return info


def _file(job, candidate):
    """A timeline can only serve a saved video inside its owned job folder."""
    if not candidate:
        return None
    try:
        path = Path(candidate)
        parent = Path(job["dir"]).resolve(strict=True)
        if path.suffix.lower() not in VIDEO_TYPES or path.is_symlink() or not path.is_file():
            return None
        path.resolve(strict=True).relative_to(parent)
    except (OSError, ValueError, TypeError):
        return None
    return path


def whole_source(job):
    """Only complete, retained VODs use a zero-based clock. Live buffers never do."""
    if job.get("kind") == "live":
        return None
    candidates = [job.get("source_path"), (job.get("source") or {}).get("path")]
    # yt-dlp's unfinished video/audio components can be readable MP4s too. They
    # are not the completed original and must not be advertised as one.
    candidates += sorted(p for p in Path(job["dir"]).glob("source.*") if p.stem == "source")
    for candidate in candidates:
        path = _file(job, candidate)
        if not path:
            continue
        if path.name.startswith("source.") and path.stem != "source":
            continue
        try:
            return clip_editor.Source(path, 0., _probe(path)["duration"])
        except (OSError, ValueError):
            continue
    return None


def _piece(job, clip):
    path = _file(job, clip.get("src"))
    if not path:
        return None
    try:
        start = clip_editor.number(clip.get("src_offset", 0))
        end = start + _probe(path)["duration"]
        if clip.get("src_end") is not None:
            end = min(end, clip_editor.number(clip["src_end"]))
        if start >= 0 and end > start:
            return clip_editor.Source(path, start, end)
    except (OSError, ValueError):
        pass
    return None


def _number(value, default=0.):
    try:
        return max(0., clip_editor.number(value))
    except ValueError:
        return default


def _ranges(sources):
    merged = []
    for source in sorted(sources, key=lambda item: item.start):
        if merged and source.start <= merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], source.end)
        else:
            merged.append({"start": source.start, "end": source.end})
    return merged


def metadata(job):
    if job.get("kind") == "live":
        raise ValueError("Полный таймлайн доступен для видео. Для эфира используйте границы сохранённого клипа.")
    full = whole_source(job)
    sources, clips = [], []
    editable = job.get("status") not in ("queued", "running")
    total = full.end if full else _number(job.get("duration"))
    for clip in job.get("clips") or []:
        if clip.get("status") == "dropped":
            continue
        start, end = _number(clip.get("start")), _number(clip.get("end"))
        source = full or _piece(job, clip)
        if source:
            sources.append(source)
        if not full:
            total = max(total, end, source.end if source else 0.)
        valid = source and source.start <= start < end <= source.end
        clips.append({"id": clip["id"], "start": start, "end": end, "status": clip.get("status"),
                      "available_start": source.start if source else None,
                      "available_end": source.end if source else None,
                      "editable": bool(editable and valid and clip.get("status") not in ("queued", "rendering")),
                      "note": ("" if valid else "Исходный фрагмент недоступен для этих границ.")})
    if full:
        sources = [full]
        stat = full.path.stat()
        prefix = f"/api/jobs/{quote(str(job['id']), safe='')}/timeline/source"
        url = f"{prefix}?v={stat.st_size:x}-{stat.st_mtime_ns:x}"
        note = "Доступно всё исходное видео. Выберите клип и измените его границы."
    else:
        url = None
        note = ("Сохранены только отдельные фрагменты: границы каждого клипа можно менять в пределах его фрагмента. "
                "Чтобы работать со всем исходником, загрузите исходный файл как новое видео." if sources else
                "Исходное видео не сохранено. Для изменения границ загрузите исходный файл как новое видео.")
    if not editable:
        note = "Поиск и сборка ещё идут. Изменять границы можно после завершения обработки. " + note
    return {"duration": total, "full_source": bool(full), "source_url": url,
            "source_start": 0., "source_end": full.end if full else None,
            "browser_compatible": bool(full and _probe(full.path)["browser"]),
            "available_ranges": _ranges(sources), "clips": clips, "editable": editable, "note": note}
