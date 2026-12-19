"""Download 50 static + 50 animated emojis from open-license sources.

Static: Twemoji (CC-BY 4.0) via jsDelivr. Animated: Google Noto animated
emoji (Apache 2.0) via fonts.gstatic.com; Pillow pulse fallback if missing.
Run: python tools/download_emojis.py
"""
from __future__ import annotations

import io
import math
import urllib.request
from pathlib import Path

from PIL import Image

BASE = Path(__file__).resolve().parent.parent
STATIC = BASE / "assets/emojis/static"
ANIMATED = BASE / "assets/emojis/animated"

# asset name -> unicode codepoint (hex, no leading zeros)
EMOJIS = {
    "dot": "26ab", "category": "1f4c2", "main": "1f451", "embed": "1f916",
    "giveaway": "1f381", "utility": "2699", "fun": "1fa84", "conversion": "1f501",
    "discord": "1f4ac", "telegram": "2708", "search": "1f50e", "web": "1f310",
    "media": "2b50", "image": "1f5bc", "games": "1f3ae", "twitch": "1f7e3",
    "lastfm": "1f3a7", "spotify": "1f3b5", "social": "1f465", "ai": "2728",
    "seller": "1f3f7", "wallet": "1f45b", "crypto": "1fa99", "economy": "1f4b0",
    "config": "1f4dc", "crown": "1f934", "gift": "1f380", "tick": "2705",
    "cross": "274c", "star": "1f31f", "heart": "2764", "fire": "1f525",
    "bolt": "26a1", "gem": "1f48e", "coin": "1f7e1", "dollar": "1f4b5",
    "ltc": "1f537", "usdt": "1f4b2", "eth": "1f539", "btc": "1f7e0",
    "rules": "1f4cb", "user": "1f464", "owner": "1f981", "premium": "1f3c6",
    "support": "2753", "announce": "1f4e3", "bug": "1f41b", "shield": "1f6e1",
    "wand": "1f52e", "rocket": "1f680",
}


def fetch(url: str) -> bytes:
    last = None
    for _ in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Fery0zoonBot/2.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except Exception as exc:
            last = exc
    raise last


def animate(img: Image.Image) -> list[Image.Image]:
    frames = []
    for i in range(12):
        scale = 0.9 + 0.1 * math.sin(i / 12 * 2 * math.pi)
        size = int(128 * scale)
        frame = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        frame.alpha_composite(img.resize((size, size), Image.LANCZOS),
                              ((128 - size) // 2, (128 - size) // 2))
        frames.append(frame)
    return frames


def main() -> None:
    STATIC.mkdir(parents=True, exist_ok=True)
    ANIMATED.mkdir(parents=True, exist_ok=True)
    assert len(EMOJIS) == 50
    static_ok = animated_ok = fallback = 0
    for name, code in EMOJIS.items():
        raw = fetch(f"https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/{code}.png")
        img = Image.open(io.BytesIO(raw)).convert("RGBA").resize((128, 128), Image.LANCZOS)
        img.save(STATIC / f"fery_{name}.png", optimize=True)
        static_ok += 1
        try:
            raw_gif = fetch(f"https://fonts.gstatic.com/s/e/notoemoji/latest/{code}/512.gif")
            gif = Image.open(io.BytesIO(raw_gif))
            frames = []
            try:
                while True:
                    frames.append(gif.convert("RGBA").resize((128, 128), Image.LANCZOS))
                    gif.seek(gif.tell() + 1)
            except EOFError:
                pass
            if len(frames) < 2:
                raise ValueError("single frame")
            frames = frames[:: max(1, len(frames) // 24)][:24]
            animated_ok += 1
        except Exception:
            frames = animate(img)
            fallback += 1
        frames[0].save(ANIMATED / f"fery_{name}.gif", save_all=True,
                       append_images=frames[1:], duration=80, loop=0, optimize=True)
    (BASE / "assets/emojis/LICENSES.md").write_text(
        "# Emoji asset licenses\n\n"
        "- Static PNGs: Twemoji by Twitter, CC-BY 4.0 "
        "(https://github.com/twitter/twemoji), downloaded from jsDelivr CDN, resized to 128x128.\n"
        "- Animated GIFs: Google Noto animated emoji, Apache License 2.0 "
        "(https://github.com/googlefonts/noto-emoji), downloaded from fonts.gstatic.com, "
        "resized to 128x128. Any missing animated emoji is a Pillow pulse animation of the static image.\n",
        encoding="utf-8")
    print(f"static {static_ok}/50, animated {animated_ok}/50, fallback-animated {fallback}")


if __name__ == "__main__":
    main()
