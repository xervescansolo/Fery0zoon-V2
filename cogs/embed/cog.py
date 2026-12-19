"""Embed category: save, edit, show and send custom embeds."""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

MAX_EMBED_CHARS = 6000
ALLOWED_KEYS = {"title", "description", "color", "url", "timestamp",
                "fields", "author", "footer", "image", "thumbnail"}
NAMED_COLORS = {
    "red": 0xED4245, "green": 0x57F287, "blue": 0x5865F2, "yellow": 0xFEE75C,
    "orange": 0xE67E22, "purple": 0x9B59B6, "pink": 0xEB459E, "white": 0xFFFFFF,
    "black": 0x23272A, "grey": 0x95A5A6, "gray": 0x95A5A6, "gold": 0xF1C40F,
    "teal": 0x1ABC9C, "blurple": 0x5865F2,
}


def parse_color(value: str) -> int | None:
    value = (value or "").strip().lower()
    if not value:
        return None
    if value in NAMED_COLORS:
        return NAMED_COLORS[value]
    hexpart = value.lstrip("#")
    if re.fullmatch(r"[0-9a-f]{6}", hexpart):
        return int(hexpart, 16)
    raise ValueError("Color must be a hex code like `#5865F2` or a name like `red`, `blue`, `gold`.")


def _check_url(value, field: str) -> str:
    value = str(value or "").strip()
    if value and not value.startswith(("http://", "https://")):
        raise ValueError(f"`{field}` must be an http(s) link.")
    return value


def validate_embed_data(data) -> dict:
    """Validate/normalise an embed dict. Raises ValueError with a friendly message."""
    if not isinstance(data, dict):
        raise ValueError("Embed JSON must be an object, e.g. `{\"title\": \"Hi\", \"description\": \"...\"}`.")
    unknown = set(data) - ALLOWED_KEYS
    if unknown:
        raise ValueError(f"Unsupported embed field(s): {', '.join(sorted(unknown))}. "
                         f"Allowed: {', '.join(sorted(ALLOWED_KEYS))}.")
    out: dict = {}
    if data.get("title"):
        out["title"] = str(data["title"])[:256]
    if data.get("description"):
        out["description"] = str(data["description"])[:4096]
    if data.get("url"):
        out["url"] = _check_url(data["url"], "url")
    if data.get("timestamp"):
        out["timestamp"] = str(data["timestamp"])[:40]
    color = data.get("color")
    if color is not None and color != "":
        if isinstance(color, str):
            parsed = parse_color(color)
            if parsed is not None:
                out["color"] = parsed
        elif isinstance(color, int) and 0 <= color <= 0xFFFFFF:
            out["color"] = color
        else:
            raise ValueError("`color` must be a hex code, a color name, or a number 0–16777215.")
    fields = data.get("fields") or []
    if fields:
        if not isinstance(fields, list) or len(fields) > 25:
            raise ValueError("`fields` must be a list of at most 25 fields.")
        clean_fields = []
        for field in fields:
            if not isinstance(field, dict) or not field.get("name") or not field.get("value"):
                raise ValueError("Every field needs a `name` and a `value`.")
            clean_fields.append({"name": str(field["name"])[:256],
                                 "value": str(field["value"])[:1024],
                                 "inline": bool(field.get("inline"))})
        out["fields"] = clean_fields
    author = data.get("author")
    if author:
        if not isinstance(author, dict) or not author.get("name"):
            raise ValueError("`author` must be an object with a `name`.")
        out["author"] = {"name": str(author["name"])[:256]}
        if author.get("url"):
            out["author"]["url"] = _check_url(author["url"], "author.url")
        if author.get("icon_url"):
            out["author"]["icon_url"] = _check_url(author["icon_url"], "author.icon_url")
    footer = data.get("footer")
    if footer:
        if isinstance(footer, str):
            footer = {"text": footer}
        if not isinstance(footer, dict) or not footer.get("text"):
            raise ValueError("`footer` must be text or an object with `text`.")
        out["footer"] = {"text": str(footer["text"])[:2048]}
        if footer.get("icon_url"):
            out["footer"]["icon_url"] = _check_url(footer["icon_url"], "footer.icon_url")
    for key in ("image", "thumbnail"):
        value = data.get(key)
        if value:
            url = value.get("url") if isinstance(value, dict) else value
            out[key] = {"url": _check_url(url, key)}
    if not out.get("title") and not out.get("description") and not out.get("fields"):
        raise ValueError("The embed needs at least a title, description, or fields.")
    total = len(json.dumps(out))
    if total > MAX_EMBED_CHARS:
        raise ValueError(f"Embed is too large ({total:,} chars, max {MAX_EMBED_CHARS:,}).")
    return out


