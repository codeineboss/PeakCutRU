"""RU exports stay clean for CapCut, including saved styles from older installs."""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, ".")


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name)


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL="", PEAKCUT_ACCOUNTS="0",
                      PEAKCUT_PROFILE="ru", PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0")
    from studio import auth, brain, config, creators, ctx, db, jobs, render, templates
    source = Path(folder) / "source.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=320x180:r=6:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", "-c:a", "aac", "-shortest", str(source)], check=True)
    original = hashlib.sha256(source.read_bytes()).hexdigest()
    words = [{"w": "ТЕКСТ НЕ ДОЛЖЕН ПОЯВИТЬСЯ", "s": .5, "e": 2.5}]
    saved = {"cap": {"show": True}, "hook": {"show": True}, "layout": "fit"}
    db.init()
    try:
        with ctx.as_user(auth.local_user().id):
            check("new RU default is the pure black backdrop", templates.default_id() == "b-black")
            own = templates.add({"name": "Старый стиль", "look": saved})
            templates.set_default(own["id"])
            check("saved explicit default remains selected", templates.default_id() == own["id"])
            check("old style cannot turn captions or heading back on", all(
                not x["look"][part]["show"] for x in templates.all_templates()["builtin"] + [own] for part in ("cap", "hook")))
            creator = creators.create({"name": "Канал", "captions": True, "lang": "ru"})
            check("creator API cannot enable removed captions", creator["captions"] is False)
            job = jobs.create({"type": "file", "name": "Тест"}, {"captions": True}, enqueue=False)
            job.update(source_path=str(source), width=320, height=180, duration=4, lang="ru", status="done")
            clip = {"id": "clean01", "start": 0., "end": 3., "status": "done", "captions": True,
                    "look": copy.deepcopy(saved), "title": "Название сохранено", "hook": "ЗАГОЛОВОК НЕ РИСОВАТЬ",
                    "description": "Описание сохранено", "hashtags": [], "score": 90, "version": 1}
            job["clips"] = [clip]
            jobs.save(job)
            check("job API cannot enable removed captions", job["options"]["captions"] is False)
            with patch.object(render, "W", 180), patch.object(render, "H", 320), \
                    patch.object(config, "OUT_FPS", 6), patch.object(render, "_qsv_ok", False), \
                    patch.object(render, "build_ass", side_effect=AssertionError("No subtitle render step")), \
                    patch.object(brain, "english_captions", side_effect=AssertionError("No caption AI")), \
                    patch.object(brain, "fix_heard", side_effect=AssertionError("No caption AI")):
                jobs.render_one(job, clip, words)
                check("old saved clip really renders without caption processing", clip["status"] == "done")
                direct = render.render_clip(source, Path(job["dir"]) / "clips", "direct", clip, words, 320, 180,
                                            extras={"note": "РЕКЛАМНЫЙ ТЕКСТ"})
            output = Path(job["dir"]) / "clips" / clip["file"]
            probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output)]))
            types = [s["codec_type"] for s in probe["streams"]]
            check("downloadable MP4 contains H264 video and AAC audio only", types == ["video", "audio"]
                  and probe["streams"][0]["codec_name"] == "h264" and probe["streams"][1]["codec_name"] == "aac")
            check("no subtitle sidecar is created", not list(output.parent.glob("*.ass")) and not list(output.parent.glob("*.srt")))
            frame = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(output), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
            import numpy as np
            rgb = np.frombuffer(frame, dtype=np.uint8).reshape(320, 180, 3)
            check("black preset has solid black top and bottom without text", int(rgb[:70].max()) <= 3 and int(rgb[-70:].max()) <= 3)
            check("source picture is visible in the centre", int(rgb[160, 90, 1]) > 80 and int(rgb[160, 90, 0]) < 15)
            reference = output.parent / direct["file"]
            def pixels(path):
                return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"])
            check("direct rendering also ignores old text overlays", pixels(output) == pixels(reference))
            check("speech data and original source remain untouched", words[0]["w"].startswith("ТЕКСТ") and hashlib.sha256(source.read_bytes()).hexdigest() == original)
            check("title and description remain in MP4 metadata", probe["format"]["tags"]["title"] == clip["title"]
                  and probe["format"]["tags"]["description"] == clip["description"])
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pc-clean-export-") as folder:
        main(folder)
