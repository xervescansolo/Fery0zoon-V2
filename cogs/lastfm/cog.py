"""LastFM category: scrobbles via ws.audioscrobbler.com/2.0 (public data)."""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

CD = commands.cooldown(1, 10, commands.BucketType.user)
API = "https://ws.audioscrobbler.com/2.0/"
PERIODS = {"overall", "7day", "1month", "3month", "6month", "12month"}


def _artist_name(track: dict) -> str:
    artist = track.get("artist") or {}
    return artist.get("#text") or artist.get("name") or "Unknown artist"


def _image(item: dict) -> str:
    for img in reversed(item.get("image") or []):
        if img.get("#text"):
            return img["#text"]
    return ""


class LastFmCog(commands.Cog):
    category = "LastFM"

    def __init__(self, bot):
        self.bot = bot

    async def _api(self, method: str, **params):
        data = await fetch_json(API, params={"method": method, "api_key": settings.lastfm_api_key,
                                             "format": "json", **params})
        if isinstance(data, dict) and data.get("error"):
            raise HttpError(f"Last.fm: {data.get('message') or 'request failed'}")
        return data or {}

    async def _username(self, ctx, username: str | None) -> str | None:
        name = (username or "").strip() or (self.bot.db.user(ctx.author.id).get("lastfm") or "").strip()
        if not name:
            await utils.error(ctx, "No Last.fm username saved. Use `/lastfm login <username>` "
                                   "or pass a username to this command.")
            return None
        if not settings.lastfm_api_key:
            await utils.error(ctx, utils.missing_key(ctx, "LASTFM_API_KEY"))
            return None
        return name

    async def _recent(self, username: str, limit: int = 1) -> list[dict]:
        data = await self._api("user.getrecenttracks", user=username, limit=limit)
        tracks = (data.get("recenttracks") or {}).get("track") or []
        return tracks if isinstance(tracks, list) else [tracks]

    @hybrid_group("lastfm", "Last.fm scrobbles: login, latest, now playing, top lists")
    async def lastfm(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "LastFM",
            "Pick a subcommand: login, logout, latest, nowplaying, spotify link, "
            "topalbums, topartists, toptracks."))

    @lastfm.command(name="login", description="Save your Last.fm username")
    @CD
    async def lastfm_login(self, ctx, username: str):
        username = username.strip()
        if not re.fullmatch(r"[\w.\-]{1,64}", username):
            return await utils.error(ctx, "That doesn't look like a valid Last.fm username.")
        self.bot.db.set_user(ctx.author.id, lastfm=username)
        await utils.ok(ctx, "🎧 Last.fm saved",
                       f"Username `{username}` saved. Try `/lastfm nowplaying`.")

    @lastfm.command(name="logout", description="Remove your saved Last.fm username")
    @CD
    async def lastfm_logout(self, ctx):
        self.bot.db.set_user(ctx.author.id, lastfm="")
        await utils.ok(ctx, "🎧 Last.fm removed", "Your saved Last.fm username was cleared.")

    @lastfm.command(name="latest", description="Show the latest scrobbled track")
    @CD
    async def lastfm_latest(self, ctx, username: str | None = None):
        await self._show_recent(ctx, username, now_only=False)

    @lastfm.command(name="nowplaying", description="Show what is playing right now")
    @CD
    async def lastfm_nowplaying(self, ctx, username: str | None = None):
        await self._show_recent(ctx, username, now_only=True)

    async def _show_recent(self, ctx, username: str | None, now_only: bool):
        name = await self._username(ctx, username)
        if not name:
            return
        await utils.defer(ctx)
        try:
            tracks = await self._recent(name, limit=1)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        if not tracks:
            return await utils.error(ctx, f"No scrobbles found for `{name}`.")
        track = tracks[0]
        playing = bool((track.get("@attr") or {}).get("nowplaying"))
        if now_only and not playing:
            return await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🎧 Not playing",
                f"`{name}` isn't playing anything right now.\n"
                f"Last track: **{track.get('name', '?')}** — {_artist_name(track)}"))
        title = "🎧 Now playing" if playing else "🎧 Latest track"
        album = (track.get("album") or {}).get("#text") or ""
        when = "" if playing else f"\nScrobbled: {(track.get('date') or {}).get('#text', '—')}"
        embed = utils.make_embed(
            self.bot, ctx.author.id, title,
            f"**{track.get('name', '?')}**\nby {_artist_name(track)}"
            + (f"\non {album}" if album else "") + when
            + f"\nUser: [{name}](https://www.last.fm/user/{quote_plus(name)})")
        if _image(track):
            embed.set_thumbnail(url=_image(track))
        await utils.reply(ctx, embed=embed)

    @lastfm.group(name="spotify", description="Spotify helpers for your Last.fm tracks")
    async def lastfm_spotify(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "LastFM Spotify", "Pick a subcommand: link."))

    @lastfm_spotify.command(name="link", description="Spotify search link for your latest track")
    @CD
    async def lastfm_spotify_link(self, ctx, username: str | None = None):
        name = await self._username(ctx, username)
        if not name:
            return
        await utils.defer(ctx)
        try:
            tracks = await self._recent(name, limit=1)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        if not tracks:
            return await utils.error(ctx, f"No scrobbles found for `{name}`.")
        track = tracks[0]
        query = f"{_artist_name(track)} {track.get('name', '')}".strip()
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎵 Spotify link",
            f"Latest track: **{track.get('name', '?')}** — {_artist_name(track)}\n"
            f"[Open in Spotify search](https://open.spotify.com/search/{quote_plus(query)})"))

    async def _top(self, ctx, username: str | None, period: str, kind: str):
        name = await self._username(ctx, username)
        if not name:
            return
        period = period if period in PERIODS else "overall"
        method = {"albums": "user.gettopalbums", "artists": "user.gettopartists",
                  "tracks": "user.gettoptracks"}[kind]
        await utils.defer(ctx)
        try:
            data = await self._api(method, user=name, period=period, limit=10)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        container = data.get(f"top{kind}") or {}
        items = container.get(kind[:-1]) or []
        if isinstance(items, dict):
            items = [items]
        if not items:
            return await utils.error(ctx, f"No top {kind} found for `{name}` ({period}).")
        lines = []
        for i, item in enumerate(items[:10], 1):
            plays = item.get("playcount") or "?"
            extra = "" if kind == "artists" else f" — {_artist_name(item)}"
            lines.append(f"**{i}.** {item.get('name', '?')}{extra}  ·  {plays} plays")
        embed = utils.make_embed(self.bot, ctx.author.id,
                                 f"🎧 Top {kind} — {name} ({period})", "\n".join(lines))
        if _image(items[0]):
            embed.set_thumbnail(url=_image(items[0]))
        await utils.reply(ctx, embed=embed)

    @lastfm.command(name="topalbums", description="Top albums (period: overall/7day/1month/3month/6month/12month)")
    @CD
    async def lastfm_topalbums(self, ctx, username: str | None = None, period: str = "overall"):
        await self._top(ctx, username, period, "albums")

    @lastfm.command(name="topartists", description="Top artists (period: overall/7day/1month/3month/6month/12month)")
    @CD
    async def lastfm_topartists(self, ctx, username: str | None = None, period: str = "overall"):
        await self._top(ctx, username, period, "artists")

    @lastfm.command(name="toptracks", description="Top tracks (period: overall/7day/1month/3month/6month/12month)")
    @CD
    async def lastfm_toptracks(self, ctx, username: str | None = None, period: str = "overall"):
        await self._top(ctx, username, period, "tracks")


async def setup(bot):
    await bot.add_cog(LastFmCog(bot))
