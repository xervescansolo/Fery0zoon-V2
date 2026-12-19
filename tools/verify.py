"""Offline verification: registry, assets, DB, pure functions. No token needed.

Run: python tools/verify.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fery-verify-"))
os.environ.setdefault("SYNC_ON_START", "0")


async def main() -> int:
    from PIL import Image

    from core import utils
    from core.db import Database
    from handler import load_all
    from main import build_bot

    failures = []

    static = sorted((BASE / "assets/emojis/static").glob("*.png"))
    animated = sorted((BASE / "assets/emojis/animated").glob("*.gif"))
    print(f"emoji assets: {len(static)} static, {len(animated)} animated")
    if len(static) != 50 or len(animated) != 50:
        failures.append("emoji asset count")
    for path in static + animated:
        if path.stat().st_size > 256 * 1024:
            failures.append(f"emoji too big {path.name}")
        with Image.open(path) as img:
            if img.size != (128, 128):
                failures.append(f"emoji size {path.name} {img.size}")

    bot = build_bot()
    await load_all(bot)
    reg = utils.registry(bot)
    total = sum(len(v) for v in reg.values())
    for category in utils.CATEGORIES:
        print(f"  {category}: {len(reg.get(category, []))}")
        if not reg.get(category):
            failures.append(f"empty category {category}")
    print(f"total commands: {total}")
    names = [c.qualified_name for cmds in reg.values() for c in cmds]
    if len(names) != len(set(names)):
        failures.append("duplicate command names")
    slash = [c.qualified_name for c in bot.tree.walk_commands()]
    print(f"slash tree entries (incl. groups): {len(slash)}")
    await bot.close()

    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp))
        db.set_user(1, secretmode=1)
        assert db.user(1)["secretmode"] == 1
        db.add_coins(1, 500)
        assert db.eco(1)["wallet"] == 500
        db.grant_premium(1, days=30)
        assert db.is_premium(1)
    print("db: ok")

    assert utils.safe_math("2+3*4") == 14
    assert utils.parse_duration("1h30m") == 5400
    assert utils.valid_eth_address("0x" + "a" * 40)
    assert utils.valid_ltc_address("ltc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh")
    assert utils.looks_like_private_key("ab" * 32)
    assert utils.qr_file("https://example.com") is not None
    print("pure functions: ok")

    if failures:
        print("FAIL:", failures)
        return 1
    print("VERIFY OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
