"""Optional search-API collection (placeholders). Results join the backlog like feed items.

The Anthropic research step already searches the web on its own, so this is mostly for
running with another model, or for widening the net before ranking. Request shapes follow
each vendor's public docs at the time of writing; confirm them against the current docs.
"""
from __future__ import annotations

import logging

from ..config import Settings
from ..net import Net
from ..store import Store
from ..textutil import iso, strip_html, truncate, utcnow

log = logging.getLogger(__name__)

KEY_ENV = {"tavily": "TAVILY_API_KEY", "brave": "BRAVE_API_KEY"}


def collect_search(settings: Settings, store: Store, net: Net) -> dict:
    provider = settings.search.provider
    if provider == "none":
        return {"skipped": "search.provider is none"}
    key = settings.secret(KEY_ENV[provider])
    if not key:
        return {"skipped": f"{KEY_ENV[provider]} is not set"}
    search = _tavily if provider == "tavily" else _brave
    report = {"added": 0, "errors": {}}
    for section, queries in settings.search.queries.items():
        for query in queries:
            try:
                items = [dict(r, section=section, source=f"{provider}: {query}") for r in search(net, key, query)]
                report["added"] += store.add_items(items)
            except Exception as exc:
                report["errors"][query] = f"{type(exc).__name__}: {exc}"
                log.warning("search %r failed: %s", query, exc)
    return report


def _tavily(net: Net, key: str, query: str) -> list[dict]:
    # PLACEHOLDER: https://docs.tavily.com - POST /search with a bearer key.
    response = net.post_json(
        "https://api.tavily.com/search",
        {"query": query, "topic": "news", "time_range": "day", "max_results": 6},
        headers={"Authorization": f"Bearer {key}"},
    )
    now = iso(utcnow())
    return [
        {"url": r["url"], "title": truncate(r.get("title") or r["url"], 300),
         "summary": truncate(strip_html(r.get("content", "")), 1200),
         "published_at": r.get("published_date") or now, "weight": 0.8, "image_url": None}
        for r in response.json().get("results", [])
    ]


def _brave(net: Net, key: str, query: str) -> list[dict]:
    # PLACEHOLDER: https://api-dashboard.search.brave.com - News Search endpoint.
    data = net.json(
        "https://api.search.brave.com/res/v1/news/search",
        params={"q": query, "freshness": "pd", "count": 10},
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
    )
    now = iso(utcnow())
    return [
        {"url": r["url"], "title": truncate(r.get("title") or r["url"], 300),
         "summary": truncate(strip_html(r.get("description", "")), 1200),
         "published_at": now, "weight": 0.8, "image_url": (r.get("thumbnail") or {}).get("src")}
        for r in data.get("results", [])
    ]
