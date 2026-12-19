#!/usr/bin/env python3
"""Add 150 more stylish custom emojis (total 200 static + 200 animated).
Same neon-badge style as make_custom_emojis.py. Icon glyphs: Font Awesome Free
(CC BY 4.0). Names validated against Font Awesome metadata; letters/numbers/
coin tickers are original letter badges.
"""
import json, math, string, sys, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from make_custom_emojis import ICONS, render, STATIC, ANIM, S, B
from PIL import Image, ImageDraw

PALETTE = [((124,58,237),(34,211,238)),((236,72,153),(249,115,22)),((34,197,94),(132,204,22)),
 ((59,130,246),(168,85,247)),((250,204,21),(239,68,68)),((20,184,166),(59,130,246)),
 ((249,115,22),(250,204,21)),((14,165,233),(34,197,94)),((244,63,94),(168,85,247)),
 ((99,102,241),(56,189,248)),((16,185,129),(250,204,21)),((217,119,6),(236,72,153))]

# Font Awesome icon names (solid unless in BRANDS)
EXTRA = """circle-check circle-xmark triangle-exclamation circle-info circle-question bell bell-slash
eye eye-slash lock lock-open key ban thumbs-up thumbs-down hand-point-right arrow-right arrow-left
arrow-up arrow-down chevron-right chevron-left plus minus check-double list calendar clock
hourglass-half stopwatch location-dot map compass bookmark tag tags link paperclip folder
folder-open file file-lines download upload share-nodes copy clipboard trash pen pen-to-square
gear hammer toolbox lightbulb battery-full wifi signal volume-high volume-xmark microphone camera
video film music guitar drum podcast radio tv display laptop mobile-screen keyboard mouse print
envelope message comments comment-dots inbox paper-plane at hashtag quote-left font palette brush
pen-nib shapes cube cubes puzzle-piece dice chess medal certificate graduation-cap book-open
newspaper flask atom dna microscope calculator chart-bar chart-pie chart-area arrow-trend-up
arrow-trend-down scale-balanced gavel landmark building cart-shopping bag-shopping credit-card
money-bill-wave hand-holding-dollar vault user-plus user-check user-xmark user-gear user-astronaut
user-ninja user-secret face-grin-hearts face-sad-tear face-angry face-surprise face-smile-wink ghost
skull dragon cat dog paw fish dove frog spider plane car bus train ship bicycle motorcycle
helicopter satellite earth-americas sun moon cloud cloud-rain snowflake umbrella rainbow leaf tree
seedling apple-whole pizza-slice burger mug-hot cake-candles candy-cane water droplet wind tornado
volcano mountain beach-umbrella tent heart-pulse heart-crack star-half-stroke chess-queen chess-rook
chess-knight chess-pawn chess-bishop crosshairs bullseye bomb explosion gun hand-fist dumbbell futbol
basketball baseball dice-five dice-six spade club diamond heart-circle-check shield-heart
magnifying-glass-chart sack-xmark coins-hand""".split()
BRANDS = set("github gitlab youtube instagram tiktok x-twitter facebook whatsapp telegram-plane discord-alt".split())
# brand icons that exist in FA free brands
EXTRA += ["github", "youtube", "instagram", "tiktok", "facebook", "whatsapp", "x-twitter", "twitch-alt"]
LETTERS = [(f"letter_{c}", c.upper()) for c in string.ascii_lowercase]
NUMBERS = [(f"num_{d}", d) for d in string.digits]
COINS = [("sol","◎"),("xrp","X"),("doge","Ð"),("ada","₳"),("avax","A"),("bnb","B"),("ton","◈"),("usdc","$")]

def load_metadata():
    cache = Path("/tmp/fa-icons.json")
    if not cache.exists():
        urllib.request.urlretrieve(
            "https://raw.githubusercontent.com/FortAwesome/Font-Awesome/6.x/metadata/icons.json", cache)
    return json.loads(cache.read_text())

def build_extra():
    meta = load_metadata(); out = {}; skipped = []
    items = []
    for fa in EXTRA:
        info = meta.get(fa)
        if not info:
            skipped.append(fa); continue
        styles = info.get("styles", [])
        if "brands" in styles and "solid" not in styles:
            font = B
        elif "solid" in styles:
            font = S
        else:
            skipped.append(fa); continue
        items.append((fa.replace("-", "_"), font, int(info["unicode"], 16)))
    for name, ch in LETTERS + NUMBERS + COINS:
        items.append((name, None, ch))
    # de-dupe vs existing + each other, take exactly 150
    seen = set(ICONS)
    for name, font, code in items:
        if name in seen:
            continue
        seen.add(name)
        c1, c2 = PALETTE[len(out) % len(PALETTE)]
        out[name] = (font, code, c1, c2)
        if len(out) == 150:
            break
    print("extra:", len(out), "skipped-invalid:", skipped)
    assert len(out) == 150, f"only {len(out)} extra icons"
    return out

def animate(static_path, out_path, seed):
    base = Image.open(static_path).convert("RGBA")
    frames = []
    for i in range(16):
        ph = i / 16 * math.pi
        scale = 0.93 + 0.07 * abs(math.sin(ph))
        size = int(128 * scale)
        im = base.resize((size, size), Image.LANCZOS)
        frame = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        frame.alpha_composite(im, ((128-size)//2, (128-size)//2 - int(3*abs(math.sin(ph)))))
        d = ImageDraw.Draw(frame)
        alpha = int(90 + 140 * abs(math.sin(ph)))
        d.rounded_rectangle([5, 5, 122, 122], 30, outline=(255, 255, 255, alpha), width=2)
        for j, (sx, sy) in enumerate([(18,20),(110,16),(114,108),(14,104)]):
            r = 4 + 3 * abs(math.sin(ph + j + seed))
            d.polygon([(sx,sy-r),(sx+r*.3,sy-r*.3),(sx+r,sy),(sx+r*.3,sy+r*.3),
                       (sx,sy+r),(sx-r*.3,sy+r*.3),(sx-r,sy),(sx-r*.3,sy-r*.3)],
                      fill=(255,255,255,230))
        frames.append(frame)
    frames[0].save(out_path, save_all=True, append_images=frames[1:], duration=70,
                   loop=0, optimize=True, disposal=2)

def main():
    extra = build_extra()
    ICONS.update(extra)
    for i, name in enumerate(extra):
        sp = STATIC / f"fery_{name}.png"
        render(name).save(sp, optimize=True)
        animate(sp, ANIM / f"fery_{name}.gif", seed=i % 7)
    print("totals:", len(list(STATIC.glob('*.png'))), len(list(ANIM.glob('*.gif'))))

if __name__ == "__main__":
    main()
