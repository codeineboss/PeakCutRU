"""Temporal frame candidates stay local, bounded, and separate from speech."""
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, ".")


def check(name, ok):
    if not ok:
        raise AssertionError(name)
    print("PASS " + name)


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL="", PEAKCUT_PROFILE="ru",
                      PEAKCUT_AI_PROVIDER="ollama", PEAKCUT_VISION_SEQUENCE="1")
    from PIL import Image
    from studio import ai, vision

    selected = {"provider": "ollama", "models": ["gemma3:4b"],
                "base_url": "http://127.0.0.1:11434/v1", "key": "", "vision_model": "qwen3.5:0.8b"}
    path = Path(folder) / "timeline.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for color in ("red", "green", "blue"):
        cmd += ["-f", "lavfi", "-i", f"color=c={color}:s=320x180:r=5:d=4"]
    cmd += ["-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]",
            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", str(path)]
    subprocess.run(cmd, check=True)
    images, times = vision.sequence_frames(path, 102, 110, source_offset=100, timeout=20)
    check("ffmpeg extracts exactly eight separate chronological JPEGs", len(images) == 8 and times == sorted(set(times)))
    check("sequence timestamps stay on the absolute recording clock", times[0] == 102 and times[-1] == 109.9)
    colors, sizes = [], []
    for raw, kind in images:
        with Image.open(io.BytesIO(raw)) as image:
            sizes.append(image.size)
            colors.append(image.convert("RGB").getpixel((image.width // 2, image.height // 2)))
        check("separate sequence sample is JPEG", kind == "image/jpeg")
    check("sequence preserves aspect ratio with a 512px long edge", sizes == [(512, 288)] * 8)
    check("source offset maps absolute102 to red at file2 and absolute109.9 to blue at file9.9",
          colors[0][0] > 200 and colors[0][2] < 30 and colors[-1][2] > 200 and colors[-1][0] < 30)
    check("intermediate green segment retains chronological order", colors[3][1] > 90 and colors[3][0] < 30)
    for start, end, offset in ((99, 110, 100), (102, 110, -1), (True, 110, 0),
                               (float("nan"), 110, 100), (102, float("inf"), 100), (102, 800, 100)):
        try:
            vision.sequence_frames(path, start, end, source_offset=offset)
            refused = False
        except (ValueError, TypeError):
            refused = True
        check("invalid sequence time is refused " + str((start, end, offset)), refused)

    from studio import vision_sequence as sequence
    captions = ["A red cube rests on a tall wooden shelf."] * 2 + [
        "The red cube tips over the edge of the wooden shelf."] * 2 + [
        "The red cube lies on the tiled floor below the wooden shelf."] * 4
    def answer():
        return {"frames": [0, 3, 7], "observations": [
            "Красный куб стоит на высокой деревянной полке.",
            "Красный куб падает с края деревянной полки.",
            "Красный куб лежит на полу под деревянной полкой."],
            "scene": "other", "event": True, "uncertain": False, "same_episode": True,
            "scene_cut": False, "action": "Красный куб падает с полки на пол.",
            "reason": "Видны куб на полке, падение и куб на полу."}
    pixels = vision._sequence_pixels(images)
    long_times = [100 + i * 4 for i in range(8)]
    def checked(out, source=captions, sampled=pixels):
        return sequence.validate(out, source, long_times, 100, 130, time.monotonic(), "image", "judge", 10, sampled)
    valid = checked(answer())
    candidate = vision.candidate(valid, 20, 30)
    check("three factual states can nominate a reviewable candidate", candidate and candidate["requires_review"])
    check("host binds selected English quotes to exact frame IDs", [e["source_quote"] for e in valid["evidence"]] == [captions[i] for i in (0, 3, 7)])
    check("displayed before and after reuse translated endpoint observations", valid["before"] == valid["evidence"][0]["observation"] and valid["after"] == valid["evidence"][-1]["observation"])
    check("video score stays65 and live threshold stays80", candidate["score"] == 65 and vision.candidate(valid, 20, 30, for_live=True)["score"] == 80)
    check("sequence remains heuristic and approximate", valid["confidence_kind"] == "heuristic_tier_not_probability" and candidate["boundary_quality"] == "sampled")
    check("legacy schema remains three-frame", vision.SCHEMA["properties"]["end_frame"]["maximum"] == 2)
    check("flat schema avoids forced string truncation", "maxLength" not in str(sequence.JUDGE_SCHEMA))
    import copy
    for key, value in (("frames", [0, 0, 7]), ("frames", [0, 7, 3]), ("frames", [False, 3, 7]),
                       ("frames", [0, 3, 8]), ("frames", [0, 7]), ("scene", "ad"),
                       ("scene_cut", True), ("same_episode", False), ("uncertain", True), ("event", False),
                       ("action", "Камера двигается по экрану."), ("reason", "Игрок радуется победе."),
                       ("action", "The red cube falls down."), ("reason", "\n\n\n")):
        out = answer(); out[key] = value
        check("invalid or unsupported decision abstains " + key + str(value), vision.candidate(checked(out)) is None)
    for value in ("", "\n" * 20, "The cube fell."):
        out = answer(); out["observations"][-1] = value
        check("empty or non-Russian result translation abstains " + repr(value), not checked(out)["event"])
    repeated = [captions[0]] * 8
    check("repeated English state cannot prove a result", not checked(answer(), repeated)["event"])
    generic = ["A player is playing a game on the screen."] * 8
    check("generic gameplay is insufficient", not checked(answer(), generic)["event"])
    cut = captions.copy(); cut[7] = "A blue boat floats on the deep ocean."
    check("unrelated endpoint subjects cannot be one action", not checked(answer(), cut)["event"])
    middle = captions.copy(); middle[3] = "A blue boat floats on the deep ocean."
    check("middle state must share the visible subject", not checked(answer(), middle)["event"])
    inferred = captions.copy(); inferred[7] = "The red cube wins and the happy player laughs."
    check("inferred outcomes and feelings cannot pass", not checked(answer(), inferred)["event"])
    check("identical endpoint pixels cannot prove textual change", not checked(answer(), sampled=[pixels[0]] * 8)["event"])
    check("bad JSON is safe", not checked([])["event"])
    check("invalid frame decisions never veto speech", not checked({"event": True})["reject"])
    check("long Russian display strings end on a whole word", len(sequence._russian("Русское предложение " * 20)) <= 200)

    speech = [{"w": "SECRET_TRANSCRIPT_DO_NOT_SEND"}]
    judges = ["qwen3.5:4b", "gemma3:4b"]
    with patch.object(ai, "current", side_effect=lambda: selected), \
         patch.object(ai, "vision_sequence", return_value=True), \
         patch.object(ai, "vision_judge_models", side_effect=lambda: judges), \
         patch.object(vision.usage, "record") as usage, \
         patch.object(vision, "sequence_frames", return_value=(images, times)):
        def reset():
            vision._cache.clear(); vision._cooldown.clear(); usage.reset_mock()
        def infer(*args, **kwargs):
            check("all stages use guarded compact local transport", kwargs["local_only"] and kwargs["compact"])
            check("speech never enters image or text prompts", "SECRET_TRANSCRIPT" not in args[1])
            check("every stage has a finite remaining deadline", 0 < kwargs["timeout"] <= 20)
            if kwargs.get("images"):
                n = infer.pair
                infer.pair += 1
                check("caption stage sends exactly two chronological frames", kwargs["images"] == images[n*2:n*2+2])
                check("caption stage uses selected image model and192 tokens", args[0] == "qwen3.5:0.8b" and kwargs["output_tokens"] == 192)
                return {"first": captions[n*2], "last": captions[n*2+1]}, 10, 5
            check("judge receives only captions on selected text model", args[0] in judges and kwargs["output_tokens"] == 768 and "Наблюдения кадров" in args[1])
            return answer(), 7, 3
        infer.pair = 0
        reset()
        with patch.object(ai, "call", side_effect=infer) as call:
            result = vision.analyse(path, 102, 110, source_offset=100, words=speech, timeout=20)
            cached = vision.analyse(path, 102, 110, source_offset=100, words=speech, timeout=20)
        check("production sequence makes four pair calls and one independent text call", call.call_count == 5 and result["calls"] == 5)
        check("usage records exactly once per call and totals both models", usage.call_count == 5 and result["tokens"] == 70 and result["judge_model"] == judges[0])
        check("cached result costs no inference tokens", cached["cached"] and cached["tokens"] == 0)
        cached["evidence"].clear()
        with patch.object(ai, "call") as call:
            untouched = vision.analyse(path, 102, 110, source_offset=100, words=speech, timeout=20)
        check("cache cannot be mutated by callers", len(untouched["evidence"]) == 3 and not call.called)

        def simple(*args, **kwargs):
            if kwargs.get("images"):
                return {"first": captions[0], "last": captions[-1]}, 1, 1
            return answer(), 1, 1
        for field, replacement in (("profile", "talk"), ("source_offset", 101)):
            options = dict(source_offset=100, words=speech, timeout=20); options[field] = replacement
            with patch.object(ai, "call", side_effect=simple) as call:
                vision.analyse(path, 102, 110, **options)
            check("cache isolates " + field, call.call_count == 5)
        with patch.object(vision.ctx, "uid_or_none", return_value="different-user"), patch.object(ai, "call", side_effect=simple) as call:
            vision.analyse(path, 102, 110, source_offset=100, words=speech, timeout=20)
        check("cache isolates accounts", call.call_count == 5)
        judges[:] = ["another-local-judge"]
        with patch.object(ai, "call", side_effect=simple) as call:
            vision.analyse(path, 102, 110, source_offset=100, words=speech, timeout=20)
        check("changing judge list invalidates sequence cache", call.call_count == 5)
        judges[:] = ["qwen3.5:4b", "gemma3:4b"]
        selected["vision_model"] = "another-image-model"
        with patch.object(ai, "call", side_effect=simple) as call:
            vision.analyse(path, 102, 110, source_offset=100, words=speech, timeout=20)
        check("changing image model invalidates sequence cache", call.call_count == 5)
        selected["vision_model"] = "qwen3.5:0.8b"

        reset(); counter = [0]
        def fallback(*args, **kwargs):
            if kwargs.get("images"):
                return simple(*args, **kwargs)
            counter[0] += 1
            if counter[0] == 1:
                raise ai.Unreadable("PRIVATE_KEY", 11, 2)
            return answer(), 7, 3
        with patch.object(ai, "call", side_effect=fallback) as call:
            recovered = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("one bounded local judge fallback uses at most six calls", call.call_count == 6 and recovered["judge_model"] == judges[1])
        check("unreadable tokens are counted once", recovered["tokens"] == 31 and usage.call_count == 6)
        reset()
        decline = answer(); decline["event"] = False
        def declined(*args, **kwargs):
            return simple(*args, **kwargs) if kwargs.get("images") else (decline, 1, 1)
        with patch.object(ai, "call", side_effect=declined) as call:
            negative = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("a valid Russian decline is final", call.call_count == 5 and not negative["event"] and not negative["reject"])
        reset()
        with patch.object(vision, "sequence_frames", return_value=([images[0]] * 8, times)), patch.object(ai, "call") as call:
            static = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("static frames skip both image and judge calls", static["status"] == "checked" and static["static"] and not static["event"] and not call.called)
        reset()
        with patch.object(ai, "call") as call:
            expired = vision.analyse(path, 102, 110, source_offset=100, timeout=0)
        check("zero budget sends no request", expired["status"] == "timeout" and not call.called)
        reset(); clock = [100.0]
        def too_slow(*args, **kwargs):
            clock[0] += 21
            return {"first": captions[0], "last": captions[1]}, 2, 3
        with patch.object(vision.time, "monotonic", side_effect=lambda: clock[0]), patch.object(ai, "call", side_effect=too_slow) as call:
            expired = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("all stages share one deadline including token accounting", expired["status"] == "timeout" and call.call_count == 1 and expired["tokens"] == 5)
        reset()
        with patch.object(ai, "call", side_effect=RuntimeError("PRIVATE_SECRET_ENDPOINT_KEY")):
            failed = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        with patch.object(ai, "call") as call:
            cooled = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("caption errors fail privately without event or veto", failed["status"] == "error" and not failed["event"] and not failed["reject"] and "PRIVATE" not in str(failed))
        check("failed sequence is cooled down", cooled["status"] == "unavailable" and not call.called)
        reset()
        with patch.object(ai, "call", return_value=({"first": "only one caption"}, 2, 3)) as call:
            partial = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("partial captions never reach a judge", partial["status"] == "error" and call.call_count == 1 and partial["tokens"] == 5)
        reset()
        def switch(*args, **kwargs):
            selected["provider"] = "openai"
            return {"first": captions[0], "last": captions[1]}, 1, 1
        with patch.object(ai, "call", side_effect=switch) as call:
            switched = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("settings switch cannot send the next pair to cloud", switched["status"] == "error" and call.call_count == 1)
        selected["provider"] = "ollama"
        for base in ("https://api.openai.com/v1", "http://192.168.1.2:11434/v1", "http://user:secret@localhost:11434/v1"):
            selected["base_url"] = base
            with patch.object(ai, "call") as call:
                denied = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
            check("nonlocal or credential-bearing image destination is refused", denied["status"] == "unavailable" and not call.called)
        selected["base_url"] = "http://127.0.0.1:11434/v1"
        reset()
        with patch.object(ai, "vision_sequence", return_value=False), patch.object(vision, "frames", return_value=(images[:3], times[:3])), patch.object(ai, "call", return_value=({}, 1, 1)) as call:
            vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("flag off retains one three-image legacy request", call.call_count == 1 and len(call.call_args.kwargs["images"]) == 3)

    for payload in (images + images[:1], [(b"x" * (vision._SEQUENCE_BYTES + 1), "image/jpeg")] + images[1:]):
        try:
            vision._sequence_pixels(payload)
            denied = False
        except ValueError:
            denied = True
        check("image count and byte budgets remain bounded", denied)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pc-vision-sequence-") as folder:
        main(folder)

