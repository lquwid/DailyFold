"""The daily run: collect, research, organize, render, publish, notify."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from PIL import Image

from . import __version__
from .collect.feeds import collect_feeds
from .collect.media import fetch_media, shrink_animation, storm_snapshot
from .collect.search import collect_search
from .collect.weather_local import collect_local
from .collect.weather_world import collect_world
from .config import Settings
from .deliver.notify import feedback_url, notify_edition, pull_feedback
from .net import Net
from .render.build import Renderer
from .research.context import EditionInputs
from .research.editor import run_desks, write_briefs
from .research.providers import make_provider
from .store import Store
from .textutil import iso, utcnow

log = logging.getLogger(__name__)

# section: (hours of news to consider, freshness half-life in hours)
WINDOWS = {"science": (96, 36.0), "ai": (60, 20.0), "weather_world": (48, 24.0)}


def edition_date(settings: Settings, now_local: datetime) -> date:
    """After the evening cutoff, a run builds tomorrow morning's paper."""
    if now_local.hour >= settings.edition.next_day_after_hour:
        return now_local.date() + timedelta(days=1)
    return now_local.date()


def is_due(settings: Settings, now_local: datetime) -> tuple[bool, str]:
    day = edition_date(settings, now_local)
    if (settings.editions_dir / f"{day}.json").exists():
        return False, f"the {day} edition is already published"
    if day == now_local.date() and now_local.hour < settings.edition.publish_hour:
        return False, f"too early: the paper is built from {settings.edition.publish_hour}:00 local time"
    return True, f"building the {day} edition"


def run(settings: Settings, *, day: date | None = None, provider_name: str | None = None,
        collect: bool = True, raw_from: Path | None = None, notify: bool = True,
        bundle: bool = False, fragment: bool = False) -> dict:
    tz = ZoneInfo(settings.edition.timezone)
    now_local = datetime.now(tz)
    day = day or edition_date(settings, now_local)
    raw_dir = settings.raw_dir(day)
    media_dir = settings.site_dir / "e" / day.isoformat() / "media"
    store = Store(settings.db_path)
    net = Net(settings.user_agent())
    try:
        if raw_from:
            _restore_raw(raw_from, raw_dir, media_dir)
            collect = False
        inputs, media, report = _inputs(settings, store, net, day, now_local, collect)
        local, world, collected_at = inputs.local, inputs.world, inputs.now
        provider = make_provider(settings, provider_name, day)
        log.info("writing with %s (%s)", provider.name, provider.model)
        candidates = inputs.candidates
        desks = run_desks(inputs, provider, notes_dir=raw_dir / "notes")
        media.update(localize_images(net, inputs.sections, media_dir, collected_at))

        edition = {
            "meta": {
                "date": day.isoformat(), "generated_at": iso(utcnow()), "version": __version__,
                "provider": provider.name, "model": provider.model,
                "stats": {"collect": report, "store": store.stats(), "desks": desks["desks"],
                          "usage": desks["usage"], "candidates": {k: len(v) for k, v in candidates.items()}},
            },
            "data": {"weather_local": compact_local(local, collected_at), "weather_world": world},
            "media": media,
            "sections": inputs.sections,
        }
        settings.editions_dir.mkdir(parents=True, exist_ok=True)
        (settings.editions_dir / f"{day}.json").write_text(json.dumps(edition, ensure_ascii=False, indent=1), encoding="utf-8")
        _remember(settings, store, day, edition)

        index = render(settings)
        outputs = {"site": str(index)}
        renderer = Renderer(settings)
        if bundle:
            outputs["bundle"] = str(renderer.write_bundle(edition, media_dir, settings.dist_dir / f"dailyfold-{day}.html"))
        if fragment:
            outputs["fragment"] = str(renderer.write_bundle(edition, media_dir, settings.dist_dir / f"dailyfold-{day}.fragment.html", fragment=True))
        if notify:
            outputs["notify"] = notify_edition(settings, net, edition)
        store.prune(keep_days=60)
        _prune_raw(settings, keep_days=7)
        return {"date": day.isoformat(), "usage": desks["usage"], "desks": desks["desks"], "outputs": outputs}
    finally:
        store.close()
        net.close()


def _inputs(settings: Settings, store: Store, net: Net, day: date, now_local: datetime,
            collect: bool) -> tuple[EditionInputs, dict, dict]:
    """Collect (or load the day's saved collection) and assemble what the desks work from."""
    tz = ZoneInfo(settings.edition.timezone)
    raw_dir = settings.raw_dir(day)
    if collect:
        local, world, media, report = collect_day(settings, store, net, day, now_local)
    else:
        local, world, media, report = (_load(raw_dir / f"{n}.json") for n in ("weather_local", "weather_world", "media", "collect"))
        report = report or {}
        media = media or {}
    collected_at = datetime.fromisoformat(local["collected_at"]).astimezone(tz) if local else now_local
    if local:
        local["verification"] = _scorecard(settings, store, local, day)
    candidates = {
        section: store.candidates(section, now=collected_at, hours=hours, half_life=half_life,
                                  limit=settings.desk(section).candidates,
                                  interests=settings.reader.interests.get(section, []))
        for section, (hours, half_life) in WINDOWS.items()
    }
    inputs = EditionInputs(settings=settings, store=store, day=day, now=collected_at, local=local,
                           world=world, candidates=candidates)
    return inputs, media, report


