"""Music via a Lavalink server (wavelink). No node = honest message."""
from __future__ import annotations

import random

from discord.ext import commands

from config import settings
from core import pro, utils
from core.factory import hybrid_group

try:
    import wavelink
except Exception:  # pragma: no cover
    wavelink = None


class MusicCog(commands.Cog):
    category = "Music"

    def __init__(self, bot):
        self.bot = bot
        self._connected = False

    async def cog_load(self):
        if wavelink is None or not settings.lavalink_host:
            return
        try:
            node = wavelink.Node(
                uri=f"{'https' if settings.lavalink_secure else 'http'}://"
                    f"{settings.lavalink_host}:{settings.lavalink_port}",
                password=settings.lavalink_password or "youshallnotpass")
            await wavelink.Pool.connect(nodes=[node], client=self.bot,
                                        cache_capacity=100)
            self._connected = True
        except Exception:
            self._connected = False

    async def _ready(self, ctx) -> bool:
        if wavelink is None:
            await utils.error(ctx, "Music library is not installed. "
                                   "Run `pip install -r requirements.txt`.")
            return False
        if not settings.lavalink_host:
            await utils.error(
                ctx, "🎵 Music needs a Lavalink server. Set `LAVALINK_HOST`, "
                     "`LAVALINK_PORT` and `LAVALINK_PASSWORD` in `.env` "
                     "(see README → Music setup), then restart.")
            return False
        if not self._connected:
            await utils.error(ctx, "🎵 Could not reach the Lavalink server. "
                                   "Check it is running and the password matches.")
            return False
        return True

    async def _player(self, ctx, connect=False):
        if not await pro.require_guild(ctx):
            return None
        player = ctx.guild.voice_client
        if player is None and connect:
            if not ctx.author.voice or not ctx.author.voice.channel:
                await utils.error(ctx, "Join a voice channel first.")
                return None
            player = await ctx.author.voice.channel.connect(cls=wavelink.Player)
            player.autoplay = wavelink.AutoPlayMode.partial
        if player is None:
            await utils.error(ctx, "Nothing is playing. Use `/music play`.")
        return player

    @hybrid_group(name="music", description="Music player (Lavalink)")
    async def music_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Music")

    @music_group.command(name="play", description="Play a song or playlist")
    async def play(self, ctx, *, query: str):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx, connect=True)
        if player is None:
            return
        tracks = await wavelink.Playable.search(query)
        if not tracks:
            return await utils.error(ctx, "No results found for that search.")
        if isinstance(tracks, wavelink.Playlist):
            added = await player.queue.put_wait(tracks)
            await utils.ok(ctx, "🎵 Playlist added",
                           f"**{tracks.name}** — {added} tracks queued.")
        else:
            track = tracks[0]
            await player.queue.put_wait(track)
            await utils.ok(ctx, "🎵 Queued", f"**{track.title}** by {track.author}")
        if not player.playing:
            await player.play(player.queue.get(), volume=70)

    @music_group.command(name="search", description="Search tracks without playing")
    async def search(self, ctx, *, query: str):
        if not await self._ready(ctx):
            return
        tracks = await wavelink.Playable.search(query)
        items = tracks.tracks if isinstance(tracks, wavelink.Playlist) else tracks
        lines = [f"**{i}.** {t.title} — {t.author}" for i, t in enumerate(items[:10], 1)]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎵 Search results",
            "\n".join(lines) or "No results."))

    @music_group.command(name="join", description="Join your voice channel")
    async def join(self, ctx):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx, connect=True)
        if player:
            await utils.ok(ctx, "🎵 Joined", f"Connected to {player.channel.mention}.")

    @music_group.command(name="leave", description="Leave voice and clear queue")
    async def leave(self, ctx):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if player:
            await player.disconnect()
            await utils.ok(ctx, "🎵 Left", "Disconnected and queue cleared.")

    @music_group.command(name="pause", description="Pause playback")
    async def pause(self, ctx):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            await p.pause(True)
            await utils.ok(ctx, "⏸️ Paused", "Playback paused.")

    @music_group.command(name="resume", description="Resume playback")
    async def resume(self, ctx):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            await p.pause(False)
            await utils.ok(ctx, "▶️ Resumed", "Playback resumed.")

    @music_group.command(name="skip", description="Skip the current track")
    async def skip(self, ctx):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            await p.skip(force=True)
            await utils.ok(ctx, "⏭️ Skipped", "Skipped to the next track.")

    @music_group.command(name="stop", description="Stop and clear the queue")
    async def stop(self, ctx):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            p.queue.clear()
            await p.stop()
            await utils.ok(ctx, "⏹️ Stopped", "Queue cleared.")

    @music_group.command(name="queue", description="Show the queue")
    async def queue_cmd(self, ctx, page: int = 1):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if not player:
            return
        tracks = list(player.queue)
        start = max(0, (page - 1) * 10)
        lines = [f"**{i}.** {t.title} — {t.author}"
                 for i, t in enumerate(tracks[start:start + 10], start + 1)]
        now = f"Now: **{player.current.title}**\n\n" if player.current else ""
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎵 Queue",
            now + ("\n".join(lines) or "Queue is empty.")))

    @music_group.command(name="nowplaying", description="Current track")
    async def nowplaying(self, ctx):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if not player or not player.current:
            return await utils.ok(ctx, "🎵 Now playing", "Nothing is playing.")
        t = player.current
        await utils.ok(ctx, "🎵 Now playing",
                       f"**{t.title}** by {t.author}\n{t.uri or ''}")

    @music_group.command(name="volume", description="Set volume 0-150")
    async def volume(self, ctx, amount: int):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            await p.set_volume(max(0, min(amount, 150)))
            await utils.ok(ctx, "🔊 Volume", f"Volume: **{p.volume}**")

    @music_group.command(name="loop", description="Loop mode: off, track, queue")
    async def loop(self, ctx, mode: str):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if not player:
            return
        modes = {"off": wavelink.QueueMode.normal, "track": wavelink.QueueMode.loop,
                 "queue": wavelink.QueueMode.loop_all}
        if mode.lower() not in modes:
            return await utils.error(ctx, "Mode must be `off`, `track` or `queue`.")
        player.queue.mode = modes[mode.lower()]
        await utils.ok(ctx, "🔁 Loop", f"Loop mode: **{mode.lower()}**")

    @music_group.command(name="shuffle", description="Shuffle the queue")
    async def shuffle(self, ctx):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            tracks = list(p.queue)
            random.shuffle(tracks)
            p.queue.clear()
            for t in tracks:
                p.queue.put(t)
            await utils.ok(ctx, "🔀 Shuffled", f"Shuffled **{len(tracks)}** tracks.")

    @music_group.command(name="remove", description="Remove a queue position")
    async def remove(self, ctx, position: int):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if not player:
            return
        tracks = list(player.queue)
        if not 1 <= position <= len(tracks):
            return await utils.error(ctx, "No track at that position.")
        removed = tracks.pop(position - 1)
        player.queue.clear()
        for t in tracks:
            player.queue.put(t)
        await utils.ok(ctx, "🎵 Removed", f"Removed **{removed.title}**.")

    @music_group.command(name="clear", description="Clear the queue")
    async def clear(self, ctx):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            count = len(p.queue)
            p.queue.clear()
            await utils.ok(ctx, "🎵 Cleared", f"Removed **{count}** tracks.")

    @music_group.command(name="seek", description="Seek to a second in the track")
    async def seek(self, ctx, seconds: int):
        if await self._ready(ctx) and (p := await self._player(ctx)):
            await p.seek(max(0, seconds) * 1000)
            await utils.ok(ctx, "⏩ Seek", f"Jumped to **{seconds}s**.")

    @music_group.command(name="autoplay", description="Toggle autoplay recommendations")
    async def autoplay(self, ctx, enabled: bool):
        if await self._ready(ctx) and (p := await self._player(ctx, connect=True)):
            p.autoplay = (wavelink.AutoPlayMode.enabled if enabled
                          else wavelink.AutoPlayMode.disabled)
            await utils.ok(ctx, "🎵 Autoplay", f"Autoplay: **{enabled}**")

    @music_group.command(name="247", description="Stay in voice 24/7 toggle")
    async def stay247(self, ctx, enabled: bool):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx, connect=True)
        if player:
            player.inactive_timeout = None if enabled else 300
            await utils.ok(ctx, "🎵 24/7", f"Stay connected: **{enabled}**")

    @music_group.command(name="filter", description="Audio filter: bass, nightcore, vaporwave, reset")
    async def filter_cmd(self, ctx, name: str):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if not player:
            return
        filters = wavelink.Filters()
        key = name.lower()
        if key == "bass":
            filters.equalizer.set(bands=[(0, 0.35), (1, 0.3), (2, 0.2)])
        elif key == "nightcore":
            filters.timescale.set(speed=1.25, pitch=1.25, rate=1.0)
        elif key == "vaporwave":
            filters.timescale.set(speed=0.8, pitch=0.8, rate=1.0)
        elif key == "reset":
            pass
        else:
            return await utils.error(
                ctx, "Filters: `bass`, `nightcore`, `vaporwave`, `reset`.")
        await player.set_filters(filters)
        await utils.ok(ctx, "🎚️ Filter", f"Filter applied: **{key}**")

    @music_group.command(name="lyrics", description="Lyrics hint for current track")
    async def lyrics(self, ctx):
        if not await self._ready(ctx):
            return
        player = await self._player(ctx)
        if not player or not player.current:
            return await utils.ok(ctx, "🎵 Lyrics", "Nothing is playing.")
        t = player.current
        await utils.ok(ctx, "🎵 Lyrics",
                       f"Search lyrics for **{t.title} — {t.author}** with "
                       f"`/search lyrics` or your lyrics provider.")


async def setup(bot):
    await bot.add_cog(MusicCog(bot))
