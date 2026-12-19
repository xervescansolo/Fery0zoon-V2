"""Voice category: voice moderation + join-to-create temp channels."""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {
    "j2c_channel": 0,
    "j2c_category": 0,
    "name_format": "{user}'s channel",
    "default_limit": 0,
}


class VoiceCog(commands.Cog):
    category = "Voice"

    def __init__(self, bot):
        self.bot = bot

    def config(self, guild_id: int) -> dict:
        return self.bot.db.get_config("tempvoice_config", guild_id, DEFAULTS)

    def save(self, guild_id: int, config: dict) -> dict:
        return self.bot.db.set_config("tempvoice_config", guild_id, config)

    # ------------------------------------------------- join-to-create flow
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member,
                                    before: discord.VoiceState,
                                    after: discord.VoiceState):
        if member.bot:
            return
        guild = member.guild
        config = self.config(guild.id)
        # Joined the join-to-create channel -> make a personal channel.
        if after.channel is not None and int(config.get("j2c_channel") or 0) \
                and after.channel.id == int(config["j2c_channel"]):
            category = guild.get_channel(int(config.get("j2c_category") or 0))
            if not isinstance(category, discord.CategoryChannel):
                category = after.channel.category
            name = (config.get("name_format") or "{user}'s channel").replace(
                "{user}", member.display_name)[:100]
            try:
                channel = await guild.create_voice_channel(
                    name, category=category,
                    user_limit=int(config.get("default_limit") or 0) or None,
                    reason=f"Temp voice for {member}")
                self.bot.db.execute(
                    "INSERT OR REPLACE INTO temp_voice_channels"
                    "(channel_id,guild_id,owner_id,created_at) VALUES(?,?,?,?)",
                    (channel.id, guild.id, member.id, time.time()))
                await member.move_to(channel, reason="Join-to-create")
            except Exception:
                pass
            return
        # Left a temp channel -> delete it when empty.
        if before.channel is not None and before.channel != after.channel:
            row = self.bot.db.one(
                "SELECT * FROM temp_voice_channels WHERE channel_id=?",
                (before.channel.id,))
            if row and len(before.channel.members) == 0:
                self.bot.db.execute(
                    "DELETE FROM temp_voice_channels WHERE channel_id=?",
                    (before.channel.id,))
                try:
                    await before.channel.delete(reason="Temp voice empty")
                except Exception:
                    pass

    def _temp_row(self, channel_id: int) -> dict | None:
        return self.bot.db.one(
            "SELECT * FROM temp_voice_channels WHERE channel_id=?", (channel_id,))

    async def _voice_target(self, ctx, user: discord.Member | None):
        """Resolve (member, voice_state) or error."""
        if not await pro.require_guild(ctx):
            return None
        target = user or ctx.author
        if target.voice is None or target.voice.channel is None:
            await utils.error(ctx, f"{target.mention} is not in a voice channel.")
            return None
        return target

    # ------------------------------------------------------------ commands
    @hybrid_group(name="voice", description="Voice channel commands")
    async def voice_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Voice")

    @voice_group.command(name="join", description="Move yourself to a voice channel (mods move others)")
    async def voice_join(self, ctx, channel: discord.VoiceChannel,
                         user: discord.Member | None = None):
        if not await pro.require_guild(ctx):
            return
        target = user or ctx.author
        if target.id != ctx.author.id and not await pro.require_perm(ctx, "move_members"):
            return
        try:
            await target.move_to(channel, reason=f"{ctx.author}: voice move")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Move failed: {exc}")
        await utils.ok(ctx, "🎧 Moved", f"{target.mention} moved to **{channel.name}**.")

    @voice_group.command(name="leave", description="Disconnect yourself or a member from voice")
    async def voice_leave(self, ctx, user: discord.Member | None = None):
        if not await pro.require_guild(ctx):
            return
        target = await self._voice_target(ctx, user)
        if target is None:
            return
        if target.id != ctx.author.id and not await pro.require_perm(ctx, "move_members"):
            return
        try:
            await target.move_to(None, reason=f"{ctx.author}: voice disconnect")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎧 Disconnected", f"{target.mention} disconnected from voice.")

    @voice_group.command(name="move", description="Move a member to another voice channel")
    async def voice_move(self, ctx, user: discord.Member, channel: discord.VoiceChannel):
        if not await pro.require_perm(ctx, "move_members"):
            return
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.move_to(channel, reason=f"{ctx.author}: voice move")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Move failed: {exc}")
        await utils.ok(ctx, "🎧 Moved", f"{user.mention} moved to **{channel.name}**.")

    @voice_group.command(name="pull", description="Pull a member into your voice channel")
    async def voice_pull(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "move_members"):
            return
        if ctx.author.voice is None or ctx.author.voice.channel is None:
            return await utils.error(ctx, "Join a voice channel first.")
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.move_to(ctx.author.voice.channel,
                               reason=f"{ctx.author}: voice pull")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Pull failed: {exc}")
        await utils.ok(ctx, "🎧 Pulled",
                       f"{user.mention} pulled to **{ctx.author.voice.channel.name}**.")

    @voice_group.command(name="mute", description="Server-mute a member in voice")
    async def voice_mute(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "mute_members"):
            return
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.edit(mute=True, reason=f"{ctx.author}: voice mute")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🔇 Muted", f"{user.mention} is server-muted.")

    @voice_group.command(name="unmute", description="Remove a member's server mute")
    async def voice_unmute(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "mute_members"):
            return
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.edit(mute=False, reason=f"{ctx.author}: voice unmute")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🔊 Unmuted", f"{user.mention} is unmuted.")

    @voice_group.command(name="deafen", description="Server-deafen a member in voice")
    async def voice_deafen(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "deafen_members"):
            return
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.edit(deafen=True, reason=f"{ctx.author}: voice deafen")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🔇 Deafened", f"{user.mention} is server-deafened.")

    @voice_group.command(name="undeafen", description="Remove a member's server deafen")
    async def voice_undeafen(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "deafen_members"):
            return
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.edit(deafen=False, reason=f"{ctx.author}: voice undeafen")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🔊 Undeafened", f"{user.mention} is undeafened.")

    @voice_group.command(name="kick", description="Kick a member from voice")
    async def voice_kick(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "move_members"):
            return
        if await self._voice_target(ctx, user) is None:
            return
        try:
            await user.move_to(None, reason=f"{ctx.author}: voice kick")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎧 Voice kick", f"{user.mention} kicked from voice.")

    async def _own_temp(self, ctx):
        """The temp channel the invoker is in + owns (or mod override)."""
        if not await pro.require_guild(ctx):
            return None, None
        if ctx.author.voice is None or ctx.author.voice.channel is None:
            await utils.error(ctx, "Join your temp voice channel first.")
            return None, None
        channel = ctx.author.voice.channel
        row = self._temp_row(channel.id)
        if row is None:
            await utils.error(ctx, "This is not a temp voice channel.")
            return None, None
        if int(row["owner_id"]) != ctx.author.id \
                and not ctx.author.guild_permissions.manage_channels:
            await utils.error(ctx, "Only the channel owner can do that.")
            return None, None
        return channel, row

    @voice_group.command(name="lock", description="Lock your temp voice channel")
    async def voice_lock(self, ctx):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        try:
            await channel.set_permissions(ctx.guild.default_role, connect=False)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🔒 Voice locked", f"**{channel.name}** is locked.")

    @voice_group.command(name="unlock", description="Unlock your temp voice channel")
    async def voice_unlock(self, ctx):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        try:
            await channel.set_permissions(ctx.guild.default_role, connect=None)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🔓 Voice unlocked", f"**{channel.name}** is unlocked.")

    @voice_group.command(name="limit", description="Set your temp channel user limit (0 = none)")
    async def voice_limit(self, ctx, limit: int):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        limit = max(0, min(limit, 99))
        try:
            await channel.edit(user_limit=limit or None)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎧 Voice limit",
                       f"Limit set to **{limit or 'none'}**.")

    @voice_group.command(name="rename", description="Rename your temp voice channel")
    async def voice_rename(self, ctx, *, name: str):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        try:
            await channel.edit(name=name[:100])
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "📝 Renamed", f"Channel renamed to **{channel.name}**.")

    @voice_group.command(name="claim", description="Claim ownership of a temp channel")
    async def voice_claim(self, ctx):
        if not await pro.require_guild(ctx):
            return
        if ctx.author.voice is None or ctx.author.voice.channel is None:
            return await utils.error(ctx, "Join the temp channel first.")
        channel = ctx.author.voice.channel
        row = self._temp_row(channel.id)
        if row is None:
            return await utils.error(ctx, "This is not a temp voice channel.")
        owner = ctx.guild.get_member(int(row["owner_id"]))
        if owner is not None and owner in channel.members \
                and owner.id != ctx.author.id:
            return await utils.error(ctx, f"{owner.mention} still owns this channel.")
        self.bot.db.execute(
            "UPDATE temp_voice_channels SET owner_id=? WHERE channel_id=?",
            (ctx.author.id, channel.id))
        await utils.ok(ctx, "👑 Claimed", f"You now own **{channel.name}**.")

    @voice_group.command(name="transfer", description="Transfer your temp channel to a member")
    async def voice_transfer(self, ctx, user: discord.Member):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        self.bot.db.execute(
            "UPDATE temp_voice_channels SET owner_id=? WHERE channel_id=?",
            (user.id, channel.id))
        await utils.ok(ctx, "👑 Transferred",
                       f"**{channel.name}** now belongs to {user.mention}.")

    @voice_group.command(name="permit", description="Allow a member into your locked temp channel")
    async def voice_permit(self, ctx, user: discord.Member):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        try:
            await channel.set_permissions(user, connect=True, view_channel=True)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "✅ Permitted", f"{user.mention} can join **{channel.name}**.")

    @voice_group.command(name="reject", description="Block a member from your temp channel")
    async def voice_reject(self, ctx, user: discord.Member):
        channel, row = await self._own_temp(ctx)
        if channel is None:
            return
        try:
            await channel.set_permissions(user, connect=False)
            if user in channel.members:
                await user.move_to(None, reason="Rejected from temp channel")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🚫 Rejected", f"{user.mention} blocked from **{channel.name}**.")

    @voice_group.command(name="info", description="Info about a voice channel")
    async def voice_info(self, ctx, channel: discord.VoiceChannel | None = None):
        if not await pro.require_guild(ctx):
            return
        target = channel or (ctx.author.voice.channel
                             if ctx.author.voice else None)
        if target is None:
            return await utils.error(ctx, "Join a voice channel or name one.")
        row = self._temp_row(target.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🎧 {target.name}",
            pro.config_lines([
                ("Members", str(len(target.members))),
                ("User limit", str(target.user_limit or "None")),
                ("Bitrate", f"{target.bitrate // 1000} kbps"),
                ("Temp channel", "Yes" if row else "No"),
                ("Owner", f"<@{row['owner_id']}>" if row else "—"),
            ])))

    @voice_group.command(name="list", description="List voice channels with members")
    async def voice_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        lines = [f"🎧 **{c.name}** — {len(c.members)} member(s)"
                 for c in ctx.guild.voice_channels if c.members]
        await pro.send_list(ctx, "🎧 Active voice channels", lines,
                            "Nobody is in voice right now.")

    # ------------------------------------------------------- j2c config
    @voice_group.command(name="setup", description="Set the join-to-create voice channel")
    async def voice_setup(self, ctx, channel: discord.VoiceChannel):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self.config(ctx.guild.id)
        config["j2c_channel"] = channel.id
        if channel.category is not None:
            config["j2c_category"] = channel.category.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎧 Join-to-create",
                       f"Joining **{channel.name}** now creates a personal channel.")

    @voice_group.command(name="disable", description="Disable join-to-create")
    async def voice_disable(self, ctx):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self.config(ctx.guild.id)
        config["j2c_channel"] = 0
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎧 Join-to-create", "Disabled.")

    @voice_group.command(name="config", description="Show temp-voice configuration")
    async def voice_config(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        j2c = ctx.guild.get_channel(int(config.get("j2c_channel") or 0))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎧 Temp voice config",
            pro.config_lines([
                ("Join-to-create", j2c.name if j2c else "Not set"),
                ("Name format", f"`{config.get('name_format')}`"),
                ("Default limit", str(config.get("default_limit") or "None")),
            ])))

    @voice_group.command(name="nameformat", description="Set temp channel name format ({user})")
    async def voice_nameformat(self, ctx, *, format_text: str):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self.config(ctx.guild.id)
        config["name_format"] = format_text[:100]
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎧 Name format", f"New channels: `{config['name_format']}`")


async def setup(bot):
    await bot.add_cog(VoiceCog(bot))
