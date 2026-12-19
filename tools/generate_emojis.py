"""Generate 50 original static PNG + 50 animated GIF emojis (128x128).

Run: python tools/generate_emojis.py
Assets land in assets/emojis/static and assets/emojis/animated.
"""
from __future__ import annotations

import colorsys
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent.parent
STATIC = BASE / "assets" / "emojis" / "static"
ANIMATED = BASE / "assets" / "emojis" / "animated"

# name -> short glyph drawn on the badge
EMOJI_DEFS: list[tuple[str, str]] = [
    ("dot", "•"), ("category", "≡"), ("main", "♛"), ("embed", "▣"), ("giveaway", "🎁"),
    ("utility", "⚙"), ("fun", "✦"), ("conversion", "⇄"), ("discord", "💬"), ("telegram", "✈"),
    ("search", "⌕"), ("web", "◎"), ("media", "★"), ("image", "▦"), ("games", "♞"),
    ("twitch", "▶"), ("lastfm", "♪"), ("spotify", "♫"), ("social", "☺"), ("ai", "✧"),
    ("seller", "🏷"), ("wallet", "◉"), ("crypto", "₿"), ("economy", "＄"), ("config", "☰"),
    ("crown", "♔"), ("gift", "🎁"), ("tick", "✔"), ("cross", "✘"), ("star", "★"),
    ("heart", "♥"), ("fire", "🔥"), ("bolt", "⚡"), ("gem", "◆"), ("coin", "●"),
    ("dollar", "＄"), ("ltc", "Ł"), ("usdt", "₮"), ("eth", "Ξ"), ("btc", "₿"),
    ("rules", "§"), ("user", "☺"), ("owner", "♛"), ("premium", "♕"), ("support", "?"),
    ("announce", "📣"), ("bug", "✚"), ("shield", "⛨"), ("wand", "✦"), ("rocket", "▲"),
]


def _font(size: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _color(index: int, shift: float = 0.0):
    r, g, b = colorsys.hsv_to_rgb((index / len(EMOJI_DEFS) + shift) % 1.0, 0.72, 0.95)
    return (int(r * 255), int(g * 255), int(b * 255))


def _badge(index: int, glyph: str, scale: float = 1.0, shift: float = 0.0,
           rotate: float = 0.0) -> Image.Image:
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(64 - 56 * scale)
    d.rounded_rectangle([pad, pad, 128 - pad, 128 - pad], radius=30, fill=_color(index, shift) + (255,))
    d.rounded_rectangle([pad, pad, 128 - pad, 128 - pad], radius=30, outline=(255, 255, 255, 220), width=4)
    glyph = glyph if len(glyph) <= 2 else glyph[:1]
    f = _font(58 if len(glyph) == 1 else 44)
    box = d.textbbox((0, 0), glyph, font=f)
    d.text(((128 - (box[2] - box[0])) / 2 - box[0], (128 - (box[3] - box[1])) / 2 - box[1]),
           glyph, font=f, fill=(255, 255, 255, 255))
    if rotate:
        img = img.rotate(rotate, resample=Image.BICUBIC, center=(64, 64))
    return img


def main() -> None:
    STATIC.mkdir(parents=True, exist_ok=True)
    ANIMATED.mkdir(parents=True, exist_ok=True)
    assert len(EMOJI_DEFS) == 50, len(EMOJI_DEFS)
    for i, (name, glyph) in enumerate(EMOJI_DEFS):
        _badge(i, glyph).save(STATIC / f"fery_{name}.png")
        frames = []
        for f in range(12):
            t = f / 12
            scale = 0.92 + 0.08 * math.sin(t * 2 * math.pi)
            frames.append(_badge(i, glyph, scale=scale, shift=t * 0.08,
                                 rotate=6 * math.sin(t * 2 * math.pi)).convert("RGB"))
        frames[0].save(ANIMATED / f"fery_{name}.gif", save_all=True,
                       append_images=frames[1:], duration=80, loop=0, optimize=True)
    print(f"Wrote {len(EMOJI_DEFS)} static + {len(EMOJI_DEFS)} animated emojis")


if __name__ == "__main__":
    main()
