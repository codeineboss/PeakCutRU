"""Bounded image discovery and review before a video's final clip budget is spent.

The source callback supplies a local file and its recording-clock offset. Long
links may supply just a temporary stretch instead of downloading the whole VOD.
Failed image checks never become evidence against a transcript candidate.
"""
import copy
import math
import time

from . import ai, config, scouting, vision


def review(job, candidates, words, loudness, start, end, source_for, on_progress=None, activity_report=None):
    options = job.get("options") or {}
    profile = scouting.normalize_profile(options.get("content_profile"))
    mode = options.get("vision_mode", "auto")
    limit = max(1, min(20, int(options.get("max_clips", 6))))
    pool = [copy.deepcopy(c) for c in candidates]
    report = {"profile": profile, "vision_mode": mode, "vision_status": "off" if mode == "off" else "pending",
              "vision_checked": 0, "visual_candidates": 0, "text_candidates": len(pool),
              "source_seconds": round(max(0, end - start), 2), "covered_seconds": 0,
              "tokens": 0, "sampled_frames": 0, "max_sample_gap": 0, "decisions": [], "note": ""}
    if mode == "off":
        report["note"] = "Изображение не проверялось: анализ выключен в настройках."
        return pool, report
    if not vision.available():
        report.update(vision_status="unavailable", note="Для проверки кадров выберите локальный Ollama с моделью, понимающей изображения.")
        return pool, report
    activity_report = activity_report if isinstance(activity_report, dict) else {}
    report["activity"] = activity_report
    began = time.monotonic() - max(0, min(20, activity_report.get("elapsed", 0)))
    budget = config.SCOUT_VISION_VIDEO_BUDGET * (2 if mode == "on" else 1)
    deadline = began + min(900, budget)
    statuses, checked_ranges = [], []
    max_windows = 6 if mode == "on" else 4
    max_reviews = min(12, max(2, limit * (2 if mode == "on" else 1)))
    max_calls = max_windows + max_reviews
    # Half the discovery slots can follow unusual audio, the rest span the source.
    # Audio is a trigger for looking, never proof of a funny or successful event.
    anchors = list(activity_report.get("anchors", []))[:max(1, max_windows // 2 - 1)]
    values = list(loudness) if loudness is not None else []
    finite = [(float(v), start + i) for i, v in enumerate(values) if math.isfinite(float(v))]
    for value, at in sorted(finite, reverse=True):
        if start <= at <= end and not any(abs(at - other) < 60 for other in anchors):
            anchors.append(at)
        if len(anchors) >= max_windows // 2:
            break
    # A short discovery window gives the eight pictures a useful time density.
    # Finalist review below still uses the original spoken clip boundaries.
    window_len = options["max_len"]
    if ai.vision_sequence():
        window_len = min(window_len, max(options["min_len"], 24))
    windows = vision.plan_windows(start, end, min_len=options["min_len"], max_len=window_len,
                                  max_windows=max_windows, anchors=anchors)

    def look(a, b):
        remaining = deadline - time.monotonic()
        if remaining < 2:
            report["budget_exhausted"] = True
            return None
        if on_progress:
            on_progress("Проверяем изображение и сравниваем моменты")
        try:
            with source_for(a, b, timeout=min(30, remaining)) as (path, offset):
                remaining = deadline - time.monotonic()
                result = vision.analyse(path, a, b, profile=profile,
                                        words=[w for w in words if a <= w.get("s", -1) <= b],
                                        timeout=min(ai.vision_timeout() if ai.vision_sequence() else config.SCOUT_VISION_CALL_TIMEOUT,
                                                    max(0, remaining)),
                                        source_offset=offset)
        except Exception:  # an unavailable preview is not a failed clipping job
            result = {"status": "error", "reason": "Не удалось получить кадры этого фрагмента.", "tokens": 0}
        statuses.append(result.get("status", "error"))
        report["decisions"].append({"start": a, "end": b, "status": result.get("status", "error"),
            "event": result.get("event") is True, "reason": result.get("reason", ""),
            "validation": result.get("validation", {})})
        report["tokens"] += result.get("tokens", 0)
        if result.get("model"):
            report["model"] = result["model"]
        if result.get("judge_model"):
            report["judge_model"] = result["judge_model"]
        if result.get("status") == "checked":
            report["vision_checked"] += 1
            checked_ranges.append((a, b))
            times = result.get("sampled_at") or []
            report["sampled_frames"] += len(times)
            if result.get("analysis_mode") == "sequence":
                report["analysis_mode"] = "sequence"
            if len(times) > 1:
                report["max_sample_gap"] = max(report["max_sample_gap"], max(y - x for x, y in zip(times, times[1:])))
        return result

    # Alternate discovery with finalist review. A weak transcript shortlist must
    # not consume every image check before a quiet visual event can be found.
    indexed = [dict(c, _scout_index=i) for i, c in enumerate(pool)]
    finalists = sorted(scouting.rank_candidates(indexed, max_reviews, profile=profile),
                       key=lambda c: -scouting.rank_score(c, profile))
    calls = []
    for i in range(max(len(windows), len(finalists))):
        if i < len(windows):
            calls.append(("discover", windows[i]))
        if i < len(finalists):
            calls.append(("review", finalists[i]))
    for kind, item in calls[:max_calls]:
        if kind == "discover":
            a, b = item
            # An existing candidate covering this window is still reviewed; no
            # second identical request is needed.
            result = look(a, b)
            if result:
                found = vision.candidate(result, options["min_len"], options["max_len"])
                if found:
                    found["vision"] = result
                    pool.append(found)
                    report["visual_candidates"] += 1
        else:
            clip = pool[item["_scout_index"]]
            a, b = max(start, clip["start"]), min(end, clip["end"])
            if b <= a:
                continue
            result = look(a, b)
            if result:
                # Preserve metadata but never let a model move a proven
                # transcript boundary during this review pass.
                clip["vision"] = result
                if result.get("analysis_mode") == "sequence":
                    # Fallible sequence evidence is supplemental. It must not
                    # veto, retime or change the score of a spoken candidate.
                    pass
                elif result.get("status") == "checked" and result.get("reject") is True:
                    clip["selection_rejected"] = True
                elif result.get("status") == "checked" and result.get("event") and result.get("confidence", 0) >= 75:
                    clip["score"] = min(100, clip.get("score", 0) + 3)
        if result is None or result.get("status") in ("unavailable", "error", "timeout", "busy"):
            break
    pool = [c for c in pool if not c.pop("selection_rejected", False)]
    for clip in pool:
        clip.setdefault("vision", {"status": "not_checked", "reason": "Кадры этого кандидата не проверены в пределах бюджета."})
    covered, last = 0, start
    for a, b in sorted(checked_ranges):
        covered += max(0, b - max(a, last))
        last = max(last, b)
    report.update(covered_seconds=round(covered, 2), elapsed=round(time.monotonic() - began, 2))
    report["max_sample_gap"] = round(report["max_sample_gap"], 2)
    report["coverage"] = round(min(1, covered / max(1, end - start)), 3)
    report["vision_status"] = "checked" if report["vision_checked"] else (statuses[-1] if statuses else "skipped")
    report["note"] = (f"Выборочная проверка: {report['vision_checked']} фрагм.; "
                      "кадры не охватывают каждую секунду видео. Границы найденных по изображению моментов приблизительные.")
    if report.get("analysis_mode") == "sequence":
        report["note"] += " Последовательности кадров дополняют поиск по речи; найденные по речи моменты сохранены."
    if statuses and statuses[-1] in ("unavailable", "error", "timeout", "busy"):
        report["note"] += " Проверка изображения прервана; доступные моменты по речи сохранены."
    return pool, report
