"""Digest fallbacks: when a desk can't reach a model, the paper still ships.

Each fallback builds its section from collected material only: official forecast text,
feed summaries and links. The renderer marks these sections as "digest".
"""
from __future__ import annotations

from ..models import (AIDesk, AINews, Brief, DayPart, FrontPage, Hazard, LocalWeather, Science,
                      Source, Story, WorldEvent, WorldWeather)
from ..store import SAME_STORY, _story_words
from ..textutil import truncate, weighted_overlap
from .context import EditionInputs

NWS_LEVEL = {"Extreme": "warning", "Severe": "warning", "Moderate": "watch", "Minor": "advisory"}


def distinct(items: list[dict], limit: int, pool: list[set[str]] | None = None) -> list[dict]:
    """The first `limit` items that each tell a different story. The store already groups most
    retellings; this catches the rest, so a digest never runs the same news twice. `pool` is a
    few days of the section's items, so rare words can be told from common ones."""
    words = [_story_words(f"{i['title']} {i.get('summary') or ''}") for i in items]
    pool = (pool or []) + words
    picked: list[int] = []
    for n, mine in enumerate(words):
        if all(weighted_overlap(mine, words[k], pool) < SAME_STORY for k in picked):
            picked.append(n)
        if len(picked) == limit:
            break
    return [items[n] for n in picked]


def _pool(inp: EditionInputs, section: str) -> list[set[str]]:
    try:
        return inp.store.word_sets(section)
    except Exception:  # no store (tests, odd setups): judge from the candidates alone
        return []


def _story(item: dict) -> Story:
    return Story(
        kicker=item["source"], headline=truncate(item["title"], 110), deck="",
        summary=truncate(item.get("summary") or "", 420), why_it_matters="", details="",
        sources=[Source(name=item["source"], url=item["url"])], image_url=item.get("image_url"),
        is_update=False,
    )


def weather_local(inp: EditionInputs) -> LocalWeather | None:
    nws = (inp.local or {}).get("nws") or {}
    periods = nws.get("periods") or []
    if not periods:
        return None
    discussion = (nws.get("discussion") or {}).get("sections") or []
    key = next((s for s in discussion if s["name"].lower() in ("key messages", "synopsis")), None)
    first = periods[0]
    return LocalWeather(
        headline=f"{first['name']}: {first['short']}",
        deck=truncate(first["detail"] or "", 200),
        summary=" ".join(p["detail"] for p in periods[:2] if p.get("detail")),
        dayparts=[DayPart(label=p["name"], headline=p["short"], detail=p["detail"] or "") for p in periods[:3]],
        hazards=[Hazard(level=NWS_LEVEL.get(a.get("severity"), "info"), title=a["event"] or "Alert",
                        when=a.get("ends") or "", detail=truncate(a.get("headline") or "", 300))
                 for a in nws.get("alerts", [])],
        forecaster_notes=truncate(key["text"], 1500) if key else "",
        confidence="moderate", confidence_reason="Digest edition: no model review today.",
        plan=[], fronts=[], map_outlook="", weekend="", feature=None,
        glossary=[], sources=[Source(name=f"NWS {inp.settings.reader.location.office_name}".strip(), url=(nws.get("discussion") or {}).get("url") or f"https://www.weather.gov/{inp.settings.reader.location.nws_office.lower()}/")],
    )


