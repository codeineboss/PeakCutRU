"""Cheap visual activity anchors, never a verdict about clip quality.

Only low-resolution gray differences and their timestamps leave FFmpeg. Keyframes
are decoded at up to one sample per second, so a long recording can be scanned
without collecting raw video frames in Python. Fast action between those frames
can be missed; a scene cut is a candidate location, not a confirmed highlight.
"""
from __future__ import annotations

import math
import re
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from . import config

_PTS = re.compile(rb"pts_time:([-+0-9.eE]+)")
_AVG = re.compile(rb"lavfi\.signalstats\.YAVG=([-+0-9.eE]+)")
_MAX_SECONDS = 24 * 3600
_MAX_POINTS = _MAX_SECONDS + 4


def _number(value, default=0.0):
    try:
        n = float(value)
        return n if math.isfinite(n) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _pick(pairs, max_anchors=12, min_gap=30, floor=2.0, deadline=None):
    """Rank exceptional local changes, not the loudest portion of a whole video."""
    if len(pairs) < 5 or (deadline is not None and time.monotonic() >= deadline - .02):
        return []
    points = sorted((float(t), max(0.0, float(v))) for t, v in pairs
                    if math.isfinite(t) and math.isfinite(v))
    if len(points) < 5:
        return []
    times = np.array([p[0] for p in points], dtype=np.float64)
    values = np.array([p[1] for p in points], dtype=np.float64)
    # Only local maxima need a baseline. This keeps long scans inexpensive and
    # avoids treating every second of one sustained transition as a new event.
    candidates = []
    for i, (at, value) in enumerate(points):
        if i % 64 == 0 and deadline is not None and time.monotonic() >= deadline - .02:
            break
        if value < floor or (i and value <= values[i - 1]) or (i + 1 < len(points) and value < values[i + 1]):
            continue
        a, b = np.searchsorted(times, [at - 60, at + 60], side='left')
        nearby = values[a:b]
        nearby_times = times[a:b]
        outside = nearby[np.abs(nearby_times - at) >= 3]
        if len(outside) < 3:
            outside = np.delete(nearby, i - a)
        if len(outside) < 3:
            continue
        median = float(np.median(outside))
        mad = float(np.median(np.abs(outside - median)))
        required_jump = max(2.5, 4 * mad, median * .5)
        if value < max(floor, median + required_jump):
            continue
        prominence = (value - median) / max(2.5, mad * 1.4826, median * .2)
        candidates.append((prominence, value - median, at))
    selected = []
    gap = max(1, min(600, _number(min_gap, 30)))
    count = max(0, min(48, int(_number(max_anchors, 12))))
    if not count:
        return []
    for _, _, at in sorted(candidates, key=lambda p: (-p[0], -p[1], p[2])):
        if all(abs(at - old) >= gap for old in selected):
            selected.append(at)
        if len(selected) >= count:
            break
    return [round(at, 3) for at in selected]


def scan(path, duration, *, start=0, end=None, source_offset=0,
         max_anchors=12, min_gap=30, timeout=20):
    """Return activity locations in absolute recording seconds.

    File time zero is source_offset. At most the configured video limit (and a
    hard 24-hour safety cap) is scanned. A time-limited result explicitly reports
    only the source prefix reached. Nothing here rejects quiet talking footage.
    """
    began = time.monotonic()
    budget = min(20, max(0, _number(timeout)))
    deadline = began + budget
    offset = max(0, _number(source_offset))
    limit = min(_MAX_SECONDS, max(0, _number(config.MAX_VIDEO_HOURS)) * 3600)
    lo = max(offset, _number(start))
    file_end = offset + max(0, _number(duration))
    hi = min(file_end, _number(end, file_end) if end is not None else file_end, lo + limit)
    span = max(0, hi - lo)
    report = {"anchors": [], "status": "unavailable", "covered_seconds": 0, "elapsed": 0,
              "sampled_frames": 0, "mode": "keyframe_activity", "source_seconds": span,
              "note": "Активность изображения — только подсказка для проверки кадров, не оценка качества момента."}
    def finish(status, note=None):
        report.update(status=status, elapsed=round(time.monotonic() - began, 3))
        if note:
            report["note"] = note
        return report
    if budget < .25:
        return finish("timeout", "Не выделено время для поиска активности изображения.")
    if span < 3 or not Path(path).is_file():
        return finish("unavailable", "Видео или достаточный отрезок пока недоступны для поиска активности.")
    # Metadata is two short lines per selected frame, not a raw-video stdout.
    # nokey accelerates long H.264 recordings while retaining scene changes;
    # select caps all-I-frame files at one gray comparison per source second.
    filters = ("select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,1),"
               "scale=96:54,format=gray,tblend=all_mode=difference,signalstats,"
               "metadata=print:key=lavfi.signalstats.YAVG:file=-")
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-threads", "1",
               "-skip_frame", "nokey", "-ss", f"{lo - offset:.3f}", "-i", str(path),
               "-t", f"{span:.3f}", "-map", "0:v:0", "-vf", filters, "-an", "-sn", "-dn",
               "-threads", "1", "-f", "null", "-"]
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError):
        return finish("unavailable", "Не удалось запустить локальный поиск активности изображения.")
    pairs, read_error = [], []
    def read():
        at = None
        try:
            while True:
                line = process.stdout.readline(2048)
                if not line:
                    break
                match = _PTS.search(line)
                if match:
                    at = _number(match.group(1), -1)
                    continue
                match = _AVG.search(line)
                if match and at is not None and 0 <= at < span + .01 and len(pairs) < _MAX_POINTS:
                    pairs.append((lo + at, max(0, _number(match.group(1)))))
        except (OSError, ValueError):
            read_error.append(True)
    reader = threading.Thread(target=read, name="visual-activity", daemon=True)
    reader.start()
    timed_out = False
    code = None
    try:
        code = process.wait(timeout=max(.01, deadline - time.monotonic() - min(.5, budget * .1)))
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            process.kill()  # only the FFmpeg process created immediately above
        except OSError:
            pass  # it may have ended between the wait and kill
        try:
            code = process.wait(timeout=max(.01, min(.2, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            pass
    finally:
        reader.join(timeout=max(0, min(.2, deadline - time.monotonic())))
        if not reader.is_alive():
            process.stdout.close()
    points = list(pairs)
    report["sampled_frames"] = len(points)
    report["covered_seconds"] = round(span if code == 0 and not read_error else
                                       min(span, max(0, points[-1][0] - lo)) if points else 0, 3)
    report["anchors"] = _pick(points, max_anchors=max_anchors, min_gap=min_gap, deadline=deadline)
    report["ranking_limited"] = time.monotonic() >= deadline - .02
    if timed_out:
        return finish("partial" if points else "timeout",
                      "Поиск активности ограничен по времени; проверена только указанная часть записи.")
    if code != 0 or read_error:
        return finish("partial" if points else "error", "Доступна только часть данных об активности изображения.")
    if report["ranking_limited"]:
        return finish("partial", "Данные активности прочитаны; сравнение пиков ограничено по времени.")
    if hi < min(file_end, _number(end, file_end) if end is not None else file_end):
        return finish("partial", "Длина поиска активности ограничена настройкой длительности видео.")
    return finish("checked" if points else "empty")
