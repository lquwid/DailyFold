"""Weather vocabulary shared by collectors and the renderer: units, codes and icon keys."""
from __future__ import annotations

import math
from datetime import datetime, timezone

COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]

# WMO weather interpretation codes used by Open-Meteo.
WMO_TEXT = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Showers", 81: "Showers",
    82: "Heavy showers", 85: "Snow showers", 86: "Heavy snow showers", 95: "Thunderstorms",
    96: "Thunderstorms, hail", 99: "Thunderstorms, hail",
}


def c_to_f(c: float | None) -> int | None:
    return None if c is None else round(c * 9 / 5 + 32)


def kmh_to_mph(v: float | None) -> int | None:
    return None if v is None else round(v * 0.621371)


def compass(deg: float | None) -> str | None:
    if deg is None:
        return None
    return COMPASS[int((deg % 360) / 22.5 + 0.5) % 16]


def haversine_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def saffir_simpson(kt: int) -> int | None:
    for limit, cat in ((137, 5), (113, 4), (96, 3), (83, 2), (64, 1)):
        if kt >= limit:
            return cat
    return None


def aqi_category(aqi: float | None) -> str | None:
    if aqi is None:
        return None
    for limit, name in ((50, "Good"), (100, "Moderate"), (150, "Unhealthy for sensitive groups"),
                        (200, "Unhealthy"), (300, "Very unhealthy")):
        if aqi <= limit:
            return name
    return "Hazardous"


def wmo_icon(code: int | None, is_day: bool | int = True) -> str:
    day = bool(is_day)
    if code is None:
        return "cloudy"
    if code == 0:
        return "clear-day" if day else "clear-night"
    if code in (1, 2):
        return "partly-day" if day else "partly-night"
    if code == 3:
        return "cloudy"
    if code in (45, 48):
        return "fog"
    if code in (56, 57, 66, 67):
        return "sleet"
    if 51 <= code <= 55 or code in (61, 80):
        return "drizzle" if code < 60 else "rain"
    if code in (63, 65, 81, 82):
        return "rain"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 95:
        return "thunder"
    return "cloudy"


def nws_icon(url: str, is_day: bool = True) -> str:
    """Map an api.weather.gov icon URL such as .../icons/land/day/rain,40/wind_bkn to an icon key."""
    path = url.split("/icons/", 1)[-1].split("?")[0]
    parts = path.split("/")
    day = (parts[1] == "day") if len(parts) > 1 else is_day
    conds = [p.split(",")[0] for p in parts[2:]] or ["few"]
    main = conds[0]
    if main in ("tsra", "tsra_sct", "tsra_hi"):
        return "thunder"
    if main in ("tropical_storm", "hurricane"):
        return "tropical"
    if main in ("snow", "blizzard", "rain_snow"):
        return "snow"
    if main in ("rain_sleet", "snow_sleet", "fzra", "rain_fzra", "snow_fzra", "sleet"):
        return "sleet"
    if main in ("rain", "rain_showers", "rain_showers_hi"):
        return "rain"
    if main in ("fog", "haze", "smoke", "dust"):
        return "fog"
    if main.startswith("wind_"):
        return "wind"
    if main in ("skc", "hot", "cold"):
        return "clear-day" if day else "clear-night"
    if main in ("few", "sct") or (main == "bkn" and day):  # NWS words daytime "bkn" as "Partly Sunny"
        return "partly-day" if day else "partly-night"
    return "cloudy"


_STORM_WORDS = ("Typhoon", "Cyclone", "Hurricane", "Tropical Storm", "Depression")


def jtwc_storms(eonet: dict, known: set, home_lat: float, home_lon: float, now: datetime,
                max_age_h: float = 36) -> list[dict]:
    """Tropical cyclones outside NHC's basins, from the JTWC positions NASA EONET relays."""
    storms = []
    for e in eonet.get("events") or []:
        title = e.get("title") or ""
        if e.get("category") != "Severe Storms" or not any(w in title for w in _STORM_WORDS):
            continue
        kind, _, name = title.rpartition(" ")
        if name in known or e.get("lat") is None or not e.get("date"):
            continue
        age_h = (now - datetime.fromisoformat(e["date"].replace("Z", "+00:00"))).total_seconds() / 3600
        if age_h > max_age_h:
            continue
        lat, lon = e["lat"], e["lon"]
        kt = float((e.get("magnitude") or "0").split()[0] or 0)
        if lat >= 0:
            basin = "West Pacific" if lon >= 100 else "North Indian"
        else:
            basin = "South Indian" if 20 <= lon < 135 else "South Pacific"
        storms.append({
            "id": f"jtwc-{name.lower()}", "name": name, "type": kind or "Tropical cyclone", "basin": basin,
            "wind_kt": round(kt), "wind_mph": round(kt * 1.15078), "category": None, "pressure_mb": None,
            "lat": lat, "lon": lon, "heading": None, "speed_mph": None, "agency": "JTWC", "advisory_url": e.get("source"),
            "track": e.get("track") or [],
            "distance_mi": round(haversine_mi(home_lat, home_lon, lat, lon)),
            "direction_from_reader": compass(bearing(home_lat, home_lon, lat, lon)),
        })
    return storms


SYNODIC = 29.530588853
_NEW_MOON = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
_PHASES = [(1.85, "New moon"), (5.54, "Waxing crescent"), (9.23, "First quarter"), (12.92, "Waxing gibbous"),
           (16.61, "Full moon"), (20.30, "Waning gibbous"), (23.99, "Last quarter"), (27.68, "Waning crescent"),
           (29.54, "New moon")]


def moon_phase(when: datetime) -> dict:
    age = ((when - _NEW_MOON).total_seconds() / 86400) % SYNODIC
    illumination = (1 - math.cos(2 * math.pi * age / SYNODIC)) / 2
    name = next(label for limit, label in _PHASES if age < limit)
    return {"age_days": round(age, 1), "illumination": round(illumination * 100), "name": name,
            "waxing": age < SYNODIC / 2}
