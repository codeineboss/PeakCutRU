"""Selection profiles and grounded reasons shared by videos and live streams.

A quiet explanation does not need a laugh, and a funny reaction does not need a
game result. Each kind of moment has its own evidence; unrelated low scores do
not cancel a strong one. No model or network is used by these helpers.
"""
from __future__ import annotations

import math
import re


PROFILES = {
    "auto": "Автоматически",
    "gaming": "Игровые события",
    "talk": "Разговоры и истории",
    "humor": "Юмор и реакции",
    "mixed": "Смешанный эфир",
}
DIMENSIONS = ("event", "humor", "insight", "reaction", "context")
LANES = {"gameplay", "talk", "humor", "reaction"}
_RELEVANT = {
    "auto": ("event", "humor", "insight", "reaction"),
    "mixed": ("event", "humor", "insight", "reaction"),
    "gaming": ("event", "humor", "reaction"),
    "talk": ("insight", "humor"),
    "humor": ("humor", "reaction"),
}
_LANE = {"event": "gameplay", "humor": "humor", "insight": "talk", "reaction": "reaction"}
_CATEGORY = {"clutch": "gameplay", "fail": "gameplay", "funny": "humor", "story": "talk", "take": "talk",
             "rage": "reaction", "shock": "reaction"}
_RULES = {
    "auto": "Рассматривай каждый эпизод отдельно: игра, разговор, история, юмор или реакция. "
            "Не определяй жанр всего видео по одному названию. Сильная спокойная мысль не хуже громкой реакции.",
    "mixed": "Ищи независимо игровые события, законченные истории и мысли, юмор и реакции. "
             "Разные типы могут чередоваться. Не требуй от разговорного момента игровой победы или крика.",
    "gaming": "Предпочитай конкретные игровые эпизоды: сложное действие, неожиданный провал, напряжение и "
              "понятный результат. Реакция и юмор важны, когда относятся к событию. "
              "По словам можно узнать только то, что сказано: не утверждай убийство, победу или счёт, которых нет в данных.",
    "talk": "Ищи законченную интересную мысль, полезное объяснение, аргумент или историю с раскрытием. "
            "Громкость, смех и активный чат не обязательны. Законченный вывод сам является развязкой; "
            "не требуй игрового результата. Обычная болтовня без содержания не становится историей.",
    "humor": "Ищи подводку и шутку, неожиданное несоответствие, смешной провал или выразительную реакцию. "
             "Смех и крик сами по себе не доказывают шутку. Объяснение должно опираться на слова и доступные кадры, "
             "а не на предположение о том, что зритель якобы увидел.",
}


def normalize_profile(value, strict=False):
    profile = str(value or "auto").strip().lower()
    if profile not in PROFILES:
        if strict:
            raise ValueError("Выберите профиль поиска моментов из списка.")
        return "auto"
    return profile


def profile_rules(profile="auto"):
    profile = normalize_profile(profile)
    return ("\nПрофиль поиска: " + PROFILES[profile] + ". " + _RULES[profile] + "\n"
            "Не называй событие увиденным: в этом проходе у тебя только расшифровка. "
            "Оконченная мысль, раскрытая история и прозвучавшая шутка тоже законченные моменты. "
            "Исключай рекламу, ожидание и незавершённую подводку независимо от жанра.\n")


