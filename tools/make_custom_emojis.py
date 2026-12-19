#!/usr/bin/env python3
"""Generate stylish custom Fery0zoon emojis: neon gradient badge + pro icon glyph.
Icons: Font Awesome Free (CC BY 4.0, https://fontawesome.com/license/free).
Badge/glow/animation: original. Output: 50 static PNG + 50 animated GIF, 128x128.
"""
import math, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "assets/emojis/static"; ANIM = ROOT / "assets/emojis/animated"
FONTS = Path("/tmp/fa-fonts"); FONTS.mkdir(exist_ok=True)
CDN = "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/webfonts/"
for fn in ("fa-solid-900.ttf", "fa-brands-400.ttf"):
    if not (FONTS / fn).exists():
        urllib.request.urlretrieve(CDN + fn, FONTS / fn)

# name: (font, codepoint or letter, gradient colour A, B)
S, B = "fa-solid-900.ttf", "fa-brands-400.ttf"
ICONS = {
 "ai":(S,0xf544,(124,58,237),(34,211,238)), "announce":(S,0xf0a1,(249,115,22),(236,72,153)),
 "bolt":(S,0xf0e7,(250,204,21),(249,115,22)), "btc":(B,0xf15a,(247,147,26),(250,204,21)),
 "bug":(S,0xf188,(34,197,94),(132,204,22)), "category":(S,0xf5fd,(99,102,241),(168,85,247)),
 "coin":(S,0xf51e,(234,179,8),(249,115,22)), "config":(S,0xf1de,(100,116,139),(56,189,248)),
 "conversion":(S,0xf362,(20,184,166),(59,130,246)), "cross":(S,0xf00d,(239,68,68),(190,18,60)),
 "crown":(S,0xf521,(250,204,21),(217,119,6)), "crypto":(S,0xf201,(16,185,129),(34,211,238)),
 "discord":(B,0xf392,(88,101,242),(139,92,246)), "dollar":(S,0xf81d,(34,197,94),(16,185,129)),
 "dot":(S,0xf111,(56,189,248),(99,102,241)), "economy":(S,0xf4d3,(236,72,153),(249,115,22)),
 "embed":(S,0xf121,(59,130,246),(34,211,238)), "eth":(B,0xf42e,(98,126,234),(168,85,247)),
 "fire":(S,0xf06d,(249,115,22),(239,68,68)), "fun":(S,0xf599,(250,204,21),(236,72,153)),
 "games":(S,0xf11b,(168,85,247),(236,72,153)), "gem":(S,0xf3a5,(34,211,238),(59,130,246)),
 "gift":(S,0xf06b,(236,72,153),(168,85,247)), "giveaway":(S,0xf091,(250,204,21),(236,72,153)),
 "heart":(S,0xf004,(244,63,94),(236,72,153)), "image":(S,0xf03e,(14,165,233),(34,197,94)),
 "lastfm":(B,0xf202,(213,16,7),(249,115,22)), "ltc":(None,"Ł",(52,93,169),(56,189,248)),
 "main":(S,0xf015,(99,102,241),(34,211,238)), "media":(S,0xf87c,(168,85,247),(59,130,246)),
 "owner":(S,0xf43f,(250,204,21),(124,58,237)), "premium":(S,0xf559,(217,119,6),(250,204,21)),
 "rocket":(S,0xf135,(239,68,68),(249,115,22)), "rules":(S,0xf70e,(120,113,108),(250,204,21)),
 "search":(S,0xf002,(56,189,248),(99,102,241)), "seller":(S,0xf54e,(16,185,129),(250,204,21)),
 "shield":(S,0xf3ed,(59,130,246),(16,185,129)), "social":(S,0xf0c0,(14,165,233),(168,85,247)),
 "spotify":(B,0xf1bc,(30,215,96),(16,185,129)), "star":(S,0xf005,(250,204,21),(249,115,22)),
 "support":(S,0xf590,(56,189,248),(34,197,94)), "telegram":(B,0xf2c6,(42,171,238),(59,130,246)),
 "tick":(S,0xf00c,(34,197,94),(132,204,22)), "twitch":(B,0xf1e8,(145,70,255),(124,58,237)),
 "usdt":(None,"₮",(38,161,123),(34,211,238)), "user":(S,0xf007,(99,102,241),(56,189,248)),
 "utility":(S,0xf7d9,(100,116,139),(250,204,21)), "wallet":(S,0xf555,(124,58,237),(236,72,153)),
 "wand":(S,0xf72b,(168,85,247),(34,211,238)), "web":(S,0xf0ac,(14,165,233),(34,197,94)),
}
assert len(ICONS) == 50, len(ICONS)
SS = 512  # supersample

