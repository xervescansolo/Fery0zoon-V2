"""Logging category: configurable server audit trail.

Message edits/deletes, member joins/leaves, bans, channel/role changes,
voice moves and moderation actions, routed to one log channel with
per-kind toggles and ignored channels.
"""
from __future__ import annotations

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {
    "enabled": False,
    "channel": 0,
    "kinds": {"message": True, "member": True, "server": True,
              "voice": False, "mod": True},
    "ignore_channels": [],
}
KINDS = tuple(DEFAULTS["kinds"].keys())


class LoggingCog(commands.Cog):
    category = "Logging"

    def __init__(self, bot):
        self.bot = bot

    def config(self, guild_id: int) -> dict:
        config = self.bot.db.get_config("log_config", guild_id, DEFAULTS)
        kinds = dict(DEFAULTS["kinds"])
        kinds.update(config.get("kinds") or {})
        config["kinds"] = kinds
        return config

    def save(self, guild_id: int, config: dict) -> dict:
        return self.bot.db.set_config("log_config", guild_id, config)

    async def send_log(self, guild: discord.Guild, title: str, description: str,
                       color: discord.Color | int | None = None,
                       kind: str = "server") -> None:
        config = self.config(guild.id)
        if not config.get("enabled"):
            return
        if not config["kinds"].get(kind, True):
            return
        channel = guild.get_channel(int(config.get("channel") or 0))
        if channel is None:
            return
        try:
            await channel.send(view=utils.embed_to_layout([utils.make_embed(
                self.bot, guild.owner_id or 0, title,
                utils.truncate(description, 3500), color=color)]))
        except Exception:
            pass

    def _ignored(self, guild_id: int, channel_id: int) -> bool:
        return channel_id in self.config(guild_id).get("ignore_channels", [])

    # ------------------------------------------------------------ listeners
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.guild is None or message.author.bot:
            return
        if self._ignored(message.guild.id, message.channel.id):
            return
        await self.send_log(
            message.guild, "🗑️ Message deleted",
            f"{message.author.mention} in {message.channel.mention}\n"
            f"**Content:** {utils.truncate(message.content or '(no text)', 500)}",
            color=discord.Color.red(), kind="message")

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.guild is None or before.author.bot:
            return
        if before.content == after.content:
            return
        if self._ignored(before.guild.id, before.channel.id):
            return
        await self.send_log(
            before.guild, "📝 Message edited",
            f"{before.author.mention} in {before.channel.mention}\n"
            f"**Before:** {utils.truncate(before.content or '(no text)', 400)}\n"
            f"**After:** {utils.truncate(after.content or '(no text)', 400)}",
            color=discord.Color.gold(), kind="message")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self.send_log(
            member.guild, "📥 Member joined",
            f"{member.mention} (`{member.id}`)\n"
            f"Account created <t:{int(member.created_at.timestamp())}:R> • "
            f"Members: **{member.guild.member_count}**",
            color=discord.Color.green(), kind="member")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self.send_log(
            member.guild, "📤 Member left",
            f"{member} (`{member.id}`) left the server.\n"
            f"Members: **{member.guild.member_count}**",
            color=discord.Color.orange(), kind="member")

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.abc.User):
        await self.send_log(guild, "🔨 Member banned",
                            f"{user} (`{user.id}`) was banned.",
                            color=discord.Color.red(), kind="mod")

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        await self.send_log(guild, "✅ Member unbanned",
                            f"{user} (`{user.id}`) was unbanned.",
                            color=discord.Color.green(), kind="mod")

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        await self.send_log(channel.guild, "➕ Channel created",
                            f"**#{channel.name}** ({channel.type}) was created.",
                            kind="server")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        await self.send_log(channel.guild, "➖ Channel deleted",
                            f"**#{channel.name}** ({channel.type}) was deleted.",
                            color=discord.Color.red(), kind="server")

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        await self.send_log(role.guild, "➕ Role created",
                            f"Role {role.mention} was created.", kind="server")

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        await self.send_log(role.guild, "➖ Role deleted",
                            f"Role **{role.name}** was deleted.",
                            color=discord.Color.red(), kind="server")

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member,
                                    before: discord.VoiceState,
                                    after: discord.VoiceState):
        if before.channel == after.channel:
            return
        if after.channel is not None and before.channel is None:
            text = f"{member.mention} joined **{after.channel.name}**"
        elif before.channel is not None and after.channel is None:
            text = f"{member.mention} left **{before.channel.name}**"
        else:
            text = (f"{member.mention} moved **{before.channel.name}** → "
                    f"**{after.channel.name}**")
        await self.send_log(member.guild, "🎧 Voice update", text, kind="voice")

    # ------------------------------------------------------------ commands
    @hybrid_group(name="logs", description="Server logging configuration")
    async def logs_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Logging")

    async def _admin(self, ctx) -> bool:
        return await pro.require_perm(ctx, "manage_guild")

    @logs_group.command(name="config", description="Show logging configuration")
    async def logs_config(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        lines = [("Enabled", pro.on_off(bool(config["enabled"]))),
                 ("Channel", pro.channel_ref(ctx.guild, config.get("channel")))]
        lines += [(f"Log {kind}", pro.on_off(bool(config["kinds"][kind])))
                  for kind in KINDS]
        lines.append(("Ignored channels", str(len(config["ignore_channels"]))))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "📜 Logging config", pro.config_lines(lines)))

    @logs_group.command(name="setup", description="Set log channel and enable logging")
    async def logs_setup(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["channel"] = channel.id
        config["enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "📜 Logging on",
                       f"Server logs will go to {channel.mention}.")
        await self.send_log(ctx.guild, "📜 Logging enabled",
                            f"Enabled by {ctx.author.mention}.", kind="server")

    @logs_group.command(name="enable", description="Enable logging")
    async def logs_enable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        if not config.get("channel"):
            return await utils.error(ctx, "Set a channel first with `/logs setup #channel`.")
        config["enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "📜 Logging on", "Logging enabled.")

    @logs_group.command(name="disable", description="Disable logging")
    async def logs_disable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["enabled"] = False
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "📜 Logging off", "Logging disabled.")

    @logs_group.command(name="channel", description="Change the log channel")
    async def logs_channel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["channel"] = channel.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "📜 Log channel", f"Logs now go to {channel.mention}.")

    async def _toggle_kind(self, ctx, kind: str, state: bool):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["kinds"][kind] = state
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "📜 Logging", f"**{kind}** logs are {pro.on_off(state)}.")

    @logs_group.command(name="message", description="Toggle message edit/delete logs")
    async def logs_message(self, ctx, state: bool):
        await self._toggle_kind(ctx, "message", state)

    @logs_group.command(name="member", description="Toggle member join/leave logs")
    async def logs_member(self, ctx, state: bool):
        await self._toggle_kind(ctx, "member", state)

    @logs_group.command(name="server", description="Toggle channel/role change logs")
    async def logs_server(self, ctx, state: bool):
        await self._toggle_kind(ctx, "server", state)

    @logs_group.command(name="voice", description="Toggle voice join/leave/move logs")
    async def logs_voice(self, ctx, state: bool):
        await self._toggle_kind(ctx, "voice", state)

    @logs_group.command(name="mod", description="Toggle moderation action logs")
    async def logs_mod(self, ctx, state: bool):
        await self._toggle_kind(ctx, "mod", state)

    @logs_group.command(name="ignore", description="Toggle ignoring a channel for message logs")
    async def logs_ignore(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        if channel.id in config["ignore_channels"]:
            config["ignore_channels"].remove(channel.id)
            state = "no longer ignored"
        else:
            config["ignore_channels"].append(channel.id)
            state = "now ignored"
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "📜 Logging", f"{channel.mention} is {state}.")

    @logs_group.command(name="test", description="Send a test log message")
    async def logs_test(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        if not config.get("enabled") or not config.get("channel"):
            return await utils.error(ctx, "Logging is not set up. Use `/logs setup #channel`.")
        await self.send_log(ctx.guild, "📜 Test log",
                            f"Test sent by {ctx.author.mention}. Logging works!",
                            kind="server")
        await utils.ok(ctx, "📜 Test sent",
                       f"Check {pro.channel_ref(ctx.guild, config['channel'])}.")

    @logs_group.command(name="reset", description="Reset logging config to defaults")
    async def logs_reset(self, ctx):
        if not await self._admin(ctx):
            return
        self.save(ctx.guild.id, {**DEFAULTS, "kinds": dict(DEFAULTS["kinds"])})
        await utils.ok(ctx, "📜 Logging reset", "Configuration reset (disabled).")


async def setup(bot):
    await bot.add_cog(LoggingCog(bot))
