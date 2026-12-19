"""Generate COMMANDS.md from the real command registry.

Run: python tools/generate_commands.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fery-data-"))
os.environ.setdefault("SYNC_ON_START", "0")


async def main() -> None:
    from core import utils
    from handler import load_all
    from main import build_bot

    bot = build_bot()
    await load_all(bot)
    reg = utils.registry(bot)
    total = sum(len(v) for v in reg.values())
    lines = ["# Fery0zoon™ Commands", "", f"Total Commands: `{total}`", "",
             "Slash commands work with User Install (DMs, group DMs, external servers) "
             "and Guild Install. Prefix commands (`+`) work where the bot is added.", ""]
    for category in utils.CATEGORIES:
        cmds = reg.get(category, [])
        lines.append(f"## {category} ({len(cmds)})")
        lines.append("")
        for cmd in cmds:
            desc = (cmd.description or "").strip()
            lines.append(f"- `/{cmd.qualified_name}` — {desc}" if desc else f"- `/{cmd.qualified_name}`")
        lines.append("")
    (BASE / "COMMANDS.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"COMMANDS.md written: {total} commands")
    for category in utils.CATEGORIES:
        print(f"  {category}: {len(reg.get(category, []))}")
    await bot.close()


if __name__ == "__main__":
    asyncio.run(main())
