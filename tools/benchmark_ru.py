"""Time real local clip selection on one transcript. Never reads Telegram settings.

--video accepts a local recording; without it, use the speech model's short Russian sample,
which is a speech fixture, not a Twitch recording. Both models receive the same words.
"""
import argparse
import json
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def worker(args):
    from studio import ai, brain, db, auth, ctx
    words = json.loads(Path(args.words).read_text(encoding="utf-8-sig"))
    duration = max(w["e"] for w in words)
    result = {"model": args.model, "duration": duration, "valid": False}
    started = time.perf_counter()
    try:
        result["health"] = ai.test()
        result["health_seconds"] = round(time.perf_counter() - started, 3)
        started = time.perf_counter()
        lines = brain.make_lines(words)
        intro = (brain.HEAD.format(title="Русская проверочная запись", uploader="", n=1)
                 + brain.FORCE_NOTE.format(n=1))
        db.init()
        audit = {}
        with ctx.as_user(auth.local_user().id):
            out, used_model, tokens = brain._ask_selection(intro, lines, min(5, duration), min(60, duration),
                                                          "Local benchmark", timeout=180, force=True, audit=audit, limit=1)
        clips = []
        for item in brain._items(out):
            s, e = brain._snap(item, lines, words, min(5, duration), min(60, duration), duration)
            clips.append(brain._tidy(item, s, e))
        details = {"model": args.model, "tokens": tokens, "raw": audit.get("raw", out), "no_highlight": not bool(clips)}
        result.update(seconds=round(time.perf_counter() - started, 3), clips=clips, details=details)
        result["valid"] = all(
            0 <= c["start"] < c["end"] <= duration + 0.1
            and all(brain.roman.CYRILLIC.search(c[k]) for k in ("title", "description", "hook"))
            for c in clips)
    except Exception as exc:
        result.update(seconds=round(time.perf_counter() - started, 3), error=str(exc)[:500])
    save(Path(args.output), result)


def benchmark_models(primary, fallback=None):
    """The selected local text model and an alternative; this never saves a choice."""
    fallback = fallback or ("qwen2.5:1.5b" if primary.lower() == "gemma3:4b" else "gemma3:4b")
    names = list(dict.fromkeys((primary, fallback)))
    for name in names:
        if not re.fullmatch(r"[A-Za-z0-9_][\w.\-:/@]{0,119}", name) or re.search(r"(?:^|[:/@-])cloud(?:$|[:/@.\-])", name, re.I):
            raise ValueError("Choose a local Ollama model name without a cloud suffix.")
    return names


def main(args):
    from studio import ai, config, fetch_model, media, transcribe
    models = benchmark_models(args.model or next(iter(ai.models()), "gemma3:4b"), args.fallback)
    diagnostics = config.DATA_DIR / "diagnostics"
    diagnostics.mkdir(parents=True, exist_ok=True)
    if args.words:
        words = json.loads(Path(args.words).read_text(encoding="utf-8-sig"))
        source = str(Path(args.words).resolve())
    else:
        audio_path = Path(args.video) if args.video else fetch_model.folder("ru") / "test_wavs/1.wav"
        source = str(audio_path.resolve())
        if not audio_path.is_file():
            raise SystemExit("Provide --video FILE or download the Russian speech model first.")
        with tempfile.TemporaryDirectory(dir=config.TMP_DIR, prefix="benchmark-") as tmp:
            wav = Path(tmp) / "audio.wav"
            media.extract_audio(audio_path, wav)
            started = time.perf_counter()
            words = transcribe.transcribe(media.load_audio(wav), lang="ru")
            print(f"Speech recognition: {time.perf_counter() - started:.2f}s", flush=True)
    if not words:
        raise SystemExit("No speech was recognized; choose another recording.")
    for w in words:
        if not isinstance(w.get("w"), str) or not (math.isfinite(w["s"]) and math.isfinite(w["e"]) and 0 <= w["s"] <= w["e"]):
            raise SystemExit("Invalid word timestamps.")
    words_path = diagnostics / "benchmark-words.json"
    save(words_path, words)
    results = []
    for model in models:
        if results and results[0]["valid"] and results[0]["seconds"] <= args.seconds and not args.compare:
            break
        if args.pull:
            if shutil.disk_usage(config.DATA_DIR).free < 2_000_000_000:
                results.append({"model": model, "valid": False, "seconds": 0, "error": "Less than 2 GB free; no download attempted."})
                continue
            try:
                subprocess.run(["ollama", "pull", model], check=True)
            except (subprocess.SubprocessError, OSError):
                results.append({"model": model, "valid": False, "seconds": 0,
                                "error": "Ollama pull failed; update Ollama or choose an installed local model."})
                continue
        with tempfile.TemporaryDirectory(dir=config.TMP_DIR, prefix="benchmark-ai-") as isolated:
            target = diagnostics / ("benchmark-" + model.replace(":", "-").replace("/", "-") + ".json")
            env = {**os.environ, "PEAKCUT_DATA": isolated, "DATABASE_URL": "", "PEAKCUT_PROFILE": "ru",
                   "PEAKCUT_AI_PROVIDER": "ollama", "PEAKCUT_AI_MODELS": model, "PEAKCUT_AI_KEY": "",
                   "PEAKCUT_AI_KEY_FILE": "", "PEAKCUT_AI_MAX_TOKENS": "512", "PEAKCUT_UPDATE_CHECK": "0"}
            with (diagnostics / "benchmark-worker.log").open("a", encoding="utf-8") as log:
                try:
                    subprocess.run([sys.executable, __file__, "--worker", "--words", str(words_path),
                                    "--model", model, "--output", str(target)], env=env,
                                   stdout=log, stderr=subprocess.STDOUT, timeout=360, check=True)
                    result = json.loads(target.read_text(encoding="utf-8"))
                except (subprocess.SubprocessError, OSError, ValueError) as exc:
                    result = {"model": model, "valid": False, "seconds": 360, "error": str(exc)[:300]}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    valid = [r for r in results if r["valid"]]
    recommended = min(valid, key=lambda r: r["seconds"])["model"] if valid else ""
    save(diagnostics / "benchmark.json", {"source": source, "fixture": not bool(args.video or args.words),
                                          "recommended": recommended, "results": results,
                                          "note": "Speed and valid local response only; quality is evaluated separately. Empty selection can be correct."})
    if not recommended:
        print("Neither model passed. The app can still record and render manual clips; review diagnostics/benchmark.json.")
    else:
        print(f"Recommended here: {recommended}. This does not benchmark the user's other computers.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video")
    p.add_argument("--words")
    p.add_argument("--pull", action="store_true")
    p.add_argument("--compare", action="store_true")
    p.add_argument("--seconds", type=float, default=45)
    p.add_argument("--fallback", help="Alternative local model (Qwen2.5 1.5B for Gemma, otherwise Gemma)")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--model", help="Local primary model; defaults to the configured first model")
    p.add_argument("--output", help=argparse.SUPPRESS)
    a = p.parse_args()
    worker(a) if a.worker else main(a)
