"""Config category: owner emoji upload (guild + application emojis).

Uploads the bundled assets in ``assets/emojis/static`` (50 PNG) and
``assets/emojis/animated`` (50 GIF). Existing emojis are skipped and
nothing is ever deleted. After an upload the name -> markup mapping is
merged into the top-level ``emoji.py`` and ``emojis.json`` (each file
replaced atomically via a temp file + ``os.replace``).

NOTE: this module is ``cogs.config.emoji``; it must never ``import emoji``
(the top-level mapping module) or the stdlib/third-party package of that
name, to avoid shadowing confusion. The mapping files are read/written
as plain files instead.
"""
from __future__ import annotations

import ast
import asyncio
import base64
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands

from config import BASE_DIR, settings
from core import utils
from core.factory import hybrid_group
from core.http import HEADERS
from core.utils import error, make_embed, reply

API_BASE = "https://discord.com/api/v10"
MAX_EMOJI_BYTES = 256 * 1024  # Discord custom-emoji size limit
GUILD_SLOT_FLOOR = 50  # 50 static + 50 animated slots on an unboosted guild
_KEY_RE = re.compile(r"[A-Za-z0-9_]{1,64}")
_NAME_RE = re.compile(r"[A-Za-z0-9_]{2,32}")
_MARKUP_RE = re.compile(r"<a?:[A-Za-z0-9_]{2,32}:\d+>")
_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif"}


@dataclass(frozen=True)
class EmojiAsset:
    path: Path
    stem: str          # file stem, e.g. "fery_ai"
    animated: bool

    @property
    def key(self) -> str:
        """Mapping key in emoji.py / emojis.json."""
        return f"{self.stem}_animated" if self.animated else self.stem

    @property
    def upload_name(self) -> str:
        """Discord emoji name. Animated assets get an ``_anim`` suffix so a
        static and an animated asset sharing a stem never collide (emoji
        names are not guaranteed unique across the two kinds)."""
        name = f"{self.stem}_anim" if self.animated else self.stem
        return name[:32]

    @property
    def mime(self) -> str:
        return _MIME.get(self.path.suffix.lower(), "image/png")


def discover_assets(base_dir: Path = BASE_DIR) -> tuple[list[EmojiAsset], list[str]]:
    """Return (valid assets, problems). Static first, then animated, sorted."""
    assets: list[EmojiAsset] = []
    problems: list[str] = []
    root = Path(base_dir) / "assets" / "emojis"
    for folder, animated, exts in (("static", False, {".png", ".jpg", ".jpeg"}),
                                   ("animated", True, {".gif"})):
        directory = root / folder
        if not directory.is_dir():
            problems.append(f"missing folder assets/emojis/{folder}")
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.suffix.lower() not in exts:
                continue
            if not _NAME_RE.fullmatch(path.stem):
                problems.append(f"{folder}/{path.name}: name must be 2-32 letters/digits/_")
                continue
            if path.stat().st_size > MAX_EMOJI_BYTES:
                problems.append(f"{folder}/{path.name}: over Discord's 256 KB emoji limit")
                continue
            assets.append(EmojiAsset(path=path, stem=path.stem, animated=animated))
    return assets, problems


def emoji_markup(name: str, emoji_id: int, animated: bool) -> str:
    return f"<{'a' if animated else ''}:{name}:{int(emoji_id)}>"


def _valid_entries(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items()
            if _KEY_RE.fullmatch(str(k)) and _MARKUP_RE.fullmatch(str(v))}


def load_mapping(base_dir: Path = BASE_DIR) -> dict[str, str]:
    """Read the current mapping from emojis.json, falling back to emoji.py."""
    base = Path(base_dir)
    try:
        return _valid_entries(json.loads((base / "emojis.json").read_text(encoding="utf-8")))
    except Exception:
        pass
    try:
        tree = ast.parse((base / "emoji.py").read_text(encoding="utf-8"))
        for node in tree.body:
            targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
            if any(isinstance(t, ast.Name) and t.id == "EMOJIS" for t in targets):
                return _valid_entries(ast.literal_eval(node.value))
    except Exception:
        pass
    return {}


