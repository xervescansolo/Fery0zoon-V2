"""Spotify category: Web API search (client-credentials) + LRCLIB lyrics."""
from __future__ import annotations

import base64
import time
from urllib.parse import quote_plus

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

CD = commands.cooldown(1, 10, commands.BucketType.user)
API = "https://api.spotify.com/v1"


def _artists(item: dict) -> str:
    return ", ".join(a.get("name", "?") for a in item.get("artists") or []) or "Unknown artist"


def _cover(item: dict) -> str:
    images = (item.get("album") or item).get("images") or []
    return images[0].get("url", "") if images else ""


def _link(item: dict) -> str:
    return (item.get("external_urls") or {}).get("spotify", "")


class SpotifyCog(commands.Cog):
    category = "Spotify"

    def __init__(self, bot):
        self.bot = bot
        self._token = ""
        self._token_expires = 0.0

    async def _missing(self, ctx, query: str) -> bool:
        """True (and message sent) when Spotify keys are not configured."""
        if settings.spotify_client_id and settings.spotify_client_secret:
            return False
        await utils.error(ctx, utils.missing_key(ctx, "SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET")
                          + f"\nSearch manually: https://open.spotify.com/search/{quote_plus(query)}")
        return True

    async def _token_value(self) -> str:
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        basic = base64.b64encode(
            f"{settings.spotify_client_id}:{settings.spotify_client_secret}".encode()).decode()
        data = await fetch_json("https://accounts.spotify.com/api/token", method="POST", cache_ttl=0,
                                headers={"Authorization": f"Basic {basic}"},
                                data={"grant_type": "client_credentials"})
        self._token = str((data or {}).get("access_token") or "")
        self._token_expires = time.time() + float((data or {}).get("expires_in") or 3600)
        if not self._token:
            raise HttpError("Spotify did not return an access token.")
        return self._token

    async def _search(self, query: str, kind: str, limit: int = 5) -> list[dict]:
        token = await self._token_value()
        data = await fetch_json(f"{API}/search", params={"q": query, "type": kind, "limit": limit},
                                headers={"Authorization": f"Bearer {token}"})
        return ((data or {}).get(f"{kind}s") or {}).get("items") or []

    @hybrid_group("spotify", "Spotify search, albums, previews and lyrics")
    async def spotify(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Spotify",
            "Pick a subcommand: album, lyrics, preview, search."))

    @spotify.command(name="search", description="Search Spotify tracks")
    @CD
    async def spotify_search(self, ctx, *, query: str):
        if await self._missing(ctx, query):
            return
        await utils.defer(ctx)
        try:
            tracks = await self._search(query, "track", limit=5)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        if not tracks:
            return await utils.error(ctx, f"No Spotify tracks found for `{query}`.")
        lines = [f"**{i}.** [{t.get('name', '?')}]({_link(t)}) — {_artists(t)}"
                 f"  ·  {(t.get('album') or {}).get('name', '')}"
                 for i, t in enumerate(tracks, 1)]
        embed = utils.make_embed(self.bot, ctx.author.id, f"🎵 Spotify: {query[:60]}", "\n".join(lines),
                                 color=discord.Color.green())
        if _cover(tracks[0]):
            embed.set_thumbnail(url=_cover(tracks[0]))
        await utils.reply(ctx, embed=embed)

    @spotify.command(name="album", description="Look up an album and its track list")
    @CD
    async def spotify_album(self, ctx, *, query: str):
        if await self._missing(ctx, query):
            return
        await utils.defer(ctx)
        try:
            albums = await self._search(query, "album", limit=1)
            if not albums:
                return await utils.error(ctx, f"No Spotify album found for `{query}`.")
            token = await self._token_value()
            album = await fetch_json(f"{API}/albums/{albums[0]['id']}",
                                     headers={"Authorization": f"Bearer {token}"})
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        track_items = ((album or {}).get("tracks") or {}).get("items") or []
        lines = [f"**{t.get('track_number', i)}.** {t.get('name', '?')}"
                 for i, t in enumerate(track_items[:15], 1)]
        embed = utils.make_embed(
            self.bot, ctx.author.id, f"💿 {album.get('name', '?')}",
            f"by {_artists(album)}  ·  {album.get('release_date', '—')}  ·  "
            f"{album.get('total_tracks', len(track_items))} tracks\n"
            + "\n".join(lines) + (f"\n[Open in Spotify]({_link(album)})" if _link(album) else ""),
            color=discord.Color.green())
        if _cover(album):
            embed.set_thumbnail(url=_cover(album))
        await utils.reply(ctx, embed=embed)

    @spotify.command(name="preview", description="30-second preview link for a track (if available)")
    @CD
    async def spotify_preview(self, ctx, *, query: str):
        if await self._missing(ctx, query):
            return
        await utils.defer(ctx)
        try:
            tracks = await self._search(query, "track", limit=1)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        if not tracks:
            return await utils.error(ctx, f"No Spotify track found for `{query}`.")
        track = tracks[0]
        preview = track.get("preview_url")
        desc = f"**{track.get('name', '?')}** — {_artists(track)}\n"
        desc += (f"[▶️ Play 30s preview]({preview})" if preview else
                 "Spotify did not provide a preview for this track.")
        if _link(track):
            desc += f"\n[Open in Spotify]({_link(track)})"
        embed = utils.make_embed(self.bot, ctx.author.id, "🎵 Track preview", desc,
                                 color=discord.Color.green())
        if _cover(track):
            embed.set_thumbnail(url=_cover(track))
        await utils.reply(ctx, embed=embed)

    @spotify.command(name="lyrics", description="Lyrics via LRCLIB (track, optional artist)")
    @CD
    async def spotify_lyrics(self, ctx, track: str, artist: str = ""):
        await utils.defer(ctx)
        params = {"track_name": track}
        if artist:
            params["artist_name"] = artist
        try:
            results = await fetch_json("https://lrclib.net/api/search", params=params)
        except HttpError as exc:
            return await utils.error(ctx, f"Lyrics lookup failed: {exc}")
        results = results if isinstance(results, list) else []
        match = next((r for r in results if r.get("plainLyrics")), None)
        if not match:
            return await utils.error(ctx, f"No lyrics found on LRCLIB for `{track}`"
                                          + (f" by `{artist}`" if artist else "") + ".")
        lyrics = utils.truncate(str(match["plainLyrics"]).strip(), 3500)
        embed = utils.make_embed(
            self.bot, ctx.author.id,
            f"🎤 {match.get('trackName', track)} — {match.get('artistName', artist or '?')}",
            lyrics + "\n\n*Lyrics via LRCLIB.*", color=discord.Color.green())
        await utils.reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(SpotifyCog(bot))
