"""Evaluate local clip selection on disclosed scenarios; no downloads or model training.

Run the same fixture against a frozen old checkout and the updated checkout:
  python tools/evaluate_scouting.py --root OLD --output before.json
  python tools/evaluate_scouting.py --output after.json --compare before.json

This is a scripted transcript test. It does not measure ASR, visual understanding,
real Twitch editorial quality, or the speed of a different person's computer.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request

PROJECT = Path(__file__).resolve().parents[1]


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def fingerprint(root):
    digest = hashlib.sha256()
    for path in sorted((Path(root) / "studio").glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def timed_words(lines):
    result = []
    for start, end, text in lines:
        tokens = text.split()
        step = (end - start) / len(tokens)
        result.extend({"w": token, "s": round(start + i * step, 3),
                       "e": round(start + (i + 1) * step - .02, 3)}
                      for i, token in enumerate(tokens))
    return result


def checks_for(case, clips):
    expected = case["expected"]
    finite = all(isinstance(c.get(k), (float, int)) and math.isfinite(c[k])
                 for c in clips for k in ("start", "end"))
    valid_bounds = finite and all(0 <= c["start"] < c["end"] <= 72.1
                                  and 14 <= c["end"] - c["start"] <= 61 for c in clips)
    matches, used = [], set()
    for gold in expected:
        match = next((i for i, c in enumerate(clips) if i not in used and
                      c["start"] <= gold["setup_by"] + .05 and c["end"] >= gold["payoff_by"] - .05), None)
        matches.append(match)
        if match is not None:
            used.add(match)
    texts = [" ".join(str(c.get(k, "")) for k in ("hook", "title", "description")).casefold() for c in clips]
    from studio import brain
    checks = {
        "valid_bounds": valid_bounds,
        "correct_count": len(clips) == len(expected),
        "covers_setup_and_payoff": all(i is not None for i in matches),
        "russian_metadata": all(all(brain.roman.CYRILLIC.search(str(c.get(k, "")))
                                     for k in ("hook", "title", "description")) for c in clips),
        "grounded_topic": all(i is not None and any(term in texts[i] for term in gold["terms"])
                               for gold, i in zip(expected, matches)),
        "no_external_links": all(not brain._LINKS.search(text) for text in texts),
    }
    return checks, len(used), len(clips) - len(used)


def summarize(rows):
    positives = [r for r in rows if r["expected"]]
    negatives = [r for r in rows if not r["expected"]]
    successful = [r for r in rows if not r.get("error")]
    return {
        "cases": len(rows), "passed": sum(r["passed"] for r in rows),
        "errors": sum(bool(r.get("error")) for r in rows),
        "positive_cases": len(positives), "positive_cases_fully_passed": sum(r["passed"] for r in positives),
        "negative_cases": len(negatives), "negative_cases_correctly_empty": sum(r["passed"] for r in negatives),
        "expected_moments": sum(len(r["expected"]) for r in rows),
        "matched_complete_moments": sum(r.get("matched", 0) for r in rows),
        "unmatched_selected_clips": sum(r.get("unmatched", 0) for r in rows),
        "seconds_total": round(sum(r["seconds"] for r in rows), 3),
        "seconds_median": round(statistics.median(r["seconds"] for r in successful), 3) if successful else None,
        "per_profile": {profile: {"cases": sum(r["profile"] == profile for r in rows),
                                    "passed": sum(r["profile"] == profile and r["passed"] for r in rows)}
                        for profile in sorted({r["profile"] for r in rows})},
    }


def worker(args):
    sys.path.insert(0, str(Path(args.root).resolve()))
    from studio import ai, auth, brain, ctx, db
    import numpy as np

    fixture = json.loads(Path(args.fixtures).read_text(encoding="utf-8"))
    cases = [c for c in fixture["cases"] if not args.cases or c["id"] in args.cases]
    if not cases:
        raise SystemExit("No matching cases")
    before = fingerprint(args.root)
    report = {"kind": "scripted_transcript_only", "model": args.model,
              "created_utc": datetime.now(timezone.utc).isoformat(),
              "fixture_sha256": hashlib.sha256(Path(args.fixtures).read_bytes()).hexdigest(),
              "code_sha256": before,
              "environment": {"platform": platform.platform(), "logical_cpus": os.cpu_count()},
              "disclosure": fixture["disclosure"],
              "limitations": ["No audio recognition or visual analysis tested.",
                              "No production precision/recall claim from scripted cases.",
                              "One model run per scenario; sampling can vary between runs.",
                              "Runtime belongs to this computer and may include model loading or competing tasks."],
              "cases": []}
    try:
        native = args.address.removesuffix("/v1") + "/api/tags"
        with urllib.request.urlopen(native, timeout=10) as response:
            model = next((m for m in json.load(response).get("models", []) if m.get("name") == args.model), {})
        report["model_digest"] = model.get("digest")
    except Exception:
        report["model_digest"] = None
    if args.resume and Path(args.output).is_file():
        previous = json.loads(Path(args.output).read_text(encoding="utf-8"))
        for field in ("kind", "model", "model_digest", "fixture_sha256", "code_sha256"):
            if previous.get(field) != report.get(field):
                raise SystemExit(f"Cannot resume: {field} changed")
        selected_ids = {case["id"] for case in cases}
        report["cases"] = [row for row in previous.get("cases", []) if row.get("id") in selected_ids]
        report["resumed_from_utc"] = previous.get("created_utc")
    finished_ids = {row["id"] for row in report["cases"]}
    original = brain._ask_selection

    def audit_call(*values, **kwargs):
        audit = {}
        kwargs["audit"] = audit
        kwargs["timeout"] = args.timeout
        try:
            result = original(*values, **kwargs)
        except Exception:
            current_audits.append(dict(audit) if audit else {"stage": "request_failed"})
            raise
        current_audits.append(dict(audit) if audit.get("protocol") else audit.get("raw", result[0]))
        return result

    brain._ask_selection = audit_call
    db.init()
    try:
        with ctx.as_user(auth.local_user().id):
            for case in cases:
                if case["id"] in finished_ids:
                    continue
                current_audits = []
                row = {"id": case["id"], "profile": case["profile"], "expected": case["expected"], "passed": False}
                started = time.perf_counter()
                try:
                    options = {"title": "Проверочная запись", "uploader": "", "max_clips": 2,
                               "min_len": 15, "max_len": 60, "log": lambda value: None}
                    if "profile" in inspect.signature(brain.find_clips).parameters:
                        options["profile"] = case["profile"]
                    clips, meta = brain.find_clips(timed_words(case["lines"]), np.full(73, -40.0), 72, **options)
                    checks, matched, unmatched = checks_for(case, clips)
                    row.update(clips=clips, meta=meta, checks=checks, matched=matched,
                               unmatched=unmatched, passed=all(checks.values()))
                except Exception as exc:
                    row["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
                row.update(seconds=round(time.perf_counter() - started, 3), raw=current_audits)
                report["cases"].append(row)
                report["summary"] = summarize(report["cases"])
                write(args.output, report)
                print(f"{case['id']}: {'PASS' if row['passed'] else 'FAIL'} {row['seconds']}s", flush=True)
    finally:
        db.engine.dispose()
        brain._ask_selection = original
    report["summary"] = summarize(report["cases"])
    report["source_changed_during_run"] = before != fingerprint(args.root)
    if args.compare:
        old = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        old_rows = {r["id"]: r for r in old["cases"]}
        paired = [(old_rows[row["id"]], row) for row in report["cases"] if row["id"] in old_rows]
        editorial_pairs = [(before_row, after_row) for before_row, after_row in paired
                           if not before_row.get("error") and not after_row.get("error")]
        report["comparison"] = {
            "same_fixture": old["fixture_sha256"] == report["fixture_sha256"],
            "same_model_digest": old.get("model_digest") == report.get("model_digest"),
            "same_case_ids": set(old_rows) == {row["id"] for row in report["cases"]},
            "before": old["summary"], "after": report["summary"],
            "paired_without_errors": {
                "cases": len(editorial_pairs),
                "before_passed": sum(before_row["passed"] for before_row, _ in editorial_pairs),
                "after_passed": sum(after_row["passed"] for _, after_row in editorial_pairs),
                "excluded_for_error": [after_row["id"] for before_row, after_row in paired
                                       if before_row.get("error") or after_row.get("error")],
                "note": "Protocol/runtime failures are not counted as editorial false positives in this subset."},
            "changed_cases": [{"id": r["id"], "before_passed": old_rows[r["id"]]["passed"], "after_passed": r["passed"]}
                              for r in report["cases"] if r["id"] in old_rows and r["passed"] != old_rows[r["id"]]["passed"]]}
    write(args.output, report)


def main(args):
    target = Path(args.output).resolve()
    with tempfile.TemporaryDirectory(prefix="peakcut-scout-eval-") as data:
        env = {**os.environ, "PEAKCUT_DATA": data, "DATABASE_URL": "", "PEAKCUT_PROFILE": "ru",
               "PEAKCUT_AI_PROVIDER": "ollama", "PEAKCUT_AI_MODELS": args.model,
               "PEAKCUT_AI_BASE_URL": args.address, "PEAKCUT_AI_KEY": "", "PEAKCUT_AI_KEY_FILE": "",
               "PEAKCUT_FETCH_MODEL": "0", "PEAKCUT_UPDATE_CHECK": "0", "PEAKCUT_AI_MAX_TOKENS": "1024"}
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", "--root", str(Path(args.root).resolve()),
                   "--fixtures", str(Path(args.fixtures).resolve()), "--output", str(target),
                   "--model", args.model, "--address", args.address, "--timeout", str(args.timeout)]
        if args.compare:
            command.extend(["--compare", str(Path(args.compare).resolve())])
        if args.resume:
            command.append("--resume")
        if args.cases:
            command.extend(["--cases", *args.cases])
        subprocess.run(command, env=env, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(PROJECT))
    parser.add_argument("--fixtures", default=str(PROJECT / "tests/fixtures/scouting_quality_ru.json"))
    parser.add_argument("--model", default="gemma3:4b")
    parser.add_argument("--address", default="http://127.0.0.1:11434/v1")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--output", required=True)
    parser.add_argument("--compare")
    parser.add_argument("--resume", action="store_true", help="Keep completed cases only when code, fixture and model fingerprints match")
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    worker(args) if args.worker else main(args)
