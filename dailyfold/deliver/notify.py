"""Phone delivery through ntfy (https://ntfy.sh): a notification whose tap opens the installed app.

ntfy also carries reactions the other way: the page posts "more like this", "less" and
"lesson complete" to a second topic, and the next run pulls them into the backlog.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone

from ..config import Settings
from ..net import Net
from ..store import Store
from ..textutil import iso

log = logging.getLogger(__name__)


def send_notification(settings: Settings, net: Net, edition: dict, url: str) -> str:
    cfg = settings.notify
    if cfg.provider == "none":
        return "notifications are off"
    topic = settings.secret(cfg.topic_env)
    if not topic:
        return f"{cfg.topic_env} is not set; no notification sent"
    sections = edition.get("sections") or {}
    front = sections.get("front") or {}
    highs = ((edition.get("data") or {}).get("weather_local") or {}).get("highlights") or {}
    day = date.fromisoformat(edition["meta"]["date"])
    lines = [front.get("lead_headline") or "Your paper is ready."]
    if highs.get("high") is not None:
        lines.append(f"High {highs['high']}°, low {highs.get('low')}°")
    if sections.get("lesson"):
        lines.append(f"Lesson: {sections['lesson']['title']}")
    build = (sections.get("ai") or {}).get("build")
    if build:
        lines.append(f"Build: {build['title']}")
    hazards = (sections.get("weather_local") or {}).get("hazards") or []
    urgent = any(h.get("level") in ("warning", "watch") for h in hazards)
    payload = {
        "topic": topic,
        "title": f"{settings.edition.title} · {day:%a, %b} {day.day}",
        "message": "\n".join(lines),
        "tags": ["warning" if urgent else "newspaper"],
        "priority": 4 if urgent else 3,
    }
    if url:
        payload["click"] = url
        payload["actions"] = [
            {"action": "view", "label": "Radar", "url": f"{url}#radar"},
            {"action": "view", "label": "Lesson", "url": f"{url}#lesson"},
        ]
    token = settings.secret(cfg.token_env)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    net.post_json(cfg.server.rstrip("/") + "/", payload, headers=headers)
    return "notification sent"


def notify_edition(settings: Settings, net: Net, edition: dict) -> str:
    """The morning ping for a saved edition, linking to its page on the site."""
    base = settings.edition.base_url.rstrip("/")
    day = edition["meta"]["date"]
    try:
        return send_notification(settings, net, edition, f"{base}/e/{day}/" if base else "")
    except Exception as exc:
        return f"notification failed: {exc}"


def send_test(settings: Settings, net: Net) -> str:
    """A one-off ping, to check the phone is subscribed to the right topic."""
    cfg = settings.notify
    topic = settings.secret(cfg.topic_env)
    if cfg.provider == "none" or not topic:
        return f"{cfg.topic_env} is not set (or notify.provider is none); nothing sent"
    token = settings.secret(cfg.token_env)
    payload = {"topic": topic, "title": f"{settings.edition.title} · test",
               "message": "If you can read this, the morning ping will reach you.", "tags": ["newspaper"]}
    if settings.edition.base_url:
        payload["click"] = settings.edition.base_url
    net.post_json(cfg.server.rstrip("/") + "/", payload,
                  headers={"Authorization": f"Bearer {token}"} if token else {})
    return f"test notification sent to {cfg.server.rstrip('/')}/{topic[:3]}... (subscribe to the full topic name in the ntfy app)"


def feedback_url(settings: Settings) -> str:
    topic = settings.secret(settings.notify.feedback_topic_env)
    return f"{settings.notify.server.rstrip('/')}/{topic}" if topic else ""


def pull_feedback(settings: Settings, net: Net, store: Store) -> int:
    url = feedback_url(settings)
    if not url:
        return 0
    response = net.get(f"{url}/json", params={"poll": "1", "since": "72h"})
    rows = []
    for line in response.text.splitlines():
        try:
            message = json.loads(line)
            if message.get("event") != "message":
                continue
            body = json.loads(message.get("message") or "{}")
        except json.JSONDecodeError:
            continue
        rows.append({
            "id": message["id"],
            "received_at": iso(datetime.fromtimestamp(message["time"], timezone.utc)),
            "edition": body.get("edition"), "ref": body.get("ref"),
            # A typed or spoken note reaches the desks as "note: ..." beside the votes.
            "value": f"note: {str(body['text'])[:400]}" if body.get("text") else body.get("value"),
        })
    return store.add_feedback(rows)
