"""The editor runs each desk in order: build context, research, write, validate, or fall back."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from ..costs import desk_costs, plan
from ..models import SECTION_MODELS
from .context import BUILDERS, EditionInputs
from .fallbacks import FALLBACKS
from .providers import Provider, Usage

log = logging.getLogger(__name__)


class BudgetReached(Exception):
    """The per-issue cap leaves too little to write this desk; use its digest."""


RESEARCH_TASK = ("Research today's material for your desk as your instructions describe. Reply with "
                 "working notes for the writer: verified facts, numbers with units, what is new since "
                 "previous coverage, open questions, and the URL behind every claim.")
WRITE_TASK = ("Write today's section from the context and research notes. Every URL you cite must "
              "appear in the context or the notes.")


def load_prompts(root: Path, desk: str, fill: dict[str, str]) -> tuple[str, str]:
    """Return (research system prompt, write system prompt) for a desk."""
    folder = root / "prompts"
    editorial = (folder / "editorial.md").read_text(encoding="utf-8")
    text = (folder / f"{desk}.md").read_text(encoding="utf-8")
    research, _, write = text.partition("\n## Write")
    research = research.split("## Research", 1)[-1]
    for key, value in fill.items():
        editorial = editorial.replace("{" + key + "}", value)
    return f"{editorial}\n\n# Desk: research\n{research.strip()}", f"{editorial}\n\n# Desk: write\n{write.strip()}"


def user_prompt(context: dict, task: str, notes: str = "") -> str:
    parts = [f"<context>\n{json.dumps(context, ensure_ascii=False, indent=1, default=str)}\n</context>"]
    if notes:
        parts.append(f"<research_notes>\n{notes}\n</research_notes>")
    parts.append(task)
    return "\n\n".join(parts)


def run_desks(inp: EditionInputs, provider: Provider, notes_dir: Path | None = None) -> dict:
    s = inp.settings
    loc = s.reader.location
    fill = {"title": s.edition.title, "place": f"{loc.name}, {loc.region}", "timezone": s.edition.timezone,
            "date": inp.day.strftime("%A, %B %d, %Y").replace(" 0", " ")}
    total = Usage()
    report = []
    cap = s.llm.budget_usd
    steps, _ = plan(s)
    desks = list(steps)
    costs = {key: desk_costs(s, key) for key in desks}
    for i, key in enumerate(desks):
        cfg = s.desk(key)
        started, usage, notes, status = time.time(), Usage(), "", "ok"
        # The plan reserves writing for every desk and hands research out by priority. Real
        # costs drift from the estimates, so re-check the actual spend before each step.
        write_cost, research_cost = costs[key]
        reserve = sum(costs[k][0] for k in desks[i:] if steps[k] != "digest")
        try:
            if steps[key] == "digest" or total.cost_usd + write_cost > cap:
                raise BudgetReached(f"budget reached (${total.cost_usd:.2f} of ${cap:.2f})")
            context = BUILDERS[key](inp)
            research_system, write_system = load_prompts(s.root, key, fill)
            effort = cfg.effort or s.llm.effort
            saved = notes_dir / f"{key}.notes.md" if notes_dir else None
            if cfg.research and provider.can_research:
                if saved and saved.exists() and saved.stat().st_size:
                    # An earlier run today already paid for this research; don't buy it twice.
                    notes, status = saved.read_text(encoding="utf-8"), "ok (reused today's research notes)"
                elif steps[key] == "research + write" and total.cost_usd + reserve + research_cost <= cap:
                    log.info("desk %s: researching", key)
                    notes = provider.research(key, research_system, user_prompt(context, RESEARCH_TASK),
                                              max_searches=cfg.max_searches, max_fetches=cfg.max_fetches,
                                              effort=effort, model=cfg.model, usage=usage,
                                              limit_usd=max(cap - total.cost_usd - reserve, 0.0))
                    if notes and saved:
                        saved.parent.mkdir(parents=True, exist_ok=True)
                        saved.write_text(notes, encoding="utf-8")
                else:
                    status = "ok (research skipped to stay under the cap)"
            log.info("desk %s: writing", key)
            result = provider.write(key, write_system, user_prompt(context, WRITE_TASK, notes),
                                    SECTION_MODELS[key], effort=effort, model=cfg.model,
                                    max_tokens=cfg.max_tokens, usage=usage)
            inp.sections[key] = result.model_dump(mode="json")
        except Exception as exc:
            log.warning("desk %s fell back: %s", key, exc)
            fallback = FALLBACKS.get(key)
            section = fallback(inp) if fallback else None
            if section is not None:
                inp.sections[key] = {**section.model_dump(mode="json"), "_digest": True}
                status = f"digest: {exc}"
            else:
                status = f"omitted: {exc}"
        total.add(usage)
        report.append({"desk": key, "status": status, "seconds": round(time.time() - started, 1),
                       **usage.as_dict()})
        log.info("desk %-13s %s (%.1fs, $%.3f)", key, status, time.time() - started, usage.cost_usd)
    return {"usage": total.as_dict(), "desks": report}
