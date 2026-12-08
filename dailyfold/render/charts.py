"""Charts drawn as inline SVG at build time: crisp on the 422-ppi panel, themed by CSS, offline.

Colors come from CSS classes (see `.chart` rules in fold.css) so both themes work. The one
exception is temperature color, which encodes data and reads on either background.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from html import escape

from ..wx import WMO_TEXT, compass, wmo_icon

TEMP_STOPS = [(0, (122, 92, 196)), (25, (74, 115, 214)), (40, (47, 152, 178)), (52, (72, 166, 104)),
              (64, (201, 168, 46)), (76, (226, 126, 46)), (90, (204, 64, 52))]


def temp_color(t: float) -> str:
    if t <= TEMP_STOPS[0][0]:
        r, g, b = TEMP_STOPS[0][1]
    elif t >= TEMP_STOPS[-1][0]:
        r, g, b = TEMP_STOPS[-1][1]
    else:
        for (t0, c0), (t1, c1) in zip(TEMP_STOPS, TEMP_STOPS[1:]):
            if t0 <= t <= t1:
                f = (t - t0) / (t1 - t0)
                r, g, b = (round(a + (b_ - a) * f) for a, b_ in zip(c0, c1))
                break
    return f"#{r:02x}{g:02x}{b:02x}"


def _smooth(points: list[tuple[float, float]]) -> str:
    """Monotone cubic (Fritsch-Carlson) so the line never overshoots the data."""
    n = len(points)
    if n < 3:
        return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    xs, ys = zip(*points)
    d = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
    m = [d[0]] + [(d[i - 1] + d[i]) / 2 if d[i - 1] * d[i] > 0 else 0.0 for i in range(1, n - 1)] + [d[-1]]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        s = a * a + b * b
        if s > 9:
            t = 3 / math.sqrt(s)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    out = [f"M{xs[0]:.1f},{ys[0]:.1f}"]
    for i in range(n - 1):
        h = xs[i + 1] - xs[i]
        out.append(f"C{xs[i] + h / 3:.1f},{ys[i] + m[i] * h / 3:.1f} {xs[i + 1] - h / 3:.1f},"
                   f"{ys[i + 1] - m[i + 1] * h / 3:.1f} {xs[i + 1]:.1f},{ys[i + 1]:.1f}")
    return " ".join(out)


def _hour_label(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    return f"{h}{'a' if dt.hour < 12 else 'p'}"


def hourly_chart(rows: list[dict], now_local: datetime, hours: int = 36) -> str:
    start = now_local.strftime("%Y-%m-%dT%H:00")
    data = [r for r in rows if r["time"] >= start][:hours]
    if len(data) < 6:
        return ""
    W, L, R = 760, 44, 14
    T0, T1 = 30, 150    # temperature lane
    P0, P1 = 178, 228   # precipitation lane
    G0, G1 = 256, 296   # wind lane
    AXIS = 318
    n = len(data)
    step = (W - L - R) / (n - 1)
    xs = [L + i * step for i in range(n)]
    times = [datetime.fromisoformat(r["time"]) for r in data]
    temps = [r["temperature_2m"] for r in data]
    feels = [r["apparent_temperature"] for r in data]
    lo, hi = min(temps + feels), max(temps + feels)
    pad = max(2.0, (hi - lo) * 0.15)
    lo, hi = lo - pad, hi + pad

    def ty(t: float) -> float:
        return T1 - (t - lo) / (hi - lo) * (T1 - T0)

    out = [f'<svg class="chart chart-hourly" viewBox="0 0 {W} 330" role="img" '
           f'aria-label="Next {n} hours: temperature, chance of rain and wind">']
    # night shading
    i = 0
    while i < n:
        if not data[i].get("is_day"):
            j = i
            while j + 1 < n and not data[j + 1].get("is_day"):
                j += 1
            x0, x1 = max(L, xs[i] - step / 2), min(W - R, xs[j] + step / 2)
            out.append(f'<rect class="c-night" x="{x0:.1f}" y="{T0 - 18}" width="{x1 - x0:.1f}" height="{AXIS - T0 + 8}"/>')
            i = j + 1
        else:
            i += 1
    # lane rules and labels
    for y, label in ((T1, "°F"), (P1, "Rain"), (G1, "Wind")):
        out.append(f'<line class="c-rule" x1="{L}" x2="{W - R}" y1="{y}" y2="{y}"/>')
        out.append(f'<text class="c-lane" x="0" y="{y - 4}">{label}</text>')
    # day boundaries (the first column already carries the "Now" marker)
    for x, t in list(zip(xs, times))[1:]:
        if t.hour == 0:
            out.append(f'<line class="c-day" x1="{x:.1f}" x2="{x:.1f}" y1="{T0 - 18}" y2="{AXIS - 10}"/>')
            out.append(f'<text class="c-dayname" x="{x + 5:.1f}" y="{T0 - 6}">{t:%a}</text>')
    # temperature and feels-like
    out.append(f'<path class="c-feels" d="{_smooth([(x, ty(f)) for x, f in zip(xs, feels)])}"/>')
    out.append(f'<path class="c-temp draw" pathLength="1" d="{_smooth([(x, ty(t)) for x, t in zip(xs, temps)])}"/>')
    imax, imin = temps.index(max(temps)), temps.index(min(temps))
    for idx in range(0, n, 3):
        if abs(idx - imax) < 2 or abs(idx - imin) < 2:
            continue
        out.append(f'<text class="c-val" x="{xs[idx]:.1f}" y="{ty(temps[idx]) - 8:.1f}">{round(temps[idx])}°</text>')
    for idx, cls, dy in ((imax, "c-hi", -10), (imin, "c-lo", 18)):
        out.append(f'<circle class="c-dot" cx="{xs[idx]:.1f}" cy="{ty(temps[idx]):.1f}" r="3.5"/>')
        out.append(f'<text class="c-val {cls}" x="{xs[idx]:.1f}" y="{ty(temps[idx]) + dy:.1f}">{round(temps[idx])}°</text>')
    # precipitation chance bars, labelled with amounts when measurable
    bar = step * 0.62
    for x, r in zip(xs, data):
        pop = r.get("precipitation_probability") or 0
        h = pop / 100 * (P1 - P0)
        amount = r.get("precipitation") or 0
        cls = "c-pop heavy" if amount >= 0.1 else "c-pop"
        if h > 0.5:
            out.append(f'<rect class="{cls} grow" x="{x - bar / 2:.1f}" y="{P1 - h:.1f}" width="{bar:.1f}" height="{h:.1f}" rx="1.5"/>')
        if pop >= 30 and amount >= 0.02:
            out.append(f'<text class="c-amt" x="{x:.1f}" y="{P1 - h - 4:.1f}">{amount:.2f}"</text>')
    peak_pop = max(data, key=lambda r: r.get("precipitation_probability") or 0)
    if (peak_pop.get("precipitation_probability") or 0) < 10:
        out.append(f'<text class="c-note" x="{(L + W - R) / 2:.0f}" y="{P1 - 16}">Dry: rain chances under 10%</text>')
    # wind: sustained area, gust line
    gusts = [r.get("wind_gusts_10m") or 0 for r in data]
    winds = [r.get("wind_speed_10m") or 0 for r in data]
    top = max(30.0, max(gusts) * 1.1)

    def gy(v: float) -> float:
        return G1 - v / top * (G1 - G0)

    area = f"M{xs[0]:.1f},{G1} " + " ".join(f"L{x:.1f},{gy(v):.1f}" for x, v in zip(xs, winds)) + f" L{xs[-1]:.1f},{G1} Z"
    out.append(f'<path class="c-wind" d="{area}"/>')
    out.append(f'<path class="c-gust" d="{_smooth([(x, gy(g)) for x, g in zip(xs, gusts)])}"/>')
    ig = gusts.index(max(gusts))
    direction = compass(data[ig].get("wind_direction_10m")) or ""
    out.append(f'<text class="c-val c-gustlabel" x="{xs[ig]:.1f}" y="{gy(gusts[ig]) - 6:.1f}">gusts {round(gusts[ig])} {direction}</text>')
    # hour axis
    for x, t in zip(xs, times):
        if t.hour % 3 == 0:
            out.append(f'<text class="c-axis" x="{x:.1f}" y="{AXIS}">{_hour_label(t)}</text>')
    out.append(f'<line class="c-now" x1="{xs[0]:.1f}" x2="{xs[0]:.1f}" y1="{T0 - 18}" y2="{AXIS - 10}"/>')
    out.append(f'<text class="c-nowlabel" x="{xs[0] + 4:.1f}" y="{T0 - 6}">Now</text>')
    out.append("</svg>")
    return "".join(out)


def week(nws_periods: list[dict], daily: list[dict], day: date, normals: dict | None,
         ensemble: list[dict] | None = None) -> list[dict]:
    """Seven rows for the range-bar outlook. NWS numbers where NWS has them, model elsewhere.

    Each row also carries the ensemble's spread (the coolest low to the warmest high that the
    middle 80% of members allow), drawn as a faint band behind the bar, so one chart shows both
    the forecast and how sure the models are."""
    rows: dict[str, dict] = {}
    for d in daily:
        if d["time"] < day.isoformat():
            continue
        rows[d["time"]] = {"date": d["time"], "high": round(d["temperature_2m_max"]),
                           "low": round(d["temperature_2m_min"]), "rain": d.get("precipitation_probability_max"),
                           "icon": wmo_icon(d.get("weather_code"), True), "text": WMO_TEXT.get(d.get("weather_code"), ""),
                           "gust": round(d.get("wind_gusts_10m_max") or 0), "source": "model"}
    for p in nws_periods:
        start = p["start"][:10]
        if start not in rows:
            continue
        if p["is_day"]:
            rows[start].update(high=p["temp"], icon=p["icon"], text=p["short"], rain=p.get("pop") or 0, source="NWS")
        else:
            rows[start]["low"] = p["temp"]  # NWS pairs each day with the night that follows it
    days = sorted(rows.values(), key=lambda r: r["date"])[:7]
    if not days:
        return []
    spread = {e["date"]: e for e in ensemble or [] if e.get("low_p10") is not None and e.get("high_p90") is not None}
    for r in days:
        e = spread.get(r["date"])
        if e:
            r["ens_low"], r["ens_high"] = round(e["low_p10"]), round(e["high_p90"])
            r["wet_chance"] = e.get("wet_chance")
    lo = min(min(r["low"], r.get("ens_low", r["low"])) for r in days)
    hi = max(max(r["high"], r.get("ens_high", r["high"])) for r in days)
    span = max(1, hi - lo)
    for r in days:
        d = date.fromisoformat(r["date"])
        r["name"] = "Today" if d == day else d.strftime("%a")
        r["dom"] = d.day
        r["left"] = round((r["low"] - lo) / span * 100, 1)
        r["width"] = max(3.0, round((r["high"] - r["low"]) / span * 100, 1))
        r["grad"] = f"linear-gradient(90deg, {temp_color(r['low'])}, {temp_color(r['high'])})"
        if "ens_low" in r:
            r["ens_left"] = round((r["ens_low"] - lo) / span * 100, 1)
            r["ens_width"] = max(3.0, round((r["ens_high"] - r["ens_low"]) / span * 100, 1))
        if normals:
            r["normal_at"] = round(min(100, max(0, (normals["high"] - lo) / span * 100)), 1)
    return days


def ensemble_chart(days: list[dict], nws_highs: dict[str, int], normal: dict | None) -> str:
    days = [d for d in days if d.get("high_p50") is not None][:7]
    if len(days) < 3:
        return ""
    W, H, L, R, T, B = 760, 230, 44, 18, 26, 196
    values = [v for d in days for v in (d["high_p10"], d["high_p90"], d["low_p10"], d["low_p90"])]
    values += list(nws_highs.values())
    if normal:
        values += [normal["high"], normal["low"]]
    lo, hi = math.floor(min(values) - 3), math.ceil(max(values) + 3)
    step = (W - L - R) / (len(days) - 1)
    xs = [L + i * step for i in range(len(days))]

    def y(v: float) -> float:
        return B - (v - lo) / (hi - lo) * (B - T)

    out = [f'<svg class="chart chart-ensemble" viewBox="0 0 {W} {H}" role="img" '
           f'aria-label="Ensemble range of daily highs and lows">']
    for v in range(int(math.ceil(lo / 10) * 10), hi + 1, 10):
        out.append(f'<line class="c-grid" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                   f'<text class="c-lane" x="0" y="{y(v) + 4:.1f}">{v}°</text>')
    for kind in ("high", "low"):
        band = [(x, y(d[f"{kind}_p90"])) for x, d in zip(xs, days)] + \
               [(x, y(d[f"{kind}_p10"])) for x, d in reversed(list(zip(xs, days)))]
        out.append(f'<path class="c-band {kind}" d="M' + " L".join(f"{a:.1f},{b:.1f}" for a, b in band) + ' Z"/>')
        out.append(f'<path class="c-median {kind} draw" pathLength="1" d="{_smooth([(x, y(d[f"{kind}_p50"])) for x, d in zip(xs, days)])}"/>')
    if normal:
        for v in (normal["high"], normal["low"]):
            out.append(f'<line class="c-normal" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
    for x, d in zip(xs, days):
        dt = date.fromisoformat(d["date"])
        out.append(f'<text class="c-axis" x="{x:.1f}" y="{H - 6}">{dt:%a}</text>')
        out.append(f'<text class="c-val small" x="{x:.1f}" y="{y(d["high_p90"]) - 6:.1f}">{round(d["high_p50"])}°</text>')
        if d["date"] in nws_highs:
            out.append(f'<circle class="c-official" cx="{x:.1f}" cy="{y(nws_highs[d["date"]]):.1f}" r="4"/>')
    out.append("</svg>")
    return "".join(out)


def tide_chart(events: list[dict], day: date, now_local: datetime) -> str:
    if not events or len(events) < 3:
        return ""
    start = datetime(day.year, day.month, day.day)
    end = start + timedelta(hours=30)
    pts = [(datetime.fromisoformat(e["time"]), e["ft"], e["type"]) for e in events]
    W, H, L, R, T, B = 760, 176, 14, 14, 30, 140
    heights = [p[1] for p in pts]
    lo, hi = min(heights) - 0.6, max(heights) + 0.6

    def x(t: datetime) -> float:
        return L + (t - start).total_seconds() / (end - start).total_seconds() * (W - L - R)

    def y(v: float) -> float:
        return B - (v - lo) / (hi - lo) * (B - T)

    curve = []
    t = start
    while t <= end:
        prev = max((p for p in pts if p[0] <= t), key=lambda p: p[0], default=None)
        nxt = min((p for p in pts if p[0] > t), key=lambda p: p[0], default=None)
        if prev and nxt:
            f = (t - prev[0]).total_seconds() / (nxt[0] - prev[0]).total_seconds()
            v = (prev[1] + nxt[1]) / 2 + (prev[1] - nxt[1]) / 2 * math.cos(math.pi * f)
            curve.append((x(t), y(v)))
        t += timedelta(minutes=20)
    if len(curve) < 3:
        return ""
    out = [f'<svg class="chart chart-tide" viewBox="0 0 {W} {H}" role="img" aria-label="Tide curve, Boston Harbor">']
    area = f"M{curve[0][0]:.1f},{B} " + " ".join(f"L{a:.1f},{b:.1f}" for a, b in curve) + f" L{curve[-1][0]:.1f},{B} Z"
    out.append(f'<path class="c-water" d="{area}"/>')
    out.append(f'<path class="c-tide draw" pathLength="1" d="M' + " L".join(f"{a:.1f},{b:.1f}" for a, b in curve) + '"/>')
    for when, ft, kind in pts:
        if start <= when <= end:
            label = f"{'High' if kind == 'high' else 'Low'} {ft:.1f} ft · {_hour_label(when)[:-1]}:{when:%M}{_hour_label(when)[-1]}"
            dy = -9 if kind == "high" else 18
            out.append(f'<circle class="c-dot" cx="{x(when):.1f}" cy="{y(ft):.1f}" r="3"/>'
                       f'<text class="c-val small" x="{x(when):.1f}" y="{y(ft) + dy:.1f}">{escape(label)}</text>')
    for hour in (0, 6, 12, 18, 24):
        t = start + timedelta(hours=hour)
        anchor = ' style="text-anchor:start"' if hour == 0 else ""
        out.append(f'<text class="c-axis" x="{x(t):.1f}" y="{H - 6}"{anchor}>{"midnight" if hour in (0, 24) else _hour_label(t)}</text>')
    now_naive = now_local.replace(tzinfo=None)
    if start <= now_naive <= end:
        out.append(f'<line class="c-now" x1="{x(now_naive):.1f}" x2="{x(now_naive):.1f}" y1="{T - 12}" y2="{B}"/>')
    out.append("</svg>")
    return "".join(out)


def anomaly_spark(values: list[float]) -> str:
    if len(values) < 10:
        return ""
    W, H, P = 320, 84, 6
    lo, hi = min(min(values), 0) - 0.05, max(max(values), 0) + 0.05

    def y(v: float) -> float:
        return H - P - (v - lo) / (hi - lo) * (H - 2 * P)

    step = (W - 2 * P) / (len(values) - 1)
    pts = [(P + i * step, y(v)) for i, v in enumerate(values)]
    zero = y(0)
    area = f"M{pts[0][0]:.1f},{zero:.1f} " + " ".join(f"L{a:.1f},{b:.1f}" for a, b in pts) + f" L{pts[-1][0]:.1f},{zero:.1f} Z"
    return (f'<svg class="chart chart-spark" viewBox="0 0 {W} {H}" role="img" aria-label="Daily global temperature anomaly, last {len(values)} days">'
            f'<line class="c-rule" x1="{P}" x2="{W - P}" y1="{zero:.1f}" y2="{zero:.1f}"/>'
            f'<path class="c-anom-area" d="{area}"/>'
            f'<path class="c-anom draw" pathLength="1" d="M' + " L".join(f"{a:.1f},{b:.1f}" for a, b in pts) + '"/>'
            f'<circle class="c-dot" cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="3.5"/></svg>')
