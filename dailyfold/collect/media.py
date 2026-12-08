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
from ..textutil import iso

log = logging.getLogger(__name__)

_GOES_FRAME = re.compile(r'href="(\d{11}_GOES19-ABI-[a-z0-9]+-GEOCOLOR-600x600\.jpg)"')


def fetch_media(net: Net, local: dict | None, world: dict | None, media_dir: Path, now: datetime) -> dict:
    media_dir.mkdir(parents=True, exist_ok=True)
    media: dict[str, dict] = {}

    def grab(key: str, url: str | None, filename: str, caption: str, credit: str) -> None:
        if not url:
            return
        try:
            body = net.content(url)
            if len(body) < 2000:
                raise ValueError(f"only {len(body)} bytes")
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
    return media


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
