"""A bounded second look for a video's requested number of real moments.

The count is a search target. Missing speech, unfinished stories and advertising
never become clips just to fill it. We reuse the same causal selector and referee
as the first pass; only independently verified finished weak moments may supplement
a short strong list, and those always need a person's review. Separate editor
drafts can supply real speech for manual selection without claiming a highlight.
"""
import math
import re
import time
from bisect import bisect_left

from . import ai, brain, scouting


SEARCH_BUDGET = 240
MAX_WINDOWS = 12
MAX_CALLS = 24
CALL_TIMEOUT = 120
_BAD_SPEECH = re.compile(r"\b(?:реклам\w*|промокод\w*|скидк\w*|спонсор\w*|покупай\w*|купите|подписывай\w*|"
                         r"перерыв\w*|вернусь|отош[её]л|загрузк\w*|ожидани\w*|жд[её]м|подожд\w*|"
                         r"казино|промо\w*|sponsor\w*|promo\w*|"
                         r"advert\w*|подпиш\w*|subscribe|brb|afk)\b|скоро\s+верн|be\s+right\s+back|https?://|www\.", re.I)


def _normal(text):
    return re.sub(r"[^\w]+", " ", str(text).casefold().replace("ё", "е")).strip()


def _grounded(clip, words, start, end, min_len, max_len):
    """Do not weaken the existing finished-content protocol for a count target."""
    selection = clip.get("selection") or {}
    if (not isinstance(selection, dict) or selection.get("complete") is not True
            or selection.get("verified") is not True
            or selection.get("semantic_state") not in ("finished_event", "finished_idea", "finished_joke")
            or selection.get("quality_tier") not in ("weak", "good", "strong")):
        return False
    try:
        a, b = float(clip["start"]), float(clip["end"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    if not (math.isfinite(a) and math.isfinite(b) and start <= a < b <= end and min_len <= b - a <= max_len):
        return False
    transcript = " " + _normal(" ".join(w["w"] for w in words if a <= w["s"] and w["e"] <= b + .05)) + " "
    return all(len(_normal(selection.get(key, ""))) >= 5
               and " " + _normal(selection[key]) + " " in transcript
               for key in ("quote", "setup_quote", "ending_quote"))


def _windows(pool, start, end, min_len, max_len):
    """Spread a small number of searches across the uncovered source, including its end."""
    gaps, at = [], start
    for clip in sorted(scouting.rank_candidates(pool, 20), key=lambda c: c["start"]):
        a, b = max(start, clip["start"]), min(end, clip["end"])
        if a > at:
            gaps.append((at, a))
        at = max(at, b)
    if at < end:
        gaps.append((at, end))
    width = max(90, max_len + 30)
    windows = []
    for a, b in gaps:
        if b - a < min_len:
            continue
        n = max(1, math.ceil((b - a) / width))
        for i in range(n):
            lo = a + i * (b - a) / n
            hi = min(b, lo + width)
            if hi - lo >= min_len:
                windows.append((round(lo, 2), round(hi, 2)))
    if len(windows) > MAX_WINDOWS:
        windows = [windows[round(i * (len(windows) - 1) / (MAX_WINDOWS - 1))] for i in range(MAX_WINDOWS)]
    return windows


def supplement(candidates, words, start, end, minimum, maximum, min_len, max_len, *,
               profile="auto", focus="", game=None, state=None, on_progress=None, checkpoint=None, accept=None):
    """Return a real candidate pool and usage; state keeps the budget across restarts."""
    pool = list(candidates)
    state = state if state is not None else {}
    state.setdefault("attempted", [])
    state.setdefault("calls", 0)
    state.setdefault("elapsed", 0.)
    # A restart cannot tell how long an interrupted request ran. Charge its
    # reserved timeout, rather than giving that request's budget back.
    state["elapsed"] += state.pop("pending_seconds", 0.)
    info = {"tokens": 0, "model": None, "search_calls": state["calls"], "search_budget_exhausted": False}
    minimum = min(maximum, max(0, minimum))
    if len(scouting.rank_candidates(pool, maximum, profile)) >= minimum:
        return pool, info
    lines = brain.make_lines(words)
    if len(lines) < 2:
        info["reason"] = "no_speech"
        return pool, info
    # Other providers retain their normal video search. This extra pass depends
    # on the local causal protocol rather than trusting unverified metadata.
    if ai.provider() != "ollama":
        info["search_unavailable"] = True
        return pool, info
    deadline = time.monotonic() + max(0, SEARCH_BUDGET - state["elapsed"])
    failures = 0
    for weak in (False, True):
        windows = _windows(pool, start, end, min_len, max_len)
        for a, b in windows:
            if len(scouting.rank_candidates(pool, maximum, profile)) >= minimum:
                return pool, info
            key = f"{'weak' if weak else 'strong'}:{a:.2f}:{b:.2f}"
            if key in state["attempted"]:
                continue
            chunk = [line for line in lines if a <= line["s"] and line["e"] <= b]
            if len(chunk) < 2:
                continue
            remaining = deadline - time.monotonic()
            if remaining < 2 or state["calls"] >= MAX_CALLS:
                info["search_budget_exhausted"] = True
                return pool, info
            state["attempted"].append(key)
            state["calls"] += 1
            timeout = min(CALL_TIMEOUT, remaining)
            state["pending_seconds"] = timeout
            info["search_calls"] = state["calls"]
            if on_progress:
                on_progress("Ищем дополнительные законченные моменты" if not weak else "Проверяем дополнительные варианты для ручного отбора")
            began = time.monotonic()
            try:
                found, model, tokens = brain._ask_selection("", chunk, min_len, max_len,
                    "Video: additional grounded search" if not weak else "Video: additional review proposals",
                    timeout=timeout, force=weak, limit=1, profile=profile, focus=focus)
                info["tokens"] += tokens
                info["model"] = model or info["model"]
                failures = 0
                for candidate in found if isinstance(found, list) else []:
                    if not isinstance(candidate, dict) or not _grounded(candidate, words, a, b, min_len, max_len):
                        continue
                    is_weak = candidate["selection"]["quality_tier"] == "weak"
                    if is_weak and not weak:
                        continue
                    candidate = brain._tidy(candidate, float(candidate["start"]), float(candidate["end"]), game)
                    if is_weak:
                        candidate.update(score=min(60, candidate["score"]), requires_review=True,
                                         minimum_supplement=True,
                                         reason="Дополнительный вариант: законченный, но слабый момент; проверьте содержание и границы вручную.")
                    if accept is not None and not accept(candidate):
                        continue
                    ranked = scouting.rank_candidates(pool + [candidate], maximum, profile)
                    if len(ranked) > len(scouting.rank_candidates(pool, maximum, profile)):
                        pool.append(candidate)
            except Exception:
                failures += 1
                if failures >= 2:
                    info["reason"] = "model_unavailable"
            finally:
                state.pop("pending_seconds", None)
                state["elapsed"] += max(0, time.monotonic() - began)
                if checkpoint:
                    checkpoint(pool, info)
            if failures >= 2:
                return pool, info
    info["search_budget_exhausted"] = state["calls"] >= MAX_CALLS or time.monotonic() >= deadline
    return pool, info


def count_report(requested, clips, words, span, min_len, search=None):
    """Count finished, usable renders; a queued or failed render is not achieved."""
    search = search or {}
    ready = [c for c in clips if c.get("status") == "done"]
    achieved = len(ready)
    drafts = sum(c.get("selection_source") == "editor_draft" for c in ready)
    shortfall = max(0, requested - achieved)
    reason = ("target_met" if not shortfall else "render_failed" if any(c.get("status") == "error" for c in clips) else "no_speech" if not words else
              "source_too_short" if span < requested * min_len else
              "search_budget_exhausted" if search.get("search_budget_exhausted") else
              search.get("reason") or "not_enough_finished_moments")
    note = (f"Готово {achieved} клипов; цель — не меньше {requested}." if not shortfall else
            f"Готово {achieved} из {requested} клипов, не хватает {shortfall}. " + {
                "no_speech": "Недостаточно речи для дополнительных законченных моментов.",
                "render_failed": "Часть найденных клипов не удалось сохранить; повторите обработку клипов с ошибкой.",
                "source_too_short": "Видео слишком короткое для такого числа отдельных клипов заданной длины.",
                "model_unavailable": "Дополнительная проверка содержания недоступна; повторите обработку после настройки ИИ.",
                "search_budget_exhausted": "Исчерпан лимит дополнительного поиска; пустые и повторяющиеся отрезки не добавлялись.",
                "not_enough_finished_moments": "Больше отдельных законченных моментов не подтверждено. Проверьте найденные варианты в редакторе.",
            }.get(reason, "Больше отдельных законченных моментов не подтверждено."))
    if drafts:
        note += f" Из них {drafts} — черновики для ручного отбора, не подтверждённые яркие моменты."
    unavailable = search.get("reason") == "model_unavailable" or bool(search.get("search_unavailable"))
    if unavailable and not shortfall:
        note += " Дополнительная проверка ИИ была недоступна; черновики требуют ручной проверки."
    return {"requested": requested, "achieved": achieved, "shortfall": shortfall, "drafts": drafts,
            "supplements": sum(bool(c.get("minimum_supplement")) for c in ready),
            "search_calls": search.get("search_calls", 0),
            "search_budget_exhausted": bool(search.get("search_budget_exhausted")),
            "additional_search_unavailable": unavailable,
            "reason": reason, "note": note}


def editor_drafts(candidates, words, start, end, minimum, maximum, min_len, max_len, *, profile="auto", excluded=()):
    """Fill only missing review slots with actual nonoverlapping speech excerpts."""
    pool = list(candidates)
    missing = max(0, min(minimum, maximum) - len(scouting.rank_candidates(pool, maximum, profile)))
    if not missing:
        return pool
    spoken = []
    for word in words:
        try:
            a, b = float(word["s"]), float(word["e"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        text = str(word.get("w") or "").strip()
        if text and math.isfinite(a) and math.isfinite(b) and start <= a < b <= end:
            spoken.append({"w": text, "s": a, "e": b})
    spoken.sort(key=lambda w: w["s"])
    # Keep the surrounding ad/BRB context out too, rather than cutting around
    # its one obvious keyword and treating the sales pitch as ordinary speech.
    blocked = list(excluded) + [(c["start"], c["end"]) for c in scouting.rank_candidates(pool, maximum, profile)]
    lines = brain.make_lines(spoken)
    for line in lines:
        if _BAD_SPEECH.search(line["text"]):
            blocked.append((max(start, line["s"] - 20), min(end, line["e"] + 20)))
    merged = []
    for a, b in sorted(blocked):
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    starts = [a for a, _ in merged]

    def overlaps_blocked(a, b):
        index = bisect_left(starts, b) - 1
        return index >= 0 and merged[index][1] > a

    usable = [w for w in spoken if not overlaps_blocked(w["s"], w["e"])]
    groups, group = [], []
    for word in usable:
        if group and (word["s"] - group[-1]["e"] > 2
                      or overlaps_blocked(group[-1]["e"], word["s"])):
            groups.append(group)
            group = []
        group.append(word)
    if group:
        groups.append(group)
    after = [0.] * (len(groups) + 1)
    for i in range(len(groups) - 1, -1, -1):
        after[i] = after[i + 1] + max(0, groups[i][-1]["e"] - groups[i][0]["s"])
    fingerprints = []
    for existing in pool:
        text = (existing.get("selection") or {}).get("quote") or existing.get("description") or ""
        parts = _normal(text).split()
        if len(parts) >= 5:
            fingerprints.append(set(zip(parts, parts[1:], parts[2:])))
    for gi, group in enumerate(groups):
        index = 0
        while index < len(group) and missing:
            first = group[index]["s"]
            available = group[-1]["e"] - first + after[gi + 1]
            target = min(max_len, max(min_len, min(30, available / missing)))
            longest = min(max_len, max(min_len, available - (missing - 1) * min_len))
            stop = index
            while stop + 1 < len(group) and group[stop + 1]["e"] - first <= longest:
                stop += 1
            valid = [i for i in range(index, stop + 1) if group[i]["e"] - first >= min_len]
            boundaries = [i for i in valid if group[i]["w"][-1:] in '.?!…'
                          or i + 1 == len(group) or group[i + 1]["s"] - group[i]["e"] >= .5]
            if valid:
                stop = min(boundaries or valid, key=lambda i: abs(group[i]["e"] - first - target))
            part = group[index:stop + 1]
            index = stop + 1
            duration = part[-1]["e"] - first
            speech = sum(w["e"] - w["s"] for w in part)
            # This deliberately cannot turn a few isolated words in silence
            # into a minute-long filler clip.
            if (not min_len <= duration <= max_len or len(part) < max(8, duration * .5) or speech < duration * .2
                    or overlaps_blocked(first, part[-1]["e"])):
                continue
            quote = brain._text(' '.join(w['w'] for w in part), 180)
            terms = _normal(quote).split()
            fingerprint = set(zip(terms, terms[1:], terms[2:]))
            if len(set(terms)) < 4 or any(len(fingerprint & old) >= .9 * min(len(fingerprint), len(old)) for old in fingerprints):
                continue
            candidate = {"start": round(first, 2), "end": round(part[-1]["e"], 2), "score": 0,
                         "category": "other", "title": f"Черновик для отбора {round(first)} с",
                         "hook": "", "description": "", "hashtags": [], "highlight_words": [],
                         "reason": "Реальный отрезок речи для ручного отбора. Яркость и законченный смысл не подтверждены; проверьте границы.",
                         "requires_review": True, "selection_source": "editor_draft", "boundary_quality": "needs_review",
                         "selection": {"profile": scouting.normalize_profile(profile), "source": "transcript", "lane": "talk",
                                       "quote": quote, "complete": False, "verified": False, "dimensions": {}}}
            pool.append(candidate)
            fingerprints.append(fingerprint)
            missing -= 1
        if not missing:
            break
    return pool
