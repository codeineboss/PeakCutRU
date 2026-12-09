"""Fetch a disposable video-only preview with a deadline and owned-process cleanup."""
import os
import math
from pathlib import Path
import signal
import subprocess
import sys

from . import config, media


def download(url, folder, start, end, timeout=30):
    if (not media.site_allowed(url) or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                              and math.isfinite(v) for v in (start, end, timeout))
            or start < 0 or end <= start or end - start > 180 or timeout <= 0):
        raise ValueError("Недопустимый фрагмент для проверки изображения.")
    from . import youtube_access
    if youtube_access.needed(url):
        with youtube_access.snapshot(url) as cookie:
            return _download(url, folder, start, end, timeout, cookie)
    return _download(url, folder, start, end, timeout)


def _download(url, folder, start, end, timeout, cookie=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--quiet", "--no-warnings",
               "--socket-timeout", "8", "--retries", "0", "--fragment-retries", "0",
               "--download-sections", f"*{max(0, start):.3f}-{end:.3f}", "--force-keyframes-at-cuts",
               "--downloader-args", "ffmpeg:-threads 1", "--max-filesize", "80M",
               "-f", "bv*[height<=480]/b[height<=480]/worstvideo",
               "-o", str(folder / "preview.%(ext)s")]
    if config.env("SSL_CERT_FILE"):
        command += ["--compat-options", "no-certifi"]
    if cookie:
        command += ["--cookies", cookie]
    command += ["--", url]
    windows = os.name == "nt"
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                              | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if windows else 0,
                               start_new_session=not windows)
    try:
        process.communicate(timeout=max(.1, min(90, timeout)))
    except BaseException:
        # The downloader can own an FFmpeg child. Stop only this process tree,
        # never an unrelated recorder or the user's Ollama service.
        if windows:
            try:
                killed = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if killed.returncode and process.poll() is None:
                    process.kill()
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            # A descendant can still hold an inherited stderr pipe. Closing our
            # pipe is bounded; never wait indefinitely for that descendant.
            if process.stderr:
                process.stderr.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        raise
    if process.returncode:
        raise RuntimeError("Сайт не предоставил кадры для проверки. Продолжаем по расшифровке.")
    files = [p for p in folder.glob("preview.*") if p.suffix not in (".part", ".ytdl", ".json") and p.is_file()]
    if not files:
        raise RuntimeError("Предварительный фрагмент не получен.")
    return max(files, key=lambda p: p.stat().st_size)
