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
from .style import tells

log = logging.getLogger(__name__)


class BudgetReached(Exception):
    """The per-issue cap leaves too little to write this desk; use its digest."""


RESEARCH_TASK = ("Research today's material for your desk as your instructions describe. Reply with "
                 "working notes for the writer: verified facts, numbers with units, what is new since "
                 "previous coverage, open questions, and the URL behind every claim. For each source, "
                 "copy the one to three sentences that say it best exactly as written, in quotation "
                 "marks with who wrote or said them, so the writer can quote the original rather than "
                 "paraphrase it.")
WRITE_TASK = ("Write today's section from the context and research notes. Every URL you cite must "
              "appear in the context or the notes.")


def prompt_fill(s, day) -> dict[str, str]:
    loc = s.reader.location
    return {"title": s.edition.title, "place": f"{loc.name}, {loc.region}", "city": loc.name,
            "station": loc.station_name, "office": loc.office_name or loc.nws_office,
            "timezone": s.edition.timezone, "date": day.strftime("%A, %B %d, %Y").replace(" 0", " ")}


def context_for(inp, key: str) -> dict:
    """A desk's context, with any one-off request from the editor for this issue."""
    context = BUILDERS[key](inp)
    request = inp.settings.requests.get(key)
    if request:
        context["editor_request"] = request
    return context


def load_prompts(root: Path, desk: str, fill: dict[str, str]) -> tuple[str, str]:
    """Return (research system prompt, write system prompt) for a desk."""
    folder = root / "prompts"
    editorial = (folder / "editorial.md").read_text(encoding="utf-8")
    text = (folder / f"{desk}.md").read_text(encoding="utf-8")
    research, _, write = text.partition("\n## Write")
    research = research.split("## Research", 1)[-1]
    for key, value in fill.items():
        editorial = editorial.replace("{" + key + "}", value)
        research = research.replace("{" + key + "}", value)
        write = write.replace("{" + key + "}", value)
    return f"{editorial}\n\n# Desk: research\n{research.strip()}", f"{editorial}\n\n# Desk: write\n{write.strip()}"


def user_prompt(context: dict, task: str, notes: str = "") -> str:
    # Compact JSON: indentation is about 15% of the context's tokens and helps the model not at all.
    parts = [f"<context>\n{json.dumps(context, ensure_ascii=False, separators=(',', ':'), default=str)}\n</context>"]
    if notes:
        parts.append(f"<research_notes>\n{notes}\n</research_notes>")
    parts.append(task)
    return "\n\n".join(parts)