def build_data(embed_json: str, title: str, description: str, color: str,
               image: str, footer: str) -> dict:
    data: dict = {}
    if embed_json.strip():
        try:
            data = json.loads(embed_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid embed JSON: {exc.msg} (position {exc.pos}).") from exc
        if not isinstance(data, dict):
            raise ValueError("Embed JSON must be an object.")
    if title.strip():
        data["title"] = title.strip()
    if description.strip():
        data["description"] = description.strip()
    if color.strip():
        data["color"] = color.strip()
    if image.strip():
        data["image"] = {"url": image.strip()}
    if footer.strip():
        data["footer"] = {"text": footer.strip()}
    return validate_embed_data(data)


def to_embed(bot, user_id: int, data: dict) -> discord.Embed:
    embed = discord.Embed.from_dict(data)
    if not embed.footer.text:
        embed.set_footer(text=settings.footer)
    if embed.color is None:
        embed.color = utils.user_color(bot, user_id)
    return embed


class EmbedCog(commands.Cog):
    category = "Embed"

    def __init__(self, bot):
        self.bot = bot

    def _get(self, user_id: int, name: str) -> dict | None:
        row = self.bot.db.one("SELECT * FROM saved_embeds WHERE user_id=? AND name=?",
                              (user_id, name.strip().lower()))
        if not row:
            return None
        try:
            return json.loads(row["data"])
        except Exception:
            return None

    @hybrid_group(name="embed", description="Create and send custom embeds")
    async def embed_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Embed")

    @embed_group.command(name="create", description="Save a custom embed (params and/or embed JSON)")
    async def embed_create(self, ctx, name: str, title: str = "", description: str = "",
                           color: str = "", image: str = "", footer: str = "",
                           embed_json: str = ""):
        name = name.strip().lower()
        if not re.fullmatch(r"[a-z0-9_\-]{1,32}", name):
            await utils.error(ctx, "Embed name must be 1–32 characters: letters, numbers, `-` or `_`.")
            return
        if self._get(ctx.author.id, name) is not None:
            await utils.error(ctx, f"You already have an embed called `{name}`. "
                                   "Use `/embed edit` to change it or pick another name.")
            return
        try:
            data = build_data(embed_json, title, description, color, image, footer)
        except ValueError as exc:
            await utils.error(ctx, str(exc))
            return
        self.bot.db.execute("INSERT INTO saved_embeds(user_id,name,data) VALUES(?,?,?)",
                            (ctx.author.id, name, json.dumps(data)))
        await utils.reply(ctx, content=f"✅ Saved embed `{name}` — preview:",
                          embed=to_embed(self.bot, ctx.author.id, data))

    @embed_group.command(name="edit", description="Edit one of your saved embeds (empty fields stay unchanged)")
    async def embed_edit(self, ctx, name: str, title: str = "", description: str = "",
                         color: str = "", image: str = "", footer: str = "",
                         embed_json: str = ""):
        name = name.strip().lower()
        existing = self._get(ctx.author.id, name)
        if existing is None:
            await utils.error(ctx, f"You have no saved embed called `{name}`. See `/embed list`.")
            return
        try:
            if embed_json.strip():
                data = build_data(embed_json, title, description, color, image, footer)
            else:
                merged = dict(existing)
                if title.strip():
                    merged["title"] = title.strip()
                if description.strip():
                    merged["description"] = description.strip()
                if color.strip():
                    merged["color"] = color.strip()
                if image.strip():
                    merged["image"] = {"url": image.strip()}
                if footer.strip():
                    merged["footer"] = {"text": footer.strip()}
                data = validate_embed_data(merged)
        except ValueError as exc:
            await utils.error(ctx, str(exc))
            return
        self.bot.db.execute("UPDATE saved_embeds SET data=? WHERE user_id=? AND name=?",
                            (json.dumps(data), ctx.author.id, name))
        await utils.reply(ctx, content=f"✅ Updated embed `{name}` — preview:",
                          embed=to_embed(self.bot, ctx.author.id, data))

    @embed_group.command(name="delete", description="Delete one of your saved embeds")
    async def embed_delete(self, ctx, name: str):
        name = name.strip().lower()
        cur = self.bot.db.execute("DELETE FROM saved_embeds WHERE user_id=? AND name=?",
                                  (ctx.author.id, name))
        if cur.rowcount:
            await utils.ok(ctx, "🗑️ Embed deleted", f"Deleted your saved embed `{name}`.")
        else:
            await utils.error(ctx, f"You have no saved embed called `{name}`. See `/embed list`.")

    @embed_group.command(name="list", description="List your saved embeds")
    async def embed_list(self, ctx):
        rows = self.bot.db.query(
            "SELECT name FROM saved_embeds WHERE user_id=? ORDER BY name", (ctx.author.id,))
        if not rows:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🤖 Your embeds",
                "You have no saved embeds yet. Create one with `/embed create`."))
            return
        lines = [f"• `{r['name']}`" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🤖 Your embeds ({len(rows)})",
            "\n".join(lines) + "\n\nUse `/embed show`, `/embed send`, `/embed edit` or `/embed delete`."))

    @embed_group.command(name="show", description="Preview one of your saved embeds")
    async def embed_show(self, ctx, name: str):
        data = self._get(ctx.author.id, name)
        if data is None:
            await utils.error(ctx, f"You have no saved embed called `{name.strip().lower()}`. See `/embed list`.")
            return
        await utils.reply(ctx, embed=to_embed(self.bot, ctx.author.id, data))

    @embed_group.command(name="send", description="Send a saved embed to a channel or Discord webhook")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def embed_send(self, ctx, name: str, channel: discord.TextChannel | None = None,
                         webhook_url: str = "", components_json: str = ""):
        data = self._get(ctx.author.id, name)
        if data is None:
            await utils.error(ctx, f"You have no saved embed called `{name.strip().lower()}`. See `/embed list`.")
            return
        components_note = ""
        if components_json.strip():
            try:
                parsed = json.loads(components_json)
            except json.JSONDecodeError as exc:
                await utils.error(ctx, f"Invalid components JSON: {exc.msg}.")
                return
            if not isinstance(parsed, list) or len(parsed) > 5:
                await utils.error(ctx, "Components JSON must be a list of at most 5 action rows.")
                return
            # Validated for shape/size only; arbitrary components are not forwarded for safety.
            if len(components_json) > 4000:
                await utils.error(ctx, "Components JSON is too large (max 4000 characters).")
                return
            components_note = " (components were validated but not attached, for safety)"

        if webhook_url.strip():
            parsed = urlparse(webhook_url.strip())
            if (parsed.scheme != "https"
                    or parsed.hostname not in ("discord.com", "discordapp.com")
                    or not re.fullmatch(r"/api/webhooks/\d+/[\w\-]+", parsed.path)):
                await utils.error(ctx, "That is not a valid Discord webhook URL. It must look like "
                                       "`https://discord.com/api/webhooks/<id>/<token>`.")
                return
            await utils.defer(ctx, ephemeral=True)
            payload = dict(data)
            if not (payload.get("footer") or {}).get("text"):
                payload["footer"] = {"text": settings.footer}
            try:
                await fetch_json(webhook_url.strip(), method="POST", cache_ttl=0,
                                 json_body={"embeds": [payload],
                                            "allowed_mentions": {"parse": []}})
            except HttpError as exc:
                await utils.error(ctx, f"Webhook send failed: {exc}")
                return
            await utils.ok(ctx, "📨 Embed sent",
                           f"Sent `{name.strip().lower()}` to that webhook.{components_note}")
            return

        target = channel or ctx.channel
        if isinstance(target, discord.TextChannel) and target.guild is not None:
            me = target.guild.me
            perms = target.permissions_for(me) if me else None
            if perms is not None and not (perms.send_messages and perms.embed_links):
                await utils.error(ctx, f"I need **Send Messages** and **Embed Links** permission in {target.mention}.")
                return
        try:
            await target.send(embed=to_embed(self.bot, ctx.author.id, data))
        except discord.Forbidden:
            await utils.error(ctx, "I don't have permission to send messages there.")
            return
        except discord.HTTPException as exc:
            await utils.error(ctx, f"Could not send the embed: {exc}")
            return
        where = target.mention if isinstance(target, discord.TextChannel) else "this channel"
        await utils.ok(ctx, "📨 Embed sent",
                       f"Sent `{name.strip().lower()}` to {where}.{components_note}")


async def setup(bot):
    await bot.add_cog(EmbedCog(bot))
