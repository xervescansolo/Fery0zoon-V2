#!/usr/bin/env python3
"""Generate 120 extra stylish custom emojis for the professional
categories (moderation, automod, antinuke, logging, tickets, voice,
automations, afk). Same neon-badge style as make_custom_emojis.py.
Icon glyphs: Font Awesome Free (CC BY 4.0). Output: static PNG 128x128
in assets/emojis/static (existing files are never overwritten).
"""
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from make_custom_emojis import ICONS, STATIC, S, B, badge, glyph_layer, sparkles  # noqa: E402
from PIL import Image  # noqa: E402

PALETTE = [((124, 58, 237), (34, 211, 238)), ((236, 72, 153), (249, 115, 22)),
           ((34, 197, 94), (132, 204, 22)), ((59, 130, 246), (168, 85, 247)),
           ((250, 204, 21), (239, 68, 68)), ((20, 184, 166), (59, 130, 246)),
           ((249, 115, 22), (250, 204, 21)), ((14, 165, 233), (34, 197, 94)),
           ((244, 63, 94), (168, 85, 247)), ((99, 102, 241), (56, 189, 248)),
           ((16, 185, 129), (250, 204, 21)), ((217, 119, 6), (236, 72, 153))]

# Custom key -> Font Awesome icon name (solid). Category keys first.
NEW = {
    "afk": "moon", "moderation": "hammer", "automod": "robot",
    "antinuke": "shield-halved", "logging": "scroll", "tickets": "ticket",
    "voice": "headset", "automations": "gears",
    "ticket": "ticket", "headset": "headset", "robot": "robot",
    "shield_halved": "shield-halved", "scroll": "scroll", "gears": "gears",
    "broom": "broom", "thumbtack": "thumbtack", "door_open": "door-open",
    "door_closed": "door-closed", "circle_exclamation": "circle-exclamation",
    "clipboard_list": "clipboard-list", "clipboard_check": "clipboard-check",
    "list_check": "list-check", "user_slash": "user-slash",
    "user_lock": "user-lock", "user_shield": "user-shield",
    "users_gear": "users-gear", "user_pen": "user-pen",
    "user_minus": "user-minus", "user_clock": "user-clock",
    "microphone_slash": "microphone-slash", "video_slash": "video-slash",
    "phone_slash": "phone-slash", "comment_slash": "comment-slash",
    "envelope_open": "envelope-open", "ticket_simple": "ticket-simple",
    "volume_low": "volume-low", "volume_off": "volume-off",
    "phone_volume": "phone-volume", "tower_broadcast": "tower-broadcast",
    "walkie_talkie": "walkie-talkie", "unlock_keyhole": "unlock-keyhole",
    "right_to_bracket": "right-to-bracket",
    "right_from_bracket": "right-from-bracket", "hand": "hand",
    "hands": "hands", "handshake": "handshake",
    "bell_concierge": "bell-concierge", "wand_magic_sparkles": "wand-magic-sparkles",
    "recycle": "recycle", "filter": "filter",
    "magnifying_glass": "magnifying-glass", "binoculars": "binoculars",
    "glasses": "glasses", "mask": "mask", "microchip": "microchip",
    "server": "server", "database": "database", "network_wired": "network-wired",
    "sitemap": "sitemap", "diagram_project": "diagram-project",
    "code_branch": "code-branch", "code": "code", "terminal": "terminal",
    "screwdriver_wrench": "screwdriver-wrench", "wrench": "wrench",
    "plug": "plug", "power_off": "power-off", "toggle_on": "toggle-on",
    "toggle_off": "toggle-off", "sliders": "sliders", "list_ol": "list-ol",
    "list_ul": "list-ul", "xmark": "xmark", "eraser": "eraser",
    "rotate": "rotate", "rotate_left": "rotate-left",
    "rotate_right": "rotate-right", "arrows_rotate": "arrows-rotate",
    "repeat": "repeat", "shuffle": "shuffle", "play": "play",
    "pause": "pause", "stop": "stop", "forward": "forward",
    "backward": "backward", "circle_play": "circle-play",
    "circle_pause": "circle-pause", "circle_stop": "circle-stop",
    "record_vinyl": "record-vinyl", "compact_disc": "compact-disc",
    "satellite_dish": "satellite-dish", "chart_line": "chart-line",
    "chart_column": "chart-column", "ranking_star": "ranking-star",
    "trophy": "trophy", "award": "award", "coins": "coins",
    "money_bill": "money-bill", "piggy_bank": "piggy-bank",
    "hand_holding_heart": "hand-holding-heart", "people_group": "people-group",
    "people_roof": "people-roof", "person": "person", "user_group": "user-group",
    "users": "users", "child": "child", "baby": "baby",
    "biohazard": "biohazard", "radiation": "radiation", "virus": "virus",
    "shield_virus": "shield-virus", "hat_wizard": "hat-wizard",
    "book": "book", "map_pin": "map-pin", "globe": "globe",
    "earth_asia": "earth-asia", "language": "language", "bold": "bold",
    "italic": "italic", "underline": "underline", "link_slash": "link-slash",
    "percent": "percent", "asterisk": "asterisk", "question": "question",
    "exclamation": "exclamation", "info": "info", "stamp": "stamp",
    "signature": "signature", "id_card": "id-card",
    "address_card": "address-card", "file_contract": "file-contract",
    "clock_rotate_left": "clock-rotate-left", "handcuffs": "handcuffs",
    "person_walking": "person-walking", "crown2": "crown",
    "gem2": "gem", "fire2": "fire", "bolt2": "bolt", "star2": "star",
    "heart2": "heart", "shield2": "shield", "key2": "key", "lock2": "lock",
}


def load_metadata():
    cache = Path("/tmp/fa-icons.json")
    if not cache.exists():
        urllib.request.urlretrieve(
            "https://raw.githubusercontent.com/FortAwesome/Font-Awesome/6.x/"
            "metadata/icons.json", cache)
    return json.loads(cache.read_text())


def main():
    meta = load_metadata()
    STATIC.mkdir(parents=True, exist_ok=True)
    existing = {p.stem.removeprefix("fery_") for p in STATIC.glob("*.png")}
    made, skipped = [], []
    for name, fa in NEW.items():
        if name in existing or name in ICONS:
            skipped.append(f"{name} (already exists)")
            continue
        info = meta.get(fa)
        if not info or "solid" not in info.get("styles", []):
            skipped.append(f"{name} (no solid FA icon {fa})")
            continue
        c1, c2 = PALETTE[len(made) % len(PALETTE)]
        ICONS[name] = (S, int(info["unicode"], 16), c1, c2)
        img = badge(c1, c2, 1.0)
        img.alpha_composite(glyph_layer(S, chr(int(info["unicode"], 16)), c2))
        img = sparkles(img, c2)
        img.resize((128, 128), Image.LANCZOS).save(
            STATIC / f"fery_{name}.png", optimize=True)
        made.append(name)
    print(f"made {len(made)} new emojis; skipped: {skipped}")
    print("static total:", len(list(STATIC.glob('*.png'))))


if __name__ == "__main__":
    main()