def _render_emoji_py(mapping: dict[str, str]) -> str:
    lines = [
        '"""Custom emoji mapping. Updated automatically by the owner emoji upload command."""',
        "",
        "EMOJIS: dict[str, str] = {",
    ]
    lines += [f"    {key!r}: {mapping[key]!r}," for key in sorted(mapping)]
    lines += ["}", ""]
    return "\n".join(lines)


def write_mapping_atomic(mapping: dict[str, str], base_dir: Path = BASE_DIR) -> dict[str, str]:
    """Validate and atomically replace emoji.py + emojis.json.

    Both temp files are fully written and fsynced in the target directory
    first, then swapped in with os.replace, so a crash never leaves a
    half-written file. Returns the cleaned mapping that was written.
    """
    clean = _valid_entries(mapping)
    if len(clean) != len(mapping):
        raise ValueError("Mapping contained invalid keys or emoji markup; nothing written.")
    base = Path(base_dir)
    payloads = {
        base / "emojis.json": json.dumps(clean, indent=2, sort_keys=True) + "\n",
        base / "emoji.py": _render_emoji_py(clean),
    }
    temps: list[tuple[Path, Path]] = []
    try:
        for target, text in payloads.items():
            fd, tmp_name = tempfile.mkstemp(dir=base, prefix=f".{target.name}.", suffix=".tmp")
            tmp = Path(tmp_name)
            temps.append((tmp, target))
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o644)  # mkstemp defaults to 0600
        for tmp, target in temps:
            os.replace(tmp, target)
    finally:
        for tmp, _ in temps:
            tmp.unlink(missing_ok=True)
    return clean


def update_mapping(new_entries: dict[str, str],
                   base_dir: Path = BASE_DIR) -> dict[str, str]:
    """Merge new entries over the saved mapping and write both files."""
    merged = load_mapping(base_dir)
    merged.update(_valid_entries(new_entries))
    return write_mapping_atomic(merged, base_dir)


