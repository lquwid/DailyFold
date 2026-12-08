"""One-time asset build: the app icons (a page with a center crease, an italic F, and the
section stripe). Uses Bodoni Moda from Google Fonts; falls back to Georgia if offline.

    python scripts/make_icons.py
"""
from __future__ import annotations

import io
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "dailyfold" / "render" / "static" / "icons"
FONT_URL = "https://github.com/google/fonts/raw/main/ofl/bodonimoda/BodoniModa-Italic%5Bopsz%2Cwght%5D.ttf"
PAPER, INK, CREASE = (241, 242, 238), (21, 24, 27), (196, 201, 198)
STRIPE = [(10, 74, 176), (0, 119, 58), (196, 39, 27), (166, 88, 0), (123, 42, 108)]


def font(size: int) -> ImageFont.FreeTypeFont:
    try:
        data = urllib.request.urlopen(FONT_URL, timeout=20).read()
        f = ImageFont.truetype(io.BytesIO(data), size)
        try:
            f.set_variation_by_axes([18, 760])  # opsz, wght: sturdier hairlines at icon sizes
        except Exception:
            pass
        return f
    except Exception:
        return ImageFont.truetype("georgiaz.ttf", size)


def draw(size: int, inset: float) -> Image.Image:
    scale = 4  # supersample, then downsize for clean edges
    s = size * scale
    img = Image.new("RGB", (s, s), (0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(s * inset)
    page = (pad, pad, s - pad, s - pad)
    d.rounded_rectangle(page, radius=int(s * 0.07), fill=PAPER)
    cx = s // 2
    d.line([(cx, page[1] + int(s * 0.04)), (cx, page[3] - int(s * 0.04))], fill=CREASE, width=max(2, s // 160))
    f = font(int((page[3] - page[1]) * 0.78))
    box = d.textbbox((0, 0), "F", font=f)
    tw, th = box[2] - box[0], box[3] - box[1]
    d.text((cx - tw / 2 - box[0], page[1] + (page[3] - page[1]) * 0.44 - th / 2 - box[1]), "F", font=f, fill=INK)
    bar_h = int((page[3] - page[1]) * 0.085)
    y0 = page[3] - int((page[3] - page[1]) * 0.15)
    x0, x1 = page[0] + int(s * 0.08), page[2] - int(s * 0.08)
    seg = (x1 - x0) / len(STRIPE)
    for i, color in enumerate(STRIPE):
        d.rectangle([x0 + i * seg, y0, x0 + (i + 1) * seg, y0 + bar_h], fill=color)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    draw(192, 0.08).save(OUT / "icon-192.png")
    draw(512, 0.08).save(OUT / "icon-512.png")
    draw(512, 0.17).save(OUT / "maskable-512.png")  # keeps the mark inside the maskable safe zone
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
