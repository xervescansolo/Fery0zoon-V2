"""Startup application-emoji synchronisation.

On every start the bot lists its application emojis, compares them with
the bundled assets in ``assets/emojis/`` and uploads only the missing
ones, then merges the name -> markup mapping into ``emojis.json`` and
``emoji.py`` (existing entries are preserved, never overwritten with
empties). Any failure is logged as a warning and startup continues --
emoji sync must never stop the bot from coming online.

Set ``EMOJI_SYNC_ON_START=0`` in .env to skip the check.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path

from config import BASE_DIR
from core import console

log = logging.getLogger("fery0zoon.emoji-sync")


def _assets(base_dir: Path = BASE_DIR):
    from cogs.config.emoji import discover_assets

    return discover_assets(base_dir)


def _load_mapping(base_dir: Path = BASE_DIR) -> dict[str, str]:
    from cogs.config.emoji import load_mapping

    return load_mapping(base_dir)


def save_mapping(entries: dict[str, str], base_dir: Path = BASE_DIR) -> int:
    """Merge entries into emojis.json + emoji.py atomically. Returns total."""
    base = Path(base_dir)
    merged = dict(_load_mapping(base))
    merged.update({k: v for k, v in entries.items() if v})
    if not merged:
        return 0
    ordered = dict(sorted(merged.items()))

    def atomic_write(path: Path, text: str) -> None:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    atomic_write(base / "emojis.json",
                 json.dumps(ordered, indent=1, ensure_ascii=False) + "\n")
    lines = ['"""Custom emoji mapping. Updated automatically by the bot."""',
             "", "EMOJIS: dict[str, str] = {"]
    lines += [f"    {k!r}: {v!r}," for k, v in ordered.items()]
    lines.append("}")
    atomic_write(base / "emoji.py", "\n".join(lines) + "\n")
    return len(ordered)


async def sync_application_emojis(bot, base_dir: Path = BASE_DIR,
                                  sleep=asyncio.sleep) -> dict:
    """Check + upload missing application emojis. Never raises."""
    result = {"checked": 0, "existing": 0, "uploaded": 0, "failed": 0,
              "skipped": False}
    if os.getenv("EMOJI_SYNC_ON_START", "1") in ("0", "false", "False"):
        result["skipped"] = True
        console.step("😀", "Emoji sync skipped (EMOJI_SYNC_ON_START=0)", "yellow")
        return result
    try:
        assets, problems = _assets(base_dir)
        for problem in problems[:5]:
            console.warn(f"Emoji asset problem: {problem}")
        if not assets:
            console.warn("No emoji assets found — skipping emoji sync.")
            return result
        result["checked"] = len(assets)
        console.step("😀", f"Checking application emojis "
                           f"({len(assets)} bundled)…", "gold")
        existing = await bot.fetch_application_emojis()
        lookup = {(e.name.lower(), bool(e.animated)): e for e in existing}
        entries: dict[str, str] = {}
        missing = []
        for asset in assets:
            found = lookup.get((asset.upload_name.lower(), asset.animated))
            if found is not None:
                result["existing"] += 1
                entries[asset.key] = (f"<{'a' if found.animated else ''}:"
                                      f"{found.name}:{found.id}>")
            else:
                missing.append(asset)
        if not missing:
            total = save_mapping(entries, base_dir)
            console.ok(f"All {len(assets)} application emojis present "
                       f"({total} mapped).")
            return result
        console.step("⬆", f"Uploading {len(missing)} missing emoji(s) "
                          f"before start…", "cyan")
        for i, asset in enumerate(missing, 1):
            try:
                created = await bot.create_application_emoji(
                    name=asset.upload_name, image=asset.path.read_bytes())
                result["uploaded"] += 1
                entries[asset.key] = (f"<{'a' if created.animated else ''}:"
                                      f"{created.name}:{created.id}>")
                console.step("😀", f"Uploaded {asset.upload_name} "
                                   f"({i}/{len(missing)})", "green")
            except Exception as exc:  # rate limit / perms / size — keep going
                result["failed"] += 1
                retry = getattr(exc, "retry_after", None)
                console.warn(f"Emoji {asset.upload_name} failed: {exc}")
                if retry:
                    await sleep(min(float(retry) + 0.5, 30.0))
            await sleep(0.35)  # stay well under emoji-create rate limits
        total = save_mapping(entries, base_dir)
        console.ok(f"Emoji sync done: {result['existing']} existing, "
                   f"{result['uploaded']} uploaded, {result['failed']} failed "
                   f"({total} mapped).")
    except Exception as exc:
        console.warn(f"Emoji sync could not finish ({exc}). "
                     "Starting anyway — run /emoji app-upload later.")
        log.warning("emoji sync failed", exc_info=exc)
    return result
