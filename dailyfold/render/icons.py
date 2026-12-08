"""Animated weather icons as inline SVG. Motion and color live in fold.css (.wx rules)."""
from __future__ import annotations

from markupsafe import Markup

_CLOUD = "M19 48h27.5a10.5 10.5 0 0 0 1.6-20.9 15 15 0 0 0-28.9-3.6A12.4 12.4 0 0 0 19 48z"
_SMALL_CLOUD = "M24 50h22a8.5 8.5 0 0 0 1.3-16.9 12 12 0 0 0-23.1-2.9A9.9 9.9 0 0 0 24 50z"
_RAYS = "".join(
    f'<line class="ray" x1="32" y1="{32 - 16}" x2="32" y2="{32 - 21}" transform="rotate({a} 32 32)"/>'
    for a in range(0, 360, 45)
)
_SUN = f'<g class="rays">{_RAYS}</g><circle class="sun" cx="32" cy="32" r="10"/>'
_MOON = '<path class="moon" d="M38 12a19 19 0 1 0 14 31A16 16 0 0 1 38 12z"/>'
_STARS = ('<circle class="star" cx="14" cy="16" r="1.4"/><circle class="star s2" cx="20" cy="40" r="1.1"/>'
          '<circle class="star s3" cx="10" cy="28" r="0.9"/>')


def _drops(kind: str, count: int = 3) -> str:
    xs = [24, 33, 42][:count]
    if kind == "rain":
        return "".join(f'<line class="drop d{i}" x1="{x}" y1="51" x2="{x - 2}" y2="57"/>' for i, x in enumerate(xs))
    if kind == "snow":
        return "".join(f'<circle class="flake d{i}" cx="{x}" cy="54" r="2.2"/>' for i, x in enumerate(xs))
    return ('<line class="drop d0" x1="25" y1="51" x2="23" y2="57"/><circle class="flake d1" cx="34" cy="54" r="2.2"/>'
            '<line class="drop d2" x1="43" y1="51" x2="41" y2="57"/>')


ICONS = {
    "clear-day": _SUN,
    "clear-night": _MOON + _STARS,
    "partly-day": f'<g transform="translate(-8 -8) scale(.85)">{_SUN}</g><g class="drift"><path class="cloud" d="{_SMALL_CLOUD}"/></g>',
    "partly-night": f'<g transform="translate(-6 -6) scale(.8)">{_MOON}</g><g class="drift"><path class="cloud" d="{_SMALL_CLOUD}"/></g>',
    "cloudy": f'<g class="drift slow" transform="translate(9 -9) scale(.7)"><path class="cloud back" d="{_CLOUD}"/></g>'
              f'<g class="drift"><path class="cloud" d="{_CLOUD}"/></g>',
    "fog": f'<path class="cloud back" d="{_CLOUD}" transform="translate(0 -6)"/>'
           '<g class="fog"><line x1="12" y1="47" x2="44" y2="47"/><line class="f2" x1="18" y1="53" x2="52" y2="53"/>'
           '<line x1="10" y1="59" x2="40" y2="59"/></g>',
    "drizzle": f'<g class="drift"><path class="cloud" d="{_CLOUD}" transform="translate(0 -4)"/></g>' + _drops("rain", 2),
    "rain": f'<g class="drift"><path class="cloud" d="{_CLOUD}" transform="translate(0 -4)"/></g>' + _drops("rain"),
    "thunder": f'<g class="drift"><path class="cloud" d="{_CLOUD}" transform="translate(0 -4)"/></g>'
               '<path class="bolt" d="M33 44l-7 11h6l-3 9 10-13h-6l4-7z"/>' + _drops("rain", 1),
    "snow": f'<g class="drift"><path class="cloud" d="{_CLOUD}" transform="translate(0 -4)"/></g>' + _drops("snow"),
    "sleet": f'<g class="drift"><path class="cloud" d="{_CLOUD}" transform="translate(0 -4)"/></g>' + _drops("mix"),
    "wind": '<g class="gust"><path d="M8 24h30a6 6 0 1 0-6-6"/><path class="w2" d="M8 34h42a7 7 0 1 1-7 7"/>'
            '<path class="w3" d="M8 44h22"/></g>',
    "tropical": '<g class="spin"><path class="storm" d="M32 22c9 0 15 6 15 14M32 42c-9 0-15-6-15-14"/>'
                '<circle class="eye" cx="32" cy="32" r="5"/></g>',
}


def icon(key: str | None, size: str = "m", label: str | None = None) -> Markup:
    body = ICONS.get(key or "", ICONS["cloudy"])
    aria = f'role="img" aria-label="{label}"' if label else 'aria-hidden="true"'
    return Markup(f'<svg class="wx wx-{size} wx-{key}" viewBox="0 0 64 64" {aria}>{body}</svg>')
