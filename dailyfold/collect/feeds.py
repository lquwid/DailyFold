"""RSS/Atom feeds and simple page watchers, written into the backlog."""
from __future__ import annotations

import calendar
import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import feedparser

from ..config import Feed, Settings
from ..net import Net
from ..store import Store
from ..textutil import clean, iso, strip_html, truncate

log = logging.getLogger(__name__)

ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5"
_ANCHOR = re.compile(r'<a\b([^>]*)href="([^"#]+)"([^>]*)>(.*?)</a>', re.S | re.I)
_HEADING = re.compile(r"<h[1-6][^>]*>(.*?)</h[1-6]>", re.S | re.I)
_PARA = re.compile(r"<p[^>]*>(.*?)</p>", re.S | re.I)
_IMG_ALT = re.compile(r'<img[^>]+alt="([^"]{12,})"', re.I)
# Feeds that hand out thumbnails, and where the full-size picture lives.
_FULL_SIZE = [(re.compile(r"(\.b-cdn\.net/csz/news/)tmb/"), r"\g<1>800a/")]  # Phys.org and Science X


def collect_feeds(settings: Settings, store: Store, net: Net) -> dict:
    feeds = [f for f in settings.feeds if f.enabled]
    known = store.known_sources()
    report = {"feeds": len(feeds), "added": 0, "by_section": defaultdict(int), "errors": {}}

    def fetch(feed: Feed):
        try:
            return fetch_feed(net, feed, first_seen=feed.name not in known), None
        except Exception as exc:  # one dead feed never stops the paper
            return [], f"{type(exc).__name__}: {str(exc)[:160]}"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch, feeds))
    for feed, (items, error) in zip(feeds, results):
        if error:
            report["errors"][feed.name] = error
            log.warning("feed %s failed: %s", feed.name, error)
            continue
        added = store.add_items(items)
        report["added"] += added
        report["by_section"][feed.section] += added
    report["by_section"] = dict(report["by_section"])
    return report


def fetch_feed(net: Net, feed: Feed, first_seen: bool = False) -> list[dict]:
    if feed.kind == "page":
        return _page_items(net, feed, first_seen)
    response = net.get(feed.url, headers={"Accept": ACCEPT})
    parsed = feedparser.parse(response.content)
    now = datetime.now(timezone.utc)
    items = []
    for entry in parsed.entries[:50]:
        link = entry.get("link")
        title = strip_html(entry.get("title", ""))
        if not link or not title:
            continue
        summary = strip_html(entry.get("summary") or entry.get("description") or "")
        if len(summary) < 80 and entry.get("content"):
            summary = strip_html(entry["content"][0].get("value", ""))
        stamp = entry.get("published_parsed") or entry.get("updated_parsed")
        published = datetime.fromtimestamp(calendar.timegm(stamp), timezone.utc) if stamp else now
        if published > now + timedelta(hours=2):
            published = now
        items.append({
            "url": link,
            "title": truncate(title, 300),
            "summary": truncate(summary, 1200),
            "published_at": iso(published),
            "source": feed.name,
            "section": feed.section,
            "weight": feed.weight,
            "image_url": _entry_image(entry),
        })
    return items


def _entry_image(entry) -> str | None:
    url = _first_image(entry)
    for pattern, full_size in _FULL_SIZE:
        url = pattern.sub(full_size, url) if url else url
    return url


def _first_image(entry) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for media in entry.get(key) or []:
            url = media.get("url")
            if url and media.get("medium", "image") == "image":
                return url
    for link in entry.get("links", []):
        if link.get("rel") == "enclosure" and str(link.get("type", "")).startswith("image/"):
            return link.get("href")
    match = re.search(r'<img[^>]+src="([^"]+)"', entry.get("summary", "") or "")
    return match.group(1) if match else None


def _page_items(net: Net, feed: Feed, first_seen: bool) -> list[dict]:
    """For sites without a feed: collect article links whose path matches link_pattern."""
    html = net.text(feed.url)
    pattern = re.compile(feed.link_pattern or ".")
    now = datetime.now(timezone.utc)
    # The first time a page is watched, everything on it is already old news.
    published = now - timedelta(days=30) if first_seen else now
    found: dict[str, dict] = {}
    for _pre, href, _post, inner in _ANCHOR.findall(html):
        if not pattern.search(href) or href in feed.exclude:
            continue
        url = urljoin(feed.url, href)
        heading = _HEADING.search(inner)
        para = _PARA.search(inner)
        alt = _IMG_ALT.search(inner)
        title = strip_html(heading.group(1)) if heading else strip_html(inner) or (alt.group(1) if alt else "")
        summary = strip_html(para.group(1)) if para else ""
        if not heading and not para and len(title) > 120:
            title, summary = _split_title(title)
        entry = found.setdefault(url, {"title": "", "summary": ""})
        if len(title) > len(entry["title"]) and len(title) < 200:
            entry["title"] = title
        if len(summary) > len(entry["summary"]):
            entry["summary"] = summary
    items = []
    for url, entry in found.items():
        if len(entry["title"]) < 12:
            continue
        items.append({
            "url": url,
            "title": truncate(clean(entry["title"]), 300),
            "summary": truncate(clean(entry["summary"]), 900),
            "published_at": iso(published),
            "source": feed.name,
            "section": feed.section,
            "weight": feed.weight,
            "image_url": None,
        })
    return items[:40]


def _split_title(text: str) -> tuple[str, str]:
    """Card links often run the title straight into the teaser; split at the first sentence."""
    match = re.match(r"(.{12,110}?)\s+([A-Z][a-z]+\s.*)", text)
    if match:
        return match.group(1), match.group(2)
    return truncate(text, 110), text
