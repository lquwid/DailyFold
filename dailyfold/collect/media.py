"""Snapshot today's graphics into the edition so it works offline and keeps its pictures.

Radar loops are the NWS's own animated GIFs. The satellite loop is rebuilt from GOES-19
frames as a compact animated WebP (the agency's GIF for the sector runs to ~11 MB).
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from ..net import Net
from ..render.worldmap import storm_box
from ..wx import jtwc_storms
from ..textutil import iso

log = logging.getLogger(__name__)

_GOES_FRAME = re.compile(r'href="(\d{11}_GOES19-ABI-[a-z0-9]+-GEOCOLOR-600x600\.jpg)"')


def fetch_media(net: Net, local: dict | None, world: dict | None, media_dir: Path, now: datetime) -> dict:
    media_dir.mkdir(parents=True, exist_ok=True)
    media: dict[str, dict] = {}

    def grab(key: str, url: str | None, filename: str, caption: str, credit: str,
             crop: list[float] | None = None) -> None:
        if not url:
            return
        try:
            body = net.content(url)
            if len(body) < 2000:
                raise ValueError(f"only {len(body)} bytes")
            if crop:
                body = crop_image(body, crop)
            (media_dir / filename).write_bytes(body)
            width, height = Image.open(io.BytesIO(body)).size
            media[key] = {"file": filename, "source_url": url, "caption": caption, "credit": credit,
                          "bytes": len(body), "width": width, "height": height, "fetched_at": iso(now)}
        except Exception as exc:
            log.warning("media %s unavailable: %s", key, exc)

    radar = (local or {}).get("radar") or {}
    site = (local or {}).get("radar_site", "")
    grab("radar_local", radar.get("loop_local"), "radar-local.gif", f"{site} base reflectivity, last two hours", "NOAA/NWS")
    grab("radar_region", radar.get("loop_region"), "radar-region.gif", "Northeast radar mosaic", "NOAA/NWS")
    fronts = radar.get("fronts") or {}
    grab("fronts_now", fronts.get("now"), "fronts-now.gif", "Surface analysis: fronts and pressure now", "NOAA/NWS Weather Prediction Center")
    for i in (1, 2, 3):
        grab(f"fronts_day{i}", fronts.get(f"day{i}"), f"fronts-day{i}.gif",
             f"Forecast fronts and precipitation, day {i}", "NOAA/NWS Weather Prediction Center")
    close = radar.get("fronts_close") or {}
    for step, label in (("now", "now"), ("h24", "24 hours ahead"), ("h48", "48 hours ahead"), ("h72", "72 hours ahead")):
        part = close.get(step) or {}
        grab(f"fronts_close_{step}", part.get("url"), f"fronts-close-{step}.png",
             "Surface analysis, close-up: fronts and pressure now" if step == "now"
             else f"Surface forecast, close-up: fronts, pressure and storm tracks {label}",
             "NOAA/NWS Ocean Prediction Center", crop=part.get("crop"))
    if radar.get("satellite_dir"):
        try:
            loop = satellite_loop(net, radar["satellite_dir"], media_dir / "satellite.webp")
            if loop:
                media["satellite"] = {**loop, "source_url": radar["satellite_dir"],
                                      "caption": "GOES-19 GeoColor, Northeast sector", "credit": "NOAA/NESDIS STAR"}
        except Exception as exc:
            log.warning("satellite loop unavailable: %s", exc)

    urls = (world or {}).get("media_urls") or {}
    grab("earth", urls.get("earth"), "earth.jpg", "GOES-19 full disk in GeoColor", "NOAA/NESDIS STAR")
    grab("outlook_atlantic", urls.get("outlook_atlantic"), "outlook-atlantic.png", "NHC 7-day outlook, Atlantic", "NOAA/NHC")
    grab("outlook_east_pacific", urls.get("outlook_east_pacific"), "outlook-east-pacific.png", "NHC 7-day outlook, East Pacific", "NOAA/NHC")
    grab("ocean_atlantic", urls.get("ocean_atlantic"), "ocean-atlantic.gif", "Surface analysis, North Atlantic", "NOAA/NWS Ocean Prediction Center")
    grab("ocean_pacific", urls.get("ocean_pacific"), "ocean-pacific.gif", "Surface analysis, North Pacific", "NOAA/NWS Ocean Prediction Center")
    for storm in (world or {}).get("storms") or []:
        grab(f"cone_{storm['id']}", storm.get("cone_image"), f"cone-{storm['id']}.png",
             f"{storm['type']} {storm['name']}: five-day forecast cone", "NOAA/NHC")
    # Storms outside NHC's basins get a drawn map with their track; put a satellite picture of the
    # same box under it, so open-ocean storms aren't a blank sea with a few dots.
    known = {s.get("name") for s in (world or {}).get("storms") or []}
    for storm in jtwc_storms((world or {}).get("events") or {}, known, 0.0, 0.0, now):
        try:
            bg = storm_background(net, storm["lat"], storm["lon"], now, media_dir / f"stormbg-{storm['id']}.jpg")
            if bg:
                media[f"stormbg_{storm['id']}"] = {**bg, "caption": f"{storm['name']}: satellite view of the area",
                                                   "fetched_at": iso(now)}
        except Exception as exc:
            log.warning("storm background %s unavailable: %s", storm["id"], exc)
    return media


def storm_background(net: Net, lat: float, lon: float, now: datetime, out_path: Path) -> dict | None:
    """A satellite picture of exactly the box a storm map draws (see worldmap.storm_box): the
    latest geostationary frame that sees it, else NASA's Blue Marble, which never fails."""
    west, north, east, south = storm_box(lat, lon)
    width, height = 1000, round(1000 * (north - south) / (east - west))
    tries: list = []
    geo = _satellite_for(lat, lon)
    if geo:
        base = (now.astimezone(timezone.utc) - timedelta(minutes=60)).replace(second=0, microsecond=0)
        base -= timedelta(minutes=base.minute % 10)
        tries = [(*geo, base - timedelta(minutes=m)) for m in (0, 40, 80, 140)]
    tries.append(("BlueMarble_ShadedRelief_Bathymetry", "NASA Blue Marble via NASA GIBS", None))
    for name, who, when in tries:
        stamp = f"&TIME={when:%Y-%m-%dT%H:%M:%SZ}" if when else ""
        url = (f"{GIBS}?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&CRS=EPSG:4326&STYLES=&FORMAT=image/jpeg"
               f"&WIDTH={width}&HEIGHT={height}&LAYERS={name},Coastlines_15m{stamp}"
               f"&BBOX={south:.2f},{west:.2f},{north:.2f},{east:.2f}")
        try:
            image = Image.open(io.BytesIO(net.content(url))).convert("RGB")
        except Exception as exc:
            log.info("storm background %s failed: %s", name, exc)
            continue
        if when and _mostly_empty(image):
            continue
        image.save(out_path, "JPEG", quality=74, optimize=True, progressive=True)
        return {"file": out_path.name, "source_url": url, "credit": who, "width": width, "height": height}
    return None