def _number(value, default=0.0):
    try:
        number = float(value) if not isinstance(value, bool) else default
    except (ValueError, TypeError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _clean_text(value, limit=180):
    text = re.sub(r"https?://\S+|www\.\S+|@\w+", "", str(value or ""))
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", text)).strip()[:limit]


def clean_selection(value):
    """Only small known fields from model metadata may reach saved jobs or the UI."""
    if not isinstance(value, dict):
        return {}
    dims = value.get("dimensions") if isinstance(value.get("dimensions"), dict) else {}
    dims = {name: round(max(0, min(100, _number(dims[name])))) for name in DIMENSIONS if name in dims}
    lane = str(value.get("lane") or "")
    result = {"profile": normalize_profile(value.get("profile")), "lane": lane if lane in LANES else "reaction",
            "quote": _clean_text(value.get("quote")), "complete": value.get("complete") is True,
            "source": "transcript", "dimensions": dims}
    state = value.get("semantic_state")
    if state in ("finished_event", "finished_idea", "finished_joke"):
        result.update(semantic_state=state, verified=value.get("verified") is True,
                      setup_quote=_clean_text(value.get("setup_quote")), ending_quote=_clean_text(value.get("ending_quote")),
                      selector_payoff_quote=_clean_text(value.get("selector_payoff_quote")))
        tier = value.get("quality_tier")
        if tier in ("weak", "good", "strong"):
            result["quality_tier"] = tier
    return result


def annotate(clip, profile="auto"):
    """Attach the quote that was already matched by brain to recorded speech."""
    profile = normalize_profile(profile)
    old = clip.get("selection") if isinstance(clip.get("selection"), dict) else {}
    dims = clip.get("dimensions") if isinstance(clip.get("dimensions"), dict) else old.get("dimensions", {})
    dims = dims if isinstance(dims, dict) else {}
    clean_dims = {name: max(0, min(100, _number(dims[name]))) for name in DIMENSIONS if name in dims}
    lane = str(clip.get("lane") or old.get("lane") or "")
    if lane not in LANES:
        strengths = {name: clean_dims[name] for name in _RELEVANT[profile] if name in clean_dims}
        lane = _LANE[max(strengths, key=strengths.get)] if strengths else _CATEGORY.get(clip.get("category"), "reaction")
    return {**clip, "selection": clean_selection({"profile": profile, "lane": lane,
            "quote": clip.get("payoff_quote") or old.get("quote"),
            "complete": clip.get("complete") is True or old.get("complete") is True,
            "dimensions": clean_dims})}


def rank_score(clip, profile="auto"):
    """Use the strongest relevant lane, never average a story with unrelated gameplay."""
    overall = max(0, min(100, _number(clip.get("score"))))
    selection = clip.get("selection") or {}
    dims = selection.get("dimensions") if isinstance(selection, dict) else {}
    if not isinstance(dims, dict) or "context" not in dims:
        return overall
    relevant = [max(0, min(100, _number(dims[name]))) for name in _RELEVANT[normalize_profile(profile)] if name in dims]
    if not relevant:
        return overall
    # A high event score cannot make an incomprehensible fragment a good standalone clip.
    context = max(0, min(100, _number(dims["context"])))
    return min(overall, .8 * max(relevant) + .2 * context, context + 20)


def _span(clip):
    start, end = _number(clip.get("start"), -1), _number(clip.get("end"), -1)
    return (start, end) if start >= 0 and end > start else None


def rank_candidates(candidates, limit, profile="auto"):
    """Choose globally, with diversity only as a tie-break between similarly good moments."""
    limit = max(0, int(_number(limit)))
    if not limit:
        return []
    remaining = []
    for clip in candidates:
        span = _span(clip) if isinstance(clip, dict) else None
        if span:
            remaining.append({**clip, "start": span[0], "end": span[1]})
    chosen, lanes = [], set()
    while remaining and len(chosen) < limit:
        remaining.sort(key=lambda c: (-rank_score(c, profile), -_number(c.get("score")), c["start"]))
        best = rank_score(remaining[0], profile)
        near = [c for c in remaining if rank_score(c, profile) >= best - 3]
        clip = next((c for c in near if clean_selection(c.get("selection")).get("lane") not in lanes), remaining[0])
        remaining.remove(clip)
        s, e = _span(clip)
        if any(min(e, old["end"]) - max(s, old["start"]) > .3 * min(e - s, old["end"] - old["start"])
               for old in chosen):
            continue
        chosen.append(clip)
        lanes.add(clean_selection(clip.get("selection")).get("lane"))
    return sorted(chosen, key=lambda c: c["start"])


def standalone_without_reaction(clip, profile="auto"):
    """A grounded, self-contained thought or joke need not be shouted or cheered by chat."""
    selection = clip.get("selection")
    if not isinstance(selection, dict) or selection.get("complete") is not True or not isinstance(selection.get("quote"), str) or len(selection["quote"]) < 10:
        return False
    if (selection.get("verified") is True and selection.get("semantic_state") in
            ("finished_event", "finished_idea", "finished_joke") and
            len(str(selection.get("setup_quote") or "")) >= 8 and
            len(str(selection.get("ending_quote") or "")) >= 8 and
            selection.get("quality_tier") in ("good", "strong")):
        return True
    profile = normalize_profile(profile)
    if profile == "gaming":
        return False
    lane = selection.get("lane")
    dimension = "insight" if lane == "talk" else "humor" if lane == "humor" else ""
    dims = selection.get("dimensions") or {}
    if not isinstance(dims, dict):
        return False
    return bool(dimension and _number(dims.get(dimension)) >= 80 and _number(dims.get("context")) >= 75)
