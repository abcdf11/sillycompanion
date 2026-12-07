"""Draw the SillyCompanion app icon (an original mark: a speech-bubble companion with a sparkle).

Renders a 1024x1024 master at 4x supersampling with Pillow, then
`npx tauri icon apps/desktop/src-tauri/icons/source/icon-1024.png` (run from apps/desktop)
produces every platform size. Colours follow the Studio theme in styles.css.

    ./sidecar/.venv/Scripts/python.exe tools/make_icon.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps" / "desktop" / "src-tauri" / "icons" / "source" / "icon-1024.png"
SIZE = 1024
SS = 4  # supersampling factor
S = SIZE * SS


def px(v: float) -> int:
    return round(v * SS)


def vertical_gradient(size: tuple[int, int], top: tuple[int, ...], bottom: tuple[int, ...]) -> Image.Image:
    w, h = size
    column = Image.new("RGBA", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        column.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return column.resize((w, h))


def mask_rounded(box: tuple[float, float, float, float], radius: float) -> Image.Image:
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(tuple(px(v) for v in box), radius=px(radius), fill=255)
    return mask


def fill(canvas: Image.Image, mask: Image.Image, paint: Image.Image | tuple[int, ...]) -> None:
    layer = paint if isinstance(paint, Image.Image) else Image.new("RGBA", (S, S), paint)
    canvas.alpha_composite(Image.composite(layer, Image.new("RGBA", (S, S), (0, 0, 0, 0)), mask))


def star(cx: float, cy: float, r: float, waist: float = 0.22) -> list[tuple[int, int]]:
    """Four-pointed sparkle (the Studio's ✦ mark)."""
    points = []
    for i in range(8):
        angle = -math.pi / 2 + i * math.pi / 4
        rr = r if i % 2 == 0 else r * waist
        points.append((px(cx + rr * math.cos(angle)), px(cy + rr * math.sin(angle))))
    return points


def main() -> None:
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Midnight squircle tile with a faint lavender rim.
    tile_box = (56, 56, 968, 968)
    tile = mask_rounded(tile_box, 228)
    fill(canvas, tile, vertical_gradient((S, S), (49, 38, 74, 255), (16, 14, 28, 255)))
    rim = ImageChops.subtract(tile, mask_rounded((62, 62, 962, 962), 222))
    fill(canvas, rim, (206, 188, 244, 70))

    # Soft glow behind the bubble.
    glow = Image.new("L", (S, S), 0)
    ImageDraw.Draw(glow).ellipse(tuple(px(v) for v in (200, 230, 830, 800)), fill=120)
    glow = glow.filter(ImageFilter.GaussianBlur(px(70)))
    fill(canvas, ImageChops.multiply(glow, tile), (193, 174, 239, 255))

    # Speech bubble body + tail.
    bubble = mask_rounded((196, 244, 828, 724), 200)
    ImageDraw.Draw(bubble).polygon([(px(318), px(660)), (px(262), px(858)), (px(482), px(702))], fill=255)
    shadow = bubble.filter(ImageFilter.GaussianBlur(px(18)))
    shadow = ImageChops.offset(shadow, 0, px(18))
    fill(canvas, ImageChops.multiply(shadow, tile), (8, 6, 16, 150))
    fill(canvas, bubble, vertical_gradient((S, S), (232, 222, 255, 255), (178, 154, 232, 255)))

    draw = ImageDraw.Draw(canvas)
    ink = (28, 20, 49, 255)

    # Blush.
    blush = Image.new("L", (S, S), 0)
    bd = ImageDraw.Draw(blush)
    for cx in (372, 652):
        bd.ellipse(tuple(px(v) for v in (cx - 50, 548, cx + 50, 590)), fill=190)
    fill(canvas, blush.filter(ImageFilter.GaussianBlur(px(8))), (255, 128, 178, 255))

    # Eyes with highlights.
    for cx in (420, 604):
        draw.ellipse(tuple(px(v) for v in (cx - 34, 432, cx + 34, 532)), fill=ink)
        draw.ellipse(tuple(px(v) for v in (cx - 18, 448, cx + 4, 470)), fill=(255, 255, 255, 255))
        draw.ellipse(tuple(px(v) for v in (cx + 8, 496, cx + 18, 506)), fill=(255, 255, 255, 220))

    # Small happy mouth.
    draw.arc(tuple(px(v) for v in (478, 520, 546, 588)), start=20, end=160, fill=ink, width=px(12))

    # Sparkles (✦) at the top right.
    draw.polygon(star(792, 238, 112), fill=(255, 244, 214, 255))
    draw.polygon(star(882, 372, 42), fill=(232, 222, 255, 235))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    canvas.resize((SIZE, SIZE), Image.Resampling.LANCZOS).save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
