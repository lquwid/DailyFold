"""Local weather: the NWS forecast, alerts, latest observation and Area Forecast Discussion;
Open-Meteo hourly, daily, ensemble, marine and air quality; NOAA tides; radar frame lists."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..config import Location, Settings
from ..net import Net
from ..textutil import iso, truncate
from ..wx import aqi_category, c_to_f, compass, kmh_to_mph, moon_phase, nws_icon

log = logging.getLogger(__name__)

NWS = "https://api.weather.gov"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
ENSEMBLE = "https://ensemble-api.open-meteo.com/v1/ensemble"
MARINE = "https://marine-api.open-meteo.com/v1/marine"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
TIDES = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
RAINVIEWER = "https://api.rainviewer.com/public/weather-maps.json"
GEOJSON = {"Accept": "application/geo+json"}

HOURLY = ("temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code,"
          "wind_speed_10m,wind_gusts_10m,wind_direction_10m,cloud_cover,is_day")
DAILY = ("weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,"
         "wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant,sunrise,sunset,daylight_duration,"
         "uv_index_max")
CURRENT = ("temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,is_day,wind_speed_10m,"
           "wind_gusts_10m,wind_direction_10m,pressure_msl,cloud_cover")


def collect_local(settings: Settings, net: Net, day: date, now: datetime) -> dict:
    loc = settings.reader.location
    tzname = settings.edition.timezone
    now_local = now.astimezone(ZoneInfo(tzname))
    data: dict = {
        "place": loc.name, "region": loc.region, "lat": loc.lat, "lon": loc.lon,
        "office": loc.nws_office, "radar_site": loc.radar_site, "station": loc.obs_station,
        "collected_at": iso(now), "errors": {},
        "names": {"station": loc.station_name, "office": loc.office_name, "tide": loc.tide_name},
    }
    steps = {
        "nws": lambda: _nws(net, loc),
        "model": lambda: _open_meteo(net, loc, tzname),
        "ensemble": lambda: _ensemble(net, loc, tzname),
        "marine": lambda: _marine(net, loc, tzname, now_local) if loc.marine_point else None,
        "air": lambda: _air(net, loc, tzname, now_local),
        "tides": lambda: _tides(net, loc, day) if loc.tide_station else None,
        "radar": lambda: _radar(net, loc),
        "national": lambda: _national_discussions(net),
    }
    for key, step in steps.items():
        try:
            data[key] = step()
        except Exception as exc:  # a missing piece degrades the page, never kills it
            data[key] = None
            data["errors"][key] = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("local weather step %s failed: %s", key, exc)
    data["normals"] = normals_for(loc.normals, day)
    data["astro"] = _astro(data.get("model"), day)
    data["highlights"] = highlights(data, now_local)
    return data


# ---- NWS -------------------------------------------------------------------------------

def _nws(net: Net, loc: Location) -> dict:
    point = net.json(f"{NWS}/points/{loc.lat:.4f},{loc.lon:.4f}", headers=GEOJSON)["properties"]
    forecast = net.json(point["forecast"], headers=GEOJSON)["properties"]
    periods = [
        {
            "name": p["name"], "start": p["startTime"], "end": p["endTime"], "is_day": p["isDaytime"],
            "temp": p["temperature"], "pop": (p.get("probabilityOfPrecipitation") or {}).get("value"),
            "wind": p.get("windSpeed"), "wind_dir": p.get("windDirection"),
            "short": p.get("shortForecast"), "detail": p.get("detailedForecast"),
            "icon": nws_icon(p.get("icon") or "", p["isDaytime"]),
        }
        for p in forecast["periods"][:14]
    ]
    alerts = []
    raw_alerts = net.json(f"{NWS}/alerts/active", params={"point": f"{loc.lat:.4f},{loc.lon:.4f}"}, headers=GEOJSON)
    for feature in raw_alerts.get("features", []):
        a = feature["properties"]
        alerts.append({
            "event": a.get("event"), "severity": a.get("severity"), "urgency": a.get("urgency"),
            "headline": a.get("headline"), "description": truncate(a.get("description") or "", 1800),
            "instruction": truncate(a.get("instruction") or "", 800), "onset": a.get("onset"),
            "ends": a.get("ends") or a.get("expires"), "sender": a.get("senderName"),
        })
    return {
        "office": point.get("gridId"), "grid": [point.get("gridX"), point.get("gridY")],
        "zone": (point.get("forecastZone") or "").rsplit("/", 1)[-1],
        "updated": forecast.get("updateTime") or forecast.get("generatedAt"),
        "periods": periods, "alerts": alerts,
        "observation": _observation(net, loc.obs_station),
        "discussion": _discussion(net, loc.nws_office),
    }


def _observation(net: Net, station: str) -> dict:
    p = net.json(f"{NWS}/stations/{station}/observations/latest", headers=GEOJSON)["properties"]

    def value(key: str):
        return (p.get(key) or {}).get("value")

    def wind(key: str):
        v, unit = value(key), (p.get(key) or {}).get("unitCode", "")
        if v is None:
            return None
        return round(v * 2.23694) if "m_s-1" in unit else kmh_to_mph(v)

    pressure = value("barometricPressure") or value("seaLevelPressure")
    humidity, visibility = value("relativeHumidity"), value("visibility")
    return {
        "time": p.get("timestamp"), "text": p.get("textDescription"),
        "temp_f": c_to_f(value("temperature")), "dewpoint_f": c_to_f(value("dewpoint")),
        "feels_f": c_to_f(value("windChill") or value("heatIndex") or value("temperature")),
        "humidity": round(humidity) if humidity is not None else None,
        "wind_mph": wind("windSpeed"), "gust_mph": wind("windGust"), "wind_dir": compass(value("windDirection")),
        "pressure_mb": round(pressure / 100, 1) if pressure else None,
        "pressure_in": round(pressure / 3386.39, 2) if pressure else None,
        "visibility_mi": round(visibility / 1609.34, 1) if visibility is not None else None,
        "icon": nws_icon(p.get("icon") or ""),
    }


def _discussion(net: Net, office: str) -> dict:
    listing = net.json(f"{NWS}/products/types/AFD/locations/{office}", headers={"Accept": "application/ld+json"})
    latest = listing["@graph"][0]
    product = net.json(latest["@id"], headers={"Accept": "application/ld+json"})
    text = product.get("productText") or ""
    return {
        "issued": product.get("issuanceTime"),
        "url": f"https://forecast.weather.gov/product.php?site={office}&issuedby={office}&product=AFD",
        "sections": parse_afd(text),
        "text": truncate(text, 20000),
    }


_AFD_SECTION = re.compile(r"^\.([A-Z][A-Z0-9 /&()\-]+?)\.\.\.(.*)$")


def parse_afd(text: str) -> list[dict]:
    """Split an Area Forecast Discussion into its dotted sections (.SYNOPSIS..., .MARINE...)."""
    sections: list[dict] = []
    current = None
    for line in text.replace("\r", "").split("\n"):
        match = _AFD_SECTION.match(line)
        if match:
            current = {"name": match.group(1).strip().title(), "lines": [match.group(2).strip()]}
            sections.append(current)
        elif line.strip() in ("&&", "$$"):
            current = None
        elif current is not None:
            current["lines"].append(line.rstrip())
    out = []
    for s in sections:
        paragraphs, buf = [], []
        for line in s["lines"]:
            if line.strip():
                buf.append(line.strip())
            elif buf:
                paragraphs.append(" ".join(buf))
                buf = []
        if buf:
            paragraphs.append(" ".join(buf))
        body = "\n\n".join(p for p in paragraphs if p)
        if body:
            out.append({"name": s["name"], "text": body})
    return out


# ---- Open-Meteo ------------------------------------------------------------------------

def _columns(block: dict) -> list[dict]:
    keys = list(block)
    return [dict(zip(keys, row)) for row in zip(*(block[k] for k in keys))]


def _open_meteo(net: Net, loc: Location, tzname: str) -> dict:
    d = net.json(OPEN_METEO, params={
        "latitude": loc.lat, "longitude": loc.lon, "timezone": tzname,
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch",
        "current": CURRENT, "hourly": HOURLY, "daily": DAILY, "past_days": 1, "forecast_days": 8,
    })
    return {"current": d.get("current", {}), "hourly": _columns(d["hourly"]), "daily": _columns(d["daily"]),
            "source": "Open-Meteo (best-match models)"}


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    k = (len(values) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return round(values[lo] + (values[hi] - values[lo]) * (k - lo), 1)


def _ensemble(net: Net, loc: Location, tzname: str, model: str = "ecmwf_ifs025") -> dict:
    d = net.json(ENSEMBLE, params={
        "latitude": loc.lat, "longitude": loc.lon, "timezone": tzname, "models": model,
        "temperature_unit": "fahrenheit", "precipitation_unit": "inch",
        "hourly": "temperature_2m,precipitation", "forecast_days": 8,
    })
    hourly = d["hourly"]
    times = hourly["time"]
    temp_keys = [k for k in hourly if k.startswith("temperature_2m")]
    rain_keys = [k for k in hourly if k.startswith("precipitation")]
    days_out = []
    for day in sorted({t[:10] for t in times}):
        idx = [i for i, t in enumerate(times) if t.startswith(day)]
        if len(idx) < 20:
            continue
        highs, lows, totals = [], [], []
        for k in temp_keys:
            vals = [hourly[k][i] for i in idx if hourly[k][i] is not None]
            if vals:
                highs.append(max(vals))
                lows.append(min(vals))
        for k in rain_keys:
            totals.append(sum(hourly[k][i] or 0 for i in idx))
        days_out.append({
            "date": day, "members": len(highs),
            "high_p10": _percentile(highs, 10), "high_p50": _percentile(highs, 50), "high_p90": _percentile(highs, 90),
            "low_p10": _percentile(lows, 10), "low_p50": _percentile(lows, 50), "low_p90": _percentile(lows, 90),
            "precip_p50": _percentile(totals, 50), "precip_p90": _percentile(totals, 90),
            "wet_chance": round(100 * sum(1 for t in totals if t >= 0.04) / len(totals)) if totals else None,
        })
    members = days_out[0]["members"] if days_out else 0
    return {"model": f"ECMWF IFS ensemble ({members} members)", "days": days_out}


def _upcoming(rows: list[dict], now_local: datetime, hours: int) -> list[dict]:
    start = now_local.strftime("%Y-%m-%dT%H:00")
    return [r for r in rows if r["time"] >= start][:hours]


def _marine(net: Net, loc: Location, tzname: str, now_local: datetime) -> dict:
    lat, lon = loc.marine_point
    d = net.json(MARINE, params={
        "latitude": lat, "longitude": lon, "timezone": tzname, "length_unit": "imperial",
        "hourly": "wave_height,wave_period,wave_direction,sea_surface_temperature", "forecast_days": 3,
    })
    rows = _upcoming(_columns(d["hourly"]), now_local, 48)
    if not rows:
        return {}
    waves = [r for r in rows[:24] if r.get("wave_height") is not None]
    peak = max(waves, key=lambda r: r["wave_height"]) if waves else None
    sst = next((r["sea_surface_temperature"] for r in rows if r.get("sea_surface_temperature") is not None), None)
    return {
        "wave_ft": rows[0].get("wave_height"), "period_s": rows[0].get("wave_period"),
        "wave_dir": compass(rows[0].get("wave_direction")),
        "peak_ft": peak["wave_height"] if peak else None, "peak_time": peak["time"] if peak else None,
        "water_f": c_to_f(sst), "point": [lat, lon],
        "series": [{"time": r["time"], "ft": r.get("wave_height")} for r in rows[::3]],
    }


def _air(net: Net, loc: Location, tzname: str, now_local: datetime) -> dict:
    d = net.json(AIR, params={
        "latitude": loc.lat, "longitude": loc.lon, "timezone": tzname,
        "current": "us_aqi,pm2_5,ozone", "hourly": "us_aqi", "forecast_days": 2,
    })
    current = d.get("current", {})
    upcoming = [r["us_aqi"] for r in _upcoming(_columns(d["hourly"]), now_local, 24) if r.get("us_aqi") is not None]
    aqi = current.get("us_aqi")
    return {"aqi": aqi, "category": aqi_category(aqi), "pm25": current.get("pm2_5"), "ozone": current.get("ozone"),
            "max_24h": max(upcoming) if upcoming else None, "max_category": aqi_category(max(upcoming)) if upcoming else None}


# ---- tides and radar -------------------------------------------------------------------

def _tides(net: Net, loc: Location, day: date) -> dict:
    d = net.json(TIDES, params={
        "station": loc.tide_station, "product": "predictions", "datum": "MLLW", "interval": "hilo",
        "units": "english", "time_zone": "lst_ldt", "format": "json", "application": "DailyFold",
        "begin_date": (day - timedelta(days=1)).strftime("%Y%m%d"), "range": 72,
    })
    events = [
        {"time": p["t"].replace(" ", "T"), "ft": round(float(p["v"]), 1), "type": "high" if p["type"] == "H" else "low"}
        for p in d.get("predictions", [])
    ]
    return {"station": loc.tide_station, "datum": "MLLW", "events": events,
            "url": f"https://tidesandcurrents.noaa.gov/stationhome.html?id={loc.tide_station}"}


WPC = "https://www.wpc.ncep.noaa.gov"
OPC = "https://ocean.weather.gov"


def _radar(net: Net, loc: Location) -> dict:
    rv = net.json(RAINVIEWER)
    frames = [{"time": f["time"], "path": f["path"]} for f in (rv.get("radar") or {}).get("past", [])]
    return {
        "rainviewer": {"host": rv.get("host"), "frames": frames, "max_zoom": 7},
        "loop_local": f"https://radar.weather.gov/ridge/standard/{loc.radar_site}_loop.gif",
        "loop_region": f"https://radar.weather.gov/ridge/standard/{loc.radar_region}_loop.gif",
        "satellite_dir": f"https://cdn.star.nesdis.noaa.gov/GOES19/ABI/SECTOR/{loc.goes_sector}/GEOCOLOR/",
        "page": f"https://radar.weather.gov/station/{loc.radar_site.lower()}/standard",
        # WPC's national maps: where the fronts are now, and where they will be at 7 a.m. on each of
        # the next three days, so the page can show them marching toward (and past) Boston.
        "fronts": {
            "now": f"{WPC}/sfc/namussfcwbg.gif",
            "day1": f"{WPC}/basicwx/92fndfd.gif",
            "day2": f"{WPC}/basicwx/94fndfd.gif",
            "day3": f"{WPC}/basicwx/96fndfd.gif",
        },
        # The same story closer in: OPC's Atlantic analysis and its 24/48/72-hour forecasts, which
        # draw the fronts and the lows' tracks. All four share one map frame (the analysis is just
        # twice the size), so one crop gives the same view at every step.
        "fronts_close": {
            "now": {"url": f"{OPC}/shtml/A_00hrsfc.gif", "crop": loc.forecast_crop},
            "h24": {"url": f"{OPC}/shtml/A_24hrsfc.gif", "crop": loc.forecast_crop},
            "h48": {"url": f"{OPC}/shtml/A_48hrsfc.gif", "crop": loc.forecast_crop},
            "h72": {"url": f"{OPC}/shtml/A_72hrsfc.gif", "crop": loc.forecast_crop},
        } if loc.forecast_crop else {},
    }


def _national_discussions(net: Net) -> dict:
    """WPC's own words on the maps: the short-range (days 1-3) and extended (days 3-7) discussions,
    which say where each front and low is going and when."""
    out = {}
    for key, code, page in (("short_range", "SPD", "pmdspd"), ("extended", "EPD", "pmdepd")):
        listing = net.json(f"{NWS}/products/types/PMD/locations/{code}", headers={"Accept": "application/ld+json"})
        product = net.json(listing["@graph"][0]["@id"], headers={"Accept": "application/ld+json"})
        out[key] = {"issued": product.get("issuanceTime"),
                    "url": f"{WPC}/discussions/hpcdiscussions.php?disc={page}",
                    "text": truncate(product.get("productText") or "", 7000)}
    return out


# ---- derived facts ---------------------------------------------------------------------

def normals_for(table: dict[int, list[float]], day: date) -> dict | None:
    """Linear interpolation between monthly normals, each pinned to the 15th."""
    if not table or day.month not in table:
        return None
    m = day.month
    mid = date(day.year, m, 15)
    if day >= mid:
        other = m % 12 + 1
        other_mid = date(day.year + (m == 12), other, 15)
    else:
        other = (m - 2) % 12 + 1
        other_mid = date(day.year - (m == 1), other, 15)
    if other not in table:
        other = m
    frac = abs((day - mid).days) / abs((other_mid - mid).days)
    high = table[m][0] + (table[other][0] - table[m][0]) * frac
    low = table[m][1] + (table[other][1] - table[m][1]) * frac
    return {"high": round(high), "low": round(low), "label": "1991–2020 normal"}


def _astro(model: dict | None, day: date) -> dict:
    out: dict = {"moon": moon_phase(datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc))}
    if not model:
        return out
    by_day = {d["time"]: d for d in model.get("daily", [])}
    today = by_day.get(day.isoformat())
    before = by_day.get((day - timedelta(days=1)).isoformat())
    if today:
        out.update(sunrise=today.get("sunrise"), sunset=today.get("sunset"), daylight_s=today.get("daylight_duration"))
        if before and before.get("daylight_duration") and today.get("daylight_duration"):
            out["daylight_change_s"] = round(today["daylight_duration"] - before["daylight_duration"])
    return out


def _window(rows: list[dict], test) -> dict | None:
    start = end = None
    for r in rows:
        if test(r):
            start = start or r["time"]
            end = r["time"]
        elif start:
            break
    return {"start": start, "end": end} if start else None


def _longest_window(rows: list[dict], test) -> dict | None:
    best, run = None, []
    for r in rows + [None]:
        if r is not None and test(r):
            run.append(r)
            continue
        if run and (best is None or len(run) > len(best)):
            best = run
        run = []
    return {"start": best[0]["time"], "end": best[-1]["time"], "hours": len(best)} if best else None


def highlights(data: dict, now_local: datetime) -> dict:
    out: dict = {}
    model, nws = data.get("model"), data.get("nws")
    if model:
        hours = _upcoming(model["hourly"], now_local, 24)
        if hours:
            gust = max(hours, key=lambda h: h.get("wind_gusts_10m") or 0)
            wet = max(hours, key=lambda h: h.get("precipitation_probability") or 0)
            temps = [h["temperature_2m"] for h in hours if h.get("temperature_2m") is not None]
            out["max_gust"] = {"mph": round(gust.get("wind_gusts_10m") or 0), "time": gust["time"]}
            out["max_pop"] = {"pct": wet.get("precipitation_probability") or 0, "time": wet["time"]}
            out["precip_24h"] = round(sum(h.get("precipitation") or 0 for h in hours), 2)
            out["temp_range_24h"] = [round(min(temps)), round(max(temps))] if temps else None
            out["rain_window"] = _window(hours, lambda h: (h.get("precipitation_probability") or 0) >= 40)
            daytime = [h for h in hours if 7 <= int(h["time"][11:13]) <= 20]
            out["dry_window"] = _longest_window(
                daytime, lambda h: (h.get("precipitation_probability") or 0) < 20 and (h.get("wind_gusts_10m") or 0) < 25)
    if nws and nws.get("periods"):
        periods = nws["periods"]
        day_idx = next((i for i, p in enumerate(periods) if p["is_day"]), None)
        if day_idx is not None:
            out["high"] = periods[day_idx]["temp"]
            out["day_name"] = periods[day_idx]["name"]
            night = next((p for p in periods[day_idx + 1:] if not p["is_day"]), None)
            if night:
                out["low"] = night["temp"]
    normals = data.get("normals")
    if normals and out.get("high") is not None:
        out["high_vs_normal"] = out["high"] - normals["high"]
    return out