def crop_image(body: bytes, box: list[float]) -> bytes:
    """Cut a fixed-projection map down to the part around the reader: `box` is [left, top, right,
    bottom] as fractions of the image. Saved as PNG, which keeps a map's flat colors small."""
    image = Image.open(io.BytesIO(body))
    w, h = image.size
    left, top, right, bottom = (round(f * n) for f, n in zip(box, (w, h, w, h)))
    part = image.crop((left, top, right, bottom))
    if part.width > 1400:
        part = part.convert("RGB")
        part.thumbnail((1400, 1400))
    out = io.BytesIO()
    part.save(out, "PNG", optimize=True)
    return out.getvalue()


# ---- a satellite picture of any storm, anywhere -------------------------------------------
# NASA GIBS serves every geostationary satellite's latest images as plain WMS maps, so each storm
# the paper mentions gets its own picture, cut around its center. GeoColor where GOES sees the
# storm (true color by day, infrared by night), infrared from Himawari over Asia and the west
# Pacific, and the day's VIIRS true-color pass where no geostationary layer reaches (Europe,
# Africa, the Indian Ocean) or near the poles.
GIBS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"


def _satellite_for(lat: float, lon: float) -> tuple[str, str] | None:
    """The geostationary GIBS layer that sees a point, with its credit; None where none does."""
    if abs(lat) > 75:
        return None
    if -110 <= lon <= -15:
        return "GOES-East_ABI_GeoColor", "NOAA GOES-19 via NASA GIBS"
    if lon < -110 or lon >= 175:
        return "GOES-West_ABI_GeoColor", "NOAA GOES-18 via NASA GIBS"
    if lon >= 80:
        return "Himawari_AHI_Band13_Clean_Infrared", "JMA Himawari (infrared) via NASA GIBS"
    return None


def _mostly_empty(image: Image.Image) -> bool:
    """True for a frame that isn't processed yet: black but for the coastlines drawn over it."""
    small = image.convert("L").resize((90, 68))
    return sum(small.histogram()[41:]) < 0.08 * 90 * 68


