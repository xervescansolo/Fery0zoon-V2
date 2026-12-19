"""Utility category: info, personal tags and general utility tools."""
from __future__ import annotations

import asyncio
import html
import io
import ipaddress
import json
import platform
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, quote_plus, urlparse

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json, fetch_text, guard_public_url

_TAG_NAME = re.compile(r"^[A-Za-z0-9_\-]{1,50}$")
_EMOJI_RE = re.compile(r"<(a)?:([A-Za-z0-9_]{2,32}):(\d{17,20})>")


def _no_mass_mentions(text: str) -> str:
    return (text.replace("@everyone", "@\u200beveryone")
                .replace("@here", "@\u200bhere")
                .replace("<@&", "<@\u200b&"))


def _joined(items: list[str], limit: int = 3900) -> str:
    text = "\n".join(items) or "None."
    return text if len(text) <= limit else text[: limit - 20] + "\n… (truncated)"


async def _group_help(ctx: commands.Context, group) -> None:
    if ctx.invoked_subcommand is None:
        names = ", ".join(f"`/{c.qualified_name}`" for c in group.commands)
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"/{group.qualified_name}",
            f"Pick a subcommand:\n{names}"))


class UtilityCog(commands.Cog):
    category = "Utility"

    def __init__(self, bot):
        self.bot = bot
        self._timers: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ info
    @hybrid_group(name="info", description="Bot and account information")
    async def info(self, ctx: commands.Context):
        await _group_help(ctx, self.info)

    @info.command(name="about", description="About this bot")
    async def info_about(self, ctx: commands.Context):
        latency = getattr(self.bot, "latency", float("nan"))
        lines = [
            f"**{settings.bot_name}** `{settings.version}` — a Discord app focused on productivity.",
            f"Commands: **{utils.total_commands(self.bot)}**",
            f"Servers: **{len(self.bot.guilds)}**",
            f"Prefix: `{settings.prefix}` (slash commands work everywhere)",
        ]
        if latency == latency and latency != float("inf"):
            lines.append(f"Latency: **{round(latency * 1000)} ms**")
        if settings.install_url:
            lines.append(f"[Install the app]({settings.install_url})")
        if settings.guild_invite_url:
            lines.append(f"[Add to a server]({settings.guild_invite_url})")
        if settings.support_server_url:
            lines.append(f"[Support server]({settings.support_server_url})")
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"About {settings.bot_name}",
                                 "\n".join(lines))
        if self.bot.user:
            embed.set_thumbnail(url=str(self.bot.user.display_avatar.url))
        await utils.reply(ctx, embed=embed)

    @info.command(name="me", description="Your account summary")
    async def info_me(self, ctx: commands.Context):
        db = ctx.bot.db
        user = db.user(ctx.author.id)
        eco = db.eco(ctx.author.id)
        tags = db.one("SELECT COUNT(*) AS n FROM tags WHERE user_id=?",
                      (ctx.author.id,)) or {"n": 0}
        if user.get("premium_lifetime"):
            premium = "Lifetime ⭐"
        elif float(user.get("premium_until") or 0) > time.time():
            premium = f"Until <t:{int(float(user['premium_until']))}:F> ⭐"
        else:
            premium = "Free"
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"{ctx.author.display_name} — account")
        embed.set_thumbnail(url=str(ctx.author.display_avatar.url))
        embed.add_field(name="Premium", value=premium, inline=True)
        embed.add_field(name="Secret mode", value="On" if user.get("secretmode") else "Off",
                        inline=True)
        embed.add_field(name="Timezone", value=f"`{user.get('timezone') or 'UTC'}`", inline=True)
        embed.add_field(
            name="Economy",
            value=(f"Wallet: **{int(eco.get('wallet') or 0):,}** coins\n"
                   f"Bank: **{int(eco.get('bank') or 0):,}** / "
                   f"{int(eco.get('bank_capacity') or 0):,} coins"),
            inline=True)
        embed.add_field(name="Personal tags", value=str(int(tags.get("n") or 0)), inline=True)
        embed.add_field(name="User ID", value=f"`{ctx.author.id}`", inline=True)
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------------ tags
    @hybrid_group(name="tags", description="Your personal tags")
    async def tags(self, ctx: commands.Context):
        await _group_help(ctx, self.tags)

    def _tag_row(self, user_id: int, name: str):
        return self.bot.db.one(
            "SELECT name, content FROM tags WHERE user_id=? AND name=? COLLATE NOCASE",
            (user_id, name.strip()))

    @tags.command(name="create", description="Create a personal tag")
    async def tags_create(self, ctx: commands.Context, name: str, *, content: str = ""):
        name, content = name.strip(), content.strip()
        if not _TAG_NAME.match(name):
            return await utils.error(ctx, "Tag names are 1–50 characters: letters, numbers, `-`, `_`.")
        if not content:
            return await utils.error(ctx, "Give the tag some content, e.g. `/tags create hello Hi there!`")
        if len(content) > 1900:
            return await utils.error(ctx, "Tag content is too long (max 1900 characters).")
        try:
            ctx.bot.db.execute("INSERT INTO tags(user_id,name,content) VALUES(?,?,?)",
                               (ctx.author.id, name, content))
        except sqlite3.IntegrityError:
            return await utils.error(ctx, f"You already have a tag named `{name}`. "
                                          "Use `/tags edit` to change it.")
        await utils.ok(ctx, "Tag created", f"`{name}` saved. Send it with `/tags send {name}`.")

    @tags.command(name="delete", description="Delete a personal tag")
    async def tags_delete(self, ctx: commands.Context, name: str):
        row = self._tag_row(ctx.author.id, name)
        if not row:
            return await utils.error(ctx, f"You have no tag named `{name.strip()}`.")
        ctx.bot.db.execute("DELETE FROM tags WHERE user_id=? AND name=?",
                           (ctx.author.id, row["name"]))
        await utils.ok(ctx, "Tag deleted", f"`{row['name']}` was deleted.")

    @tags.command(name="edit", description="Edit a personal tag")
    async def tags_edit(self, ctx: commands.Context, name: str, *, content: str = ""):
        row = self._tag_row(ctx.author.id, name)
        if not row:
            return await utils.error(ctx, f"You have no tag named `{name.strip()}`. "
                                          "Create it with `/tags create`.")
        content = content.strip()
        if not content or len(content) > 1900:
            return await utils.error(ctx, "New content must be 1–1900 characters.")
        ctx.bot.db.execute("UPDATE tags SET content=? WHERE user_id=? AND name=?",
                           (content, ctx.author.id, row["name"]))
        await utils.ok(ctx, "Tag updated", f"`{row['name']}` now says:\n{utils.truncate(content, 500)}")

    @tags.command(name="list", description="List your personal tags")
    async def tags_list(self, ctx: commands.Context):
        rows = ctx.bot.db.query(
            "SELECT name FROM tags WHERE user_id=? ORDER BY name COLLATE NOCASE",
            (ctx.author.id,))
        if not rows:
            return await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "Your tags",
                "No tags yet. Create one with `/tags create name content`."))
        names = [f"• `{r['name']}`" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"Your tags ({len(rows)})", _joined(names)))

    @tags.command(name="send", description="Post one of your tags")
    async def tags_send(self, ctx: commands.Context, name: str):
        row = self._tag_row(ctx.author.id, name)
        if not row:
            return await utils.error(ctx, f"You have no tag named `{name.strip()}`. "
                                          "See `/tags list`.")
        # Plain content (not an embed) so links/media render; mass mentions neutralised.
        await utils.reply(ctx, _no_mass_mentions(row["content"])[:2000])

    @tags.command(name="export", description="Export your tags as a JSON file")
    async def tags_export(self, ctx: commands.Context):
        rows = ctx.bot.db.query(
            "SELECT name, content FROM tags WHERE user_id=? ORDER BY name COLLATE NOCASE",
            (ctx.author.id,))
        if not rows:
            return await utils.error(ctx, "You have no tags to export yet.")
        payload = {r["name"]: r["content"] for r in rows}
        buf = io.BytesIO(json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))
        await utils.reply(
            ctx, f"Exported **{len(rows)}** tag(s). Re-import with `/tags import`.",
            file=discord.File(buf, filename="my-tags.json"))

    @tags.command(name="import", description="Import tags from JSON text or a file")
    async def tags_import(self, ctx: commands.Context, text: str = "",
                          attachment: discord.Attachment | None = None):
        await utils.defer(ctx)
        raw = text.strip()
        att = attachment or (ctx.message.attachments[0] if ctx.message and ctx.message.attachments else None)
        if att is not None:
            if att.size > 512 * 1024:
                return await utils.error(ctx, "That file is too large (max 512 KB).")
            try:
                raw = (await att.read()).decode("utf-8", "replace")
            except discord.HTTPException:
                return await utils.error(ctx, "I couldn't download that attachment.")
        if not raw:
            return await utils.error(ctx, "Paste JSON like `{\"hello\": \"Hi!\"}` or attach a "
                                          "`.json` file from `/tags export`.")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return await utils.error(ctx, "That isn't valid JSON. Expected an object like "
                                          "`{\"name\": \"content\"}`.")
        items: list[tuple[str, str]] = []
        if isinstance(data, dict) and isinstance(data.get("tags"), (dict, list)):
            data = data["tags"]
        if isinstance(data, dict):
            items = [(str(k), str(v)) for k, v in data.items()]
        elif isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict) and "name" in entry and "content" in entry:
                    items.append((str(entry["name"]), str(entry["content"])))
        if not items:
            return await utils.error(ctx, "No tags found in that JSON.")
        imported = skipped = 0
        for name, content in items[:200]:
            name, content = name.strip(), content.strip()
            if not _TAG_NAME.match(name) or not content or len(content) > 1900:
                skipped += 1
                continue
            ctx.bot.db.execute(
                "INSERT INTO tags(user_id,name,content) VALUES(?,?,?) "
                "ON CONFLICT(user_id,name) DO UPDATE SET content=excluded.content",
                (ctx.author.id, name, content))
            imported += 1
        skipped += max(0, len(items) - 200)
        await utils.ok(ctx, "Tags imported",
                       f"Imported/updated **{imported}** tag(s)"
                       + (f", skipped **{skipped}** invalid/extra." if skipped else "."))

    # --------------------------------------------------------------- utility
    @hybrid_group(name="utility", description="General utility tools")
    async def utility(self, ctx: commands.Context):
        await _group_help(ctx, self.utility)

    @utility.command(name="avatar", description="Show a user's avatar")
    async def util_avatar(self, ctx: commands.Context, user: discord.User | None = None):
        target = user or ctx.author
        url = str(target.display_avatar.replace(size=1024).url)
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"{target.display_name}'s avatar",
                                 f"[Open full size]({url})")
        embed.set_image(url=url)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="banner", description="Show a user's profile banner")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def util_banner(self, ctx: commands.Context, user: discord.User | None = None):
        await utils.defer(ctx)
        target = user or ctx.author
        try:
            fetched = await ctx.bot.fetch_user(target.id)
        except discord.HTTPException:
            return await utils.error(ctx, "I couldn't fetch that user from Discord.")
        if not fetched.banner:
            accent = f" Their accent colour is `#{fetched.accent_color.value:06x}`." \
                if fetched.accent_color else ""
            return await utils.error(ctx, f"{fetched.display_name} has no profile banner.{accent}")
        url = str(fetched.banner.replace(size=1024).url)
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"{fetched.display_name}'s banner",
                                 f"[Open full size]({url})")
        embed.set_image(url=url)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="boostcount", description="Server boost count and level")
    async def util_boostcount(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        g = ctx.guild
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"{g.name} boosts",
            f"Boosts: **{g.premium_subscription_count or 0}**\n"
            f"Level: **{g.premium_tier}**\n"
            f"Boosters I can see: **{len(g.premium_subscribers)}**"))

    @utility.command(name="emojiinfo", description="Info about an emoji")
    async def util_emojiinfo(self, ctx: commands.Context, emoji: str):
        emoji = emoji.strip()
        match = _EMOJI_RE.fullmatch(emoji)
        found = None
        if match:
            eid = int(match.group(3))
            found = ctx.bot.get_emoji(eid)
            if not found:
                ext = "gif" if match.group(1) else "png"
                url = f"https://cdn.discordapp.com/emojis/{eid}.{ext}?size=256"
                embed = utils.make_embed(
                    ctx.bot, ctx.author.id, f":{match.group(2)}:",
                    f"ID: `{eid}`\nAnimated: **{'yes' if match.group(1) else 'no'}**\n"
                    f"[Open image]({url})\n"
                    "It's from a server I'm not in, so I can't see more details.")
                embed.set_thumbnail(url=url)
                return await utils.reply(ctx, embed=embed)
        elif emoji.isdigit() or (ctx.guild and emoji):
            pool = ctx.guild.emojis if ctx.guild else []
            found = next((e for e in pool
                          if str(e.id) == emoji or e.name.lower() == emoji.strip(":").lower()), None)
        if found:
            embed = utils.make_embed(
                ctx.bot, ctx.author.id, f":{found.name}:",
                f"ID: `{found.id}`\nAnimated: **{'yes' if found.animated else 'no'}**\n"
                f"Server: **{found.guild.name if found.guild else 'unknown'}**\n"
                f"Available: **{'yes' if found.available else 'no'}**\n"
                f"[Open image]({found.url})")
            embed.set_thumbnail(url=str(found.url))
            return await utils.reply(ctx, embed=embed)
        if emoji and len(emoji) <= 8 and not emoji.isascii():
            points = " ".join(f"U+{ord(c):04X}" for c in emoji)
            return await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, f"{emoji} emoji",
                f"Unicode code point(s): `{points}`\n"
                f"[Look it up](https://emojipedia.org/search/?q={quote_plus(emoji)})"))
        await utils.error(ctx, "I couldn't find that emoji. Paste a custom emoji, give its "
                               "name/ID from this server, or send a unicode emoji.")

    @utility.command(name="icon", description="Show the server icon")
    async def util_icon(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        if not ctx.guild.icon:
            return await utils.error(ctx, f"**{ctx.guild.name}** has no server icon set.")
        url = str(ctx.guild.icon.replace(size=1024).url)
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"{ctx.guild.name} icon",
                                 f"[Open full size]({url})")
        embed.set_image(url=url)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="ip", description="Rough location/ISP for an IP or domain")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def util_ip(self, ctx: commands.Context, query: str):
        await utils.defer(ctx)
        query = query.strip().lower()
        query = re.sub(r"^https?://", "", query).split("/")[0].split(":")[0]
        try:
            addr = ipaddress.ip_address(query)
            if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local:
                return await utils.error(ctx, "That's a private/local address — nothing public to look up.")
            ip = str(addr)
        except ValueError:
            if not re.fullmatch(r"[a-z0-9.\-]{3,253}", query) or "." not in query:
                return await utils.error(ctx, "Give me a public IP address or a domain like `example.com`.")
            try:
                infos = await asyncio.wait_for(
                    asyncio.get_running_loop().getaddrinfo(query, None), timeout=8)
                ip = infos[0][4][0]
            except Exception:
                return await utils.error(ctx, f"I couldn't resolve `{query}`.")
        try:
            data = await fetch_json(
                f"http://ip-api.com/json/{quote(ip)}",
                params={"fields": "status,message,country,city,isp,query"})
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        if not isinstance(data, dict) or data.get("status") != "success":
            msg = data.get("message") if isinstance(data, dict) else None
            return await utils.error(ctx, f"Lookup failed{': ' + msg if msg else '.'}")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"IP lookup — {query}",
            f"IP: `{data.get('query', ip)}`\n"
            f"City: **{data.get('city') or 'unknown'}**\n"
            f"Country: **{data.get('country') or 'unknown'}**\n"
            f"ISP: **{data.get('isp') or 'unknown'}**\n"
            "_City-level estimate only — this is not a precise location._"))

    @utility.command(name="listbots", description="List bots in this server")
    async def util_listbots(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        bots = sorted((m for m in ctx.guild.members if m.bot), key=lambda m: m.name.lower())
        lines = [f"• {m.mention} (`{m.id}`)" for m in bots]
        note = "" if ctx.guild.chunked else "\n_Member list may be partial until the server is fully loaded._"
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"Bots in {ctx.guild.name} ({len(bots)})",
            _joined(lines) + note))

    @utility.command(name="listemoji", description="List this server's custom emoji")
    async def util_listemoji(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        emojis = sorted(ctx.guild.emojis, key=lambda e: e.name.lower())
        lines = [f"{e} `:{e.name}:` (`{e.id}`)" for e in emojis]
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id,
            f"Emoji in {ctx.guild.name} ({len(emojis)}/{ctx.guild.emoji_limit})",
            _joined(lines)))

    @utility.command(name="listroles", description="List this server's roles")
    async def util_listroles(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        roles = sorted(ctx.guild.roles, reverse=True)
        lines = [f"• {r.mention} — {len(r.members)} member(s) (`{r.id}`)" for r in roles]
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"Roles in {ctx.guild.name} ({len(roles)})",
            _joined(lines)))

    @utility.command(name="math", description="Calculate a maths expression")
    async def util_math(self, ctx: commands.Context, *, expression: str = ""):
        expression = expression.strip()
        if not expression:
            return await utils.error(ctx, "Give me an expression, e.g. `/utility math 2*(3+4)^2`. "
                                          "Functions: sqrt, sin, cos, tan, log, floor, ceil, abs, round; constants pi, e.")
        try:
            result = utils.safe_math(expression)
        except (ValueError, ZeroDivisionError, OverflowError, SyntaxError) as exc:
            return await utils.error(ctx, f"Couldn't calculate that: {exc}")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "🧮 Math",
            f"`{utils.truncate(expression, 200)}` = **{utils.fmt_num(result)}**"))

    @utility.group(name="medaltv", description="Medal.tv tools")
    async def util_medaltv(self, ctx: commands.Context):
        await _group_help(ctx, self.util_medaltv)

    @util_medaltv.command(name="repost", description="Repost a public Medal.tv clip")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def util_medaltv_repost(self, ctx: commands.Context, url: str):
        await utils.defer(ctx)
        url = url.strip()
        host = (urlparse(url).hostname or "").lower()
        if host not in ("medal.tv", "www.medal.tv"):
            return await utils.error(ctx, "That isn't a Medal.tv link. Paste a public "
                                          "`https://medal.tv/clips/...` URL.")
        try:
            await guard_public_url(url)
            page = await fetch_text(url, max_bytes=1024 * 1024)
        except HttpError as exc:
            return await utils.error(ctx, f"Medal.tv blocked or failed that fetch: {exc} "
                                          "The clip may be private or the site may be rate-limiting.")

        def meta(prop: str) -> str:
            for pattern in (rf'<meta[^>]+property=["\']{prop}["\'][^>]+content=["\']([^"\']+)["\']',
                            rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']{prop}["\']'):
                m = re.search(pattern, page, re.IGNORECASE)
                if m:
                    return html.unescape(m.group(1)).strip()
            return ""

        title = meta("og:title") or "Medal.tv clip"
        image = meta("og:image")
        if not image:
            return await utils.error(ctx, "I opened the page but Medal.tv didn't expose a "
                                          "preview image (it may be private or blocked). "
                                          f"Original link: {url}")
        embed = utils.make_embed(ctx.bot, ctx.author.id, title[:256],
                                 f"[Watch on Medal.tv]({url})\nShared by {ctx.author.mention}")
        embed.set_image(url=image)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="membercount", description="Server member count")
    async def util_membercount(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        g = ctx.guild
        bots = sum(1 for m in g.members if m.bot)
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"{g.name} members",
            f"Total: **{g.member_count or len(g.members):,}**\n"
            f"Humans I can see: **{len(g.members) - bots:,}**\n"
            f"Bots I can see: **{bots:,}**"))

    @utility.command(name="palindrome", description="Check if text reads the same backwards")
    async def util_palindrome(self, ctx: commands.Context, *, text: str = ""):
        cleaned = re.sub(r"[^a-z0-9]", "", text.lower())
        if not cleaned:
            return await utils.error(ctx, "Give me some text to check, e.g. `racecar`.")
        verdict = cleaned == cleaned[::-1]
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "Palindrome check",
            f"`{utils.truncate(text.strip(), 200)}` is "
            f"{'**a palindrome** ✅' if verdict else '**not a palindrome** ❌'}"
            f"\nCleaned: `{utils.truncate(cleaned, 200)}`"))

    @utility.command(name="roleinfo", description="Info about a server role (name or ID)")
    async def util_roleinfo(self, ctx: commands.Context, *, role: str = ""):
        if not await utils.require_guild(ctx):
            return
        role = role.strip()
        if not role:
            return await utils.error(ctx, "Give me a role name or ID, e.g. `/utility roleinfo Moderator`.")
        found = None
        if role.isdigit():
            found = ctx.guild.get_role(int(role))
        if not found:
            found = next((r for r in ctx.guild.roles if r.name.lower() == role.lower()), None)
        if not found:
            matches = [r for r in ctx.guild.roles if role.lower() in r.name.lower()]
            if len(matches) == 1:
                found = matches[0]
            elif len(matches) > 1:
                names = ", ".join(f"`{r.name}`" for r in matches[:10])
                return await utils.error(ctx, f"Several roles match: {names}. Be more specific.")
        if not found:
            return await utils.error(ctx, f"No role matching `{role}` in this server.")
        perms = [name.replace("_", " ") for name, value in found.permissions if value]
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"Role — {found.name}",
                                 color=found.color if found.color.value else None)
        embed.add_field(name="ID", value=f"`{found.id}`", inline=True)
        embed.add_field(name="Members", value=str(len(found.members)), inline=True)
        embed.add_field(name="Position", value=str(found.position), inline=True)
        embed.add_field(name="Colour", value=f"`#{found.color.value:06x}`", inline=True)
        embed.add_field(name="Hoisted", value="Yes" if found.hoist else "No", inline=True)
        embed.add_field(name="Mentionable", value="Yes" if found.mentionable else "No", inline=True)
        embed.add_field(name="Created", value=f"<t:{int(found.created_at.timestamp())}:F>",
                        inline=False)
        embed.add_field(name=f"Permissions ({len(perms)})",
                        value=utils.truncate(", ".join(perms) or "None", 1000), inline=False)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="screenshot", description="Screenshot a public website")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def util_screenshot(self, ctx: commands.Context, url: str):
        await utils.defer(ctx)
        url = url.strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            url = "https://" + url
        try:
            url = await guard_public_url(url)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        shot = f"https://image.thum.io/get/width/1200/{url}"
        embed = utils.make_embed(ctx.bot, ctx.author.id, "Website screenshot",
                                 f"[{url}]({url})\n"
                                 "_Rendered by thum.io — it can take a few seconds to appear._")
        embed.set_image(url=shot)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="stats", description="Bot statistics")
    async def util_stats(self, ctx: commands.Context):
        started = getattr(self.bot, "started_at", time.time())
        users = sum(g.member_count or 0 for g in self.bot.guilds)
        latency = getattr(self.bot, "latency", float("nan"))
        lines = [
            f"Uptime: **{utils.human_duration(time.time() - started)}** "
            f"(since <t:{int(started)}:R>)",
            f"Servers: **{len(self.bot.guilds):,}**",
            f"Users (approx., summed server sizes): **{users:,}**",
            f"Commands: **{utils.total_commands(self.bot)}**",
            f"Python: **{platform.python_version()}**",
            f"discord.py: **{discord.__version__}**",
        ]
        if latency == latency and latency != float("inf"):
            lines.append(f"Latency: **{round(latency * 1000)} ms**")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"{settings.bot_name} stats", "\n".join(lines)))

    @utility.command(name="timer", description="Set a reminder (max 7 days)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def util_timer(self, ctx: commands.Context, duration: str, *, message: str = ""):
        seconds = utils.parse_duration(duration)
        if seconds <= 0:
            return await utils.error(ctx, "Give a duration like `10m`, `1h30m`, `2d` or plain seconds.")
        if seconds > 7 * 86400:
            return await utils.error(ctx, "Timers are capped at 7 days.")
        message = _no_mass_mentions((message or "Reminder!").strip()[:500])
        channel, author = ctx.channel, ctx.author
        when = int(time.time() + seconds)

        async def fire():
            try:
                await asyncio.sleep(seconds)
                text = f"⏰ {author.mention} {message}"
                try:
                    await author.send(f"⏰ Reminder: {message}")
                    return
                except (discord.HTTPException, discord.Forbidden):
                    pass
                try:
                    await channel.send(text, allowed_mentions=discord.AllowedMentions(users=[author]))
                except (discord.HTTPException, discord.Forbidden):
                    pass
            except asyncio.CancelledError:
                pass

        task = asyncio.create_task(fire())
        self._timers.add(task)
        task.add_done_callback(self._timers.discard)
        await utils.ok(ctx, "⏰ Timer set",
                       f"I'll remind you <t:{when}:R> (<t:{when}:F>): {message}\n"
                       "_Note: timers don't survive a bot restart._")

    @utility.command(name="timestamp", description="Build Discord timestamps from a date")
    async def util_timestamp(self, ctx: commands.Context, date: str,
                             offset_hours: float = 0.0):
        if not -12 <= offset_hours <= 14:
            return await utils.error(ctx, "Timezone offset must be between -12 and +14 hours "
                                          "(e.g. `5.5` for IST, `6` for Bangladesh).")
        raw = date.strip().replace("T", " ")
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return await utils.error(ctx, "Use `YYYY-MM-DD HH:MM`, e.g. `2026-12-25 18:30`, "
                                          "plus your UTC offset in hours.")
        aware = parsed.replace(tzinfo=timezone(timedelta(hours=offset_hours)))
        epoch = int(aware.timestamp())
        lines = [f"Input: `{raw}` at UTC{offset_hours:+g}"]
        for style, label in (("F", "Full"), ("f", "Short date/time"), ("D", "Date"),
                             ("d", "Short date"), ("T", "Time"), ("t", "Short time"),
                             ("R", "Relative")):
            lines.append(f"{label}: <t:{epoch}:{style}>  →  `<t:{epoch}:{style}>`")
        lines.append(f"Unix epoch: `{epoch}`")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "Discord timestamps", "\n".join(lines)))

    @utility.command(name="userinfo", description="Info about a user")
    async def util_userinfo(self, ctx: commands.Context, user: discord.User | None = None):
        target = user or ctx.author
        member = ctx.guild.get_member(target.id) if ctx.guild else None
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"{target.display_name}")
        embed.set_thumbnail(url=str(target.display_avatar.url))
        embed.add_field(name="Username", value=f"`{target}`", inline=True)
        embed.add_field(name="ID", value=f"`{target.id}`", inline=True)
        embed.add_field(name="Bot", value="Yes" if target.bot else "No", inline=True)
        embed.add_field(name="Account created",
                        value=f"<t:{int(target.created_at.timestamp())}:F> "
                              f"(<t:{int(target.created_at.timestamp())}:R>)", inline=False)
        if member:
            if member.joined_at:
                embed.add_field(name="Joined this server",
                                value=f"<t:{int(member.joined_at.timestamp())}:F> "
                                      f"(<t:{int(member.joined_at.timestamp())}:R>)", inline=False)
            roles = [r.mention for r in reversed(member.roles) if r != ctx.guild.default_role]
            embed.add_field(name=f"Roles ({len(roles)})",
                            value=utils.truncate(" ".join(roles) or "None", 1000), inline=False)
            embed.add_field(name="Status", value=str(member.status), inline=True)
            embed.add_field(name="Top role", value=member.top_role.mention, inline=True)
        elif ctx.guild:
            embed.add_field(name="Server", value="Not a member of this server.", inline=False)
        await utils.reply(ctx, embed=embed)

    @utility.command(name="vanity", description="Check if a Discord invite code looks taken")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def util_vanity(self, ctx: commands.Context, code: str):
        await utils.defer(ctx)
        code = code.strip().rstrip("/").split("/")[-1]
        if not re.fullmatch(r"[A-Za-z0-9\-_]{2,32}", code):
            return await utils.error(ctx, "Give me an invite code like `discord` or a "
                                          "`discord.gg/code` link.")
        try:
            data = await fetch_json(
                f"https://discord.com/api/v10/invites/{quote(code)}", cache_ttl=0)
        except HttpError as exc:
            if "404" in str(exc):
                return await utils.reply(ctx, embed=utils.make_embed(
                    ctx.bot, ctx.author.id, f"discord.gg/{code}",
                    "No invite with this code was found, so it **may** be available.\n"
                    "_Not guaranteed:_ vanity URLs need a Level 3 boosted server, Discord "
                    "reserves some words, and a code can be taken at any moment."))
            return await utils.error(ctx, str(exc))
        guild = (data or {}).get("guild") or {}
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"discord.gg/{code}",
            "This code is **taken**"
            + (f" by **{guild.get('name')}**." if guild.get("name") else ".")))

    @utility.command(name="ytsearch", description="Search YouTube")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def util_ytsearch(self, ctx: commands.Context, *, query: str = ""):
        query = query.strip()
        if not query:
            return await utils.error(ctx, "What should I search YouTube for?")
        await utils.defer(ctx)
        search_link = utils.search_url("youtube", query)
        results: list[tuple[str, str, str]] = []  # title, url, extra
        piped_instances = ("https://pipedapi.kavin.rocks", "https://pipedapi.adminforge.de",
                           "https://api.piped.yt")
        for base in piped_instances:
            try:
                data = await fetch_json(f"{base}/search",
                                        params={"q": query, "filter": "videos"}, timeout=10)
                for item in (data or {}).get("items", [])[:5]:
                    url = item.get("url") or ""
                    if url.startswith("/watch"):
                        url = "https://www.youtube.com" + url
                    if item.get("title") and url:
                        extra = item.get("uploaderName") or ""
                        results.append((str(item["title"]), url, str(extra)))
                if results:
                    break
            except HttpError:
                continue
        if not results:
            for base in ("https://inv.nadeko.net", "https://invidious.nerdvpn.de"):
                try:
                    data = await fetch_json(f"{base}/api/v1/search",
                                            params={"q": query, "type": "video"}, timeout=10)
                    for item in (data or [])[:5]:
                        if isinstance(item, dict) and item.get("videoId") and item.get("title"):
                            results.append((str(item["title"]),
                                            f"https://www.youtube.com/watch?v={item['videoId']}",
                                            str(item.get("author") or "")))
                    if results:
                        break
                except HttpError:
                    continue
        if not results:
            return await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, f"YouTube search — {utils.truncate(query, 80)}",
                "The public search mirrors I use are unreachable right now, so I can't list "
                f"videos honestly.\n[Open YouTube results]({search_link})"))
        lines = [f"{i}. [{utils.truncate(title, 90)}]({url})"
                 + (f" — {extra}" if extra else "")
                 for i, (title, url, extra) in enumerate(results, 1)]
        lines.append(f"\n[All results on YouTube]({search_link})")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"YouTube — {utils.truncate(query, 80)}",
            "\n".join(lines)))


async def setup(bot):
    await bot.add_cog(UtilityCog(bot))