def lerp(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def badge(c1, c2, glow=1.0):
    img = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    # outer glow
    g = Image.new("RGBA", (SS, SS), (0, 0, 0, 0)); gd = ImageDraw.Draw(g)
    gd.rounded_rectangle([52, 52, SS-52, SS-52], 120, fill=c1 + (int(150*glow),))
    img.alpha_composite(g.filter(ImageFilter.GaussianBlur(38)))
    # gradient body via mask
    small = Image.new("RGB", (64, 64)); px = small.load()
    for y in range(64):
        for x in range(64): px[x, y] = lerp(c1, c2, (x + y) / 128)
    grad = small.resize((SS, SS), Image.BILINEAR)
    dark = Image.new("RGB", (SS, SS), (13, 16, 32))
    body = Image.blend(dark, grad, 0.42).convert("RGBA")
    mask = Image.new("L", (SS, SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle([58, 58, SS-58, SS-58], 116, fill=255)
    img.paste(body, (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([58, 58, SS-58, SS-58], 116, outline=c2 + (255,), width=13)
    d.rounded_rectangle([82, 82, SS-82, SS-82], 96, outline=(255, 255, 255, 70), width=4)
    # top shine
    shine = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    ImageDraw.Draw(shine).ellipse([90, 40, SS-90, 250], fill=(255, 255, 255, 52))
    shine.putalpha(shine.split()[3].point(lambda a: a))
    img.alpha_composite(Image.composite(shine, Image.new("RGBA", (SS, SS), (0,0,0,0)), mask))
    return img

def glyph_layer(font_file, ch, c2, scale=1.0, dy=0):
    layer = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    size = int(215 * scale)
    font = ImageFont.truetype(str(FONTS / font_file) if font_file else
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    d = ImageDraw.Draw(layer)
    box = d.textbbox((0, 0), ch, font=font)
    x = (SS - (box[2]-box[0]))/2 - box[0]; y = (SS - (box[3]-box[1]))/2 - box[1] + dy
    # coloured glow + white core
    glow = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    ImageDraw.Draw(glow).text((x, y), ch, font=font, fill=c2 + (255,))
    layer.alpha_composite(glow.filter(ImageFilter.GaussianBlur(20)))
    d = ImageDraw.Draw(layer)
    d.text((x, y+7), ch, font=font, fill=(0, 0, 0, 140))
    d.text((x, y), ch, font=font, fill=(255, 255, 255, 255))
    return layer

def sparkles(img, c2, phase=0.0):
    d = ImageDraw.Draw(img)
    for i, (sx, sy, r) in enumerate([(108,120,17),(404,108,13),(420,398,16),(96,392,11)]):
        rr = r * (0.75 + 0.45 * abs(math.sin(phase + i * 1.7)))
        d.polygon([(sx, sy-rr),(sx+rr*0.28, sy-rr*0.28),(sx+rr, sy),(sx+rr*0.28, sy+rr*0.28),
                   (sx, sy+rr),(sx-rr*0.28, sy+rr*0.28),(sx-rr, sy),(sx-rr*0.28, sy-rr*0.28)],
                  fill=(255, 255, 255, 235))
    return img

def render(name, phase=0.0, animated=False):
    font_file, code, c1, c2 = ICONS[name]
    ch = chr(code) if isinstance(code, int) else code
    glow = 0.75 + 0.45 * abs(math.sin(phase)) if animated else 1.0
    img = badge(c1, c2, glow)
    bounce = int(-13 * abs(math.sin(phase))) if animated else 0
    scale = 1.0 + (0.05 * math.sin(phase * 2) if animated else 0)
    img.alpha_composite(glyph_layer(font_file, ch, c2, scale, bounce))
    img = sparkles(img, c2, phase)
    return img.resize((128, 128), Image.LANCZOS)

def main():
    STATIC.mkdir(parents=True, exist_ok=True); ANIM.mkdir(parents=True, exist_ok=True)
    for old in list(STATIC.glob("*")) + list(ANIM.glob("*")): old.unlink()
    for name in ICONS:
        render(name).save(STATIC / f"fery_{name}.png", optimize=True)
        frames = [render(name, phase=i/16*math.pi, animated=True) for i in range(16)]
        frames[0].save(ANIM / f"fery_{name}.gif", save_all=True, append_images=frames[1:],
                       duration=70, loop=0, optimize=True, disposal=2)
    (ROOT / "assets/emojis/LICENSE-ATTRIBUTION.md").write_text(
        "# Emoji attribution\n\nStylish custom badge/glow/animation design: original, made for Fery0zoon.\n"
        "Icon glyphs: Font Awesome Free, CC BY 4.0 — https://fontawesome.com/license/free\n")
    print("done", len(list(STATIC.glob('*.png'))), len(list(ANIM.glob('*.gif'))))

if __name__ == "__main__":
    main()