def storm_snapshot(net: Net, lat: float, lon: float, now: datetime, out_path: Path,
                   span: float = 14.0) -> dict | None:
    """A satellite picture about `span` degrees of latitude tall, centered on the storm and marked
    with a small ring. Tries the latest images first, then a little older, then yesterday's pass."""
    import math
    from PIL import ImageDraw
    width, height = 900, 675
    half_lat = span / 2
    half_lon = half_lat * width / height / max(math.cos(math.radians(lat)), 0.35)
    south, north = max(lat - half_lat, -90), min(lat + half_lat, 90)
    west, east = lon - half_lon, lon + half_lon
    if west < -180:
        west, east = -180, -180 + 2 * half_lon
    if east > 180:
        west, east = 180 - 2 * half_lon, 180
    geo = _satellite_for(lat, lon)
    tries: list = []
    if geo:  # GIBS posts geostationary frames an hour or two after they are taken
        base = (now.astimezone(timezone.utc) - timedelta(minutes=60)).replace(second=0, microsecond=0)
        base -= timedelta(minutes=base.minute % 10)
        tries = [(*geo, base - timedelta(minutes=m)) for m in (0, 40, 80, 140)]
    day = now.astimezone(timezone.utc).date()
    tries += [("VIIRS_NOAA20_CorrectedReflectance_TrueColor", "NOAA-20 VIIRS via NASA GIBS", day - timedelta(days=d))
              for d in (0, 1)]
    for name, who, when in tries:
        stamp = when.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(when, datetime) else when.isoformat()
        url = (f"{GIBS}?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&CRS=EPSG:4326&STYLES=&FORMAT=image/jpeg"
               f"&WIDTH={width}&HEIGHT={height}&LAYERS={name},Coastlines_15m&TIME={stamp}"
               f"&BBOX={south:.2f},{west:.2f},{north:.2f},{east:.2f}")
        try:
            image = Image.open(io.BytesIO(net.content(url))).convert("RGB")
        except Exception as exc:
            log.info("satellite snapshot %s failed: %s", name, exc)
            continue
        if _mostly_empty(image):
            continue
        x = (lon - west) / (east - west) * width
        y = (north - lat) / (north - south) * height
        draw = ImageDraw.Draw(image)
        for r, color in ((19, (0, 0, 0)), (17, (255, 214, 0))):
            draw.ellipse((x - r, y - r, x + r, y + r), outline=color, width=3)
        image.save(out_path, "JPEG", quality=78, optimize=True, progressive=True)
        label = (f"{when:%I:%M %p}".lstrip("0") + f" UTC, {when:%b} {when.day}" if isinstance(when, datetime)
                 else f"the {when:%b} {when.day} pass")
        return {"file": out_path.name, "source_url": url, "credit": who, "taken": label,
                "width": width, "height": height}
    return None


def satellite_loop(net: Net, directory: str, out_path: Path, frames: int = 14, step: int = 2) -> dict | None:
    """Last ~2.3 hours of 5-minute GOES frames, every second frame, as an animated WebP."""
    names = sorted(set(_GOES_FRAME.findall(net.text(directory))))
    picked = names[-frames * step::step]
    images = []
    for name in picked:
        try:
            images.append(Image.open(io.BytesIO(net.content(directory + name))).convert("RGB"))
        except Exception as exc:
            log.debug("skipping frame %s: %s", name, exc)
    if len(images) < 4:
        return None
    durations = [120] * (len(images) - 1) + [1400]
    images[0].save(out_path, format="WEBP", save_all=True, append_images=images[1:],
                   duration=durations, loop=0, quality=62, method=4)
    return {"file": out_path.name, "frames": len(images), "bytes": out_path.stat().st_size,
            "width": images[0].width, "height": images[0].height,
            "start": iso(_goes_time(picked[0])), "end": iso(_goes_time(picked[-1]))}


def shrink_animation(image: Image.Image, out_path: Path, max_side: int = 720, max_frames: int = 36) -> tuple[int, int]:
    """Re-encode an animated GIF or WebP as a small looping WebP that runs for the same time."""
    step = -(-image.n_frames // max_frames)
    frames: list[Image.Image] = []
    durations: list[int] = []
    for i in range(image.n_frames):
        image.seek(i)
        duration = image.info.get("duration") or 80
        if i % step:
            durations[-1] += duration
            continue
        frame = image.convert("RGB")
        frame.thumbnail((max_side, max_side))
        frames.append(frame)
        durations.append(duration)
    frames[0].save(out_path, format="WEBP", save_all=True, append_images=frames[1:],
                   duration=durations, loop=0, quality=60, method=4)
    return frames[0].size


def _goes_time(name: str) -> datetime:
    stamp = name[:11]  # YYYYDDDHHMM
    year, doy, hh, mm = int(stamp[:4]), int(stamp[4:7]), int(stamp[7:9]), int(stamp[9:11])
    return datetime(year, 1, 1, hh, mm, tzinfo=timezone.utc) + timedelta(days=doy - 1)
