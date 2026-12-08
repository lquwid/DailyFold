"""World weather: active tropical cyclones (NHC), disaster alerts (GDACS), natural events
(NASA EONET), conditions in world cities, and two climate vital signs (ERA5, NSIDC)."""
from __future__ import annotations

import html
import json
import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta

import httpx

from ..config import City, Location, Settings
from ..net import Net
from ..textutil import iso, truncate
from ..wx import bearing, compass, haversine_mi, saffir_simpson

log = logging.getLogger(__name__)

NHC = "https://www.nhc.noaa.gov"
GDACS = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP"
EONET = "https://eonet.gsfc.nasa.gov/api/v3/events"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
ERA5_WORLD = "https://climatereanalyzer.org/clim/t2_daily/json/era5_world_t2_day.json"
SEA_ICE = "https://noaadata.apps.nsidc.org/NOAA/G02135/{hemi}/daily/data/{h}_seaice_extent_daily_v4.0.csv"
MEDIA = {
    "earth": "https://cdn.star.nesdis.noaa.gov/GOES19/ABI/FD/GEOCOLOR/678x678.jpg",
    "outlook_atlantic": f"{NHC}/xgtwo/two_atl_7d0.png",
    "outlook_east_pacific": f"{NHC}/xgtwo/two_pac_7d0.png",
}
STORM_TYPES = {
    "TD": "Tropical Depression", "TS": "Tropical Storm", "HU": "Hurricane", "MH": "Major Hurricane",
    "STD": "Subtropical Depression", "STS": "Subtropical Storm", "PTC": "Potential Tropical Cyclone",
    "PC": "Post-Tropical Cyclone", "TY": "Typhoon",
}
GDACS_TYPES = {"TC": "Tropical cyclone", "FL": "Flood", "DR": "Drought", "WF": "Wildfire"}
EONET_SKIP = {"Earthquakes", "Volcanoes", "Manmade"}


def collect_world(settings: Settings, net: Net, now: datetime) -> dict:
    loc = settings.reader.location
    data: dict = {"collected_at": iso(now), "errors": {}, "media_urls": dict(MEDIA)}
    steps = {
        "storms": lambda: _storms(net, loc),
        "hazards": lambda: _gdacs(net),
        "events": lambda: _eonet(net),
        "cities": lambda: _cities(net, settings.reader.world_cities),
        "global_temp": lambda: _global_temp(net, now.date()),
        "sea_ice": lambda: _sea_ice(net),
    }
    for key, step in steps.items():
        try:
            data[key] = step()
        except Exception as exc:
            data[key] = None
            data["errors"][key] = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("world weather step %s failed: %s", key, exc)
    return data


# ---- tropical cyclones -----------------------------------------------------------------

def _storms(net: Net, loc: Location) -> list[dict]:
    raw = json.loads(net.content(f"{NHC}/CurrentStorms.json").decode("utf-8-sig"))
    storms = []
    for s in raw.get("activeStorms", []):
        kt = int(s.get("intensity") or 0)
        lat, lon = s.get("latitudeNumeric"), s.get("longitudeNumeric")
        cls = s.get("classification") or ""
        basin = {"al": "Atlantic", "ep": "East Pacific", "cp": "Central Pacific"}.get(s["id"][:2], "Pacific")
        storm = {
            "id": s["id"], "name": s.get("name"), "basin": basin, "classification": cls,
            "type": STORM_TYPES.get(cls, cls), "wind_kt": kt, "wind_mph": round(kt * 1.15078 / 5) * 5,
            "category": saffir_simpson(kt) if cls in ("HU", "MH") else None,
            "pressure_mb": int(s["pressure"]) if s.get("pressure") else None,
            "lat": lat, "lon": lon, "heading": compass(s.get("movementDir")), "speed_mph": s.get("movementSpeed"),
            "updated": s.get("lastUpdate"),
            "advisory_number": (s.get("publicAdvisory") or {}).get("advNum"),
            "advisory_url": (s.get("publicAdvisory") or {}).get("url"),
            "discussion_url": (s.get("forecastDiscussion") or {}).get("url"),
            "graphics_url": (s.get("forecastGraphics") or {}).get("url"),
        }
        if lat is not None and lon is not None:
            storm["distance_mi"] = round(haversine_mi(loc.lat, loc.lon, lat, lon))
            storm["direction_from_reader"] = compass(bearing(loc.lat, loc.lon, lat, lon))
        for key, fetch in (("advisory", _advisory), ("cone_image", _cone_image)):
            url = storm["advisory_url"] if key == "advisory" else storm["graphics_url"]
            try:
                storm[key] = fetch(net, url) if url else None
            except Exception as exc:
                storm[key] = None
                log.info("storm %s %s unavailable: %s", storm["name"], key, exc)
        storms.append(storm)
    storms.sort(key=lambda s: s.get("distance_mi") or 1e9)
    return storms


