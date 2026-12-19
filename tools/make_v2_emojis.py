#!/usr/bin/env python3
"""Top up emojis to 600 static + 400 animated, same neon badge style.
Glyphs: Font Awesome Free (CC BY 4.0). Existing files never overwritten."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from make_custom_emojis import STATIC, ANIM, S, badge, glyph_layer, sparkles
from make_more_emojis import animate
from PIL import Image

PALETTE = [((124,58,237),(34,211,238)),((236,72,153),(249,115,22)),
 ((34,197,94),(132,204,22)),((59,130,246),(168,85,247)),
 ((250,204,21),(239,68,68)),((20,184,166),(59,130,246)),
 ((249,115,22),(250,204,21)),((14,165,233),(34,197,94)),
 ((244,63,94),(168,85,247)),((99,102,241),(56,189,248)),
 ((16,185,129),(250,204,21)),((217,119,6),(236,72,153))]
# category keys needed by V2 help
PRIORITY = {"leveling":"star","applications":"clipboard-list",
 "suggestions":"lightbulb","modmail":"envelope-open-text",
 "tempvoice":"headset","invites":"link","ownerpanel":"crown",
 "tools":"toolbox","music":"music"}

def main():
    meta = json.loads(Path("/tmp/fa-icons.json").read_text())
    existing = {p.stem.removeprefix("fery_") for p in STATIC.glob("*.png")}
    need_static = 600 - len(existing)
    candidates = []
    for key, icon in PRIORITY.items():
        if key not in existing:
            candidates.append((key, icon))
    for name, data in sorted(meta.items()):
        if "solid" not in data.get("styles", []):
            continue
        key = name.replace("-", "_")
        if key in existing or len(key) > 24:
            continue
        candidates.append((key, name))
    made = 0
    for key, icon in candidates:
        if made >= need_static:
            break
        data = meta.get(icon)
        if not data:
            continue
        code = int(data["unicode"], 16)
        c1, c2 = PALETTE[made % len(PALETTE)]
        img = badge(c1, c2, 1.0)
        img.alpha_composite(glyph_layer(S, chr(code), c2))
        img = sparkles(img, c2, made)
        img.resize((128, 128), Image.LANCZOS).save(
            STATIC / f"fery_{key}.png", optimize=True)
        made += 1
    print("static made", made, "total", len(list(STATIC.glob('*.png'))))
    anim_existing = {p.stem.removeprefix("fery_") for p in ANIM.glob("*.gif")}
    need_anim = 400 - len(anim_existing)
    made_a = 0
    for png in sorted(STATIC.glob("*.png")):
        if made_a >= need_anim:
            break
        key = png.stem.removeprefix("fery_")
        if key in anim_existing or len(key) > 26:
            continue
        animate(png, ANIM / f"fery_{key}.gif", seed=made_a % 7)
        made_a += 1
    print("animated made", made_a, "total", len(list(ANIM.glob('*.gif'))))

if __name__ == "__main__":
    main()