class EmojiCog(commands.Cog):
    category = "Config"

    def __init__(self, bot):
        self.bot = bot
        self._upload_lock = asyncio.Lock()

    # ------------------------------------------------------------------ group
    @hybrid_group(name="emoji", description="Owner emoji upload and mapping (owner only)")
    async def emoji_group(self, ctx: commands.Context):
        lines = [f"`/{c.qualified_name}` — {c.description or ''}"
                 for c in sorted(self.emoji_group.commands, key=lambda c: c.qualified_name)]
        await reply(ctx, embed=make_embed(
            self.bot, ctx.author.id, "😀 Emoji (owner only)",
            "\n".join(lines) + f"\n\nPrefix form: `{settings.prefix}emoji upload`"))

    # ---------------------------------------------------------------- helpers
    def _report(self, ctx, title: str, counts: dict, failed: list[str],
                mapping_total: int | None, extra: str = ""):
        lines = [
            f"✅ Created: **{counts['created']}** "
            f"({counts['created_static']} static, {counts['created_animated']} animated)",
            f"⏭️ Skipped (already existed): **{counts['skipped_existing']}**",
        ]
        if counts.get("skipped_full"):
            lines.append(f"🚫 Skipped (slots full): **{counts['skipped_full']}**")
        lines.append(f"❌ Failed: **{len(failed)}**")
        if failed:
            lines.append("\n".join(f"• {item}" for item in failed[:10]))
            if len(failed) > 10:
                lines.append(f"…and {len(failed) - 10} more failures.")
        if mapping_total is not None:
            lines.append(f"🗂️ Mapping saved: **{mapping_total}** entries in "
                         "`emoji.py` + `emojis.json`.")
        if extra:
            lines.append(extra)
        lines.append("Nothing was deleted. Re-running is safe: existing emojis are skipped.")
        return make_embed(self.bot, ctx.author.id, title, "\n".join(lines),
                          color=discord.Color.green() if not failed else discord.Color.orange())

    async def _save_mapping(self, ctx, entries: dict[str, str]) -> int | None:
        try:
            return len(update_mapping(entries))
        except Exception as exc:
            await error(ctx, "Emojis were uploaded but the mapping files could not be "
                             f"written ({type(exc).__name__}). Fix the file permissions "
                             "and re-run — existing emojis will be skipped and the "
                             "mapping rewritten.")
            return None

    @staticmethod
    def _existing_lookup(existing) -> dict[tuple[str, bool], object]:
        """(lowercase name, animated) -> emoji-ish object/dict."""
        lookup: dict[tuple[str, bool], object] = {}
        for item in existing:
            if isinstance(item, dict):
                name, animated = str(item.get("name") or ""), bool(item.get("animated"))
            else:
                name, animated = str(getattr(item, "name", "")), bool(getattr(item, "animated", False))
            if name:
                lookup.setdefault((name.lower(), animated), item)
        return lookup

    @staticmethod
    def _find_existing(lookup: dict, asset: EmojiAsset):
        """Match by upload name, or by bare stem (pre-suffix uploads)."""
        return (lookup.get((asset.upload_name.lower(), asset.animated))
                or lookup.get((asset.stem.lower(), asset.animated)))

    # ------------------------------------------------------------ guild upload
    @emoji_group.command(name="upload",
                         description="Upload bundled emojis to this server (owner only)")
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def emoji_upload(self, ctx: commands.Context):
        if not await utils.require_owner(ctx):
            return
        if not await utils.require_guild(ctx):
            return
        guild = ctx.guild
        me = guild.me
        perms = getattr(me, "guild_permissions", None)
        can_manage = bool(perms and (getattr(perms, "manage_emojis_and_stickers", False)
                                     or getattr(perms, "manage_expressions", False)
                                     or getattr(perms, "administrator", False)))
        if not can_manage:
            return await error(ctx, "I need the **Manage Expressions** permission in this "
                                    "server to upload emojis.")
        if self._upload_lock.locked():
            return await error(ctx, "An emoji upload is already running — wait for it to finish.")
        assets, problems = discover_assets()
        if not assets:
            return await error(ctx, "No emoji assets found in `assets/emojis/static` / "
                                    "`assets/emojis/animated`.")
        await utils.defer(ctx)
        counts = {"created": 0, "created_static": 0, "created_animated": 0,
                  "skipped_existing": 0, "skipped_full": 0}
        failed = list(problems)
        entries: dict[str, str] = {}
        async with self._upload_lock:
            lookup = self._existing_lookup(guild.emojis)
            limit = max(GUILD_SLOT_FLOOR, int(getattr(guild, "emoji_limit", 0) or 0))
            used = {False: sum(1 for e in guild.emojis if not e.animated),
                    True: sum(1 for e in guild.emojis if e.animated)}
            for asset in assets:
                found = self._find_existing(lookup, asset)
                if found is not None:
                    counts["skipped_existing"] += 1
                    entries[asset.key] = emoji_markup(found.name, found.id, found.animated)
                    continue
                if used[asset.animated] >= limit:
                    counts["skipped_full"] += 1
                    continue
                try:
                    created = await guild.create_custom_emoji(
                        name=asset.upload_name,
                        image=asset.path.read_bytes(),
                        reason=f"{settings.bot_name} emoji upload by owner")
                except discord.Forbidden:
                    failed.append(f"{asset.upload_name}: Discord refused (missing permission)")
                    break
                except discord.HTTPException as exc:
                    failed.append(f"{asset.upload_name}: HTTP {exc.status} {utils.truncate(str(exc.text or exc), 120)}")
                    continue
                except OSError as exc:
                    failed.append(f"{asset.upload_name}: could not read asset ({exc.strerror or exc})")
                    continue
                counts["created"] += 1
                counts["created_animated" if asset.animated else "created_static"] += 1
                used[asset.animated] += 1
                lookup[(created.name.lower(), created.animated)] = created
                entries[asset.key] = emoji_markup(created.name, created.id, created.animated)
        total = await self._save_mapping(ctx, entries)
        if total is None:
            return
        await reply(ctx, embed=self._report(
            ctx, f"😀 Guild emoji upload — {guild.name}", counts, failed, total,
            extra=f"Slots now used: {used[False]}/{limit} static, "
                  f"{used[True]}/{limit} animated."))

    # ------------------------------------------------------- application upload
    def _application_id(self) -> int:
        return int(getattr(self.bot, "application_id", 0) or settings.client_id
                   or (self.bot.user.id if getattr(self.bot, "user", None) else 0) or 0)

    async def _app_request(self, session: aiohttp.ClientSession, method: str,
                           url: str, json_body: dict | None = None) -> tuple[int, object]:
        """One Discord API call with bot auth; retries 429s. Never logs the token."""
        headers = {**HEADERS, "Authorization": f"Bot {settings.token}"}
        for attempt in range(4):
            async with session.request(method, url, headers=headers, json=json_body) as resp:
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    data = {}
                if resp.status == 429 and attempt < 3:
                    retry = 1.0
                    if isinstance(data, dict):
                        retry = float(data.get("retry_after") or 1.0)
                    await asyncio.sleep(min(max(retry, 0.5), 30.0))
                    continue
                return resp.status, data
        return 429, {}

    async def _app_emojis(self, session: aiohttp.ClientSession, app_id: int) -> list[dict]:
        status, data = await self._app_request(
            session, "GET", f"{API_BASE}/applications/{app_id}/emojis")
        if status >= 400:
            raise RuntimeError(f"listing application emojis failed (HTTP {status})")
        items = data.get("items") if isinstance(data, dict) else data
        return [i for i in (items or []) if isinstance(i, dict)]

    @emoji_group.command(name="app-upload",
                         description="Upload bundled emojis as application emojis (owner only)")
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def emoji_app_upload(self, ctx: commands.Context):
        if not await utils.require_owner(ctx):
            return
        app_id = self._application_id()
        if not settings.token or not app_id:
            return await error(ctx, "Application emoji upload needs the bot token and "
                                    "application ID. Set `DISCORD_TOKEN` and `CLIENT_ID` "
                                    "in `.env` and restart.")
        if self._upload_lock.locked():
            return await error(ctx, "An emoji upload is already running — wait for it to finish.")
        assets, problems = discover_assets()
        if not assets:
            return await error(ctx, "No emoji assets found in `assets/emojis/static` / "
                                    "`assets/emojis/animated`.")
        await utils.defer(ctx)
        counts = {"created": 0, "created_static": 0, "created_animated": 0,
                  "skipped_existing": 0, "skipped_full": 0}
        failed = list(problems)
        entries: dict[str, str] = {}
        async with self._upload_lock:
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                try:
                    existing = await self._app_emojis(session, app_id)
                except Exception as exc:
                    return await error(ctx, f"Could not list application emojis: {exc}. "
                                            "Check the bot token / application ID.")
                lookup = self._existing_lookup(existing)
                for asset in assets:
                    found = self._find_existing(lookup, asset)
                    if found is not None:
                        counts["skipped_existing"] += 1
                        entries[asset.key] = emoji_markup(
                            str(found.get("name")), int(found.get("id") or 0),
                            bool(found.get("animated")))
                        continue
                    try:
                        encoded = base64.b64encode(asset.path.read_bytes()).decode("ascii")
                    except OSError as exc:
                        failed.append(f"{asset.upload_name}: could not read asset ({exc.strerror or exc})")
                        continue
                    status, data = await self._app_request(
                        session, "POST", f"{API_BASE}/applications/{app_id}/emojis",
                        json_body={"name": asset.upload_name,
                                   "image": f"data:{asset.mime};base64,{encoded}"})
                    if status >= 400 or not isinstance(data, dict) or not data.get("id"):
                        message = ""
                        if isinstance(data, dict):
                            message = utils.truncate(str(data.get("message") or ""), 120)
                        failed.append(f"{asset.upload_name}: HTTP {status} {message}".strip())
                        if status in (401, 403):
                            failed.append("Stopping: Discord rejected the bot token/permissions.")
                            break
                        continue
                    counts["created"] += 1
                    counts["created_animated" if asset.animated else "created_static"] += 1
                    lookup[(str(data.get("name")).lower(), bool(data.get("animated")))] = data
                    entries[asset.key] = emoji_markup(
                        str(data.get("name")), int(data["id"]), bool(data.get("animated")))
        total = await self._save_mapping(ctx, entries)
        if total is None:
            return
        await reply(ctx, embed=self._report(
            ctx, "😀 Application emoji upload", counts, failed, total,
            extra="Application emojis work in every server/DM where the app is installed."))

    # ------------------------------------------------------------------ status
    @emoji_group.command(name="status",
                         description="Emoji assets, mapping and slot status (owner only)")
    async def emoji_status(self, ctx: commands.Context):
        if not await utils.require_owner(ctx):
            return
        await utils.defer(ctx)
        assets, problems = discover_assets()
        mapping = load_mapping()
        static_assets = sum(1 for a in assets if not a.animated)
        animated_assets = sum(1 for a in assets if a.animated)
        mapped = sum(1 for a in assets if a.key in mapping)
        lines = [
            f"**Assets:** {static_assets} static + {animated_assets} animated "
            f"in `assets/emojis/`",
            f"**Mapping:** {len(mapping)} entries in `emoji.py` + `emojis.json` "
            f"({mapped}/{len(assets)} bundled assets mapped)",
        ]
        if problems:
            lines.append("**Asset problems:** " + "; ".join(problems[:5]))
        if ctx.guild is not None:
            guild = ctx.guild
            limit = max(GUILD_SLOT_FLOOR, int(getattr(guild, "emoji_limit", 0) or 0))
            lookup = self._existing_lookup(guild.emojis)
            present = sum(1 for a in assets if self._find_existing(lookup, a) is not None)
            lines.append(
                f"**This server:** {sum(1 for e in guild.emojis if not e.animated)}/{limit} "
                f"static, {sum(1 for e in guild.emojis if e.animated)}/{limit} animated "
                f"slots used; {present}/{len(assets)} bundled emojis present. "
                f"Run `{settings.prefix}emoji upload` here to fill missing ones.")
        else:
            lines.append(f"**Guild upload:** run `{settings.prefix}emoji upload` inside a "
                         "server where the bot has Manage Expressions.")
        app_id = self._application_id()
        if settings.token and app_id:
            try:
                async with aiohttp.ClientSession(
                        timeout=aiohttp.ClientTimeout(total=15)) as session:
                    existing = await self._app_emojis(session, app_id)
                lookup = self._existing_lookup(existing)
                present = sum(1 for a in assets if self._find_existing(lookup, a) is not None)
                lines.append(f"**Application emojis:** {len(existing)} total, "
                             f"{present}/{len(assets)} bundled emojis present. "
                             "Run `/emoji app-upload` to fill missing ones.")
            except Exception as exc:
                lines.append(f"**Application emojis:** could not check ({exc}).")
        else:
            lines.append("**Application emojis:** set `DISCORD_TOKEN` + `CLIENT_ID` to check.")
        await reply(ctx, embed=make_embed(self.bot, ctx.author.id, "😀 Emoji status",
                                          "\n".join(lines)))

    # -------------------------------------------------------------------- list
    @emoji_group.command(name="list",
                         description="List saved emoji mapping entries (owner only)")
    async def emoji_list(self, ctx: commands.Context):
        if not await utils.require_owner(ctx):
            return
        mapping = load_mapping()
        if not mapping:
            return await error(ctx, "The emoji mapping is empty. Run "
                                    f"`{settings.prefix}emoji upload` in a server or "
                                    "`/emoji app-upload` first.")
        entries = [f"{markup} `{key}`" for key, markup in sorted(mapping.items())]
        embeds = []
        for start in range(0, len(entries), 25):
            chunk = entries[start:start + 25]
            title = f"😀 Emoji mapping ({len(mapping)} entries)" if start == 0 else "😀 Emoji mapping (continued)"
            embeds.append(make_embed(self.bot, ctx.author.id, title, "\n".join(chunk)))
        # Discord caps total embed size at 6000 chars per message: send in batches.
        await reply(ctx, embeds=embeds[:2])
        for start in range(2, len(embeds), 2):
            await ctx.send(view=utils.embed_to_layout(embeds[start:start + 2]))


async def setup(bot):
    await bot.add_cog(EmojiCog(bot))