_HEADER = re.compile(r"\n([A-Z][A-Z ,/&]+)\n-{4,}\n")


def _advisory(net: Net, url: str) -> dict:
    """Pull the summary block and land hazards out of an NHC public advisory."""
    page = net.text(url)
    pre = re.search(r"<pre[^>]*>(.*?)</pre>", page, re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", pre.group(1) if pre else page)).replace("\r", "")

    def field(label: str) -> str | None:
        m = re.search(rf"^{label}\.\.\.(.+)$", text, re.M)
        return m.group(1).strip() if m else None

    parts = _HEADER.split(text)
    sections = {parts[i].strip().title(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    head = parts[0]
    headlines = [re.sub(r"\s+", " ", h).strip(". ").capitalize()
                 for h in re.findall(r"\.\.\.(.+?)\.\.\.", head.split("SUMMARY OF")[0], re.S)]
    issued = re.search(r"^\d{3,4} [AP]M [A-Z]{3} .+\d{4}$", text, re.M)
    return {
        "issued": issued.group(0) if issued else None,
        "headlines": headlines,
        "location": field("LOCATION"),
        "reference": [m.strip() for m in re.findall(r"^ABOUT (.+)$", text, re.M)],
        "winds": field("MAXIMUM SUSTAINED WINDS"),
        "movement": field("PRESENT MOVEMENT"),
        "pressure": field("MINIMUM CENTRAL PRESSURE"),
        "watches": truncate(re.sub(r"\s+", " ", sections.get("Watches And Warnings", "")), 900),
        "hazards": truncate(sections.get("Hazards Affecting Land", ""), 2500),
        "outlook": truncate(re.sub(r"\s+", " ", sections.get("Discussion And Outlook", "")), 1600),
    }


def _cone_image(net: Net, graphics_url: str) -> str | None:
    """The graphics page links a 60-px thumbnail; the full cone shares its folder and stamp."""
    page = net.text(graphics_url)
    thumb = re.search(r'src="(/storm_graphics/[^"]+?)_5day_cone_sm\+png/(\d+)_5day_cone_sm\.png"', page)
    return f"{NHC}{thumb.group(1)}_5day_cone+png/{thumb.group(2)}.png" if thumb else None


# ---- hazards and events ----------------------------------------------------------------

def _gdacs(net: Net) -> list[dict]:
    data = net.json(GDACS, timeout=httpx.Timeout(20, read=150), retries=1)  # GDACS can take 90 s to answer
    events = []
    for feature in data.get("features", []):
        p = feature.get("properties") or {}
        code = p.get("eventtype")
        if code not in GDACS_TYPES or str(p.get("iscurrent")).lower() != "true":
            continue
        coords = (feature.get("geometry") or {}).get("coordinates") or [None, None]
        events.append({
            "type": GDACS_TYPES[code], "code": code, "name": p.get("eventname") or p.get("name"),
            "title": p.get("name"), "alert": (p.get("alertlevel") or "").lower(), "country": p.get("country"),
            "from": p.get("fromdate"), "to": p.get("todate"),
            "severity": (p.get("severitydata") or {}).get("severitytext"),
            "lon": coords[0], "lat": coords[1], "url": (p.get("url") or {}).get("report"),
        })
    events.sort(key=lambda e: e.get("to") or "", reverse=True)
    rank = {"red": 0, "orange": 1, "green": 2}
    events.sort(key=lambda e: rank.get(e["alert"], 3))
    return events[:30]


def _eonet(net: Net) -> dict:
    data = net.json(EONET, params={"status": "open", "days": 10, "limit": 80}, headers={"Accept": "application/json"})
    events = []
    for e in data.get("events", []):
        category = (e.get("categories") or [{}])[0].get("title", "Other")
        if category in EONET_SKIP:
            continue
        geometry = (e.get("geometry") or [])[-1:]
        point = geometry[0] if geometry and geometry[0].get("type") == "Point" else None
        events.append({
            "title": e.get("title"), "category": category,
            "date": point.get("date") if point else None,
            "lon": point["coordinates"][0] if point else None, "lat": point["coordinates"][1] if point else None,
            "magnitude": f"{point.get('magnitudeValue')} {point.get('magnitudeUnit')}" if point and point.get("magnitudeValue") else None,
            "source": (e.get("sources") or [{}])[0].get("url"),
        })
    return {"events": events[:40], "counts": dict(Counter(e["category"] for e in events))}


def _cities(net: Net, cities: list[City]) -> list[dict]:
    if not cities:
        return []
    data = net.json(OPEN_METEO, params={
        "latitude": ",".join(f"{c.lat}" for c in cities), "longitude": ",".join(f"{c.lon}" for c in cities),
        "current": "temperature_2m,weather_code,is_day", "timezone": "auto", "forecast_days": 1,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "temperature_unit": "fahrenheit",
    })
    rows = data if isinstance(data, list) else [data]
    out = []
    for city, row in zip(cities, rows):
        current, daily = row.get("current") or {}, row.get("daily") or {}
        first = lambda key: (daily.get(key) or [None])[0]  # noqa: E731
        out.append({
            "name": city.name, "lat": city.lat, "lon": city.lon,
            "temp_f": round(current["temperature_2m"]) if current.get("temperature_2m") is not None else None,
            "code": current.get("weather_code"), "is_day": current.get("is_day"),
            "high_f": round(first("temperature_2m_max")) if first("temperature_2m_max") is not None else None,
            "low_f": round(first("temperature_2m_min")) if first("temperature_2m_min") is not None else None,
            "pop": first("precipitation_probability_max"), "local_time": current.get("time"),
            "tz": row.get("timezone_abbreviation"),
        })
    return out


# ---- climate vital signs ---------------------------------------------------------------

def _global_temp(net: Net, today: date) -> dict | None:
    """Global mean surface air temperature (ERA5) against the 1991-2020 average for the date."""
    series = {s["name"]: s["data"] for s in net.json(ERA5_WORLD)}
    current, mean = series.get(str(today.year)), series.get("1991-2020")
    if not current or not mean:
        return None
    last = max(i for i, v in enumerate(current) if v is not None)
    years = {name: data[last] for name, data in series.items()
             if name.isdigit() and len(data) > last and data[last] is not None}
    rank = 1 + sum(1 for v in years.values() if v > current[last])
    recent = [round(current[i] - mean[i], 2) for i in range(max(0, last - 119), last + 1)
              if current[i] is not None and mean[i] is not None]
    return {
        "date": (date(today.year, 1, 1) + timedelta(days=last)).isoformat(),
        "value_c": round(current[last], 2), "anomaly_c": round(current[last] - mean[last], 2),
        "baseline": "1991–2020", "rank": rank, "years": len(years), "recent_anomalies": recent,
        "source": "ERA5 via Climate Reanalyzer (University of Maine)",
        "url": "https://climatereanalyzer.org/clim/t2_daily/",
    }


def _sea_ice(net: Net) -> dict:
    out = {}
    for hemi, h in (("north", "N"), ("south", "S")):
        rows = []
        for line in net.text(SEA_ICE.format(hemi=hemi, h=h)).splitlines()[2:]:
            parts = line.split(",")[:4]
            try:
                rows.append((int(parts[0]), int(parts[1]), int(parts[2]), float(parts[3])))
            except (ValueError, IndexError):
                continue
        if not rows:
            continue
        y, m, d, extent = rows[-1]
        same_day = {yy: e for yy, mm, dd, e in rows if mm == m and dd == d}
        baseline = [e for yy, e in same_day.items() if 1991 <= yy <= 2020]
        mean = sum(baseline) / len(baseline) if baseline else None
        out[hemi] = {
            "date": f"{y:04d}-{m:02d}-{d:02d}", "extent_mkm2": round(extent, 2),
            "anomaly_mkm2": round(extent - mean, 2) if mean else None,
            "rank_lowest": 1 + sum(1 for yy, e in same_day.items() if e < extent and yy != y),
            "years": len(same_day), "baseline": "1991–2020",
            "source": "NSIDC Sea Ice Index v4", "url": "https://nsidc.org/sea-ice-today",
        }
    return out