def weather_world(inp: EditionInputs) -> WorldWeather | None:
    world = inp.world or {}
    events = []
    for storm in (world.get("storms") or [])[:3]:
        events.append(WorldEvent(
            kind="tropical", severity="high" if storm["wind_mph"] >= 74 else "moderate",
            region=storm["basin"], lat=storm.get("lat"), lon=storm.get("lon"),
            headline=f"{storm['type']} {storm['name']}", summary=(storm.get("advisory") or {}).get("outlook") or "",
            impact=truncate((storm.get("advisory") or {}).get("hazards") or "", 240),
            sources=[Source(name="National Hurricane Center", url=storm.get("advisory_url") or "https://www.nhc.noaa.gov")]))
    for low in [o for o in world.get("ocean_storms") or [] if not o.get("hours")][:2]:
        where = f"{abs(low['lat'])}°{'N' if low['lat'] >= 0 else 'S'} {abs(low['lon'])}°{'W' if low['lon'] < 0 else 'E'}"
        moving = f", moving {low['heading']} at {low['speed_mph']} mph" if low.get("heading") else ""
        events.append(WorldEvent(
            kind="storm", severity="high" if low["warning"] == "Hurricane-force" else "moderate",
            region=low["basin"], lat=low["lat"], lon=low["lon"],
            headline=f"{low['warning']} low, {low['basin']}",
            summary=f"A {low['pressure_mb']} mb low {'over land ' if low.get('inland') else ''}near {where}{moving}, "
                    f"with winds to {low.get('peak_wind_mph') or '?'} mph over the open water.",
            impact=f"{low['distance_mi']:,} miles {low['direction_from_reader']} of {inp.settings.reader.location.name}.",
            sources=[Source(name="NOAA Ocean Prediction Center", url=low.get("source_url") or "https://ocean.weather.gov")]))
    for hazard in (world.get("hazards") or [])[:4]:
        if hazard["alert"] in ("red", "orange"):
            events.append(WorldEvent(
                kind="tropical" if hazard["code"] == "TC" else "flood" if hazard["code"] == "FL" else "other",
                severity="extreme" if hazard["alert"] == "red" else "high", region=hazard.get("country") or "",
                lat=hazard.get("lat"), lon=hazard.get("lon"), headline=hazard.get("title") or hazard["name"],
                summary=hazard.get("severity") or "", impact="",
                sources=[Source(name="GDACS", url=hazard.get("url") or "https://www.gdacs.org")]))
    if not events and not inp.candidates.get("weather_world"):
        return None
    return WorldWeather(headline="Around the world", deck="", summary="", events=events, tropics="",
                        climate_pulse="", sources=[])


def science(inp: EditionInputs) -> Science | None:
    items = inp.candidates.get("science") or []
    if not items:
        return None
    items = distinct(items, 7, _pool(inp, "science"))
    return Science(headline="Today in science", lead=_story(items[0]),
                   stories=[_story(i) for i in items[1:7]], numbers=[])


def ai(inp: EditionInputs) -> AIDesk | None:
    items = inp.candidates.get("ai") or []
    if not items:
        return None
    news = [AINews(kicker=i["source"], headline=truncate(i["title"], 110), summary=truncate(i.get("summary") or "", 360),
                   for_you="", try_it="", sources=[Source(name=i["source"], url=i["url"])]) for i in distinct(items, 6, _pool(inp, "ai"))]
    return AIDesk(headline="What changed in AI", deck="", news=news, build=None, quick_wins=[], watchlist=[])


def front(inp: EditionInputs) -> FrontPage:
    sections = inp.sections
    order = ["weather_local", "science", "ai", "weather_world", "lesson"]
    lead = next((k for k in order if sections.get(k)), "weather_local")
    lead_sec = sections.get(lead) or {}
    headline = lead_sec.get("headline") or (lead_sec.get("lead") or {}).get("headline") or "Good morning"
    briefs = []
    for key in order:
        sec = sections.get(key)
        if not sec:
            continue
        text = sec.get("deck") or sec.get("headline") or sec.get("title") or ""
        if key == "science" and sec.get("lead"):
            text = sec["lead"]["headline"]
        if text:
            briefs.append(Brief(section=key, text=truncate(text, 140)))
    return FrontPage(lead_section=lead, lead_headline=headline, lead_deck=lead_sec.get("deck") or "",
                     lead_body=lead_sec.get("summary") or "", briefs=briefs, editor_note="")


FALLBACKS = {
    "weather_local": weather_local,
    "weather_world": weather_world,
    "science": science,
    "ai": ai,
    "front": front,
}
