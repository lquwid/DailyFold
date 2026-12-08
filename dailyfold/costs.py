"""Cost presets, and a rough per-edition estimate for each.

A preset fills in the model, effort, research limits and budget. Anything you write in
config.yaml wins over the preset, so you can start from one and nudge a single desk.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .research.providers import WEB_SEARCH_USD, price

ORDER = ["weather_local", "weather_world", "science", "ai", "lesson", "front"]

# (max_searches, max_fetches, candidates) per desk; 0 searches and fetches means no research.
_LEAN = {"weather_local": (0, 0, 0), "weather_world": (1, 1, 12), "science": (2, 2, 20),
         "ai": (2, 2, 20), "lesson": (1, 1, 0)}
_STANDARD = {"weather_local": (1, 1, 0), "weather_world": (3, 2, 18), "science": (4, 3, 30),
             "ai": (4, 4, 30), "lesson": (2, 2, 0)}
_DELUXE = {"weather_local": (3, 3, 0), "weather_world": (6, 4, 25), "science": (6, 8, 40),
           "ai": (8, 8, 40), "lesson": (4, 4, 0)}


def _desks(limits: dict, **extra: dict) -> dict:
    out = {}
    for desk, (searches, fetches, candidates) in limits.items():
        out[desk] = {"research": bool(searches or fetches), "max_searches": searches, "max_fetches": fetches,
                     **({"candidates": candidates} if candidates else {}), **extra.get(desk, {})}
    out["front"] = {"research": False, "effort": "medium", "max_tokens": 8000}
    return out


PRESETS: dict[str, dict] = {
    "digest": {"llm": {"provider": "none", "budget_usd": 0.0}},
    "lean": {"llm": {"model": "claude-sonnet-5-5", "effort": "medium", "budget_usd": 1.50}, "desks": _desks(_LEAN)},
    "standard": {"llm": {"model": "claude-sonnet-5-5", "effort": "medium", "budget_usd": 2.50},
                 "desks": _desks(_STANDARD, ai={"effort": "high"})},
    "deluxe": {"llm": {"model": "claude-opus-5-5", "effort": "high", "budget_usd": 7.50}, "desks": _desks(_DELUXE)},
}
BLURBS = {
    "digest": "No Claude: sections are assembled straight from their sources.",
    "lean": "Sonnet, light research. Good stories, shorter lesson research, simpler builds.",
    "standard": "Sonnet, solid research; the AI desk thinks harder. The recommended default.",
    "deluxe": "Opus at high effort with deep research. The best paper, at several times the price.",
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in over.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def apply_preset(raw: dict, preset: str | None = None) -> dict:
    """The config with its preset underneath it: what config.yaml says explicitly wins."""
    name = preset or (raw.get("llm") or {}).get("preset") or "standard"
    if name not in PRESETS:
        raise SystemExit(f"Unknown preset {name!r}; choose one of {', '.join(PRESETS)}")
    merged = _merge(PRESETS[name], raw)
    merged.setdefault("llm", {})["preset"] = name
    if preset:  # a preset chosen on the command line beats the file's model and limits too
        merged = _merge(merged, PRESETS[name])
        cap = (raw.get("llm") or {}).get("budget_usd")
        if cap is not None:  # ...but never a spending cap you set yourself
            merged["llm"]["budget_usd"] = min(float(cap), merged["llm"].get("budget_usd", cap))
    return merged


# ---- the estimate ------------------------------------------------------------------------
# Context tokens per desk: measured with count_tokens on a live collection (Dec. 2026, full
# candidate lists, compact JSON) plus about 15% headroom. `dailyfold cost` prints what past
# editions actually cost next to the estimate; retune these if the two drift apart.
_CONTEXT = {"weather_local": 10_500, "weather_world": 10_500, "science": 6_500, "ai": 8_000,
            "lesson": 2_500, "front": 2_500}
_WRITE_OUT = {"weather_local": 3_000, "weather_world": 3_500, "science": 5_000, "ai": 7_000,
              "lesson": 7_000, "front": 1_500}
_PER_SEARCH, _PER_FETCH, _NOTES = 6_000, 10_000, 2_500
_THINK = {"low": 400, "medium": 900, "high": 1_500, "xhigh": 2_500, "max": 4_000}


def estimate_desk(desk: str, model: str, effort: str, searches: int, fetches: int, research: bool) -> float:
    p_in, p_out, p_cache = price(model)
    context = _CONTEXT.get(desk, 10_000)
    think = _THINK.get(effort, 1_500)
    cost = 0.0
    if research:
        steps = searches + fetches
        fresh = context + searches * _PER_SEARCH + fetches * _PER_FETCH
        reread = steps * (context + fresh) / 2           # each step re-reads the growing context from cache
        cost += fresh * p_in * 1.25 / 1e6 + reread * p_cache / 1e6
        cost += (max(steps, 1) * think + _NOTES) * p_out / 1e6 + searches * WEB_SEARCH_USD
    write_in = context + (_NOTES if research else 0) + 2_000
    cost += write_in * p_in / 1e6 + (_WRITE_OUT.get(desk, 3_000) + 2 * think) * p_out / 1e6
    return cost


def desk_costs(settings, desk: str) -> tuple[float, float]:
    """(cost to write the desk without research, extra cost if it researches first)."""
    if settings.llm.provider != "anthropic":
        return 0.0, 0.0
    d = settings.desk(desk)
    args = (desk, d.model or settings.llm.model, d.effort or settings.llm.effort, d.max_searches, d.max_fetches)
    write = estimate_desk(*args, research=False)
    return write, (estimate_desk(*args, research=True) - write) if d.research else 0.0


# When the cap can't pay for every desk's research, these get it first.
RESEARCH_PRIORITY = ["ai", "science", "lesson", "weather_world", "weather_local"]


def plan(settings, desks: list[str] | None = None, cap: float | None = None,
         scale: float = 1.0, prepaid: set[str] | frozenset[str] = frozenset()) -> tuple[dict[str, str], float]:
    """What each desk will do under the cap if real costs are `scale` times the estimates.

    Writing every section is reserved first (the latest desks lose it first if even that
    doesn't fit); research then goes to desks in RESEARCH_PRIORITY order while money is left.
    The editor re-plans before each desk with the desks still to run, the money really left,
    and `scale` set to how far real costs have run from the estimates so far, so a dear
    morning drops low-priority research instead of the AI desk's or the front page.
    Desks in `prepaid` already have today's research notes (bought earlier, or written by
    Claude Code on the owner's subscription), so their research costs nothing here."""
    desks = [k for k in (desks or ORDER) if settings.desk(k).enabled]
    costs = {k: tuple(c * scale for c in desk_costs(settings, k)) for k in desks}
    costs.update({k: (costs[k][0], 0.0) for k in prepaid if k in costs})
    cap = settings.llm.budget_usd if cap is None else cap
    spent, out = 0.0, {}
    for k in desks:
        if spent + costs[k][0] <= cap:
            out[k], spent = "write", spent + costs[k][0]
        else:
            out[k] = "digest"
    for k in sorted(desks, key=lambda d: RESEARCH_PRIORITY.index(d) if d in RESEARCH_PRIORITY else 99):
        if out[k] == "write" and costs[k][1]:
            if spent + costs[k][1] <= cap:
                out[k], spent = "research + write", spent + costs[k][1]
            else:
                out[k] = "write only"
    return {k: out[k] for k in desks}, spent


def estimate(settings) -> dict[str, float]:
    if settings.llm.provider != "anthropic":
        return {desk: 0.0 for desk in ORDER}
    out = {}
    for desk in ORDER:
        d = settings.desk(desk)
        if not d.enabled:
            continue
        out[desk] = estimate_desk(desk, d.model or settings.llm.model, d.effort or settings.llm.effort,
                                  d.max_searches, d.max_fetches, d.research)
    return out


def actual(editions_dir: Path, last: int = 7) -> list[dict]:
    """What recent researched editions really cost, per desk."""
    rows = []
    for path in sorted(editions_dir.glob("*.json"), reverse=True):
        meta = json.loads(path.read_text(encoding="utf-8")).get("meta") or {}
        if meta.get("provider") != "anthropic":
            continue
        stats = meta.get("stats") or {}
        rows.append({"date": meta.get("date"), "model": meta.get("model"),
                     "total": (stats.get("usage") or {}).get("cost_usd", 0.0),
                     "desks": {d["desk"]: d.get("cost_usd", 0.0) for d in stats.get("desks") or []}})
        if len(rows) == last:
            break
    return rows
