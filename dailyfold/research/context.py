"""Context packs: what each desk is shown before it researches and writes."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from ..config import Settings
from ..store import Store
from ..wx import WMO_TEXT, compass


@dataclass
class EditionInputs:
    settings: Settings
    store: Store
    day: date
    now: datetime  # aware, reader's time zone
    local: dict | None
    world: dict | None
    candidates: dict[str, list[dict]]
    verification: dict | None = None
    sections: dict[str, dict] = field(default_factory=dict)


def _clock(stamp: str) -> str:
    """'2026-10-22T14:00' -> 'Thu 2 PM' (stamps from Open-Meteo are already local)."""
    dt = datetime.fromisoformat(stamp)
    hour = dt.strftime("%I").lstrip("0")
    return f"{dt:%a} {hour} {dt:%p}"


def _hourly(model: dict, now: datetime, hours: int, step: int) -> list[dict]:
    start = now.strftime("%Y-%m-%dT%H:00")
    rows = [r for r in model.get("hourly", []) if r["time"] >= start][:hours:step]
    return [
        {"t": _clock(r["time"]), "temp": round(r["temperature_2m"]), "feels": round(r["apparent_temperature"]),
         "pop": r.get("precipitation_probability"), "precip_in": r.get("precipitation"),
         "wind": round(r.get("wind_speed_10m") or 0), "gust": round(r.get("wind_gusts_10m") or 0),
         "dir": compass(r.get("wind_direction_10m")), "sky": WMO_TEXT.get(r.get("weather_code"), "")}
        for r in rows
    ]


def _daily(model: dict, day: date) -> list[dict]:
    return [
        {"date": d["time"], "high": round(d["temperature_2m_max"]), "low": round(d["temperature_2m_min"]),
         "pop": d.get("precipitation_probability_max"), "precip_in": d.get("precipitation_sum"),
         "gust": round(d.get("wind_gusts_10m_max") or 0), "sky": WMO_TEXT.get(d.get("weather_code"), "")}
        for d in model.get("daily", []) if d["time"] >= day.isoformat()
    ]


def reader_card(s: Settings) -> dict:
    loc = s.reader.location
    return {
        "home": f"{loc.name}, {loc.region}", "timezone": s.edition.timezone,
        "reads_on": "Samsung Galaxy Z Fold8 Ultra, unfolded 8-inch screen",
    }


def _maps(local: dict) -> list[str]:
    radar = local.get("radar") or {}
    out = []
    if radar.get("fronts_close"):
        out.append("Close-up of the Northeast: WPC surface analysis now, then OPC forecasts 24, 48 and 72 hours ahead")
    if radar.get("fronts"):
        out.append("National: WPC surface analysis now, then forecast fronts and precipitation for days 1, 2 and 3")
    return out


def weather_local(inp: EditionInputs) -> dict:
    local = inp.local or {}
    nws = local.get("nws") or {}
    model = local.get("model") or {}
    discussion = nws.get("discussion") or {}
    storms = [
        {k: v for k, v in storm.items() if k not in ("cone_image",)}
        for storm in (inp.world or {}).get("storms") or []
        if (storm.get("distance_mi") or 1e9) < 1500
    ]
    marine = {k: v for k, v in (local.get("marine") or {}).items() if k != "series"}
    return {
        "reader": reader_card(inp.settings),
        "edition_date": inp.day.isoformat(),
        "now_local": inp.now.strftime("%a %b %d, %I:%M %p %Z"),
        "official_forecast": nws.get("periods", [])[:8],
        "alerts": nws.get("alerts", []),
        "observation": nws.get("observation"),
        "forecast_discussion": {"issued": discussion.get("issued"), "url": discussion.get("url"),
                                "sections": discussion.get("sections", [])},
        # What the Weather Prediction Center says about the same maps the page prints.
        "national_discussions": local.get("national"),
        "maps_on_the_page": _maps(local),
        "hourly_model": _hourly(model, inp.now, 48, 2),
        "daily_model": _daily(model, inp.day),
        "ensemble": local.get("ensemble"),
        "derived": local.get("highlights"),
        "normals": local.get("normals"),
        "tides_ft_mllw": (local.get("tides") or {}).get("events"),
        "marine": marine,
        "air_quality": local.get("air"),
        "sun_and_moon": local.get("astro"),
        "nearby_tropical_systems": storms,
        "yesterday_check": inp.verification,
        "previous_coverage": inp.store.recent_coverage("weather_local", inp.day, 3),
        "data_gaps": local.get("errors"),
    }


def weather_world(inp: EditionInputs) -> dict:
    world = inp.world or {}
    temp = dict(world.get("global_temp") or {})
    recent = temp.pop("recent_anomalies", [])
    temp["last_7_anomalies_c"] = recent[-7:]
    return {
        "reader": reader_card(inp.settings),
        "edition_date": inp.day.isoformat(),
        "tropical_cyclones_nhc": [{k: v for k, v in s.items() if k != "cone_image"} for s in world.get("storms") or []],
        "nhc_season_open": world.get("tropical_season"),
        "ocean_storms_opc": world.get("ocean_storms"),
        "gdacs_alerts": (world.get("hazards") or [])[:20],
        "nasa_eonet": world.get("events"),
        "world_cities": world.get("cities"),
        "global_temperature": temp,
        "sea_ice": world.get("sea_ice"),
        "news_candidates": inp.candidates.get("weather_world", []),
        "previous_coverage": inp.store.recent_coverage("weather_world", inp.day, 7),
        "data_gaps": world.get("errors"),
    }


def science(inp: EditionInputs) -> dict:
    return {
        "reader": reader_card(inp.settings),
        "edition_date": inp.day.isoformat(),
        "interests": inp.settings.reader.interests.get("science", []),
        "candidates": inp.candidates.get("science", []),
        "previous_coverage": inp.store.recent_coverage("science", inp.day, 14),
    }


def ai(inp: EditionInputs) -> dict:
    tech = inp.settings.reader.tech
    return {
        "reader": reader_card(inp.settings),
        "edition_date": inp.day.isoformat(),
        "owned_tech": tech.owned, "considering": tech.considering, "notes": tech.notes,
        "interests": inp.settings.reader.interests.get("ai", []),
        "candidates": inp.candidates.get("ai", []),
        "previous_coverage": inp.store.recent_coverage("ai", inp.day, 10),
        "recent_builds": inp.store.recent_builds(inp.day, 60),
        "reader_feedback": inp.store.feedback_summary(30),
    }


def lesson(inp: EditionInputs) -> dict:
    sci = inp.sections.get("science") or {}
    stories = ([sci["lead"]] if sci.get("lead") else []) + sci.get("stories", [])
    learning = inp.settings.reader.learning
    return {
        "reader": reader_card(inp.settings),
        "edition_date": inp.day.isoformat(),
        "learner": learning.model_dump(),
        "todays_science": [
            {"kicker": s["kicker"], "headline": s["headline"], "summary": s["summary"],
             "sources": s.get("sources", [])} for s in stories
        ],
        "recent_lessons": inp.store.recent_lessons(inp.day, learning.avoid_repeat_days),
        "recall_card": inp.store.recall_card(inp.day),
    }


def front(inp: EditionInputs) -> dict:
    digest = {}
    for key, sec in inp.sections.items():
        if key == "front":
            continue
        entry = {k: sec.get(k) for k in ("headline", "deck", "summary") if sec.get(k)}
        if key == "weather_local":
            entry["hazards"] = sec.get("hazards", [])
            if sec.get("feature"):
                entry["special_feature"] = sec["feature"].get("title")
        if key == "science" and sec.get("lead"):
            entry["stories"] = [sec["lead"]["headline"]] + [s["headline"] for s in sec.get("stories", [])]
        if key == "lesson":
            entry = {"title": sec.get("title"), "hook": sec.get("hook"), "field": sec.get("field")}
        if key == "ai":
            entry["news"] = [n["headline"] for n in sec.get("news", [])]
            entry["build"] = (sec.get("build") or {}).get("title")
        digest[key] = entry
    local = inp.local or {}
    return {
        "reader": reader_card(inp.settings),
        "edition_date": inp.day.isoformat(),
        "weekday": inp.day.strftime("%A"),
        "sections": digest,
        "weather_numbers": {"derived": local.get("highlights"), "normals": local.get("normals"),
                            "sun_and_moon": local.get("astro")},
    }


BUILDERS = {
    "weather_local": weather_local,
    "weather_world": weather_world,
    "science": science,
    "ai": ai,
    "lesson": lesson,
    "front": front,
}
