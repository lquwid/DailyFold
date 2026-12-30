"""Render editions. One template, three outputs:

- site:     the installable PWA (manifest, service worker, live radar), one page per edition
- bundle:   a single self-contained HTML file with media embedded (share it, open it offline)
- fragment: the bundle without document tags, for hosts that supply their own (e.g. an artifact)
"""
from __future__ import annotations

from types import SimpleNamespace

import base64
import hashlib
import json
import mimetypes
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from .. import __version__
from ..config import Settings
from ..textutil import roman
from ..wx import WMO_TEXT, compass, jtwc_storms, wmo_icon
from . import charts, worldmap
from .icons import icon
from .sanitize import markdown, sanitize_svg

HERE = Path(__file__).parent
STATIC = HERE / "static"
FONTS = ("https://fonts.googleapis.com/css2?family=Bodoni+Moda:ital,opsz,wght@0,6..96,400..900;1,6..96,400..900"
         "&family=Literata:ital,opsz,wght@0,7..72,200..900;1,7..72,200..900"
         "&family=Schibsted+Grotesk:ital,wght@0,400..900;1,400..900"
         "&family=JetBrains+Mono:wght@400;600&family=Noto+Sans+Math&display=swap")


def _static_version() -> str:
    """A short hash of the stylesheet, script and service worker. Asset URLs carry it, so a phone
    that kept yesterday's files offline fetches the new ones as soon as they change."""
    h = hashlib.sha1()
    for name in ("fold.css", "fold.js", "sw.js"):
        h.update((STATIC / name).read_bytes())
    return h.hexdigest()[:10]

# Newspaper sections, lettered in page order, each riding an MBTA line color.
SECTIONS = {
    "weather_local": {"letter": "B", "line": "blue", "label": "Weather", "anchor": "weather", "title": "The Forecast Desk"},
    "weather_world": {"letter": "C", "line": "green", "label": "World", "anchor": "world", "title": "The Planet Desk"},
    "science": {"letter": "D", "line": "red", "label": "Science", "anchor": "science", "title": "Discovery"},
    "lesson": {"letter": "E", "line": "orange", "label": "Lesson", "anchor": "lesson", "title": "Today's Lesson"},
    "ai": {"letter": "F", "line": "purple", "label": "AI", "anchor": "ai", "title": "The Machine Room"},
}
mimetypes.add_type("image/webp", ".webp")


def ap_time(dt: datetime | None) -> str:
    """AP style: 6 a.m., 3:12 p.m., noon, midnight."""
    if dt is None:
        return ""
    if dt.minute == 0 and dt.hour in (0, 12):
        return "midnight" if dt.hour == 0 else "noon"
    hour = dt.hour % 12 or 12
    suffix = "a.m." if dt.hour < 12 else "p.m."
    return f"{hour}:{dt.minute:02d} {suffix}" if dt.minute else f"{hour} {suffix}"


def ordinal(n: int | None) -> str:
    if n is None:
        return ""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _words(node) -> int:
    if isinstance(node, str):
        return len(node.split())
    if isinstance(node, dict):
        return sum(_words(v) for k, v in node.items() if k not in ("url", "image_url", "figure_svg", "code"))
    if isinstance(node, list):
        return sum(_words(v) for v in node)
    return 0


