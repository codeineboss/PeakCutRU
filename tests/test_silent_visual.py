"""Real silent media can use local visual scouting without fabricating audio."""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, ".")


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name)


def inspect(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], text=True))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL="", PEAKCUT_PROFILE="ru",
                      PEAKCUT_AI_PROVIDER="ollama", PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0",
                      PEAKCUT_TIDY="0", PEAKCUT_SKIP_STATIC="0")
    from studio import activity, ai, auth, brain, config, ctx, db, fetch_model, jobs, media, render, templates, transcribe, vision

    silent = Path(folder) / "silent-source.mp4"
    sounding = Path(folder) / "audio-source.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=6:duration=20", "-an", "-c:v", "libx264",
                    "-preset", "ultrafast", "-threads", "1", "-pix_fmt", "yuv420p", str(silent)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000:duration=20", "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-threads", "1", "-shortest", str(sounding)], check=True)
    originals = {path: digest(path) for path in (silent, sounding)}
    try:
        media.probe(silent)
        refused = False
    except media.NoAudio:
        refused = True
    check("default probe explicitly refuses a source without an audio track", refused)
    info = media.probe(silent, allow_silent=True)
    check("silent probe reports dimensions duration and missing audio", info["has_audio"] is False
          and info["width"] == 320 and info["height"] == 180 and 19.9 <= info["duration"] <= 20.1)
    normal_info = media.probe(sounding)
    check("normal probe keeps its existing audio-present response", normal_info.get("has_audio", True)
          and normal_info["width"] == 320 and normal_info["height"] == 180)

    look = templates.legacy("clean", "crop")
    look["cap"]["show"] = False
    look["hook"]["show"] = False
    clip = {"start": 1.0, "end": 3.0, "look": look, "captions": False,
            "hook": "", "title": "Тест без наложений", "description": ""}
    out_dir = Path(folder) / "rendered"
    with patch.object(render, "W", 180), patch.object(render, "H", 320), \
         patch.object(config, "OUT_FPS", 6), patch.object(render, "_qsv_ok", False):
        for name, source, audio_expected in (("silent", silent, False), ("audio", sounding, True)):
            result = render.render_clip(source, out_dir, name, clip, [], 320, 180)
            output = out_dir / result["file"]
            facts = inspect(output)
            videos = [s for s in facts["streams"] if s["codec_type"] == "video"]
            audios = [s for s in facts["streams"] if s["codec_type"] == "audio"]
            check(name + " source really renders H264 vertical MP4", output.is_file() and len(videos) == 1
                  and videos[0]["codec_name"] == "h264" and (videos[0]["width"], videos[0]["height"]) == (180, 320))
            check(name + " render preserves the requested duration", 1.8 <= float(facts["format"]["duration"]) <= 2.3)
            check(name + " render has the expected audio streams", (len(audios) == 1 and audios[0]["codec_name"] == "aac")
                  if audio_expected else not audios)
            check(name + " renderer creates the normal cover", (out_dir / result["cover"]).is_file())
    check("real renders do not modify either original source", all(digest(p) == h for p, h in originals.items()))

    visual = {"status": "checked", "analysis_mode": "sequence", "reason": "Виден завершённый физический эпизод.",
              "tokens": 7, "event": True, "complete": True, "confidence": 85, "salience": 76,
              "reject": False, "language_valid": True, "scene": "other", "requires_review": True,
              "window_start": 0., "window_end": 20., "start": 2., "end": 18., "sampled_at": [0., 10., 19.9],
              "evidence": [{"frame": 0, "at": 0., "observation": "Красный куб стоит на высокой полке."},
                           {"frame": 7, "at": 19.9, "observation": "Красный куб лежит на полу под полкой."}]}
    rendered = []
    def render_stand_in(job, candidate, words):
        rendered.append({"candidate": copy.deepcopy(candidate), "words": list(words)})
        candidate["status"] = "done"

    clocks = []
    real_slim = jobs.slim
    def inspect_clock(job, audio):
        clocks.append((len(audio), audio.strides, audio.flags.owndata))
        return real_slim(job, audio)

    db.init()
    try:
        with ctx.as_user(auth.local_user().id), ExitStack() as stack:
            def mocked(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))
            model_ready = mocked(transcribe, "model_ready", return_value=False)
            ensure = mocked(fetch_model, "ensure", side_effect=AssertionError("Silent input must not fetch ASR weights"))
            asr = mocked(transcribe, "transcribe", side_effect=AssertionError("Silent input must not invoke ASR"))
            extract = mocked(media, "extract_audio", side_effect=AssertionError("No track exists to extract"))
            load_audio = mocked(media, "load_audio", side_effect=AssertionError("No fake PCM file should be read"))
            loudness = mocked(media, "loudness_per_second", side_effect=AssertionError("No loudness exists"))
            find = mocked(brain, "find_clips", side_effect=AssertionError("No transcript exists to select"))
            mocked(ai, "call", side_effect=AssertionError("No actual model inference in this test"))
            mocked(ai, "provider", return_value="ollama")
            mocked(vision, "available", return_value=True)
            mocked(vision, "plan_windows", return_value=[(0., 20.)])
            analyse = mocked(vision, "analyse", return_value=visual)
            mocked(activity, "scan", return_value={"anchors": [], "elapsed": 0})
            mocked(media, "save_thumb", return_value=False)
            mocked(jobs, "render_one", side_effect=render_stand_in)
            mocked(jobs, "slim", side_effect=inspect_clock)
            mocked(config, "TIDY", new=False)
            mocked(config, "SKIP_STATIC", new=False)
            options = {"vision_mode": "auto", "content_profile": "mixed", "min_clips": 0,
                       "max_clips": 1, "min_len": 15, "max_len": 20, "layout": "crop", "captions": False}
            job = jobs.create({"type": "file", "path": str(silent), "name": "Без аудиодорожки"}, options, enqueue=False)
            jobs._run_job(job)
            check("silent source completes visual scouting and selects one clip", job["status"] == "done"
                  and len(job["clips"]) == 1 and len(rendered) == 1
                  and job["clips"][0]["selection_source"] == "vision")
            check("silent source never fetches speech models or invokes ASR", not ensure.called and not asr.called and not model_ready.called)
            check("silent source never extracts loads or measures nonexistent audio", not extract.called and not load_audio.called and not loudness.called)
            check("empty real transcript reaches discovery and renderer", analyse.call_args.kwargs["words"] == []
                  and rendered[0]["words"] == [] and not find.called
                  and json.loads((Path(job["dir"]) / "words.json").read_text()) == [])
            check("silent clock is a zero-stride virtual array", clocks == [(20 * 16000, (0,), False)])
            check("silent-source report discloses image-only analysis", job["selection_report"]["visual_candidates"] == 1
                  and "нет звука" in job["selection_report"]["note"])
            check("silent pipeline preserves original source bytes", digest(silent) == originals[silent])
            for mode, available in (("off", True), ("auto", False)):
                rendered.clear(); analyse.reset_mock()
                # Off/unavailable keeps the original audio-path preparation;
                # an already installed recognizer lets us test NoAudio itself.
                with patch.object(vision, "available", return_value=available), \
                     patch.object(transcribe, "model_ready", return_value=True):
                    disabled = jobs.create({"type": "file", "path": str(silent), "name": "Проверка отказа"},
                                           {**options, "vision_mode": mode}, enqueue=False)
                    try:
                        jobs._run_job(disabled)
                        refused = False
                    except media.NoAudio:
                        refused = True
                check("silent source keeps the previous refusal when visual mode is " + mode + "/" + str(available),
                      refused and not analyse.called and not rendered)
            check("refused processing preserves original source bytes", digest(silent) == originals[silent])
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pc-silent-visual-") as folder:
        main(folder)
