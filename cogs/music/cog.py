"""Music via a Lavalink server (wavelink). No node = honest message."""
from __future__ import annotations

import asyncio
import time
import random

import discord

from discord.ext import commands

from config import settings
from core import pro, utils
from core.factory import hybrid_group

try:
    import wavelink
except Exception:  # pragma: no cover
    wavelink = None


def _fmt_ms(ms):
    sec = max(0, int(ms or 0) // 1000)
    return f"{sec // 60}:{sec % 60:02d}"


def _progress_bar(position, length, width=18):
    if not length:
        return "🔴 LIVE"
    ratio = max(0.0, min(1.0, (position or 0) / length))
    filled = int(ratio * width)
    return "🟨" * filled + "⬛" * (width - filled)


class MusicMenu(discord.ui.View):
    """Stylish music control menu with custom emojis."""

    def __init__(self, cog, guild_id):
        super().__init__(timeout=None)
        self.cog = cog
        self.guild_id = guild_id

    def _player(self, interaction):
        return interaction.guild.voice_client if interaction.guild else None

    async def _refresh(self, interaction):
        embed = self.cog.menu_embed(interaction.guild)
        await interaction.response.edit_message(
            view=utils.embed_to_layout(
                [embed], None, MusicMenu(self.cog, self.guild_id)))

    @discord.ui.button(label="Back", emoji="⏮️", style=discord.ButtonStyle.secondary, custom_id="fery_music:back", row=0)
    async def back_b(self, interaction, button):
        player = self._player(interaction)
        if player and player.current:
            await player.seek(0)
        await self._refresh(interaction)

    @discord.ui.button(label="Pause/Resume", emoji="⏸️", style=discord.ButtonStyle.primary, custom_id="fery_music:pause", row=0)
    async def pause_b(self, interaction, button):
        player = self._player(interaction)
        if player:
            await player.pause(not player.paused)
        await self._refresh(interaction)

    @discord.ui.button(label="Skip", emoji="⏭️", style=discord.ButtonStyle.secondary, custom_id="fery_music:skip", row=0)
    async def skip_b(self, interaction, button):
        player = self._player(interaction)
        if player:
            await player.skip(force=True)
            await asyncio.sleep(1)
        await self._refresh(interaction)

    @discord.ui.button(label="Stop", emoji="⏹️", style=discord.ButtonStyle.danger, custom_id="fery_music:stop", row=0)
    async def stop_b(self, interaction, button):
        player = self._player(interaction)
        if player:
            player.queue.clear()
            await player.stop()
            if self.guild_id not in self.cog._247:
                await player.disconnect()
        self.cog._stop_updater(self.guild_id)
        await interaction.response.edit_message(
            view=utils.embed_to_layout([utils.make_embed(
                self.cog.bot, interaction.user.id, "🎵 Music stopped",
                "Queue cleared and disconnected.")]))

    @discord.ui.button(label="Shuffle", emoji="🔀", style=discord.ButtonStyle.secondary, custom_id="fery_music:shuffle", row=1)
    async def shuffle_b(self, interaction, button):
        player = self._player(interaction)
        if player:
            tracks = list(player.queue)
            random.shuffle(tracks)
            player.queue.clear()
            for t in tracks:
                player.queue.put(t)
        await self._refresh(interaction)

    @discord.ui.button(label="Loop", emoji="🔁", style=discord.ButtonStyle.secondary, custom_id="fery_music:loop", row=1)
    async def loop_b(self, interaction, button):
        player = self._player(interaction)
        if player and wavelink is not None:
            order = [wavelink.QueueMode.normal, wavelink.QueueMode.loop,
                     wavelink.QueueMode.loop_all]
            idx = order.index(player.queue.mode) if player.queue.mode in order else 0
            player.queue.mode = order[(idx + 1) % len(order)]
        await self._refresh(interaction)

    @discord.ui.button(label="Vol +", emoji="🔊", style=discord.ButtonStyle.secondary, custom_id="fery_music:volup", row=1)
    async def volup_b(self, interaction, button):
        player = self._player(interaction)
        if player:
            await player.set_volume(min(150, player.volume + 10))
        await self._refresh(interaction)

    @discord.ui.button(label="Vol -", emoji="🔉", style=discord.ButtonStyle.secondary, custom_id="fery_music:voldown", row=1)
    async def voldown_b(self, interaction, button):
        player = self._player(interaction)
        if player:
            await player.set_volume(max(0, player.volume - 10))
        await self._refresh(interaction)

    @discord.ui.button(label="Queue", emoji="📜", style=discord.ButtonStyle.secondary, custom_id="fery_music:queue", row=2)
    async def queue_b(self, interaction, button):
        player = self._player(interaction)
        lines = []
        if player:
            lines = [f"**{i}.** {t.title} — {t.author}"
                     for i, t in enumerate(list(player.queue)[:10], 1)]
        await interaction.response.send_message(
            embed=utils.customise_embed(utils.make_embed(
                self.cog.bot, interaction.user.id, "🎵 Queue",
                "\n".join(lines) or "Queue is empty.")),
            ephemeral=True)


class MusicCog(commands.Cog):
    category = "Music"

    def __init__(self, bot):
        self.bot = bot
        self._connected = False
        self._menus = {}
        self._updaters = {}
        self._requesters = {}
        self._pos_base = {}
        self._247 = set()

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
        self._menus = {}
        self._updaters = {}
        self._requesters = {}
        self._pos_base = {}
        self._247 = set()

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


    def menu_embed(self, guild):
        player = guild.voice_client if guild else None
        if not player or not player.current:
            return utils.make_embed(
                self.bot, 0, "🎵 Music Menu",
                "Nothing is playing. Use `/music play <song>`.")
        t = player.current
        now = time.monotonic()
        base_pos, base_time, base_title = self._pos_base.get(
            guild.id, (player.position, now, t.title))
        if base_title != t.title or abs(player.position - base_pos) > 15000:
            base_pos, base_time = player.position, now
            self._pos_base[guild.id] = (base_pos, base_time, t.title)
        elif player.paused:
            base_pos, base_time = player.position, now
            self._pos_base[guild.id] = (base_pos, base_time, t.title)
        position = base_pos if player.paused else int(
            base_pos + (now - base_time) * 1000)
        if t.length:
            position = min(position, t.length)
        loop_name = {0: "Off", 1: "Track", 2: "Queue"}.get(
            int(getattr(player.queue.mode, "value", 0)), "Off")
        requester = self._requesters.get(guild.id, "—")
        desc = (
            f"**[{t.title}]({t.uri})**\n"
            f"by **{t.author}**\n\n"
            f"{_progress_bar(position, t.length)}\n"
            f"**{_fmt_ms(position)} / {_fmt_ms(t.length)}**"
            f"{'  ⏸️ Paused' if player.paused else ''}\n\n"
            f"Queue: **{len(player.queue)} tracks** • "
            f"Volume: **{player.volume}** • Loop: **{loop_name}**\n"
            f"Requested by **{requester}** • 🔊 {player.channel.name}")
        embed = utils.make_embed(self.bot, 0, "🎵 Now Playing", desc)
        if getattr(t, "artwork", None):
            embed.set_thumbnail(url=t.artwork)
        return embed

    def _stop_updater(self, guild_id):
        task = self._updaters.pop(guild_id, None)
        if task:
            task.cancel()

    async def _updater(self, guild_id):
        try:
            while True:
                await asyncio.sleep(5)
                msg = self._menus.get(guild_id)
                guild = self.bot.get_guild(guild_id)
                if msg is None or guild is None:
                    return
                player = guild.voice_client
                if not player or not player.current:
                    cfg = self.bot.db.get_config("music_config", guild_id, {})
                    if cfg.get("queue"):
                        cfg["queue"] = []
                        self.bot.db.set_config("music_config", guild_id, cfg)
                    return
                self._save_state(guild)
                try:
                    await msg.edit(view=utils.embed_to_layout(
                        [self.menu_embed(guild)], None,
                        MusicMenu(self, guild_id)))
                except Exception:
                    return
        except asyncio.CancelledError:
            return

    async def _send_menu(self, ctx):
        msg = await utils.reply(
            ctx, embed=self.menu_embed(ctx.guild),
            view=MusicMenu(self, ctx.guild.id))
        if msg is not None:
            self._menus[ctx.guild.id] = msg
            self._stop_updater(ctx.guild.id)
            self._updaters[ctx.guild.id] = asyncio.create_task(
                self._updater(ctx.guild.id))
        return msg


    # ---- persistence: 24/7, volume, loop, queue survive restarts ----
    def _save_state(self, guild):
        try:
            player = guild.voice_client
            cfg = self.bot.db.get_config("music_config", guild.id, {})
            cfg["stay247"] = guild.id in self._247
            if player:
                cfg["channel_id"] = player.channel.id if player.channel else None
                cfg["volume"] = player.volume
                cfg["loop"] = int(getattr(player.queue.mode, "value", 0))
                tracks = []
                if player.current:
                    tracks.append({"uri": player.current.uri,
                                   "title": player.current.title,
                                   "position": int(player.position or 0)})
                for t in list(player.queue)[:50]:
                    tracks.append({"uri": t.uri, "title": t.title,
                                   "position": 0})
                cfg["queue"] = tracks
            self.bot.db.set_config("music_config", guild.id, cfg)
        except Exception:
            pass

    async def _restore(self, guild):
        try:
            cfg = self.bot.db.get_config("music_config", guild.id, {})
            if not cfg.get("stay247") or not cfg.get("channel_id"):
                return
            channel = guild.get_channel(cfg["channel_id"])
            if channel is None or guild.voice_client:
                return
            player = await channel.connect(cls=wavelink.Player)
            player.autoplay = wavelink.AutoPlayMode.partial
            player.inactive_timeout = None
            self._247.add(guild.id)
            volume = int(cfg.get("volume") or 70)
            modes = [wavelink.QueueMode.normal, wavelink.QueueMode.loop,
                     wavelink.QueueMode.loop_all]
            player.queue.mode = modes[min(2, int(cfg.get("loop") or 0))]
            first_position = 0
            for item in cfg.get("queue") or []:
                if not item.get("uri"):
                    continue
                found = await wavelink.Playable.search(item["uri"])
                items = found.tracks if isinstance(
                    found, wavelink.Playlist) else found
                if items:
                    await player.queue.put_wait(items[0])
                    if not first_position:
                        first_position = int(item.get("position") or 0)
            if not player.queue.is_empty:
                await player.play(player.queue.get(), volume=volume,
                                  start=first_position)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_ready(self):
        if wavelink is None:
            return
        for _ in range(12):
            if self._connected:
                break
            await asyncio.sleep(5)
        if not self._connected:
            return
        for guild in self.bot.guilds:
            await self._restore(guild)

    @hybrid_group(name="music", description="Music player (Lavalink)")
    async def music_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Music")

    @music_group.command(name="play", description="Play a song or playlist")
    async def play(self, ctx, *, query: str):
        await utils.defer(ctx)
        if not await self._ready(ctx):
            return
        player = await self._player(ctx, connect=True)
        if player is None:
            return
        tracks = await wavelink.Playable.search(query)
        if not tracks:
            return await utils.error(ctx, "No results found for that search.")
        self._requesters[ctx.guild.id] = ctx.author.display_name
        if isinstance(tracks, wavelink.Playlist):
            await player.queue.put_wait(tracks)
        else:
            await player.queue.put_wait(tracks[0])
        if not player.playing:
            await player.play(player.queue.get(), volume=70)
            await asyncio.sleep(1)
        self._save_state(ctx.guild)
        await self._send_menu(ctx)

    @music_group.command(name="search", description="Search tracks without playing")
    async def search(self, ctx, *, query: str):
        await utils.defer(ctx)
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
            self._247.discard(ctx.guild.id)
            cfg = self.bot.db.get_config("music_config", ctx.guild.id, {})
            cfg.update({"stay247": False, "queue": []})
            self.bot.db.set_config("music_config", ctx.guild.id, cfg)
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
        await self._send_menu(ctx)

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
            if enabled:
                self._247.add(ctx.guild.id)
            else:
                self._247.discard(ctx.guild.id)
            self._save_state(ctx.guild)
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
    cog = MusicCog(bot)
    await bot.add_cog(cog)
    bot.add_view(MusicMenu(cog, 0))
