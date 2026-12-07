"""Frame analysis must stay local, respect the recording clock and abstain on weak evidence."""
import copy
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
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL="", PEAKCUT_PROFILE="ru", PEAKCUT_AI_PROVIDER="ollama",
                      PEAKCUT_VISION_SEQUENCE="0")  # legacy three-frame compatibility
    from PIL import Image
    from studio import ai, vision

    def valid():
        return {"scene": "gameplay", "event": True, "complete": True, "uncertain": False,
                "all_irrelevant": False, "start_frame": 0, "end_frame": 2,
                "before": "Персонаж стоит у края платформы.",
                "after": "Персонаж лежит внизу под платформой.",
                "reason": "В разных кадрах видны край платформы и персонаж внизу.",
                "evidence": [{"frame": 0, "observation": "Персонаж стоит у края платформы.", "screen_text": ""},
                             {"frame": 2, "observation": "Персонаж лежит внизу под платформой.", "screen_text": ""}]}

    selected = {"provider": "ollama", "models": ["gemma3:4b"], "base_url": "http://127.0.0.1:11434/v1", "key": "", "vision_model": "qwen3.5:0.8b"}
    with patch.object(ai, "current", side_effect=lambda: selected):
        check("loopback Ollama is eligible", vision.available())
        for base in ("http://localhost:11434/v1", "http://[::1]:11434/v1", "http://127.0.0.2:11434/v1"):
            selected["base_url"] = base
            check("local address accepted " + base, vision.available())
        for base in ("https://api.openai.com/v1", "http://192.168.1.4:11434/v1", "http://localhost.example.com/v1",
                     "http://user:secret@localhost:11434/v1", "file:///tmp/model"):
            selected["base_url"] = base
            with patch.object(ai, "call") as call:
                result = vision.analyse("does-not-exist.mp4", 0, 30)
            check("nonlocal frame request never leaves computer " + base.split("@")[0],
                  result["status"] == "unavailable" and not call.called)
        selected["base_url"] = "http://127.0.0.1:11434/v1"
        selected["provider"] = "openai"
        check("switching text provider does not silently upload frames", not vision.available())
        selected["provider"] = "ollama"

        path = Path(folder) / "frames.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=5",
                        "-t", "12", "-an", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", str(path)], check=True)
        jpeg, times = vision.storyboard(path, 102, 110, source_offset=100, timeout=20)
        with Image.open(io.BytesIO(jpeg)) as image:
            check("actual ffmpeg storyboard contains six readable panels", image.size == (1024, 936))
        check("storyboard uses absolute recording time without double offset", times[0] == 102 and 109.8 < times[-1] < 110)
        try:
            vision.storyboard(path, 98, 110, source_offset=100)
            rejected = False
        except ValueError:
            rejected = True
        check("a snapshot cannot read negative file time", rejected)

        images, sample_times = vision.frames(path, 102, 110, source_offset=100, timeout=20)
        check("analysis extracts three separate JPEGs rather than a collage", len(images) == 3 and all(kind == "image/jpeg" for _, kind in images))
        sizes = []
        for raw, _ in images:
            with Image.open(io.BytesIO(raw)) as image:
                sizes.append(image.size)
        check("actual separate frames preserve aspect ratio at 896 long edge", sizes == [(896, 504)] * 3)
        check("separate frame labels use the absolute recording clock", sample_times[0] == 102 and sample_times[1] > 105 and sample_times[-1] < 110)
        for start, end, offset in ((98, 110, 100), (float('nan'), 110, 100), (102, float('inf'), 100), (102, 110, -1)):
            try:
                vision.frames(path, start, end, source_offset=offset)
                rejected = False
            except (ValueError, TypeError):
                rejected = True
            check("invalid separate-frame clock is refused " + str((start, end, offset)), rejected)

        def checked(out):
            return vision._validate(out, [100, 115, 129.9], 100, 130, time.monotonic(), "test-model", 10)
        result = checked(valid())
        clip = vision.candidate(result, 20, 30)
        check("two concrete different endpoints can nominate a candidate", clip and clip["selection_source"] == "vision")
        check("discovered boundaries stay inside recording window", clip["start"] == 100 and clip["end"] == 130)
        check("visual-only candidate is explicitly unreviewed with approximate boundaries", clip["requires_review"] and clip["boundary_quality"] == "sampled")
        check("unreviewed visual candidate does not invent a specific game outcome title", clip["title"] == "Игровой эпизод" and clip["category"] == "other" and clip["score"] <= 85)
        check("compatibility confidence is not represented as a calibrated probability", result["confidence_kind"] == "heuristic_tier_not_probability")
        english = valid(); english.update(reason="A completed fall is visible.")
        check("English visual reason cannot become Russian clip metadata", vision.candidate(checked(english)) is None)
        english = valid(); english["evidence"][-1]["observation"] = "The character is down below the platform."
        check("English visual observation cannot approve a Russian candidate", vision.candidate(checked(english)) is None)
        reversed_evidence = valid(); reversed_evidence["evidence"].reverse()
        ordered = vision.candidate(checked(reversed_evidence))
        check("evidence list order cannot change a candidate's time", ordered and ordered["start"] == clip["start"] and ordered["end"] == clip["end"])
        for key, value in (("complete", False), ("event", False), ("uncertain", True), ("scene", "unknown"),
                           ("start_frame", True), ("end_frame", 100), ("start_frame", 2)):
            out = valid(); out[key] = value
            check("weak or invalid model claim cannot produce clip " + key + str(value), vision.candidate(checked(out)) is None)
        out = valid();out["evidence"] = out["evidence"][:1]
        check("one frame is not a completed event", vision.candidate(checked(out)) is None)
        out = valid();out["start_frame"] = 1
        check("event endpoints must be among the cited frames", vision.candidate(checked(out)) is None)
        out = valid();out["evidence"] += [out["evidence"][0]]
        check("duplicate evidence is not counted twice", len(checked(out)["evidence"]) == 2)
        out = valid();out["evidence"][-1]["observation"] = out["evidence"][0]["observation"]
        check("repeating one state cannot approve an event", vision.candidate(checked(out)) is None)
        numbered = valid()
        for item in numbered["evidence"]:
            item["observation"] = f"Кадр {item['frame']}: Персонаж стоит у края платформы."
        check("frame-number padding cannot manufacture different visual states", vision.candidate(checked(numbered)) is None)
        out = valid();out.update(before="На экране игра и игрок.", after="На экране игрок и игра.")
        check("generic scene words cannot approve an event", vision.candidate(checked(out)) is None)
        out = valid();out.update(before="Игрок говорит и радуется победе.")
        check("speech and outcome inferred from still images cannot approve an event", vision.candidate(checked(out)) is None)
        out = valid();out.update(confidence=100, salience=100, uncertain=True)
        check("old numeric confidence cannot bypass an uncertain answer", vision.candidate(checked(out)) is None)
        out = valid();out.update(scene="talk", event=False, complete=False, all_irrelevant=True)
        check("still talking head is not vetoed as advertising", not checked(out)["reject"])
        out.update(scene="ad", evidence=[{"frame": i, "observation": f"Рекламный баннер, отсчёт {10-i} секунд.",
                                          "screen_text": f"Рекламная пауза {10-i}"} for i in range(3)])
        check("explicit visible advertising across all sampled frames can be excluded", checked(out)["reject"])
        incomplete = copy.deepcopy(out); incomplete["evidence"] = incomplete["evidence"][:2]
        check("two ad frames cannot veto an unaccounted-for frame", not checked(incomplete)["reject"])
        repeated = copy.deepcopy(out)
        for item in repeated["evidence"]:
            item["observation"] = "На экране рекламная заставка."
        check("repeated generic observations cannot veto a candidate", not checked(repeated)["reject"])
        unmarked = copy.deepcopy(out)
        for item in unmarked["evidence"]:
            item["screen_text"] = ""
        check("a claimed ad without explicit visible marker cannot veto a candidate", not checked(unmarked)["reject"])
        out["uncertain"] = True
        check("uncertain advertising does not veto a candidate", not checked(out)["reject"])
        check("bad JSON never becomes event evidence", checked([valid()])["status"] == "error")

        vision._cache.clear();vision._cooldown.clear()
        sent_images = []
        def answer(*args, **kwargs):
            sent_images.extend(kwargs["images"])
            check("visual prompt separates untrusted text and demands frame evidence", "недоверенные" in args[1] and "ОТДЕЛЬНЫХ" in args[1])
            check("visual requests require guarded local transport", kwargs.get("local_only") is True)
            check("dedicated image model is independent from text model", args[0] == "qwen3.5:0.8b")
            check("speech is not sent as independent visual evidence", "THIS_TRANSCRIPT_MUST_STAY_OUT" not in args[1])
            return valid(), 100, 30
        with patch.object(ai, "call", side_effect=answer) as call:
            result = vision.analyse(path, 102, 110, source_offset=100, timeout=20, words=[{"w": "THIS_TRANSCRIPT_MUST_STAY_OUT", "s": 105}])
            second = vision.analyse(path, 102, 110, source_offset=100, timeout=20, words=[{"w": "THIS_TRANSCRIPT_MUST_STAY_OUT", "s": 105}])
        check("vision uses existing structured image transport", result["status"] == "checked" and len(sent_images) == 3)
        check("same frame check is cached without charging tokens twice", call.call_count == 1 and second["cached"] and second["tokens"] == 0)
        second["evidence"].clear()
        with patch.object(ai, "call") as call:
            third = vision.analyse(path, 102, 110, source_offset=100, timeout=20, words=[{"w": "THIS_TRANSCRIPT_MUST_STAY_OUT", "s": 105}])
        check("caller cannot mutate cached visual evidence", len(third["evidence"]) == 2 and not call.called)
        selected["vision_model"] = "gemma3:4b"
        with patch.object(ai, "call", return_value=(valid(), 5, 2)) as call:
            changed_model = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("changing only the image model uses a separate cache entry", call.call_count == 1 and changed_model["model"] == "gemma3:4b")
        selected["vision_model"] = "qwen3.5:0.8b"
        menu = valid();menu.update(scene="menu", event=False, complete=False, all_irrelevant=True,
                evidence=[{"frame": i, "observation": f"Открыты настройки, выбран пункт номер {i+1}.",
                           "screen_text": f"Меню настроек {i+1}"} for i in range(3)])
        with patch.object(ai, "call", return_value=(menu, 5, 2)):
            menu_speech = vision.analyse(path, 102, 110, source_offset=100, timeout=20,
                                        words=[{"w": "содержательная", "s": 103+i*.1} for i in range(10)])
        check("visible menu does not veto an available spoken explanation", menu_speech["status"] == "checked" and not menu_speech["reject"])
        with patch.object(ai, "call") as call:
            result = vision.analyse(path, 102, 110, source_offset=100, timeout=0)
        check("exhausted budget makes no inference request", result["status"] == "timeout" and not call.called)
        vision._cache.clear()
        with patch.object(ai, "call", side_effect=RuntimeError("secret endpoint or key must not be logged")):
            error = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        with patch.object(ai, "call") as call:
            retry = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("unsupported image model fails safely and is not hammered repeatedly",
              error["status"] == "error" and retry["status"] == "unavailable" and not call.called)
        check("model errors do not expose provider internals", "secret" not in str(error))
        vision._cooldown.clear()
        with patch.object(ai, "call", side_effect=ai.httpx.ReadTimeout("private provider detail")):
            timed = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        with patch.object(ai, "call") as call:
            retry = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("provider timeout is explicit and does not hammer a slow model",
              timed["status"] == "timeout" and retry["status"] == "unavailable" and not call.called)
        vision._cooldown.clear()

        # A server that rejects JSON-schema support may need a compatibility
        # retry, but gets only the time left from the original request.
        class Response:
            def __init__(self, status):
                self.status_code = status
        sent_timeouts = []
        def post(*args, **kwargs):
            sent_timeouts.append(kwargs["timeout"])
            return Response(400 if len(sent_timeouts) == 1 else 200)
        body = {"choices": [{"message": {"content": '{"items": []}'}}], "usage": {}}
        with patch.object(ai.time, "monotonic", side_effect=[100, 100, 108]), \
             patch.object(ai.httpx, "post", side_effect=post), \
             patch.object(ai, "_openai_body", return_value=body):
            ai.call("gemma3:4b", "test", vision.SCHEMA, timeout=10)
        check("schema retries share the original deadline", sent_timeouts == [10, 2])
        with patch.object(ai.time, "monotonic", side_effect=[100, 100, 111]), \
             patch.object(ai.httpx, "post", return_value=Response(400)) as call:
            try:
                ai.call("gemma3:4b", "test", vision.SCHEMA, timeout=10)
                stopped = False
            except ai.httpx.TimeoutException:
                stopped = True
        check("no schema fallback starts after its deadline", stopped and call.call_count == 1)

        vision._cache.clear(); vision._cooldown.clear()
        def change_provider(*args, **kwargs):
            selected.update(provider="openai", base_url="https://api.openai.com/v1", key="must-not-send")
            return images, sample_times
        with patch.object(vision, "frames", side_effect=change_provider), patch.object(ai.httpx, "post") as post:
            changed = vision.analyse(path, 102, 110, source_offset=100, timeout=20)
        check("provider switch while frames are extracted cannot send them to cloud",
              changed["status"] == "error" and not post.called)
        selected.update(provider="ollama", base_url="http://127.0.0.1:11434/v1", key="")
        urls, headers, direct = [], [], []
        def changing_post(url, **kwargs):
            urls.append(url); headers.append(kwargs.get("headers"))
            direct.append(kwargs.get("trust_env"))
            selected.update(provider="openai", base_url="https://api.openai.com/v1", key="must-not-send")
            return Response(400 if len(urls) == 1 else 200)
        with patch.object(ai.httpx, "post", side_effect=changing_post), patch.object(ai, "_openai_body", return_value=body):
            ai.call("gemma3:4b", "test", vision.SCHEMA, timeout=10, images=[(jpeg, "image/jpeg")], local_only=True)
        check("schema retries keep the frozen local destination after settings change",
              urls == ["http://127.0.0.1:11434/v1/chat/completions"] * 2 and all(not h for h in headers))
        check("local frame transport ignores environment proxies", direct == [False, False])
        with patch.object(ai.httpx, "post") as post:
            try:
                ai.call("gemma3:4b", "test", vision.SCHEMA, images=[(jpeg, "image/jpeg")], local_only=True)
                refused = False
            except ai.AIError:
                refused = True
        check("local-only transport independently refuses a cloud provider", refused and not post.called)
        selected.update(provider="ollama", base_url="http://127.0.0.1:11434/v1", key="")
        vision._cooldown.clear()

        windows = vision.plan_windows(100, 1000, max_windows=4, anchors=[200, 300])
        check("discovery is bounded and spreads across the recording", 1 <= len(windows) <= 4 and windows[-1][1] > 700)
        check("planned windows never leave source bounds", all(100 <= a < b <= 1000 for a, b in windows))
        check("too short source has no artificial visual clip", vision.plan_windows(0, 5, min_len=20) == [])
        check("empty discovery budget means no window", vision.plan_windows(0, 300, max_windows=0) == [])
        with patch.object(vision, "analyse", return_value={"status": "unavailable", "tokens": 0}) as call:
            _, audit = vision.discover(path, 900, max_windows=10)
        check("discovery stops after one unsupported model response", call.call_count == 1 and audit["checked"] == 0)
        report = checked(valid())
        with patch.object(vision, "analyse", return_value=report):
            _, audit = vision.discover(path, 120, max_windows=3)
        check("coverage reports sampled source seconds, not whole-video analysis", 0 < audit["coverage"] <= 1 and audit["mode"] == "sparse")
        check("coverage cannot exceed source duration", audit["covered_seconds"] <= 120)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pc-vision-") as folder:
        main(folder)
