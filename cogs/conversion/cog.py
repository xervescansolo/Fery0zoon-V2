"""Conversion category: encodings, ID lookups, QR, image-to-GIF, timezones."""
from __future__ import annotations

import asyncio
import base64
import binascii
import io
import re
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord.ext import commands

from config import settings
from core import image_utils, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json, fetch_text


async def _group_help(ctx: commands.Context, group) -> None:
    if ctx.invoked_subcommand is None:
        names = ", ".join(f"`/{c.qualified_name}`" for c in group.commands)
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"/{group.qualified_name}",
            f"Pick a subcommand:\n{names}"))


class ConversionCog(commands.Cog):
    category = "Conversion"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="conversion", description="Conversion tools")
    async def conversion(self, ctx: commands.Context):
        await _group_help(ctx, self.conversion)

    # ---------------------------------------------------------------- base64
    @conversion.group(name="base64", description="Base64 encode/decode")
    async def conv_base64(self, ctx: commands.Context):
        await _group_help(ctx, self.conv_base64)

    @conv_base64.command(name="encode", description="Encode text to Base64")
    async def b64_encode(self, ctx: commands.Context, *, text: str = ""):
        if not text:
            return await utils.error(ctx, "Give me text to encode.")
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "Base64 encode",
            f"Input: `{utils.truncate(text, 300)}`\n"
            f"Output:\n```\n{utils.truncate(encoded, 1500)}\n```"))

    @conv_base64.command(name="decode", description="Decode Base64 to text")
    async def b64_decode(self, ctx: commands.Context, *, text: str = ""):
        cleaned = re.sub(r"\s+", "", text)
        if not cleaned:
            return await utils.error(ctx, "Give me Base64 text to decode.")
        try:
            decoded = base64.b64decode(cleaned, validate=True).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return await utils.error(ctx, "That isn't valid Base64 UTF-8 text.")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "Base64 decode",
            f"Output:\n```\n{utils.truncate(decoded, 1500)}\n```"))

    # ------------------------------------------------------------- discord id
    @conversion.command(name="discordid2user", description="Look up a Discord user by ID")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def discord_id_to_user(self, ctx: commands.Context, user_id: str):
        user_id = user_id.strip().strip("<@!>")
        if not user_id.isdigit() or not 15 <= len(user_id) <= 21:
            return await utils.error(ctx, "Give me a numeric Discord user ID (15–21 digits).")
        await utils.defer(ctx)
        try:
            user = await ctx.bot.fetch_user(int(user_id))
        except discord.NotFound:
            return await utils.error(ctx, f"No Discord user exists with ID `{user_id}`.")
        except discord.HTTPException:
            return await utils.error(ctx, "Discord wouldn't return that user right now.")
        embed = utils.make_embed(ctx.bot, ctx.author.id, user.display_name,
                                 f"Username: `{user}`\nID: `{user.id}`\n"
                                 f"Bot: **{'yes' if user.bot else 'no'}**\n"
                                 f"Created: <t:{int(user.created_at.timestamp())}:F> "
                                 f"(<t:{int(user.created_at.timestamp())}:R>)")
        embed.set_thumbnail(url=str(user.display_avatar.url))
        await utils.reply(ctx, embed=embed)

    @conversion.command(name="discorduser2id", description="Get a Discord user's ID")
    async def discord_user_to_id(self, ctx: commands.Context,
                                 user: discord.User | None = None):
        target = user or ctx.author
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "Discord user ID",
            f"{target.mention} (`{target}`)\nID: `{target.id}`"))

    # -------------------------------------------------------------- image2gif
    @conversion.command(name="image2gif", description="Turn an attached image into a GIF")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def image_to_gif(self, ctx: commands.Context,
                           attachment: discord.Attachment | None = None):
        att = attachment or (ctx.message.attachments[0]
                             if ctx.message and ctx.message.attachments else None)
        if att is None:
            return await utils.error(ctx, "Attach an image to the command "
                                          "(slash: use the attachment option).")
        await utils.defer(ctx)
        try:
            raw = await utils.get_image_bytes(ctx, attachment=att)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))

        def build() -> io.BytesIO:
            img = image_utils.load_image(raw)
            frames = image_utils.animated_frames(img, "pulse", frames=16)
            buf = io.BytesIO()
            frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:],
                           duration=80, loop=0)
            buf.seek(0)
            return buf

        try:
            buf = await asyncio.to_thread(build)
        except Exception:
            return await utils.error(ctx, "I couldn't read that file as an image. "
                                          "Try a PNG or JPG.")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "Image → GIF", "Pulsing animated GIF created."),
            file=discord.File(buf, filename="animated.gif"))

    # -------------------------------------------------------------------- qr
    @conversion.group(name="qr", description="QR code tools")
    async def conv_qr(self, ctx: commands.Context):
        await _group_help(ctx, self.conv_qr)

    @conv_qr.command(name="generate", description="Generate a QR code")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def qr_generate(self, ctx: commands.Context, *, text: str = ""):
        text = text.strip()
        if not text:
            return await utils.error(ctx, "Give me text or a link to put in the QR code.")
        if len(text) > 1000:
            return await utils.error(ctx, "QR content is capped at 1000 characters here.")
        try:
            file = utils.qr_file(text)
        except Exception:
            return await utils.error(ctx, "That text is too large for a QR code.")
        embed = utils.make_embed(ctx.bot, ctx.author.id, "QR code",
                                 f"Content: `{utils.truncate(text, 200)}`")
        embed.set_image(url="attachment://qr.png")
        await utils.reply(ctx, embed=embed, file=file)

    @conv_qr.command(name="scan", description="Decode a QR code from an attached image")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def qr_scan(self, ctx: commands.Context,
                      attachment: discord.Attachment | None = None):
        att = attachment or (ctx.message.attachments[0]
                             if ctx.message and ctx.message.attachments else None)
        if att is None:
            return await utils.error(ctx, "Attach an image containing a QR code.")
        await utils.defer(ctx)
        try:
            raw = await utils.get_image_bytes(ctx, attachment=att)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))

        def decode() -> str | None:
            """None = no decoder installed; '' = decoder ran, nothing found."""
            try:
                from pyzbar.pyzbar import decode as zbar_decode
                from PIL import Image
                results = zbar_decode(Image.open(io.BytesIO(raw)))
                return results[0].data.decode("utf-8", "replace") if results else ""
            except ImportError:
                pass
            try:
                import cv2
                import numpy as np
                img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    return ""
                data, _points, _straight = cv2.QRCodeDetector().detectAndDecode(img)
                return data or ""
            except ImportError:
                return None

        try:
            result = await asyncio.to_thread(decode)
        except Exception:
            return await utils.error(ctx, "I couldn't read that file as an image.")
        if result is None:
            return await utils.error(
                ctx, "No QR decoder is installed on the bot host, so I can't scan images yet. "
                     "The owner can enable this by installing `pyzbar` (plus the system "
                     "`libzbar0` library) or `opencv-python-headless`, then restarting. "
                     "Generating QR codes with `/conversion qr generate` works without it.")
        if not result:
            return await utils.error(ctx, "No QR code was found in that image. "
                                          "Try a clearer, straight-on picture.")
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "QR code decoded",
            f"```\n{utils.truncate(result, 1500)}\n```"
            "_Check links carefully before opening them._"))

    # ---------------------------------------------------------------- roblox
    @conversion.command(name="robloxid2user", description="Look up a Roblox user by ID")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def roblox_id_to_user(self, ctx: commands.Context, user_id: str):
        user_id = user_id.strip()
        if not user_id.isdigit():
            return await utils.error(ctx, "Give me a numeric Roblox user ID.")
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"https://users.roblox.com/v1/users/{user_id}")
        except HttpError as exc:
            if "404" in str(exc):
                return await utils.error(ctx, f"No Roblox user exists with ID `{user_id}`.")
            return await utils.error(ctx, str(exc))
        created = str(data.get("created") or "")[:10]
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"Roblox — {data.get('displayName') or data.get('name')}",
            f"Username: `{data.get('name')}`\n"
            f"Display name: **{data.get('displayName')}**\n"
            f"ID: `{data.get('id')}`\n"
            + (f"Joined: **{created}**\n" if created else "")
            + f"Banned: **{'yes' if data.get('isBanned') else 'no'}**\n"
            f"[Profile](https://www.roblox.com/users/{data.get('id')}/profile)"))

    @conversion.command(name="robloxuser2id", description="Look up a Roblox user's ID")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def roblox_user_to_id(self, ctx: commands.Context, username: str):
        username = username.strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", username):
            return await utils.error(ctx, "Roblox usernames are 3–20 letters, numbers or `_`.")
        await utils.defer(ctx)
        try:
            data = await fetch_json(
                "https://users.roblox.com/v1/usernames/users", method="POST",
                json_body={"usernames": [username], "excludeBannedUsers": False},
                cache_ttl=0)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        entries = (data or {}).get("data") or []
        if not entries:
            return await utils.error(ctx, f"No Roblox user named `{username}` was found.")
        entry = entries[0]
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"Roblox — {entry.get('displayName') or entry.get('name')}",
            f"Username: `{entry.get('name')}`\n"
            f"Display name: **{entry.get('displayName')}**\n"
            f"ID: `{entry.get('id')}`\n"
            f"[Profile](https://www.roblox.com/users/{entry.get('id')}/profile)"))

    # -------------------------------------------------------------- telegram
    @conversion.command(name="telegramuser2id",
                        description="Resolve a public Telegram username to its ID")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def telegram_user_to_id(self, ctx: commands.Context, username: str):
        username = username.strip().lstrip("@").rstrip("/").split("/")[-1]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
            return await utils.error(ctx, "Telegram usernames are 5–32 characters, starting "
                                          "with a letter (letters, numbers, `_`).")
        await utils.defer(ctx)
        token = settings.telegram_bot_token
        if token:
            try:
                data = await fetch_json(
                    f"https://api.telegram.org/bot{token}/getChat",
                    params={"chat_id": f"@{username}"}, cache_ttl=0)
            except HttpError as exc:
                return await utils.error(
                    ctx, f"Telegram's bot API couldn't resolve @{username} ({exc}). "
                         "Public channels/groups resolve this way; private users usually "
                         "only resolve if they've interacted with the bot.")
            result = (data or {}).get("result") or {}
            if result.get("id") is not None:
                name = result.get("title") or " ".join(
                    p for p in (result.get("first_name"), result.get("last_name")) if p)
                return await utils.reply(ctx, embed=utils.make_embed(
                    ctx.bot, ctx.author.id, f"Telegram — @{username}",
                    f"ID: `{result['id']}`\nType: **{result.get('type', 'unknown')}**"
                    + (f"\nName: **{name}**" if name else "")
                    + f"\n[Open](https://t.me/{username})"))
            return await utils.error(ctx, f"Telegram returned no ID for @{username}.")
        # No bot token: check the public page, but never invent an ID.
        try:
            page = await fetch_text(f"https://t.me/{quote(username)}")
        except HttpError as exc:
            return await utils.error(ctx, f"I couldn't reach t.me to check @{username}: {exc}")
        id_match = re.search(r"tg://user\?id=(\d+)", page)
        if id_match:
            return await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, f"Telegram — @{username}",
                f"ID: `{id_match.group(1)}`\n[Open](https://t.me/{username})"))
        title_match = re.search(r'<meta property="og:title" content="([^"]+)"', page)
        exists = f"tg://resolve?domain={username}" in page or bool(title_match)
        if exists:
            name = f" (**{title_match.group(1)}**)" if title_match else ""
            return await utils.error(
                ctx, f"@{username}{name} exists, but Telegram doesn't publish numeric IDs "
                     "on public profile pages, so I can't give you a trustworthy ID. "
                     "The bot owner can set `TELEGRAM_BOT_TOKEN` in `.env` to enable "
                     "API lookups (works for public channels/groups, and users who have "
                     "interacted with that bot).")
        await utils.error(ctx, f"No public Telegram account found for @{username}.")

    # -------------------------------------------------------------- timezone
    @conversion.group(name="timezone", description="Your timezone settings")
    async def conv_timezone(self, ctx: commands.Context):
        await _group_help(ctx, self.conv_timezone)

    @conv_timezone.command(name="set", description="Save your timezone (e.g. Asia/Dhaka)")
    async def timezone_set(self, ctx: commands.Context, timezone_name: str):
        name = timezone_name.strip()
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            return await utils.error(
                ctx, f"`{name}` isn't a known timezone. Use an IANA name like "
                     "`Asia/Dhaka`, `Asia/Kolkata`, `Europe/London` or `America/New_York`.")
        ctx.bot.db.set_user(ctx.author.id, timezone=name)
        now = datetime.now(ZoneInfo(name))
        await utils.ok(ctx, "Timezone saved",
                       f"Your timezone is now `{name}` — currently "
                       f"**{now:%Y-%m-%d %H:%M}** (UTC{now:%z}).")

    @conv_timezone.command(name="view", description="View current time in a timezone")
    async def timezone_view(self, ctx: commands.Context,
                            user: discord.User | None = None, timezone_name: str = ""):
        if timezone_name.strip():
            name, whose = timezone_name.strip(), "That timezone"
        else:
            target = user or ctx.author
            name = ctx.bot.db.user(target.id).get("timezone") or "UTC"
            whose = f"{target.display_name}'s timezone"
        try:
            zone = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            return await utils.error(ctx, f"`{name}` isn't a known IANA timezone name.")
        now = datetime.now(zone)
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"🕐 {whose} — {name}",
            f"Now: **{now:%A, %Y-%m-%d %H:%M:%S}**\n"
            f"UTC offset: **UTC{now:%z}**\n"
            f"Discord time: <t:{int(now.timestamp())}:F>"))


async def setup(bot):
    await bot.add_cog(ConversionCog(bot))
