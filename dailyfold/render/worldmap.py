"""World map for the world weather page: land, graticule, the night side at press time,
numbered events that match the story list, and live tropical cyclones."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from functools import lru_cache
from html import escape
from pathlib import Path

from markupsafe import Markup

ASSET = Path(__file__).parent / "assets" / "world-110m.txt"
W, NORTH, SOUTH = 1000.0, 80.0, -60.0
H = (NORTH - SOUTH) / 360 * W

_STORM = ('<g class="m-storm"><g class="spin"><path d="M0,-8C5,-8 8,-4 7,1M0,8C-5,8 -8,4 -7,-1"/></g>'
          '<circle r="2.4"/></g>')


def project(lon: float, lat: float) -> tuple[float, float]:
    return (lon + 180) / 360 * W, (NORTH - lat) / 360 * W


@lru_cache(maxsize=1)
def land_path() -> str:
    return ASSET.read_text(encoding="utf-8")


def night_path(when: datetime) -> str:
    """Polygon of the hemisphere in darkness (NOAA solar-position approximation)."""
    when = when.astimezone(timezone.utc)
    hour = when.hour + when.minute / 60
    g = 2 * math.pi / 365 * (when.timetuple().tm_yday - 1 + (hour - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    subsolar = -15 * (hour - 12 + eqtime / 60)
    if abs(decl) < 1e-4:
        decl = 1e-4
    pts = []
    for lon in range(-180, 181, 3):
        lat = math.degrees(math.atan(-math.cos(math.radians(lon - subsolar)) / math.tan(decl)))
        pts.append(project(lon, lat))
    cap = -20.0 if decl < 0 else H + 20  # darkness wraps over the winter pole
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f" L{W + 5:.0f},{cap:.0f} L-5,{cap:.0f} Z"


def world_map(events: list[dict], storms: list[dict], home: tuple[float, float, str], when: datetime,
              lows: list[dict] | None = None) -> Markup:
    out = [f'<svg class="worldmap" viewBox="0 0 {W:.0f} {H:.0f}" role="img" '
           f'aria-label="Map of today\'s world weather events, numbered to match the list below">']
    out.append(f'<rect class="m-sea" width="{W:.0f}" height="{H:.0f}"/>')
    for lon in range(-150, 180, 30):
        x = project(lon, 0)[0]
        out.append(f'<line class="m-grid" x1="{x:.1f}" x2="{x:.1f}" y1="0" y2="{H:.0f}"/>')
    for lat in (60, 30, 0, -30):
        y = project(0, lat)[1]
        cls = "m-grid m-equator" if lat == 0 else "m-grid"
        out.append(f'<line class="{cls}" x1="0" x2="{W:.0f}" y1="{y:.1f}" y2="{y:.1f}"/>')
    out.append(f'<path class="m-land" d="{land_path()}"/>')
    out.append(f'<path class="m-night" d="{night_path(when)}"/>')
    plotted = []
    for i, e in enumerate(events, 1):
        if e.get("lat") is None or e.get("lon") is None:
            continue
        x, y = project(e["lon"], e["lat"])
        plotted.append((x, y))
        out.append(f'<g class="m-ev sev-{escape(e.get("severity", "moderate"))}" transform="translate({x:.1f},{y:.1f})">'
                   f'<circle class="m-pulse" r="13"/><circle class="m-dot" r="11"/><text class="m-num" y="5">{i}</text></g>')
    for low in lows or []:
        x, y = project(low["lon"], low["lat"])
        if any(abs(x - px) < 18 and abs(y - py) < 18 for px, py in plotted):
            continue
        out.append(f'<g class="m-low" transform="translate({x:.1f},{y:.1f})"><text class="m-L" y="6">L</text>'
                   f'<text class="m-label" x="10" y="4">{low["pressure_mb"]} mb</text></g>')
    for storm in storms:
        if storm.get("lat") is None:
            continue
        x, y = project(storm["lon"], storm["lat"])
        if any(abs(x - px) < 18 and abs(y - py) < 18 for px, py in plotted):
            continue
        out.append(f'<g transform="translate({x:.1f},{y:.1f})">{_STORM}'
                   f'<text class="m-label" x="11" y="4">{escape(storm.get("name") or "")}</text></g>')
    # Home goes on top as a small diamond; the reader knows where home is, so no label on the map.
    hx, hy = project(home[1], home[0])
    out.append(f'<g class="m-home" transform="translate({hx:.1f},{hy:.1f})"><title>{escape(home[2])}</title>'
               f'<rect x="-4" y="-4" width="8" height="8" transform="rotate(45)"/></g>')
    out.append("</svg>")
    return Markup("".join(out))


def storm_box(lat: float, lon: float, span_lon: float = 50.0, span_lat: float = 32.0) -> tuple[float, float, float, float]:
    """The area a storm map covers: (west, north, east, south) in degrees. The collector fetches a
    satellite picture of exactly this box, so the two must agree."""
    west = min(max(lon - span_lon / 2, -180.0), 180.0 - span_lon)
    north = min(max(lat + span_lat / 2, SOUTH + span_lat), NORTH)
    return west, north, west + span_lon, north - span_lat


def storm_map(storm: dict, background: str | None = None) -> Markup:
    """A regional map around one storm: a satellite picture of the area when one was saved (else
    drawn coastlines), a 10-degree graticule, its recent track (one dot per fix) and where it is
    now. For storms with no agency cone graphic."""
    lat, lon = storm["lat"], storm["lon"]
    west, north, east, south = storm_box(lat, lon)
    span_lon, span_lat = east - west, north - south
    x0, y0 = project(west, north)
    x1, y1 = project(west + span_lon, north - span_lat)
    w, h = x1 - x0, y1 - y0
    u = w / 100  # one hundredth of the map's width, so marks keep their size at any zoom
    name = escape(storm.get("name") or "")
    out = [f'<svg class="stormmap{" on-photo" if background else ""}" viewBox="{x0:.2f} {y0:.2f} {w:.2f} {h:.2f}" role="img" '
           f'aria-label="Map of {name}: current position and recent track">',
           f'<rect class="m-sea" x="{x0:.2f}" y="{y0:.2f}" width="{w:.2f}" height="{h:.2f}"/>']
    if background:  # same plate carrée frame as the map, so it lines up exactly
        out.append(f'<image href="{escape(background)}" x="{x0:.2f}" y="{y0:.2f}" width="{w:.2f}" '
                   f'height="{h:.2f}" preserveAspectRatio="none"/>')
    for g in range(-180, 181, 10):
        if west < g < west + span_lon:
            x = project(g, 0)[0]
            out.append(f'<line class="m-grid" x1="{x:.2f}" x2="{x:.2f}" y1="{y0:.2f}" y2="{y1:.2f}"/>')
            out.append(f'<text class="s-tick" x="{x + u:.2f}" y="{y1 - u:.2f}" font-size="{2.6 * u:.2f}">'
                       f'{abs(g)}°{"E" if g > 0 else "W" if g < 0 else ""}</text>')
    for g in range(-80, 81, 10):
        if north - span_lat < g < north:
            y = project(0, g)[1]
            out.append(f'<line class="m-grid{" m-equator" if g == 0 else ""}" x1="{x0:.2f}" x2="{x1:.2f}" y1="{y:.2f}" y2="{y:.2f}"/>')
            out.append(f'<text class="s-tick" x="{x0 + u:.2f}" y="{y - u:.2f}" font-size="{2.6 * u:.2f}">'
                       f'{abs(g)}°{"N" if g > 0 else "S" if g < 0 else ""}</text>')
    if not background:
        out.append(f'<path class="m-land" d="{land_path()}"/>')
    track = [project(p[0], p[1]) for p in storm.get("track") or [] if len(p) >= 2]
    if len(track) > 1:
        out.append(f'<polyline class="s-track" points="{" ".join(f"{x:.2f},{y:.2f}" for x, y in track)}" '
                   f'stroke-width="{0.7 * u:.2f}"/>')
        out.extend(f'<circle class="s-fix" cx="{x:.2f}" cy="{y:.2f}" r="{0.9 * u:.2f}"/>' for x, y in track[:-1])
    x, y = project(lon, lat)
    out.append(f'<g transform="translate({x:.2f},{y:.2f}) scale({0.25 * u:.3f})">{_STORM}'
               f'<text class="m-label" x="11" y="4">{name}</text></g>')
    out.append("</svg>")
    return Markup("".join(out))
