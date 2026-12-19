"""Twitch category: live status via the official Helix API (app access token)."""
from __future__ import annotations

import re
import time

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

CD = commands.cooldown(1, 10, commands.BucketType.user)


class TwitchCog(commands.Cog):
    category = "Twitch"

    def __init__(self, bot):
        self.bot = bot
        self._token = ""
        self._token_expires = 0.0

    async def _app_token(self) -> str:
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        data = await fetch_json(
            "https://id.twitch.tv/oauth2/token", method="POST", cache_ttl=0,
            data={"client_id": settings.twitch_client_id,
                  "client_secret": settings.twitch_client_secret,
                  "grant_type": "client_credentials"})
        self._token = str((data or {}).get("access_token") or "")
        self._token_expires = time.time() + float((data or {}).get("expires_in") or 3600)
        if not self._token:
            raise HttpError("Twitch did not return an access token.")
        return self._token

    @hybrid_group("twitch", "Twitch live status")
    async def twitch(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Twitch", "Pick a subcommand: live."))

    @twitch.command(name="live", description="Check if a Twitch channel is live")
    @CD
    async def twitch_live(self, ctx, channel: str):
        channel = channel.strip().lstrip("@").lower()
        channel = re.sub(r"^https?://(www\.)?twitch\.tv/", "", channel).split("/")[0]
        if not re.fullmatch(r"[a-z0-9_]{3,25}", channel):
            return await utils.error(ctx, "Give a valid Twitch channel name, e.g. `shroud`.")
        link = f"https://www.twitch.tv/{channel}"
        if not settings.twitch_client_id or not settings.twitch_client_secret:
            return await utils.error(
                ctx, utils.missing_key(ctx, "TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET")
                + f"\nChannel: {link}")
        await utils.defer(ctx)
        try:
            token = await self._app_token()
            headers = {"Client-Id": settings.twitch_client_id,
                       "Authorization": f"Bearer {token}"}
            users = await fetch_json("https://api.twitch.tv/helix/users",
                                     params={"login": channel}, headers=headers)
            streams = await fetch_json("https://api.twitch.tv/helix/streams",
                                       params={"user_login": channel}, headers=headers, cache_ttl=30)
        except HttpError as exc:
            return await utils.error(ctx, f"{exc}\nChannel: {link}")
        user_rows = (users or {}).get("data") or []
        if not user_rows:
            return await utils.error(ctx, f"No Twitch channel named `{channel}` was found.")
        user = user_rows[0]
        stream_rows = (streams or {}).get("data") or []
        if stream_rows:
            s = stream_rows[0]
            embed = utils.make_embed(
                self.bot, ctx.author.id, f"🔴 {user.get('display_name', channel)} is LIVE",
                f"**{s.get('title', '')}**\n"
                f"Game: {s.get('game_name') or '—'}\n"
                f"Viewers: {int(s.get('viewer_count') or 0):,}\n"
                f"Started: {s.get('started_at', '—')}\n{link}",
                color=discord.Color.purple())
            thumb = str(s.get("thumbnail_url") or "").replace("{width}", "640").replace("{height}", "360")
            if thumb:
                embed.set_image(url=thumb)
        else:
            embed = utils.make_embed(
                self.bot, ctx.author.id, f"⚫ {user.get('display_name', channel)} is offline",
                f"{utils.truncate(str(user.get('description') or ''), 300)}\n{link}",
                color=discord.Color.purple())
        if user.get("profile_image_url"):
            embed.set_thumbnail(url=user["profile_image_url"])
        await utils.reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(TwitchCog(bot))
