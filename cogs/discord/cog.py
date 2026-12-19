"""Discord category: server analysis, emoji info, bot invites, server lookup.

Public data only: discordstatus.com summary API and Discord's public invite
lookup endpoint (no token needed). Invite links are plain OAuth2 URLs.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import quote

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

CD = commands.cooldown(1, 5, commands.BucketType.user)
_CUSTOM_EMOJI = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d{17,20})>")
_INVITE_CODE = re.compile(r"(?:discord(?:app)?\.com/invite/|discord\.gg/)?([A-Za-z0-9-]{2,32})")


def _ts(unix: float) -> str:
    return f"<t:{int(unix)}:F> (<t:{int(unix)}:R>)"


class DiscordCog(commands.Cog):
    category = "Discord"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="discord", description="Discord server analysis, emoji, invites and servers")
    async def discord_group(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            names = ", ".join(f"`/{c.qualified_name}`" for c in self.discord_group.commands)
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "/discord", f"Pick a subcommand:\n{names}"))

    @discord_group.command(name="dsa", description="Detailed Discord server analysis")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def dsa(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        g = ctx.guild
        bots = sum(1 for m in g.members if m.bot)
        online = sum(1 for m in g.members if m.status != discord.Status.offline)
        text_ch = len(g.text_channels); voice_ch = len(g.voice_channels)
        static_e = sum(1 for e in g.emojis if not e.animated)
        anim_e = sum(1 for e in g.emojis if e.animated)
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"📊 Server analysis — {g.name}",
            f"ID `{g.id}` • Created {_ts(g.created_at.timestamp())}")
        embed.add_field(name="Members", value=f"{g.member_count:,} total\n{online:,} online (cached)\n{bots:,} bots")
        embed.add_field(name="Channels", value=f"{text_ch} text • {voice_ch} voice\n{len(g.categories)} categories • {len(g.threads)} threads")
        embed.add_field(name="Roles", value=f"{len(g.roles)} roles\nTop: {g.roles[-1].mention if len(g.roles)>1 else '—'}")
        embed.add_field(name="Boosts", value=f"Level {g.premium_tier} • {g.premium_subscription_count or 0} boosts")
        embed.add_field(name="Emojis", value=f"{static_e} static • {anim_e} animated\nLimit {g.emoji_limit} each")
        embed.add_field(name="Settings", value=f"Verification: {g.verification_level}\n2FA required: {'yes' if g.mfa_level else 'no'}\nLocale: {g.preferred_locale}")
        if g.icon: embed.set_thumbnail(url=g.icon.url)
        await utils.reply(ctx, embed=embed)

    @discord_group.command(name="emoji", description="Info + large image for a custom or unicode emoji")
    @CD
    async def emoji(self, ctx: commands.Context, *, emoji: str = ""):
        raw = (emoji or "").strip()
        if not raw:
            await utils.error(ctx, "Give an emoji, e.g. `/discord emoji :wave:` or paste a custom emoji.")
            return
        match = _CUSTOM_EMOJI.search(raw)
        if match or raw.isdigit():
            animated, name, emoji_id = (bool(match.group(1)), match.group(2), match.group(3)) \
                if match else (False, "emoji", raw)
            ext = "gif" if animated else "png"
            url = f"https://cdn.discordapp.com/emojis/{emoji_id}.{ext}?size=512"
            embed = utils.make_embed(ctx.bot, ctx.author.id, f":{name}:",
                                     f"[Open full size]({url})")
            embed.add_field(name="ID", value=emoji_id)
            embed.add_field(name="Animated", value="Yes" if animated else "No")
            embed.add_field(name="Created", value=_ts(utils.snowflake_time(int(emoji_id))))
            if ctx.guild:
                guild_emoji = discord.utils.get(ctx.guild.emojis, id=int(emoji_id))
                if guild_emoji:
                    embed.add_field(name="Server", value=ctx.guild.name)
                    embed.add_field(name="Managed (integration)",
                                    value="Yes" if guild_emoji.managed else "No")
            embed.set_image(url=url)
            embed.set_thumbnail(url=url)
            await utils.reply(ctx, embed=embed)
            return
        chars = [c for c in raw if not c.isspace()][:8]
        lines = []
        for char in chars:
            try:
                label = unicodedata.name(char)
            except ValueError:
                label = "unknown"
            lines.append(f"{char}  `U+{ord(char):04X}` {label.title()}")
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"Emoji {raw[:32]}",
                                 "\n".join(lines) or "No emoji characters found.")
        await utils.reply(ctx, embed=embed)

    @discord_group.command(name="getbotinvite", description="OAuth invite link for a bot user or bot ID")
    @CD
    async def getbotinvite(self, ctx: commands.Context, user: discord.User | None = None,
                           bot_id: str = "", permissions: int = 0):
        target_id = ""
        if user is not None:
            if not user.bot:
                await utils.error(ctx, f"{user.mention} is not a bot account, so it has no invite link.")
                return
            target_id = str(user.id)
        elif (bot_id or "").strip().isdigit():
            target_id = bot_id.strip()
        if not target_id:
            await utils.error(ctx, "Pick a bot user or give its application/bot ID, "
                                   "e.g. `/discord getbotinvite bot_id:123456789012345678`.")
            return
        perms = max(0, int(permissions or 0))
        url = ("https://discord.com/oauth2/authorize"
               f"?client_id={target_id}&scope=bot%20applications.commands&permissions={perms}")
        embed = utils.make_embed(
            ctx.bot, ctx.author.id, "🤖 Bot invite link",
            f"[Add bot `{target_id}` to a server]({url})\n"
            "Only works if that ID belongs to a public bot application; "
            "you need Manage Server permission where you add it.")
        embed.add_field(name="Permissions integer", value=str(perms))
        await utils.reply(ctx, embed=embed)

    @discord_group.command(name="invite", description=f"Invite {settings.bot_name} to your account/server")
    @CD
    async def invite(self, ctx: commands.Context):
        if not settings.client_id:
            await utils.error(ctx, utils.missing_key(ctx, "CLIENT_ID"))
            return
        lines = [f"**User install** (use {settings.bot_name} anywhere):\n{settings.install_url}",
                 f"**Server install**:\n{settings.guild_invite_url}"]
        if settings.support_server_url:
            lines.append(f"**Support server**:\n{settings.support_server_url}")
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"💬 Invite {settings.bot_name}", "\n\n".join(lines))
        await utils.reply(ctx, embed=embed)

    @discord_group.command(name="server", description="Server info by invite code, or this server")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def server(self, ctx: commands.Context, code: str = ""):
        raw = (code or "").strip()
        if not raw:
            if not await utils.require_guild(ctx):
                return
            guild = ctx.guild
            embed = utils.make_embed(ctx.bot, ctx.author.id, f"🏠 {guild.name}",
                                     guild.description or "")
            embed.add_field(name="ID", value=str(guild.id))
            embed.add_field(name="Owner", value=f"<@{guild.owner_id}>")
            embed.add_field(name="Members", value=f"{guild.member_count:,}")
            embed.add_field(name="Created", value=_ts(guild.created_at.timestamp()))
            embed.add_field(name="Boosts", value=f"{guild.premium_subscription_count} "
                                                 f"(level {guild.premium_tier})")
            embed.add_field(name="Channels", value=str(len(guild.channels)))
            embed.add_field(name="Roles", value=str(len(guild.roles)))
            embed.add_field(name="Emoji", value=str(len(guild.emojis)))
            if guild.icon:
                embed.set_thumbnail(url=str(guild.icon.url))
            await utils.reply(ctx, embed=embed)
            return
        match = _INVITE_CODE.fullmatch(raw)
        if not match:
            await utils.error(ctx, "Give an invite code or link, e.g. `discord.gg/example`.")
            return
        invite_code = match.group(1)
        await utils.defer(ctx)
        try:
            data = await fetch_json(
                f"https://discord.com/api/v10/invites/{quote(invite_code)}"
                "?with_counts=true&with_expiration=true", cache_ttl=60, timeout=15)
        except HttpError:
            await utils.error(ctx, f"Invite `{invite_code}` was not found — it may be "
                                   "invalid, expired, or revoked.")
            return
        guild = (data or {}).get("guild") or {}
        channel = (data or {}).get("channel") or {}
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"🏠 {guild.get('name') or 'Unknown server'}",
                                 str(guild.get("description") or ""))
        if guild.get("id"):
            embed.add_field(name="Server ID", value=str(guild["id"]))
        if data.get("approximate_member_count") is not None:
            embed.add_field(name="Members (approx.)",
                            value=f"{int(data['approximate_member_count']):,}")
        if data.get("approximate_presence_count") is not None:
            embed.add_field(name="Online (approx.)",
                            value=f"{int(data['approximate_presence_count']):,}")
        if channel.get("name"):
            embed.add_field(name="Invite channel", value=f"#{channel['name']}")
        inviter = data.get("inviter") or {}
        if inviter.get("username"):
            embed.add_field(name="Invited by", value=str(inviter["username"]))
        if data.get("expires_at"):
            try:
                when = datetime.fromisoformat(str(data["expires_at"]).replace("Z", "+00:00"))
                embed.add_field(name="Invite expires",
                                value=_ts(when.astimezone(timezone.utc).timestamp()))
            except ValueError:
                pass
        if guild.get("id") and guild.get("icon"):
            embed.set_thumbnail(
                url=f"https://cdn.discordapp.com/icons/{guild['id']}/{guild['icon']}.png?size=256")
        embed.add_field(name="Join", value=f"[discord.gg/{invite_code}]"
                                           f"(https://discord.gg/{invite_code})", inline=False)
        await utils.reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(DiscordCog(bot))
