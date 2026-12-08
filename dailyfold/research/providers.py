"""Model providers. A desk calls `research()` for cited notes, then `write()` for a validated section.

Research and writing are separate calls on purpose: research uses server-side web search and
fetch (which return citations), while writing uses structured outputs (which can't be combined
with citations). Splitting them also lets any provider slot in for either step.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from ..config import LLMSettings, Settings
from .schema import strict_schema

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

# USD per million tokens: input, output, cache read. Cache writes bill at 1.25x input.
PRICES = {
    "claude-fable-5-1": (10.0, 50.0, 0.25),
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
WEB_SEARCH_USD = 10.0 / 1000


class DeskError(RuntimeError):
    """A desk could not produce its section; the editor falls back to a digest."""


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    web_searches: int = 0
    web_fetches: int = 0
    cost_usd: float = 0.0

    def add(self, other: "Usage") -> None:
        for f in fields(self):
            setattr(self, f.name, getattr(self, f.name) + getattr(other, f.name))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["cost_usd"] = round(d["cost_usd"], 4)
        return d


class Provider(Protocol):
    name: str
    model: str
    can_research: bool

    def research(self, desk: str, system: str, prompt: str, *, max_searches: int, max_fetches: int,
                 effort: str, model: str | None, usage: Usage) -> str: ...

    def write(self, desk: str, system: str, prompt: str, schema: type[T], *, effort: str,
              model: str | None, max_tokens: int, usage: Usage) -> T: ...


class AnthropicProvider:
    name = "anthropic"
    can_research = True

    def __init__(self, cfg: LLMSettings):
        import anthropic

        self._anthropic = anthropic
        self.cfg = cfg
        self.model = cfg.model
        self.client = anthropic.Anthropic(max_retries=3, timeout=900.0)

    def research(self, desk, system, prompt, *, max_searches, max_fetches, effort, model, usage) -> str:
        model = model or self.model
        tools = []
        if max_searches > 0:
            tools.append({"type": self.cfg.web_search_tool, "name": "web_search", "max_uses": max_searches})
        if max_fetches > 0:
            tools.append({"type": self.cfg.web_fetch_tool, "name": "web_fetch", "max_uses": max_fetches})
        messages: list[dict] = [{"role": "user", "content": prompt}]
        notes: list[str] = []
        consulted: dict[str, str] = {}
        for _ in range(self.cfg.max_continuations + 1):
            msg = self._call(desk, "research", model, usage, max_tokens=32000, system=system,
                             messages=messages, tools=tools, output_config={"effort": effort},
                             cache_control={"type": "ephemeral"})
            _collect_research(msg, notes, consulted)
            if msg.stop_reason != "pause_turn":
                break
            # A server-side tool loop hit its iteration cap; send the turn back to resume it.
            messages.append({"role": "assistant", "content": msg.content})
        text = "\n".join(notes).strip()
        if consulted:
            text += "\n\nSources consulted:\n" + "\n".join(f"- {title} <{url}>" for url, title in consulted.items())
        return text

    def write(self, desk, system, prompt, schema, *, effort, model, max_tokens, usage):
        model = model or self.model
        msg = self._call(desk, "write", model, usage, max_tokens=max_tokens, system=system,
                         messages=[{"role": "user", "content": prompt}],
                         output_config={"effort": effort,
                                        "format": {"type": "json_schema", "schema": strict_schema(schema)}})
        if msg.stop_reason == "max_tokens":
            raise DeskError(f"{desk}: output hit max_tokens; raise desks.{desk}.max_tokens")
        text = "".join(block.text for block in msg.content if block.type == "text")
        try:
            return schema.model_validate_json(text)
        except ValidationError as exc:
            raise DeskError(f"{desk}: output failed validation: {exc.errors()[:3]}") from exc

    def _call(self, desk: str, phase: str, model: str, usage: Usage, **params):
        a = self._anthropic
        extra = {}
        if self.cfg.fallbacks and not model.startswith("claude-haiku"):
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        try:
            with self.client.beta.messages.stream(model=model, **extra, **params) as stream:
                msg = stream.get_final_message()
        except a.AuthenticationError as exc:
            raise DeskError("ANTHROPIC_API_KEY is missing or invalid") from exc
        except a.BadRequestError as exc:
            raise DeskError(f"{desk}/{phase}: request rejected: {exc.message}") from exc
        except a.RateLimitError as exc:
            raise DeskError(f"{desk}/{phase}: rate limited, try again later") from exc
        except a.APIStatusError as exc:
            raise DeskError(f"{desk}/{phase}: API error {exc.status_code}") from exc
        except a.APIConnectionError as exc:
            raise DeskError(f"{desk}/{phase}: could not reach the API ({exc})") from exc
        usage.add(_usage(msg, model))
        if msg.stop_reason == "refusal":
            category = getattr(getattr(msg, "stop_details", None), "category", None)
            raise DeskError(f"{desk}/{phase}: request declined ({category or 'no category'})")
        return msg


def _collect_research(msg, notes: list[str], consulted: dict[str, str]) -> None:
    for block in msg.content:
        kind = getattr(block, "type", "")
        if kind == "text":
            notes.append(block.text)
            for cite in getattr(block, "citations", None) or []:
                url = getattr(cite, "url", None)
                if url:
                    consulted.setdefault(url, getattr(cite, "title", None) or url)
        elif kind == "web_search_tool_result" and isinstance(block.content, list):
            for result in block.content:
                url = getattr(result, "url", None)
                if url:
                    consulted.setdefault(url, getattr(result, "title", None) or url)
        elif kind == "web_fetch_tool_result":
            url = getattr(block.content, "url", None)
            if url:
                consulted.setdefault(url, url)


def _usage(msg, model: str) -> Usage:
    u = msg.usage
    server = getattr(u, "server_tool_use", None)
    searches = (getattr(server, "web_search_requests", 0) or 0) if server else 0
    fetches = (getattr(server, "web_fetch_requests", 0) or 0) if server else 0
    tokens_in = u.input_tokens or 0
    tokens_out = u.output_tokens or 0
    cache_read = getattr(u, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(u, "cache_creation_input_tokens", 0) or 0
    p_in, p_out, p_cache = PRICES.get(model, PRICES["claude-opus-5-5"])
    cost = (tokens_in * p_in + tokens_out * p_out + cache_read * p_cache + cache_write * p_in * 1.25) / 1e6
    return Usage(1, tokens_in, tokens_out, cache_read, cache_write, searches, fetches, cost + searches * WEB_SEARCH_USD)


class FixtureProvider:
    """Replays saved desk output: fixtures/<date>/<desk>.json (and optional <desk>.notes.md)."""

    name = "fixtures"
    can_research = True

    def __init__(self, directory: Path):
        self.directory = directory
        self.model = f"fixtures:{directory.name}"

    def research(self, desk, system, prompt, **_) -> str:
        path = self.directory / f"{desk}.notes.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def write(self, desk, system, prompt, schema, **_):
        path = self.directory / f"{desk}.json"
        if not path.exists():
            raise DeskError(f"no fixture at {path}")
        return schema.model_validate_json(path.read_text(encoding="utf-8"))


class DigestProvider:
    """No model at all: every desk uses its digest fallback (links, official text, data)."""

    name = "none"
    model = "none"
    can_research = False

    def research(self, *_, **__) -> str:
        return ""

    def write(self, desk, *_, **__):
        raise DeskError("digest mode (llm.provider is none)")


class CustomProvider:
    """PLACEHOLDER for another model or a local one.

    research() should return markdown notes that include the URLs it relied on.
    write() must return an instance of `schema`; strict_schema(schema) gives you the JSON
    schema to request, and schema.model_validate_json(text) validates the reply.
    """

    name = "custom"
    model = "custom"
    can_research = False

    def research(self, *_, **__) -> str:
        raise NotImplementedError("Implement CustomProvider.research in dailyfold/research/providers.py")

    def write(self, *_, **__):
        raise NotImplementedError("Implement CustomProvider.write in dailyfold/research/providers.py")


def make_provider(settings: Settings, name: str | None, day) -> Provider:
    name = name or settings.llm.provider
    if name == "anthropic":
        return AnthropicProvider(settings.llm)
    if name == "fixtures":
        dated = settings.fixtures_dir / day.isoformat()
        return FixtureProvider(dated if dated.exists() else settings.fixtures_dir / "sample")
    if name == "custom":
        return CustomProvider()
    return DigestProvider()
