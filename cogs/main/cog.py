"""Main category: core bot commands, misc lookups, owner keys, text jokes."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import itertools
import random
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import quote, quote_plus

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_command, hybrid_group
from core.http import HttpError, fetch_json, guard_public_url
from core.image_utils import card

JOKE_NOTE = "Just a joke, not real."


def _seeded_pct(*parts) -> int:
    seed = "|".join(str(p) for p in parts) + "|" + datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return random.Random(seed).randint(0, 100)


def _fmt_ts(ts: float) -> str:
    if not ts:
        return "—"
    return f"<t:{int(ts)}:F> (<t:{int(ts)}:R>)"


class PollView(discord.ui.View):
    def __init__(self, cog, question: str, options: list[str], duration_minutes: int, author_id: int):
        super().__init__(timeout=max(60, duration_minutes * 60))
        self.cog = cog
        self.question = question
        self.options = options
        self.author_id = author_id
        self.votes: dict[int, int] = {}
        self.message: discord.Message | None = None
        self.ended = False
        for idx, label in enumerate(options):
            btn = discord.ui.Button(label=label[:80], style=discord.ButtonStyle.primary,
                                    custom_id=f"fery_poll:{idx}")
            btn.callback = self._make_callback(idx)
            self.add_item(btn)

    def _make_callback(self, idx: int):
        async def callback(interaction: discord.Interaction):
            if self.ended:
                await interaction.response.send_message("This poll has ended.", ephemeral=True)
                return
            self.votes[interaction.user.id] = idx
            await interaction.response.edit_message(view=utils.embed_to_layout([self.embed()], view=self))
        return callback

    def embed(self, final: bool = False) -> discord.Embed:
        total = len(self.votes)
        counts = [sum(1 for v in self.votes.values() if v == i) for i in range(len(self.options))]
        lines = []
        for label, count in zip(self.options, counts):
            pct = (count / total * 100) if total else 0
            bar = "█" * int(pct // 10) + "░" * (10 - int(pct // 10))
            lines.append(f"**{label}**\n{bar} {count} vote(s) • {pct:.0f}%")
        title = ("📊 Poll results: " if final else "📊 Poll: ") + self.question
        embed = utils.make_embed(self.cog.bot, self.author_id, title, "\n\n".join(lines))
        embed.set_footer(text=f"{settings.footer} • {total} total vote(s)"
                              + (" • Poll ended" if final else " • Tap a button to vote (you can change your vote)"))
        return embed

    async def on_timeout(self):
        self.ended = True
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=utils.embed_to_layout([self.embed(final=True)], view=self))
            except Exception:
                pass


class MainCog(commands.Cog):
    category = "Main"

    def __init__(self, bot):
        self.bot = bot

    # ---------- top-level ----------
    @hybrid_group(name="blacklist", description="Manage the bot blacklist (owner/dev only)")
    async def blacklist_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    @blacklist_group.command(name="add", description="Blacklist a user from using the bot (owner/dev only)")
    async def blacklist_add(self, ctx, user: discord.User, *, reason: str = ""):
        if not await utils.require_owner(ctx):
            return
        if utils.is_owner(self.bot, user.id):
            await utils.error(ctx, "You cannot blacklist an owner/dev.")
            return
        self.bot.db.execute(
            "INSERT INTO blacklist(user_id,reason,added_by,added_at) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason, added_by=excluded.added_by, added_at=excluded.added_at",
            (user.id, reason[:500], ctx.author.id, time.time()))
        await utils.ok(ctx, "🚫 Blacklisted", f"{user.mention} (`{user.id}`) can no longer use {settings.bot_name}."
                       + (f"\nReason: {reason}" if reason else ""))

    @blacklist_group.command(name="list", description="List blacklisted users (owner/dev only)")
    async def blacklist_list(self, ctx):
        if not await utils.require_owner(ctx):
            return
        rows = self.bot.db.query("SELECT * FROM blacklist ORDER BY added_at DESC LIMIT 50")
        if not rows:
            await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, "🚫 Blacklist", "Nobody is blacklisted."))
            return
        lines = [f"<@{r['user_id']}> (`{r['user_id']}`)"
                 + (f" — {r['reason']}" if r.get("reason") else "")
                 + f" • added {_fmt_ts(r.get('added_at') or 0)}" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id,
                                                       f"🚫 Blacklist ({len(rows)})", "\n".join(lines)))

    @blacklist_group.command(name="remove", description="Remove a user from the blacklist (owner/dev only)")
    async def blacklist_remove(self, ctx, user: discord.User):
        if not await utils.require_owner(ctx):
            return
        cur = self.bot.db.execute("DELETE FROM blacklist WHERE user_id=?", (user.id,))
        if cur.rowcount:
            await utils.ok(ctx, "✅ Removed", f"{user.mention} (`{user.id}`) was removed from the blacklist.")
        else:
            await utils.error(ctx, f"{user.mention} is not blacklisted.")

    @hybrid_command(name="count-words", description="Count words, characters and reading time in text")
    async def count_words(self, ctx, *, text: str):
        words = len(text.split())
        chars = len(text)
        chars_no_space = len(re.sub(r"\s", "", text))
        sentences = len([s for s in re.split(r"[.!?]+", text) if s.strip()])
        lines = text.count("\n") + 1
        read_secs = words / 200 * 60
        desc = (f"**Words:** {words:,}\n**Characters:** {chars:,} ({chars_no_space:,} without spaces)\n"
                f"**Sentences:** {sentences:,}\n**Lines:** {lines:,}\n"
                f"**Reading time:** ~{utils.human_duration(read_secs)} at 200 wpm")
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, "🔢 Word count", desc))

    @hybrid_command(name="donation", description="Support the bot with a donation")
    async def donation(self, ctx):
        if not settings.donation_url:
            await utils.error(ctx, "Donations are not configured yet. The bot owner needs to set "
                                   "`DONATION_URL` in the bot's `.env` file.")
            return
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Donate", style=discord.ButtonStyle.link,
                                        url=settings.donation_url))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "💖 Donate",
            f"Thank you for supporting {settings.bot_name}! Tap the button below to donate."),
            view=view)

    @hybrid_command(name="help", description="Show the help menu with all command categories")
    async def help_cmd(self, ctx):
        from core.help_ui import send_help
        await send_help(ctx)

    @hybrid_command(name="ping", description="Check the bot's latency")
    async def ping(self, ctx):
        ws = round(self.bot.latency * 1000) if self.bot.latency == self.bot.latency else -1
        start = time.perf_counter()
        msg = await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, "🏓 Pong!",
                                                            f"WebSocket latency: **{ws} ms**"))
        roundtrip = round((time.perf_counter() - start) * 1000)
        try:
            await msg.edit(view=utils.embed_to_layout([utils.make_embed(
                self.bot, ctx.author.id, "🏓 Pong!",
                f"WebSocket latency: **{ws} ms**\nRound-trip: **{roundtrip} ms**")]))
        except Exception:
            pass

    @hybrid_command(name="say", description="Make the bot say something")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def say(self, ctx, *, text: str):
        if not text.strip():
            await utils.error(ctx, "Give me some text to say.")
            return
        # Neutralise mass/role/user mentions so the bot never pings anyone.
        safe = text.replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
        safe = safe.replace("<@", "<@\u200b")
        if ctx.interaction is None and ctx.message is not None:
            try:
                await ctx.message.delete()
            except Exception:
                pass
        try:
            await ctx.send(safe[:2000], allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            print(f"[say] {type(exc).__name__}: {exc}")
            await utils.reply(ctx, safe[:2000])

    # ---------- /main ----------
    @hybrid_group(name="main", description="Main commands")
    async def main_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    @main_group.command(name="appinfo", description="Information about this bot app")
    async def main_appinfo(self, ctx):
        bot = self.bot
        guilds = len(bot.guilds)
        members = sum(g.member_count or 0 for g in bot.guilds)
        uptime = utils.human_duration(time.time() - getattr(bot, "started_at", time.time()))
        lines = [
            f"**Name:** {settings.bot_name}",
            f"**Version:** `{settings.version}`",
            f"**Bot user:** {bot.user} (`{bot.user.id if bot.user else '?'}`)",
            f"**Servers:** {guilds:,}",
            f"**Users reached:** {members:,}",
            f"**Commands:** {utils.total_commands(bot):,}",
            f"**Prefix:** `{settings.prefix}` (slash commands work everywhere)",
            f"**Uptime:** {uptime}",
            f"**Latency:** {round(bot.latency * 1000)} ms",
        ]
        if settings.install_url:
            lines.append(f"**Install (user app):** {settings.install_url}")
        if settings.guild_invite_url:
            lines.append(f"**Add to server:** {settings.guild_invite_url}")
        if settings.support_server_url:
            lines.append(f"**Support:** {settings.support_server_url}")
        embed = utils.make_embed(bot, ctx.author.id, f"ℹ️ {settings.bot_name} — App Info", "\n".join(lines))
        if bot.user:
            embed.set_thumbnail(url=bot.user.display_avatar.url)
        await utils.reply(ctx, embed=embed)

    @main_group.command(name="bug", description="Report a bug to the bot team")
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def main_bug(self, ctx, *, report: str):
        if len(report.strip()) < 5:
            await utils.error(ctx, "Please describe the bug in a bit more detail.")
            return
        cur = self.bot.db.execute("INSERT INTO reports(user_id,kind,text,at) VALUES(?,?,?,?)",
                                  (ctx.author.id, "bug", report[:2000], time.time()))
        report_id = cur.lastrowid
        sent = False
        if settings.bug_channel_id:
            channel = self.bot.get_channel(settings.bug_channel_id)
            if channel is not None:
                try:
                    await channel.send(view=utils.embed_to_layout([utils.make_embed(
                        self.bot, ctx.author.id, f"🐛 Bug report #{report_id}",
                        f"**From:** {ctx.author} (`{ctx.author.id}`)\n"
                        f"**Where:** {ctx.guild.name if ctx.guild else 'DMs'}\n\n{report[:1500]}")]))
                    sent = True
                except Exception:
                    sent = False
        await utils.ok(ctx, "🐛 Bug reported",
                       f"Thanks! Your report was saved as **#{report_id}**"
                       + (" and sent to the team channel." if sent else
                          ". The team will review saved reports."))

    @main_group.command(name="chatgpt", description="Ask ChatGPT a question")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def main_chatgpt(self, ctx, *, prompt: str):
        if not settings.openai_api_key:
            await utils.error(ctx, utils.missing_key(ctx, "OPENAI_API_KEY"))
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(
                "https://api.openai.com/v1/chat/completions",
                method="POST", cache_ttl=0, timeout=60,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json_body={"model": settings.openai_model,
                           "messages": [
                               {"role": "system", "content": f"You are {settings.bot_name}, a helpful Discord assistant. Keep answers concise."},
                               {"role": "user", "content": prompt[:4000]}],
                           "max_tokens": 800})
        except HttpError as exc:
            await utils.error(ctx, f"ChatGPT request failed: {exc}")
            return
        try:
            answer = data["choices"][0]["message"]["content"].strip()
        except Exception:
            await utils.error(ctx, "ChatGPT returned an unexpected response.")
            return
        embed = utils.make_embed(self.bot, ctx.author.id, "🤖 ChatGPT",
                                 f"**You:** {utils.truncate(prompt, 500)}\n\n{utils.truncate(answer, 3200)}")
        embed.set_footer(text=f"{settings.footer} • Model: {settings.openai_model}")
        await utils.reply(ctx, embed=embed)

    @main_group.command(name="firstmsg", description="Show the first message in a channel")
    async def main_firstmsg(self, ctx, channel: discord.TextChannel | None = None):
        target = channel or ctx.channel
        try:
            async for msg in target.history(limit=1, oldest_first=True):
                desc = (f"**Author:** {msg.author} (`{msg.author.id}`)\n"
                        f"**Sent:** {_fmt_ts(msg.created_at.timestamp())}\n"
                        f"**Channel:** {getattr(target, 'mention', 'DMs')}\n\n"
                        f"{utils.truncate(msg.content or '*(no text — attachment/embed only)*', 1500)}\n\n"
                        f"[Jump to message]({msg.jump_url})")
                await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id,
                                                               "📌 First message", desc))
                return
            await utils.error(ctx, "That channel has no messages I can see.")
        except discord.Forbidden:
            await utils.error(ctx, "I don't have permission to read that channel's history.")
        except discord.HTTPException as exc:
            await utils.error(ctx, f"Could not read channel history: {exc}")

    @main_group.command(name="google", description="Search Google and get a quick instant answer")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def main_google(self, ctx, *, query: str):
        await utils.defer(ctx)
        link = utils.search_url("google", query)
        lines = [f"🔗 [Open Google results for “{utils.truncate(query, 100)}”]({link})"]
        try:
            data = await fetch_json("https://api.duckduckgo.com/",
                                    params={"q": query, "format": "json", "no_html": "1",
                                            "skip_disambig": "1"}, cache_ttl=300)
            abstract = (data or {}).get("AbstractText") or ""
            source = (data or {}).get("AbstractSource") or ""
            source_url = (data or {}).get("AbstractURL") or ""
            if abstract:
                lines.append(f"\n**Quick answer** ({source}):\n{utils.truncate(abstract, 1200)}")
                if source_url:
                    lines.append(f"[Source]({source_url})")
            else:
                topics = [t for t in (data or {}).get("RelatedTopics", []) if isinstance(t, dict) and t.get("Text")]
                for topic in topics[:3]:
                    lines.append(f"• {utils.truncate(topic['Text'], 200)}")
        except HttpError:
            pass  # The Google link above still works.
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id,
                                                       f"🔎 Search: {utils.truncate(query, 80)}",
                                                       "\n".join(lines)))

    @main_group.command(name="lyrics", description="Find song lyrics (e.g. Artist - Title)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def main_lyrics(self, ctx, *, query: str):
        await utils.defer(ctx)
        title, artist, lyrics = "", "", ""
        try:
            data = await fetch_json("https://lrclib.net/api/search",
                                    params={"q": query}, cache_ttl=3600)
            for row in data or []:
                if row.get("plainLyrics"):
                    title = row.get("trackName") or query
                    artist = row.get("artistName") or ""
                    lyrics = row["plainLyrics"]
                    break
        except HttpError:
            pass
        if not lyrics and " - " in query:
            artist_part, title_part = [p.strip() for p in query.split(" - ", 1)]
            try:
                data = await fetch_json(
                    f"https://api.lyrics.ovh/v1/{quote(artist_part)}/{quote(title_part)}",
                    cache_ttl=3600)
                lyrics = (data or {}).get("lyrics") or ""
                title, artist = title_part, artist_part
            except HttpError:
                pass
        if not lyrics:
            await utils.error(ctx, f"No lyrics found for “{utils.truncate(query, 100)}”. "
                                   "Try `Artist - Title` format.")
            return
        truncated = len(lyrics) > 3400
        desc = utils.truncate(lyrics, 3400) + ("\n\n*(truncated — full lyrics are longer)*" if truncated else "")
        heading = f"🎵 {title}" + (f" — {artist}" if artist else "")
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, heading, desc))

    @main_group.command(name="poll", description="Create a button poll (options separated by |)")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def main_poll(self, ctx, question: str, options: str = "Yes|No", duration_minutes: int = 5):
        opts = [o.strip() for o in options.split("|") if o.strip()][:5]
        if len(opts) < 2:
            await utils.error(ctx, "Give at least 2 options separated by `|`, e.g. `Yes|No|Maybe`.")
            return
        duration_minutes = max(1, min(duration_minutes, 60 * 24))
        view = PollView(self, question[:200], opts, duration_minutes, ctx.author.id)
        msg = await utils.reply(ctx, embed=view.embed(), view=view)
        view.message = msg if isinstance(msg, discord.Message) else None

    @main_group.command(name="serverinfo", description="Information about this server")
    async def main_serverinfo(self, ctx):
        if not await utils.require_guild(ctx):
            return
        g = ctx.guild
        text_channels = len(g.text_channels)
        voice_channels = len(g.voice_channels)
        bots = sum(1 for m in g.members if m.bot) if g.members else 0
        lines = [
            f"**Name:** {g.name}",
            f"**ID:** `{g.id}`",
            f"**Owner:** <@{g.owner_id}> (`{g.owner_id}`)",
            f"**Created:** {_fmt_ts(g.created_at.timestamp())}",
            f"**Members:** {g.member_count:,} ({bots:,} bots)" if g.member_count else "**Members:** unknown",
            f"**Channels:** {text_channels} text • {voice_channels} voice • {len(g.categories)} categories",
            f"**Roles:** {len(g.roles)}",
            f"**Boosts:** {g.premium_subscription_count} (level {g.premium_tier})",
            f"**Verification:** {g.verification_level}",
            f"**Emojis:** {len(g.emojis)} • **Stickers:** {len(g.stickers)}",
        ]
        if g.description:
            lines.append(f"**Description:** {utils.truncate(g.description, 300)}")
        embed = utils.make_embed(self.bot, ctx.author.id, f"🏠 {g.name}", "\n".join(lines))
        if g.icon:
            embed.set_thumbnail(url=g.icon.url)
        if g.banner:
            embed.set_image(url=g.banner.url)
        await utils.reply(ctx, embed=embed)

    @main_group.command(name="status", description="Set the bot's rotating status texts, separated by | (owner only)")
    async def main_status(self, ctx, *, texts: str):
        if not await utils.require_owner(ctx):
            return
        new_texts = [t.strip()[:128] for t in texts.split("|") if t.strip()]
        if not new_texts:
            await utils.error(ctx, "Give at least one status text (separate several with `|`).")
            return
        settings.status_texts = new_texts
        self.bot.status_cycle = itertools.cycle(new_texts)
        try:
            await self.bot.change_presence(activity=discord.Game(name=new_texts[0]))
        except Exception as exc:
            await utils.error(ctx, f"Status texts saved, but presence update failed: {exc}")
            return
        await utils.ok(ctx, "🟢 Status updated",
                       "Rotating statuses now:\n" + "\n".join(f"• {t}" for t in new_texts)
                       + "\n\nNote: this lasts until restart; set `STATUS_TEXTS` in `.env` to make it permanent.")

    @main_group.command(name="support", description="Open a support ticket / get support help")
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def main_support(self, ctx, *, issue: str = ""):
        cur = self.bot.db.execute("INSERT INTO reports(user_id,kind,text,at) VALUES(?,?,?,?)",
                                  (ctx.author.id, "support", (issue or "(no description)")[:2000], time.time()))
        ticket_id = cur.lastrowid
        posted = False
        if settings.support_channel_id:
            channel = self.bot.get_channel(settings.support_channel_id)
            if channel is not None:
                try:
                    await channel.send(view=utils.embed_to_layout([utils.make_embed(
                        self.bot, ctx.author.id, f"🎫 Support ticket #{ticket_id}",
                        f"**From:** {ctx.author} (`{ctx.author.id}`)\n"
                        f"**Where:** {ctx.guild.name if ctx.guild else 'DMs'}\n\n"
                        f"{utils.truncate(issue or '(no description)', 1500)}")]))
                    posted = True
                except Exception:
                    posted = False
        dm_sent = False
        try:
            dm_lines = [f"🎫 Your {settings.bot_name} support ticket **#{ticket_id}** was created.",
                        "The team will reply when they can. Please keep your DMs open."]
            if settings.support_server_url:
                dm_lines.append(f"Support server: {settings.support_server_url}")
            await ctx.author.send("\n".join(dm_lines))
            dm_sent = True
        except Exception:
            dm_sent = False
        lines = [f"Ticket **#{ticket_id}** created."]
        if posted:
            lines.append("It was posted to the support channel.")
        if settings.support_server_url:
            lines.append(f"Support server: {settings.support_server_url}")
        lines.append("Check your DMs for confirmation." if dm_sent
                     else "I couldn't DM you (DMs may be closed), but your ticket is saved.")
        view = None
        if settings.support_server_url:
            view = discord.ui.View(timeout=None)
            view.add_item(discord.ui.Button(label="Support Server", style=discord.ButtonStyle.link,
                                            url=settings.support_server_url))
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, "🎫 Support",
                                                       "\n".join(lines)), view=view)

    @main_group.command(name="sync", description="Sync slash commands (owner only)")
    async def main_sync(self, ctx, scope: str = "global"):
        if not await utils.require_owner(ctx):
            return
        await utils.defer(ctx, ephemeral=True)
        try:
            if scope.lower() == "guild":
                if not ctx.guild:
                    await utils.error(ctx, "Guild sync needs to be run inside a server.")
                    return
                self.bot.tree.copy_global_to(guild=ctx.guild)
                synced = await self.bot.tree.sync(guild=ctx.guild)
                where = f"to **{ctx.guild.name}**"
            else:
                synced = await self.bot.tree.sync()
                where = "globally (can take up to an hour to appear everywhere)"
        except Exception as exc:
            await utils.error(ctx, f"Sync failed: {exc}")
            return
        await utils.ok(ctx, "🔄 Synced", f"Synced **{len(synced)}** slash commands {where}.")

    @main_group.command(name="weather", description="Current weather for a city (Open-Meteo)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def main_weather(self, ctx, *, city: str):
        await utils.defer(ctx)
        try:
            geo = await fetch_json("https://geocoding-api.open-meteo.com/v1/search",
                                   params={"name": city, "count": 1, "language": "en",
                                           "format": "json"}, cache_ttl=86400)
            results = (geo or {}).get("results") or []
            if not results:
                await utils.error(ctx, f"Couldn't find a place called “{utils.truncate(city, 80)}”.")
                return
            place = results[0]
            data = await fetch_json("https://api.open-meteo.com/v1/forecast", params={
                "latitude": place["latitude"], "longitude": place["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "forecast_days": 1, "timezone": "auto"}, cache_ttl=600)
        except HttpError as exc:
            await utils.error(ctx, f"Weather lookup failed: {exc}")
            return
        cur = (data or {}).get("current") or {}
        daily = (data or {}).get("daily") or {}
        codes = {0: "☀️ Clear sky", 1: "🌤️ Mostly clear", 2: "⛅ Partly cloudy", 3: "☁️ Overcast",
                 45: "🌫️ Fog", 48: "🌫️ Fog", 51: "🌦️ Light drizzle", 53: "🌦️ Drizzle",
                 55: "🌦️ Dense drizzle", 61: "🌧️ Light rain", 63: "🌧️ Rain", 65: "🌧️ Heavy rain",
                 71: "🌨️ Light snow", 73: "🌨️ Snow", 75: "❄️ Heavy snow", 80: "🌦️ Rain showers",
                 81: "🌧️ Rain showers", 82: "⛈️ Violent showers", 95: "⛈️ Thunderstorm",
                 96: "⛈️ Thunderstorm with hail", 99: "⛈️ Thunderstorm with hail"}
        condition = codes.get(cur.get("weather_code"), "🌡️ Unknown conditions")
        name = place.get("name", city)
        region = ", ".join(p for p in [place.get("admin1"), place.get("country")] if p)
        lines = [f"**{condition}**",
                 f"🌡️ **{cur.get('temperature_2m', '?')}°C** (feels like {cur.get('apparent_temperature', '?')}°C)",
                 f"💧 Humidity: {cur.get('relative_humidity_2m', '?')}%",
                 f"💨 Wind: {cur.get('wind_speed_10m', '?')} km/h"]
        if daily.get("temperature_2m_max"):
            lines.append(f"📈 Today: {daily['temperature_2m_min'][0]}°C – {daily['temperature_2m_max'][0]}°C")
        if daily.get("precipitation_probability_max"):
            lines.append(f"☔ Rain chance: {daily['precipitation_probability_max'][0]}%")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🌦️ Weather — {name}" + (f", {region}" if region else ""),
            "\n".join(lines)))

    # ---------- /misc ----------
    @hybrid_group(name="misc", description="Miscellaneous lookup commands")
    async def misc_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    @misc_group.command(name="define", description="Dictionary definition of a word")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_define(self, ctx, *, word: str):
        word = word.strip().split()[0].lower() if word.strip() else ""
        if not word:
            await utils.error(ctx, "Give me a word to define.")
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(
                f"https://api.dictionaryapi.dev/api/v2/entries/en/{quote(word)}", cache_ttl=86400)
        except HttpError:
            await utils.error(ctx, f"No definition found for “{word}”.")
            return
        if not data:
            await utils.error(ctx, f"No definition found for “{word}”.")
            return
        entry = data[0]
        lines = []
        phonetic = entry.get("phonetic") or ""
        if phonetic:
            lines.append(f"*{phonetic}*")
        for meaning in (entry.get("meanings") or [])[:3]:
            part = meaning.get("partOfSpeech", "")
            for definition in (meaning.get("definitions") or [])[:2]:
                lines.append(f"**{part}** — {definition.get('definition', '')}")
                if definition.get("example"):
                    lines.append(f"> *“{definition['example']}”*")
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id,
                                                       f"📖 {entry.get('word', word)}",
                                                       "\n".join(lines) or "No definitions available."))

    @misc_group.command(name="getimage", description="Get a random photo from Unsplash")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_getimage(self, ctx, *, query: str = ""):
        if not settings.unsplash_access_key:
            await utils.error(ctx, utils.missing_key(ctx, "UNSPLASH_ACCESS_KEY"))
            return
        await utils.defer(ctx)
        params = {"query": query} if query.strip() else {}
        try:
            data = await fetch_json("https://api.unsplash.com/photos/random", params=params,
                                    headers={"Authorization": f"Client-ID {settings.unsplash_access_key}"},
                                    cache_ttl=0)
        except HttpError as exc:
            await utils.error(ctx, f"Unsplash request failed: {exc}")
            return
        urls = (data or {}).get("urls") or {}
        if not urls.get("regular"):
            await utils.error(ctx, "Unsplash returned no image. Try a different search.")
            return
        photographer = ((data.get("user") or {}).get("name") or "Unknown")
        embed = utils.make_embed(self.bot, ctx.author.id,
                                 f"🖼️ {utils.truncate(data.get('alt_description') or query or 'Random photo', 100)}",
                                 f"Photo by **{photographer}** on Unsplash"
                                 + (f"\n[View on Unsplash]({data['links']['html']})"
                                    if (data.get("links") or {}).get("html") else ""))
        embed.set_image(url=urls["regular"])
        await utils.reply(ctx, embed=embed)

    @misc_group.command(name="gitsearch", description="Search GitHub repositories")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_gitsearch(self, ctx, *, query: str):
        await utils.defer(ctx)
        try:
            data = await fetch_json("https://api.github.com/search/repositories",
                                    params={"q": query, "per_page": 5, "sort": "stars"},
                                    cache_ttl=300)
        except HttpError as exc:
            await utils.error(ctx, f"GitHub search failed: {exc}")
            return
        items = (data or {}).get("items") or []
        if not items:
            await utils.error(ctx, f"No repositories found for “{utils.truncate(query, 80)}”.")
            return
        lines = []
        for repo in items:
            lines.append(f"**[{repo['full_name']}]({repo['html_url']})** ⭐ {repo.get('stargazers_count', 0):,}"
                         + (f" • {repo['language']}" if repo.get("language") else "")
                         + f"\n{utils.truncate(repo.get('description') or 'No description.', 150)}")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🐙 GitHub: {utils.truncate(query, 60)}",
            "\n\n".join(lines) + f"\n\n[More results](https://github.com/search?q={quote_plus(query)}&type=repositories)"))

    @misc_group.command(name="gituser", description="Look up a GitHub user")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_gituser(self, ctx, username: str):
        username = username.strip().lstrip("@")
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"https://api.github.com/users/{quote(username)}", cache_ttl=300)
        except HttpError:
            await utils.error(ctx, f"GitHub user “{utils.truncate(username, 60)}” not found.")
            return
        lines = [f"**[{data.get('login')}]({data.get('html_url')})**"
                 + (f" — {data['name']}" if data.get("name") else "")]
        if data.get("bio"):
            lines.append(utils.truncate(data["bio"], 300))
        lines += [f"📦 Public repos: {data.get('public_repos', 0):,}",
                  f"👥 Followers: {data.get('followers', 0):,} • Following: {data.get('following', 0):,}"]
        if data.get("location"):
            lines.append(f"📍 {data['location']}")
        if data.get("created_at"):
            lines.append(f"📅 Joined GitHub: {data['created_at'][:10]}")
        embed = utils.make_embed(self.bot, ctx.author.id, f"🐙 {data.get('login', username)}",
                                 "\n".join(lines))
        if data.get("avatar_url"):
            embed.set_thumbnail(url=data["avatar_url"])
        await utils.reply(ctx, embed=embed)

    @misc_group.command(name="iplookup", description="Look up an IP address (city/country/ISP only)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_iplookup(self, ctx, ip: str):
        ip = ip.strip()
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            await utils.error(ctx, "That is not a valid IP address.")
            return
        if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local:
            await utils.error(ctx, "That is a private/local IP address, so there is nothing public to look up.")
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"http://ip-api.com/json/{quote(ip)}",
                                    params={"fields": "status,message,country,city,isp,query"},
                                    cache_ttl=3600)
        except HttpError as exc:
            await utils.error(ctx, f"IP lookup failed: {exc}")
            return
        if (data or {}).get("status") != "success":
            await utils.error(ctx, f"Lookup failed: {(data or {}).get('message', 'unknown error')}")
            return
        lines = [f"**IP:** `{data.get('query', ip)}`",
                 f"**City:** {data.get('city') or 'Unknown'}",
                 f"**Country:** {data.get('country') or 'Unknown'}",
                 f"**ISP:** {data.get('isp') or 'Unknown'}",
                 "",
                 "*Approximate network location only — not a precise or personal location.*"]
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, "🌐 IP Lookup",
                                                       "\n".join(lines)))

    @misc_group.command(name="nitro", description="Nitro gift card image (joke card)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_nitro(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        img = card("Nitro Gift",
                   [f"For: {target.display_name}",
                    "This is a joke image only.",
                    "It is NOT a real Nitro gift and",
                    "there is no claim link."],
                   bg=(30, 20, 46), accent=(255, 115, 250), watermark=True)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎁 Fake Nitro card",
            f"A joke card for {target.mention}. **This is fake** — it is not a real Nitro gift "
            "and there is no claim link."),
            file=utils.pil_to_file(img, "fake-nitro.png"))

    @misc_group.command(name="phcomment", description="Comment card image")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_phcomment(self, ctx, username: str = "", *, text: str = "Great video!"):
        name = (username or ctx.author.display_name)[:40]
        img = card("Comment",
                   [f"{name}  •  just now",
                    utils.truncate(text, 180),
                    "Like 1.2K    Dislike    Reply"],
                   bg=(18, 18, 18), accent=(255, 153, 0), watermark=True)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "💬 Comment card"),
            file=utils.pil_to_file(img, "comment-card.png"))

    @misc_group.command(name="phlogo", description="Logo card image")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def misc_phlogo(self, ctx, *, text: str = "VideoHub"):
        img = card(utils.truncate(text, 24),
                   ["Premium logo card."],
                   bg=(18, 18, 18), accent=(255, 153, 0), watermark=True)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎨 Logo card"),
            file=utils.pil_to_file(img, "logo-card.png"))

    # ---------- /owner keys ----------
    @hybrid_group(name="owner", description="Owner-only commands")
    async def owner_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    @owner_group.group(name="keys", description="Premium gift keys (owner only)")
    async def keys_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    @keys_group.command(name="create", description="Create a premium gift key (owner only)")
    async def keys_create(self, ctx, duration_days: int = 30, lifetime: bool = False, *, note: str = ""):
        if not await utils.require_owner(ctx):
            return
        duration_days = max(1, min(duration_days, 3650))
        key = "FERY-" + "-".join(secrets.token_hex(2).upper() for _ in range(4))
        self.bot.db.execute(
            "INSERT INTO gift_keys(key,created_by,duration_days,lifetime,note,created_at) VALUES(?,?,?,?,?,?)",
            (key, ctx.author.id, duration_days, 1 if lifetime else 0, note[:200], time.time()))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔑 Gift key created",
            f"**Key:** `{key}`\n**Value:** {'Lifetime premium' if lifetime else f'{duration_days} days of premium'}"
            + (f"\n**Note:** {note}" if note else "")
            + "\n\nShare it privately — anyone with the key can redeem it once."),
            ephemeral=True)

    @keys_group.command(name="extend", description="Extend a user's premium (owner only)")
    async def keys_extend(self, ctx, user: discord.User, days: int = 30, lifetime: bool = False):
        if not await utils.require_owner(ctx):
            return
        days = max(1, min(days, 3650))
        until = self.bot.db.grant_premium(user.id, days=days, lifetime=lifetime,
                                           detail=f"owner extend by {ctx.author.id}")
        await utils.ok(ctx, "⭐ Premium extended",
                       f"{user.mention} now has "
                       + ("**lifetime premium**." if lifetime else f"premium until {_fmt_ts(until)}."))

    @keys_group.command(name="list", description="List recent gift keys (owner only)")
    async def keys_list(self, ctx):
        if not await utils.require_owner(ctx):
            return
        rows = self.bot.db.query("SELECT * FROM gift_keys ORDER BY created_at DESC LIMIT 20")
        if not rows:
            await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, "🔑 Gift keys",
                                                           "No keys created yet."), ephemeral=True)
            return
        lines = []
        for r in rows:
            masked = r["key"][:9] + "••••-" + r["key"][-4:]
            if r.get("revoked"):
                status = "revoked"
            elif r.get("redeemed_by"):
                status = f"redeemed by <@{r['redeemed_by']}>"
            else:
                status = "unused"
            value = "lifetime" if r.get("lifetime") else f"{r.get('duration_days')}d"
            lines.append(f"`{masked}` • {value} • {status}"
                         + (f" • {r['note']}" if r.get("note") else ""))
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id,
                                                       f"🔑 Gift keys (latest {len(rows)})",
                                                       "\n".join(lines)), ephemeral=True)

    @keys_group.command(name="revoke", description="Revoke a gift key (owner only)")
    async def keys_revoke(self, ctx, key: str):
        if not await utils.require_owner(ctx):
            return
        row = self.bot.db.one("SELECT * FROM gift_keys WHERE key=?", (key.strip(),))
        if not row:
            await utils.error(ctx, "That key does not exist.")
            return
        if row.get("revoked"):
            await utils.error(ctx, "That key is already revoked.")
            return
        self.bot.db.execute("UPDATE gift_keys SET revoked=1 WHERE key=?", (key.strip(),))
        extra = ""
        if row.get("redeemed_by"):
            self.bot.db.revoke_premium(row["redeemed_by"], detail=f"key revoked by {ctx.author.id}")
            extra = f"\nPremium was also removed from <@{row['redeemed_by']}>, who had redeemed it."
        await utils.ok(ctx, "🔑 Key revoked", f"Key `…{key.strip()[-4:]}` can no longer be used.{extra}")

    @keys_group.command(name="userinfo", description="Show a user's premium status and history (owner only)")
    async def keys_userinfo(self, ctx, user: discord.User):
        if not await utils.require_owner(ctx):
            return
        record = self.bot.db.user(user.id)
        premium = self.bot.db.is_premium(user.id)
        if record.get("premium_lifetime"):
            status = "⭐ Lifetime premium"
        elif premium:
            status = f"⭐ Premium until {_fmt_ts(float(record.get('premium_until') or 0))}"
        else:
            status = "Free user"
        history = self.bot.db.query(
            "SELECT * FROM premium_history WHERE user_id=? ORDER BY at DESC LIMIT 10", (user.id,))
        keys = self.bot.db.query(
            "SELECT key, redeemed_at FROM gift_keys WHERE redeemed_by=? ORDER BY redeemed_at DESC LIMIT 10",
            (user.id,))
        lines = [f"**User:** {user} (`{user.id}`)", f"**Status:** {status}",
                 f"**Blacklisted:** {'yes' if self.bot.db.is_blacklisted(user.id) else 'no'}"]
        if history:
            lines.append("\n**Premium history:**")
            lines += [f"• {h['action']} — {h.get('detail') or ''} • {_fmt_ts(h.get('at') or 0)}"
                      for h in history]
        if keys:
            lines.append("\n**Redeemed keys:**")
            lines += [f"• `…{k['key'][-4:]}` • {_fmt_ts(k.get('redeemed_at') or 0)}" for k in keys]
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id,
                                                       f"👤 {user.display_name}", "\n".join(lines)),
                          ephemeral=True)

    # ---------- /secret ----------
    @hybrid_group(name="secret", description="Secret owner commands")
    async def secret_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    @secret_group.command(name="announce", description="Post an announcement embed here (owner only)")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def secret_announce(self, ctx, title: str = "Announcement", *, message: str = ""):
        if not await utils.require_owner(ctx):
            return
        if not message.strip():
            await utils.error(ctx, "Give an announcement message.")
            return
        embed = utils.make_embed(self.bot, ctx.author.id, f"📢 {title[:200]}", message[:3500])
        embed.set_author(name=settings.bot_name,
                         icon_url=self.bot.user.display_avatar.url if self.bot.user else None)
        await utils.reply(ctx, embed=embed)

    # ---------- /text ----------
    @hybrid_group(name="text", description="Fun text and joke commands")
    async def text_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    async def _joke_pct(self, ctx, title: str, label: str, pct: int, extra: str = ""):
        bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
        desc = f"{label}\n\n{bar} **{pct}%**"
        if extra:
            desc += f"\n{extra}"
        desc += f"\n\n*{JOKE_NOTE}*"
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, title, desc))

    @text_group.command(name="8ball", description="Ask the magic 8-ball a question")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_8ball(self, ctx, *, question: str):
        answers = ["It is certain.", "Without a doubt.", "Yes, definitely.", "Most likely.",
                   "Signs point to yes.", "Reply hazy, try again.", "Ask again later.",
                   "Better not tell you now.", "Cannot predict now.", "Don't count on it.",
                   "My reply is no.", "Outlook not so good.", "Very doubtful.", "Absolutely yes!"]
        answer = random.Random(f"8ball|{ctx.author.id}|{question.lower()}|{time.time() // 60}").choice(answers)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎱 Magic 8-Ball",
            f"**Q:** {utils.truncate(question, 300)}\n**A:** {answer}\n\n*{JOKE_NOTE}*"))

    @text_group.command(name="hotcalc", description="Joke hotness calculator")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_hotcalc(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        pct = _seeded_pct("hotcalc", target.id)
        await self._joke_pct(ctx, "🔥 Hot Calc", f"{target.mention} is:", pct)

    @text_group.command(name="howautistic", description="Joke percentage meter")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_howautistic(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        pct = _seeded_pct("howautistic", target.id)
        await self._joke_pct(ctx, "🧩 How Autistic", f"{target.mention} scored:", pct,
                             "This meter means absolutely nothing.")

    @text_group.command(name="howgay", description="Joke percentage meter")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_howgay(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        pct = _seeded_pct("howgay", target.id)
        await self._joke_pct(ctx, "🌈 How Gay", f"{target.mention} scored:", pct)

    @text_group.command(name="ppsize", description="Joke size meter")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_ppsize(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        size = random.Random(f"ppsize|{target.id}|{datetime.now(timezone.utc):%Y-%m-%d}").randint(1, 15)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🍆 PP Size",
            f"{target.mention}\n\n8{'=' * size}D — **{size} inches**\n\n*{JOKE_NOTE}*"))

    @text_group.command(name="rate", description="Rate anything out of 100 (joke)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_rate(self, ctx, *, thing: str):
        pct = _seeded_pct("rate", thing.lower(), ctx.author.id)
        verdict = ("Terrible 😬" if pct < 25 else "Meh 😐" if pct < 50
                   else "Pretty good 🙂" if pct < 75 else "Amazing 🔥")
        await self._joke_pct(ctx, "⭐ Rate", f"I rate **{utils.truncate(thing, 100)}**:", pct, verdict)

    @text_group.command(name="rizz", description="Joke rizz meter")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_rizz(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        pct = _seeded_pct("rizz", target.id)
        level = ("No rizz 😭" if pct < 25 else "Casual rizz 🙂" if pct < 50
                 else "W rizz 😎" if pct < 80 else "Unspoken rizz 🔥")
        await self._joke_pct(ctx, "😏 Rizz Meter", f"{target.mention}'s rizz:", pct, level)

    @text_group.command(name="roast", description="Get a light-hearted roast (joke)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def text_roast(self, ctx, user: discord.User | None = None):
        target = user or ctx.author
        roasts = [
            "You're the reason the gene pool needs a lifeguard.",
            "I'd agree with you, but then we'd both be wrong.",
            "You're not stupid; you just have bad luck thinking.",
            "Your Wi-Fi signal is stronger than your arguments.",
            "You're like a cloud — when you disappear, it's a beautiful day.",
            "I'd explain it to you, but I left my crayons at home.",
            "You're proof that even evolution takes breaks.",
            "Your secrets are safe with me. I never listen when you tell me them.",
            "You're the human version of a participation trophy.",
            "If laughter is the best medicine, your face must be curing the world.",
        ]
        line = random.Random(f"roast|{target.id}|{time.time() // 60}").choice(roasts)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔥 Roast",
            f"{target.mention}, {line}\n\n*{JOKE_NOTE}*"))

    @text_group.command(name="plus", description="Get the install link to add this app")
    async def text_plus(self, ctx):
        if not settings.install_url:
            await utils.error(ctx, "The install link is not configured yet. The bot owner needs to "
                                   "set `CLIENT_ID` in the bot's `.env` file.")
            return
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Install App", style=discord.ButtonStyle.link,
                                        url=settings.install_url))
        if settings.guild_invite_url:
            view.add_item(discord.ui.Button(label="Add to Server", style=discord.ButtonStyle.link,
                                            url=settings.guild_invite_url))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"➕ Add {settings.bot_name}",
            "Install it as a user app to use it anywhere, or add it to your server:"),
            view=view)

    # ---------- /virus ----------
    @hybrid_group(name="virus", description="VirusTotal file, hash and URL checks")
    async def virus_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Main")

    def _vt_headers(self) -> dict:
        return {"x-apikey": settings.virustotal_api_key}

    async def _vt_report(self, ctx, title: str, stats: dict, link: str = ""):
        malicious = stats.get("malicious", 0)
        suspicious = stats.get("suspicious", 0)
        harmless = stats.get("harmless", 0)
        undetected = stats.get("undetected", 0)
        verdict = ("🔴 **Malicious** — do not open/run this." if malicious
                   else "🟠 **Suspicious** — be careful." if suspicious
                   else "🟢 **No detections** from VirusTotal engines.")
        lines = [verdict, "",
                 f"Malicious: **{malicious}** • Suspicious: **{suspicious}**",
                 f"Harmless: **{harmless}** • Undetected: **{undetected}**"]
        if link:
            lines.append(f"\n[Full VirusTotal report]({link})")
        color = discord.Color.red() if malicious else (
            discord.Color.orange() if suspicious else discord.Color.green())
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, title,
                                                       "\n".join(lines), color=color))

    @virus_group.command(name="file", description="Scan an attached file with VirusTotal (max 8 MB)")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def virus_file(self, ctx, file: discord.Attachment):
        if not settings.virustotal_api_key:
            await utils.error(ctx, utils.missing_key(ctx, "VIRUSTOTAL_API_KEY"))
            return
        if file.size > 8 * 1024 * 1024:
            await utils.error(ctx, "File is too large (max 8 MB for this command).")
            return
        await utils.defer(ctx)
        try:
            raw = await file.read()
        except Exception:
            await utils.error(ctx, "Could not download that attachment.")
            return
        sha256 = hashlib.sha256(raw).hexdigest()
        try:
            data = await fetch_json(f"https://www.virustotal.com/api/v3/files/{sha256}",
                                    headers=self._vt_headers(), cache_ttl=0, timeout=30)
            stats = data["data"]["attributes"]["last_analysis_stats"]
            await self._vt_report(ctx, f"🦠 {utils.truncate(file.filename, 60)}", stats,
                                  f"https://www.virustotal.com/gui/file/{sha256}")
            return
        except HttpError as exc:
            if "404" not in str(exc):
                await utils.error(ctx, f"VirusTotal lookup failed: {exc}")
                return
        # Unknown file: upload it for analysis.
        try:
            import aiohttp
            form = aiohttp.FormData()
            form.add_field("file", raw, filename=file.filename or "upload.bin",
                           content_type="application/octet-stream")
            data = await fetch_json("https://www.virustotal.com/api/v3/files", method="POST",
                                    headers=self._vt_headers(), data=form, cache_ttl=0, timeout=60)
            analysis_id = data["data"]["id"]
        except Exception as exc:
            await utils.error(ctx, f"VirusTotal upload failed: {exc}")
            return
        for _ in range(6):
            await asyncio.sleep(5)
            try:
                result = await fetch_json(
                    f"https://www.virustotal.com/api/v3/analyses/{analysis_id}",
                    headers=self._vt_headers(), cache_ttl=0, timeout=30)
                attrs = result["data"]["attributes"]
                if attrs.get("status") == "completed":
                    await self._vt_report(ctx, f"🦠 {utils.truncate(file.filename, 60)}",
                                          attrs.get("stats") or {},
                                          f"https://www.virustotal.com/gui/file/{sha256}")
                    return
            except HttpError:
                break
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🦠 Scan submitted",
            f"VirusTotal is still analysing `{utils.truncate(file.filename, 60)}`.\n"
            f"SHA-256: `{sha256}`\nCheck back with `/virus hash` or "
            f"[view the report](https://www.virustotal.com/gui/file/{sha256})."))

    @virus_group.command(name="hash", description="Look up a file hash (MD5/SHA1/SHA256) on VirusTotal")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def virus_hash(self, ctx, hash_value: str):
        if not settings.virustotal_api_key:
            await utils.error(ctx, utils.missing_key(ctx, "VIRUSTOTAL_API_KEY"))
            return
        value = hash_value.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64}", value):
            await utils.error(ctx, "Give a valid MD5 (32), SHA1 (40) or SHA256 (64) hex hash.")
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"https://www.virustotal.com/api/v3/files/{value}",
                                    headers=self._vt_headers(), cache_ttl=0, timeout=30)
        except HttpError as exc:
            if "404" in str(exc):
                await utils.error(ctx, "VirusTotal has never seen that hash, so there is no report. "
                                       "Upload the file with `/virus file` to scan it.")
            else:
                await utils.error(ctx, f"VirusTotal lookup failed: {exc}")
            return
        attrs = data["data"]["attributes"]
        name = attrs.get("meaningful_name") or value[:16] + "…"
        await self._vt_report(ctx, f"🦠 {utils.truncate(name, 60)}",
                              attrs.get("last_analysis_stats") or {},
                              f"https://www.virustotal.com/gui/file/{value}")

    @virus_group.command(name="url", description="Check a URL on VirusTotal")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def virus_url(self, ctx, url: str):
        if not settings.virustotal_api_key:
            await utils.error(ctx, utils.missing_key(ctx, "VIRUSTOTAL_API_KEY"))
            return
        try:
            await guard_public_url(url)
        except HttpError as exc:
            await utils.error(ctx, str(exc))
            return
        await utils.defer(ctx)
        url_id = base64.urlsafe_b64encode(url.encode()).decode().strip("=")
        try:
            data = await fetch_json(f"https://www.virustotal.com/api/v3/urls/{url_id}",
                                    headers=self._vt_headers(), cache_ttl=0, timeout=30)
            stats = data["data"]["attributes"]["last_analysis_stats"]
            await self._vt_report(ctx, "🦠 URL check", stats,
                                  f"https://www.virustotal.com/gui/url/{url_id}")
            return
        except HttpError as exc:
            if "404" not in str(exc):
                await utils.error(ctx, f"VirusTotal lookup failed: {exc}")
                return
        try:
            data = await fetch_json("https://www.virustotal.com/api/v3/urls", method="POST",
                                    headers=self._vt_headers(), data={"url": url},
                                    cache_ttl=0, timeout=30)
            analysis_id = data["data"]["id"]
        except HttpError as exc:
            await utils.error(ctx, f"VirusTotal submission failed: {exc}")
            return
        for _ in range(6):
            await asyncio.sleep(5)
            try:
                result = await fetch_json(
                    f"https://www.virustotal.com/api/v3/analyses/{analysis_id}",
                    headers=self._vt_headers(), cache_ttl=0, timeout=30)
                attrs = result["data"]["attributes"]
                if attrs.get("status") == "completed":
                    await self._vt_report(ctx, "🦠 URL check", attrs.get("stats") or {},
                                          f"https://www.virustotal.com/gui/url/{url_id}")
                    return
            except HttpError:
                break
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🦠 Scan submitted",
            "VirusTotal is still analysing that URL. "
            f"[View the report](https://www.virustotal.com/gui/url/{url_id}) in a minute."))


async def setup(bot):
    await bot.add_cog(MainCog(bot))
