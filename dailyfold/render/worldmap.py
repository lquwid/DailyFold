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


def world_map(events: list[dict], storms: list[dict], home: tuple[float, float, str], when: datetime) -> Markup:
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
    for storm in storms:
        if storm.get("lat") is None:
            continue
        x, y = project(storm["lon"], storm["lat"])
        if any(abs(x - px) < 18 and abs(y - py) < 18 for px, py in plotted):
            continue
        out.append(f'<g transform="translate({x:.1f},{y:.1f})">{_STORM}'
                   f'<text class="m-label" x="11" y="4">{escape(storm.get("name") or "")}</text></g>')
    # Home goes on top; its label moves to the left when a marker sits where it would go.
    hx, hy = project(home[1], home[0])
    crowded = any(-14 <= px - hx < 80 and abs(py - hy) < 18 for px, py in plotted)
    label = '<text x="-9" y="4" text-anchor="end">' if crowded else '<text x="9" y="4">'
    out.append(f'<g class="m-home" transform="translate({hx:.1f},{hy:.1f})"><rect x="-4" y="-4" width="8" height="8" '
               f'transform="rotate(45)"/>{label}{escape(home[2])}</text></g>')
    out.append("</svg>")
    return Markup("".join(out))
