"""One-time asset build: Natural Earth 1:110m land (via world-atlas TopoJSON) -> one SVG path.

The output is an equirectangular path in a 1000-wide viewBox covering 80N to 60S, simplified
with Douglas-Peucker so the whole map stays around 20 KB. Run it only to regenerate the asset:

    python scripts/make_world_map.py
"""
from __future__ import annotations

import json
import math
import urllib.request
from pathlib import Path

SOURCE = "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/land-110m.json"
OUT = Path(__file__).resolve().parent.parent / "dailyfold" / "render" / "assets" / "world-110m.txt"
WIDTH, NORTH, SOUTH = 1000.0, 80.0, -60.0
TOLERANCE = 0.55  # in output units


def project(lon: float, lat: float) -> tuple[float, float]:
    return (lon + 180) / 360 * WIDTH, (NORTH - lat) / 360 * WIDTH


def simplify(points: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    if len(points) < 4:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy)
        best, index = 0.0, -1
        for i in range(a + 1, b):
            x0, y0 = points[i]
            if norm < 1e-9:  # closed ring: the segment collapses to a point
                dist = math.hypot(x0 - x1, y0 - y1)
            else:
                dist = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / norm
            if dist > best:
                best, index = dist, i
        if best > tol and index > 0:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, k in zip(points, keep) if k]


def main() -> None:
    topo = json.load(urllib.request.urlopen(SOURCE))
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)

    def ring(indices: list[int]) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for i in indices:
            arc = arcs[i] if i >= 0 else arcs[~i][::-1]
            pts.extend(arc if not pts else arc[1:])
        return pts

    land = topo["objects"]["land"]
    geometries = land["geometries"] if land["type"] == "GeometryCollection" else [land]
    parts = []
    for geom in geometries:
        polygons = [geom["arcs"]] if geom["type"] == "Polygon" else geom["arcs"]
        for polygon in polygons:
            for indices in polygon:
                pts = [project(lon, lat) for lon, lat in ring(indices)]
                if max(lat for _, lat in ring(indices)) < SOUTH:
                    continue
                pts = simplify(pts, TOLERANCE)
                if len(pts) < 4:
                    continue
                cmd, prev = [], None
                for x, y in pts:
                    jump = prev is not None and abs(x - prev[0]) > WIDTH / 2
                    cmd.append(("M" if prev is None or jump else "L") + f"{x:.1f} {y:.1f}")
                    prev = (x, y)
                parts.append("".join(cmd) + "Z")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(parts), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.1f} KB, {len(parts)} rings)")


if __name__ == "__main__":
    main()