def prepare(settings: Settings, *, day: date, collect: bool = True) -> Path:
    """Collect the day, then write one research brief per desk for an outside researcher.

    The briefs go to data/raw/<day>/briefs/<desk>.md. A researcher (the workflow runs Claude Code
    on the owner's subscription) answers each with notes saved as data/raw/<day>/notes/<desk>.notes.md;
    `run --no-collect` then reuses those notes and pays only for the writing."""
    tz = ZoneInfo(settings.edition.timezone)
    store = Store(settings.db_path)
    net = Net(settings.user_agent())
    try:
        inputs, _, _ = _inputs(settings, store, net, day, datetime.now(tz), collect)
        return write_briefs(inputs, settings.raw_dir(day))
    finally:
        store.close()
        net.close()


def collect_day(settings: Settings, store: Store, net: Net, day: date, now_local: datetime) -> tuple:
    """Gather everything for one edition and save it under data/raw/<day>/ and the edition's media folder."""
    log.info("collecting for %s", day)
    try:
        pulled = pull_feedback(settings, net, store)
    except Exception as exc:
        pulled = 0
        log.warning("feedback pull failed: %s", exc)
    report = {**collect_feeds(settings, store, net), "search": collect_search(settings, store, net),
              "feedback_pulled": pulled}
    local = collect_local(settings, net, day, now_local)
    world = collect_world(settings, net, now_local)
    media = fetch_media(net, local, world, settings.site_dir / "e" / day.isoformat() / "media", now_local)
    raw_dir = settings.raw_dir(day)
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in (("weather_local", local), ("weather_world", world), ("media", media), ("collect", report)):
        (raw_dir / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return local, world, media, report


def render(settings: Settings) -> Path:
    """Rebuild the whole site from saved editions (newest first)."""
    files = sorted(settings.editions_dir.glob("*.json"), reverse=True)[: settings.edition.keep_editions]
    editions = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    if not editions:
        raise SystemExit("No editions yet. Run `python -m dailyfold run` or `python -m dailyfold sample` first.")
    return Renderer(settings).write_site(editions, settings.site_dir, feedback_url(settings))


def compact_local(local: dict | None, now_local: datetime) -> dict | None:
    """Keep what the page draws: three days of hours, the week, and the discussion's sections."""
    if not local:
        return local
    out = json.loads(json.dumps(local))
    model = out.get("model") or {}
    start = (now_local - timedelta(hours=2)).strftime("%Y-%m-%dT%H:00")
    model["hourly"] = [r for r in model.get("hourly", []) if r["time"] >= start][:76]
    discussion = (out.get("nws") or {}).get("discussion")
    if discussion:
        discussion.pop("text", None)
    for national in (out.get("national") or {}).values():
        national.pop("text", None)
    return out


def localize_images(net: Net, sections: dict, media_dir: Path, now: datetime) -> dict:
    """Copy story images into the edition, resized for the screen, so pages work offline.
    Animations stay animated, as a lighter WebP. A copy already on disk is reused."""
    media = {}
    for event in (sections.get("weather_world") or {}).get("events") or []:
        lat, lon = event.get("lat"), event.get("lon")
        if lat is None or lon is None:
            continue
        key = "sat-" + hashlib.sha1(f"{lat:.1f},{lon:.1f},{now:%Y%m%d%H}".encode()).hexdigest()[:10]
        saved = media_dir / f"{key}.jpg"
        try:  # a rebuild within the hour reuses the picture it already took
            shot = ({"file": saved.name, "width": 900, "height": 675, "credit": "NASA GIBS", "taken": ""}
                    if saved.exists() else storm_snapshot(net, lat, lon, now, saved))
        except Exception as exc:
            log.info("satellite picture skipped (%s, %s): %s", lat, lon, exc)
            continue
        if shot:
            media[key] = {**shot, "caption": f"{event.get('headline') or 'The storm'}, seen from space"
                          + (f" at {shot['taken']}" if shot.get("taken") else ""), "fetched_at": iso(now)}
            event["image_key"] = key
    science = sections.get("science") or {}
    for story in [science.get("lead")] + list(science.get("stories") or []):
        url = (story or {}).get("image_url")
        if not url:
            continue
        key = "img-" + hashlib.sha1(url.encode()).hexdigest()[:10]
        try:
            file, (width, height) = _story_image(net, url, media_dir, key)
            credit = next((s["name"] for s in story.get("sources") or [] if s.get("name")),
                          urlsplit(url).netloc.removeprefix("www."))
            media[key] = {"file": file, "source_url": url, "credit": credit,
                          "width": width, "height": height, "fetched_at": iso(now)}
            story["image_key"] = key
        except Exception as exc:
            log.info("story image skipped (%s): %s", url, exc)
    return media


def _story_image(net: Net, url: str, media_dir: Path, key: str) -> tuple[str, tuple[int, int]]:
    for saved in (media_dir / f"{key}.webp", media_dir / f"{key}.jpg"):
        if saved.exists():
            with Image.open(saved) as image:
                return saved.name, image.size
    image = Image.open(io.BytesIO(net.content(url)))
    media_dir.mkdir(parents=True, exist_ok=True)
    if getattr(image, "n_frames", 1) > 1:
        return f"{key}.webp", shrink_animation(image, media_dir / f"{key}.webp")
    image = image.convert("RGB")
    image.thumbnail((1400, 1400))
    image.save(media_dir / f"{key}.jpg", "JPEG", quality=80, optimize=True, progressive=True)
    return f"{key}.jpg", image.size


def _scorecard(settings: Settings, store: Store, local: dict, day: date) -> dict | None:
    """Remember today's forecast high; grade yesterday's against the model analysis."""
    place = settings.reader.location.name
    highs = local.get("highlights") or {}
    if highs.get("high") is not None:
        store.record_forecast(day, place, "forecast", highs.get("high"), highs.get("low"), highs.get("precip_24h"))
    yesterday = day - timedelta(days=1)
    observed = next((d for d in (local.get("model") or {}).get("daily", []) if d["time"] == yesterday.isoformat()), None)
    if not observed or observed.get("temperature_2m_max") is None:
        return None
    store.record_forecast(yesterday, place, "observed", round(observed["temperature_2m_max"]),
                          round(observed["temperature_2m_min"]), observed.get("precipitation_sum"))
    said = store.forecast(yesterday, place, "forecast")
    if not said:
        return None
    return {"forecast_high": said["high"], "observed_high": round(observed["temperature_2m_max"])}


def _remember(settings: Settings, store: Store, day: date, edition: dict) -> None:
    """Write what ran into the backlog so tomorrow's desks build on it instead of repeating it."""
    sections = edition["sections"]
    urls: list[str] = []

    def cite(sources) -> list[str]:
        found = [s["url"] for s in sources or [] if s.get("url")]
        urls.extend(found)
        return found

    if sections.get("weather_local"):
        w = sections["weather_local"]
        store.record_coverage(day, "weather_local", [(w["headline"], w["summary"], cite(w.get("sources")))])
    if sections.get("weather_world"):
        store.record_coverage(day, "weather_world", [(e["headline"], e["summary"], cite(e.get("sources")))
                                                     for e in sections["weather_world"].get("events", [])])
    if sections.get("science"):
        sci = sections["science"]
        stories = [sci["lead"]] + sci.get("stories", [])
        store.record_coverage(day, "science", [(s["headline"], s["summary"], cite(s.get("sources"))) for s in stories])
    if sections.get("ai"):
        ai = sections["ai"]
        entries = [(n["headline"], n["summary"], cite(n.get("sources"))) for n in ai.get("news", [])]
        if ai.get("build"):
            entries.append((f"Build: {ai['build']['title']}", ai["build"]["tagline"], []))
            store.record_build(day, ai["build"])
        store.record_coverage(day, "ai", entries)
    if sections.get("lesson"):
        store.record_lesson(day, sections["lesson"])
    store.mark_used(urls, day)
    number = (day - settings.edition.first_issue).days + 1
    meta = edition["meta"]
    store.record_edition(day, number, "published", meta["provider"], meta["model"], meta["stats"]["usage"])


def _prune_raw(settings: Settings, keep_days: int) -> None:
    """Raw snapshots and research notes are only useful for re-running a recent day."""
    root = settings.data_dir / "raw"
    if not root.is_dir():
        return
    cutoff = (date.today() - timedelta(days=keep_days)).isoformat()
    for folder in root.iterdir():
        if folder.is_dir() and folder.name < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _restore_raw(source: Path, raw_dir: Path, media_dir: Path) -> None:
    """Load a saved day (e.g. the bundled sample) as if it had just been collected."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name in ("weather_local", "weather_world", "media", "collect"):
        if (source / f"{name}.json").exists():
            shutil.copy2(source / f"{name}.json", raw_dir / f"{name}.json")
    if (source / "media").is_dir():
        media_dir.mkdir(parents=True, exist_ok=True)
        for f in (source / "media").iterdir():
            shutil.copy2(f, media_dir / f.name)