def run_desks(inp: EditionInputs, provider: Provider, notes_dir: Path | None = None) -> dict:
    s = inp.settings
    fill = prompt_fill(s, inp.day)
    total = Usage()
    report = []
    # The cap only governs a paid provider; fixtures and digests cost nothing.
    cap = s.llm.budget_usd if provider.name == "anthropic" else float("inf")
    desks = list(plan(s, cap=cap)[0])
    saved_notes = {key: notes_dir / f"{key}.notes.md" for key in desks} if notes_dir else {}
    # Desks whose research is already on disk (an earlier run today, or Claude Code working on
    # the owner's subscription before this run) only need writing.
    prepaid = {key for key, path in saved_notes.items() if path.is_file() and path.stat().st_size}
    estimates = {key: desk_costs(s, key) for key in desks}
    estimates.update({key: (estimates[key][0], 0.0) for key in prepaid})
    estimated_so_far = 0.0  # what the estimates said the paid steps run so far would cost
    for i, key in enumerate(desks):
        cfg = s.desk(key)
        started, usage, notes, status, style = time.time(), Usage(), "", "ok", []
        # Re-plan with the money really left and the estimates scaled by how far real costs
        # have run from them so far: writing for every remaining desk stays reserved, and
        # research still goes by priority, including to desks that come later.
        scale = min(max(total.cost_usd / estimated_so_far, 0.5), 3.0) if estimated_so_far else 1.0
        steps, _ = plan(s, desks=desks[i:], cap=cap - total.cost_usd, scale=scale, prepaid=prepaid)
        costs = {k: (w * scale, r * scale) for k, (w, r) in estimates.items()}
        write_cost, research_cost = costs[key]
        reserve = sum(costs[k][0] for k in desks[i:] if steps[k] != "digest")
        reserve += sum(costs[k][1] for k in desks[i + 1:] if steps[k] == "research + write")
        try:
            if steps[key] == "digest" or total.cost_usd + write_cost > cap:
                raise BudgetReached(f"budget reached (${total.cost_usd:.2f} of ${cap:.2f})")
            context = context_for(inp, key)
            research_system, write_system = load_prompts(s.root, key, fill)
            effort = cfg.effort or s.llm.effort
            saved = saved_notes.get(key)
            if key in prepaid:
                # Today's research is already done; don't buy it twice. Used even by desks
                # the preset doesn't research, since it costs nothing more than the writing.
                notes, status = saved.read_text(encoding="utf-8"), "ok (used today's saved research notes)"
            elif cfg.research and provider.can_research:
                if steps[key] == "research + write" and total.cost_usd + reserve + research_cost <= cap:
                    log.info("desk %s: researching", key)
                    estimated_so_far += estimates[key][1]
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
            estimated_so_far += estimates[key][0]
            result = provider.write(key, write_system, user_prompt(context, WRITE_TASK, notes),
                                    SECTION_MODELS[key], effort=effort, model=cfg.model,
                                    max_tokens=cfg.max_tokens, usage=usage)
            inp.sections[key] = result.model_dump(mode="json")
            style = tells(inp.sections[key])
            if style:
                log.warning("desk %s: machine-prose habits slipped through: %s", key, ", ".join(style))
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
                       **usage.as_dict(), **({"style": style} if style else {})})
        log.info("desk %-13s %s (%.1fs, $%.3f)", key, status, time.time() - started, usage.cost_usd)
    return {"usage": total.as_dict(), "desks": report}


# Desks an outside researcher can work for; the front page is written from the other sections.
BRIEF_DESKS = ["weather_local", "weather_world", "science", "ai", "lesson"]

BRIEF_HOW = """# How to work today
You are doing this desk's research as Claude Code, with web search and web fetch. There is no
per-story limit on searching or fetching today, so do the research properly: for every story you
pick, open the article itself and the primary source behind it (the paper, preprint, agency page,
release notes or documentation), and note what it actually says. Drop a story rather than pass on
a guess. Don't edit files or run commands.

Reply with the notes only, as markdown: no preamble, no sign-off. Your reply is saved as-is and
handed to the writer, who has the same context below and can cite only URLs that appear in the
context or in your notes."""


def write_briefs(inp: EditionInputs, raw_dir: Path) -> Path:
    """One self-contained research brief per desk: instructions, today's context and the task."""
    s = inp.settings
    fill = prompt_fill(s, inp.day)
    out = raw_dir / "briefs"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.md"):
        old.unlink()
    if s.llm.provider != "anthropic":  # the free option writes nothing, so research would go unused
        log.info("llm.provider is %s; no research briefs", s.llm.provider)
        return out
    for key in BRIEF_DESKS:
        if not s.desk(key).enabled:
            continue
        if (raw_dir / "notes" / f"{key}.notes.md").is_file():
            log.info("desk %s already has today's notes; no brief", key)
            continue
        try:
            context = context_for(inp, key)
        except Exception as exc:
            log.warning("no brief for %s: %s", key, exc)
            continue
        research_system, _ = load_prompts(s.root, key, fill)
        (out / f"{key}.md").write_text(
            f"{research_system}\n\n{BRIEF_HOW}\n\n{user_prompt(context, RESEARCH_TASK)}\n", encoding="utf-8")
    return out