class Renderer:
    def __init__(self, settings: Settings):
        self.s = settings
        self.tz = ZoneInfo(settings.edition.timezone)
        env = Environment(loader=FileSystemLoader(HERE / "templates"),
                          autoescape=select_autoescape(default=True, default_for_string=True),
                          trim_blocks=True, lstrip_blocks=True)
        env.filters.update(
            md=markdown, mdi=lambda t: markdown(t, inline=True), svg=sanitize_svg,
            clock=lambda v: ap_time(self.local_dt(v)), tcolor=charts.temp_color, compass=compass,
            json=lambda v: Markup(json.dumps(v, ensure_ascii=False).replace("</", "<\\/")),
        )
        env.globals.update(icon=icon, SECTIONS=SECTIONS, ap_time=ap_time, WMO_TEXT=WMO_TEXT, ordinal=ordinal)
        self.env = env

    # ---- helpers -----------------------------------------------------------------------

    def local_dt(self, value) -> datetime | None:
        if not value:
            return None
        if isinstance(value, datetime):
            dt = value
        else:
            try:
                dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                return None
        return dt.astimezone(self.tz) if dt.tzinfo else dt.replace(tzinfo=self.tz)

    def _media(self, edition: dict, prefix: str, folder: Path | None, embed: bool) -> Callable[[str], dict | None]:
        items = edition.get("media") or {}

        def resolve(key: str) -> dict | None:
            item = items.get(key)
            if not item:
                return None
            path = folder / item["file"] if folder else None
            if path is not None and not path.exists():
                return None
            if embed and path is not None:
                mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                return {**item, "url": f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"}
            return {**item, "url": prefix + item["file"]}

        return resolve

    # ---- view model --------------------------------------------------------------------

    def view(self, e: dict, media: Callable[[str], dict | None] | None = None) -> dict:
        s = self.s
        meta = e["meta"]
        day = date.fromisoformat(meta["date"])
        data = e.get("data") or {}
        local = data.get("weather_local") or {}
        world = data.get("weather_world") or {}
        sections = e.get("sections") or {}
        generated = self.local_dt(meta.get("generated_at")) or datetime.now(self.tz)
        collected = self.local_dt(local.get("collected_at")) or generated
        days_in = max(0, (day - s.edition.first_issue).days)
        nav = [{"key": k, **v, "minutes": max(1, round(_words(sections[k]) / 230))}
               for k, v in SECTIONS.items() if sections.get(k)]
        here = self._place(local)
        return {
            "e": e, "meta": meta, "day": day, "sections": sections, "nav": nav, "settings": s, "here": here,
            "number": days_in + 1, "volume": roman(days_in // 365 + 1),
            "date_long": f"{day:%A}, {day:%B} {day.day}, {day.year}",
            "generated": generated, "collected": collected,
            "wl": self._local_view(local, sections.get("weather_local") or {}, day, collected),
            "ww": self._world_view(world, sections.get("weather_world") or {}, collected, here, media),
            "stats": meta.get("stats") or {},
        }

    def _local_view(self, local: dict, sec: dict, day: date, now_local: datetime) -> dict:
        nws = local.get("nws") or {}
        model = local.get("model") or {}
        obs = nws.get("observation") or {}
        cur = model.get("current") or {}
        periods = nws.get("periods") or []

        def pick(*values):
            return next((v for v in values if v is not None), None)

        # Text and icon come from the same source: the Logan observation when it has words, else the model.
        if obs.get("text") or not cur:
            text, icon_key = obs.get("text") or "", obs.get("icon") or "cloudy"
        else:
            text, icon_key = WMO_TEXT.get(cur.get("weather_code"), ""), wmo_icon(cur.get("weather_code"), cur.get("is_day", 1))
        current = {
            "temp": pick(obs.get("temp_f"), round(cur["temperature_2m"]) if cur.get("temperature_2m") is not None else None),
            "feels": pick(obs.get("feels_f"), round(cur["apparent_temperature"]) if cur.get("apparent_temperature") is not None else None),
            "text": text,
            "icon": icon_key,
            "wind": pick(obs.get("wind_mph"), round(cur.get("wind_speed_10m") or 0)),
            "wind_dir": obs.get("wind_dir") or compass(cur.get("wind_direction_10m")),
            # A gust is reported only when the station measured one; a modeled gust isn't an observation.
            "gust": obs.get("gust_mph") if obs else (round(cur["wind_gusts_10m"]) if cur.get("wind_gusts_10m") else None),
            "humidity": pick(obs.get("humidity"), cur.get("relative_humidity_2m")),
            "dewpoint": obs.get("dewpoint_f"), "pressure_in": obs.get("pressure_in"),
            "visibility": obs.get("visibility_mi"), "time": self.local_dt(obs.get("time")),
            "station": local.get("station"),
        }
        dayparts = []
        for i, dp in enumerate(sec.get("dayparts") or []):
            match = next((p for p in periods if p["name"].lower() == dp["label"].lower()), None)
            p = match or (periods[i] if i < len(periods) else None)
            dayparts.append({**dp, "temp": p["temp"] if p else None, "is_day": p["is_day"] if p else True,
                             "icon": p["icon"] if p else "cloudy", "rain": p.get("pop") if p else None,
                             "wind": f"{p.get('wind_dir') or ''} {p.get('wind') or ''}".strip() if p else ""})
        nws_highs = {p["start"][:10]: p["temp"] for p in periods if p["is_day"]}
        tides = local.get("tides") or {}
        astro = dict(local.get("astro") or {})
        for key in ("sunrise", "sunset"):
            astro[f"{key}_text"] = ap_time(self.local_dt(astro.get(key)))
        if astro.get("daylight_s"):
            h, m = divmod(round(astro["daylight_s"] / 60), 60)
            astro["daylight_text"] = f"{h} h {m} min"
        if astro.get("daylight_change_s") is not None:
            sign = "+" if astro["daylight_change_s"] >= 0 else "−"
            mm, ss = divmod(abs(astro["daylight_change_s"]), 60)
            astro["change_text"] = f"{sign}{mm} min {ss} s"
        air = local.get("air") or {}
        return {
            "present": bool(local), "place": local.get("place"), "office": local.get("office"),
            "current": current, "dayparts": dayparts, "periods": periods, "alerts": nws.get("alerts") or [],
            "discussion": nws.get("discussion") or {}, "national": local.get("national") or {}, "forecast_updated": self.local_dt(nws.get("updated")),
            "highlights": local.get("highlights") or {}, "normals": local.get("normals"),
            "hourly_svg": Markup(charts.hourly_chart(model.get("hourly", []), now_local)),
            "week": charts.week(periods, model.get("daily", []), day, local.get("normals"),
                               (local.get("ensemble") or {}).get("days")),
            "ensemble": local.get("ensemble") or {},
            "ensemble_svg": Markup(charts.ensemble_chart((local.get("ensemble") or {}).get("days", []), nws_highs, local.get("normals"))),
            "tides": tides, "tide_svg": Markup(charts.tide_chart(tides.get("events", []), day, now_local)),
            "tides_today": [{**t, "clock": ap_time(datetime.fromisoformat(t["time"]))}
                            for t in tides.get("events", []) if t["time"][:10] == day.isoformat()],
            "astro": astro, "air": air, "aqi_pos": min(100, round((air.get("aqi") or 0) / 3)),
            "marine": local.get("marine") or {}, "radar": local.get("radar") or {},
            "verification": local.get("verification"),
            "errors": local.get("errors") or {},
        }

    def _place(self, local: dict) -> SimpleNamespace:
        """Where this edition was made for. An edition saved with another place (an overlay issue)
        keeps its own names and position when the site is rendered again later."""
        loc = self.s.reader.location
        same = not local or local.get("place") in (None, loc.name)
        names = local.get("names") or {}
        return SimpleNamespace(
            name=local.get("place") or loc.name,
            lat=local.get("lat", loc.lat), lon=local.get("lon", loc.lon),
            radar_site=local.get("radar_site") or loc.radar_site,
            station_name=names.get("station") or (loc.station_name if same else local.get("station") or "the airport"),
            office_name=names.get("office") or (loc.office_name if same else local.get("office") or ""),
            tide_name=names.get("tide") or (loc.tide_name if same else "Local"),
        )

    def _world_view(self, world: dict, sec: dict, when: datetime, here: SimpleNamespace,
                    media: Callable[[str], dict | None] | None = None) -> dict:
        loc = here
        cities = []
        for c in world.get("cities") or []:
            clock = ap_time(datetime.fromisoformat(c["local_time"])) if c.get("local_time") else ""
            cities.append({**c, "icon": wmo_icon(c.get("code"), c.get("is_day", 1)), "clock": clock})
        temp = world.get("global_temp") or {}
        # NHC covers the Atlantic and eastern Pacific; JTWC's storms (via EONET) fill in the rest of the world.
        storms = list(world.get("storms") or [])
        storms += jtwc_storms(world.get("events") or {}, {s.get("name") for s in storms}, loc.lat, loc.lon, when)
        # NHC storms come with NHC's forecast cone; everyone else gets a regional map with their track.
        storm_maps = []
        for s in storms:
            if not s.get("agency") or s.get("lat") is None:
                continue
            bg = media(f"stormbg_{s['id']}") if media else None
            storm_maps.append({
                "key": s["id"], "svg": worldmap.storm_map(s, bg["url"] if bg else None),
                "caption": f"{s['name']}, {s['basin']}: position and recent track",
                "credit": f"{s.get('agency') or 'JTWC'} via NASA EONET" + (f"; picture: {bg['credit']}" if bg else ""),
            })
        ocean = world.get("ocean_storms") or []
        season = world.get("tropical_season")
        return {
            "present": bool(world),
            "map": worldmap.world_map(sec.get("events") or [], storms, (loc.lat, loc.lon, loc.name), when,
                                      lows=[o for o in ocean if not o.get("hours")]),
            # Older editions have no season flag; they were all built in hurricane season.
            "tropics_label": "The tropics" if season is None or any(season.values()) else "Storm systems",
            "storms": storms, "ocean_storms": ocean, "storm_maps": storm_maps, "cities": cities, "global_temp": temp,
            "spark": Markup(charts.anomaly_spark(temp.get("recent_anomalies") or [])),
            "sea_ice": world.get("sea_ice") or {}, "hazards": world.get("hazards") or [],
            "eonet": world.get("events") or {},
        }

    # ---- output ------------------------------------------------------------------------

    def page(self, edition: dict, mode: str, *, asset_prefix: str = "", home: str = "",
             media_prefix: str = "media/", media_dir: Path | None = None, feedback_url: str = "") -> str:
        embed = mode in ("bundle", "fragment")
        media = self._media(edition, media_prefix, media_dir, embed)
        ctx = self.view(edition, media)
        ctx.update(
            mode=mode, fragment=mode == "fragment", inline=embed, fonts_url=FONTS, home=home,
            asset=lambda name: f"{asset_prefix}assets/{name}?v={_static_version()}",
            media=media,
            css=Markup((STATIC / "fold.css").read_text(encoding="utf-8")) if embed else None,
            js=Markup((STATIC / "fold.js").read_text(encoding="utf-8")) if embed else None,
            live_radar=mode == "site", feedback_url=feedback_url, version=__version__,
        )
        return self.env.get_template("edition.html.j2").render(**ctx)

    def write_site(self, editions: list[dict], site_dir: Path, feedback_url: str = "") -> Path:
        """editions: newest first. Media for each edition lives in site/e/<date>/media/."""
        assets = site_dir / "assets"
        if assets.exists():
            shutil.rmtree(assets)
        shutil.copytree(STATIC, assets, ignore=shutil.ignore_patterns("sw.js"))
        # Drop folders (and their media) for editions no longer kept, so site/ and its cache stay bounded.
        kept = {e["meta"]["date"] for e in editions}
        if (site_dir / "e").is_dir():
            for old in (site_dir / "e").iterdir():
                if old.is_dir() and old.name not in kept:
                    shutil.rmtree(old)
        for e in editions:
            d = e["meta"]["date"]
            folder = site_dir / "e" / d
            folder.mkdir(parents=True, exist_ok=True)
            html = self.page(e, "site", asset_prefix="../../", home="../../", media_prefix="media/",
                             media_dir=folder / "media", feedback_url=feedback_url)
            (folder / "index.html").write_text(html, encoding="utf-8")
        latest = editions[0]
        d = latest["meta"]["date"]
        (site_dir / "index.html").write_text(
            self.page(latest, "site", asset_prefix="", home="", media_prefix=f"e/{d}/media/",
                      media_dir=site_dir / "e" / d / "media", feedback_url=feedback_url), encoding="utf-8")
        archive = self.env.get_template("archive.html.j2").render(
            editions=[self._archive_row(e) for e in editions], fonts_url=FONTS, settings=self.s,
            asset=lambda name: f"../assets/{name}?v={_static_version()}", home="../")
        (site_dir / "archive").mkdir(exist_ok=True)
        (site_dir / "archive" / "index.html").write_text(archive, encoding="utf-8")
        # A rebuild of the same day must still replace the phone's offline copy, so the id carries
        # the assets' hash and the edition's own content as well as the date.
        content = hashlib.sha1(json.dumps(latest, sort_keys=True, default=str).encode()).hexdigest()[:8]
        build_id = f"{__version__}-{d}-{len(editions)}-{_static_version()}-{content}"
        (site_dir / "sw.js").write_text((STATIC / "sw.js").read_text(encoding="utf-8")
                                        .replace("__BUILD__", build_id).replace("__ASSETV__", _static_version()), encoding="utf-8")
        (site_dir / "manifest.webmanifest").write_text(json.dumps(self._manifest(), indent=2), encoding="utf-8")
        (site_dir / "latest.json").write_text(json.dumps(self._latest(latest), indent=2), encoding="utf-8")
        (site_dir / ".nojekyll").write_text("", encoding="utf-8")
        return site_dir / "index.html"

    def write_bundle(self, edition: dict, media_dir: Path, out: Path, fragment: bool = False) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(self.page(edition, "fragment" if fragment else "bundle", media_dir=media_dir), encoding="utf-8")
        return out

    def _archive_row(self, e: dict) -> dict:
        sec = e.get("sections") or {}
        day = date.fromisoformat(e["meta"]["date"])
        return {"date": e["meta"]["date"], "label": f"{day:%a}, {day:%b} {day.day}",
                "headline": (sec.get("front") or {}).get("lead_headline") or "",
                "lesson": (sec.get("lesson") or {}).get("title"), "build": ((sec.get("ai") or {}).get("build") or {}).get("title")}

    def _manifest(self) -> dict:
        title = self.s.edition.title
        return {
            "name": title, "short_name": title.replace("The ", ""), "id": "./", "start_url": "./?source=app",
            "scope": "./", "display": "fullscreen", "display_override": ["fullscreen", "standalone"],
            "orientation": "any", "background_color": "#000000", "theme_color": "#000000",
            "description": "A researched morning paper: local weather, world weather, science, a daily lesson and AI.",
            "icons": [
                {"src": "assets/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "assets/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                {"src": "assets/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
            "shortcuts": [
                {"name": "Radar", "url": "./#radar"},
                {"name": "Today's lesson", "url": "./#lesson"},
                {"name": "Today's build", "url": "./#build"},
            ],
        }

    def _latest(self, e: dict) -> dict:
        sec = e.get("sections") or {}
        hl = ((e.get("data") or {}).get("weather_local") or {}).get("highlights") or {}
        return {"date": e["meta"]["date"], "headline": (sec.get("front") or {}).get("lead_headline"),
                "high": hl.get("high"), "low": hl.get("low"),
                "lesson": (sec.get("lesson") or {}).get("title"),
                "build": ((sec.get("ai") or {}).get("build") or {}).get("title"),
                "url": f"{self.s.edition.base_url}e/{e['meta']['date']}/" if self.s.edition.base_url else None}
