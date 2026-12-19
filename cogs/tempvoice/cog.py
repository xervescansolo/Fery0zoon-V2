"""TempVoice owner controls for join-to-create channels."""
from __future__ import annotations

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group


class TempVoiceCog(commands.Cog):
    category = "TempVoice"

    def __init__(self, bot):
        self.bot = bot

    def owned_channel(self, ctx):
        row = self.bot.db.one(
            "SELECT * FROM temp_voice_channels WHERE owner_id=? AND guild_id=?",
            (ctx.author.id, ctx.guild.id)) if ctx.guild else None
        if not row:
            return None
        return ctx.guild.get_channel(int(row["channel_id"]))

    @hybrid_group(name="tempvoice", description="Your temp voice channel controls")
    async def tv_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "TempVoice")

    async def _mine(self, ctx):
        if not await pro.require_guild(ctx):
            return None
        channel = self.owned_channel(ctx)
        if channel is None:
            await utils.error(ctx, "You do not own a temp channel. Join the "
                                   "join-to-create channel first.")
        return channel

    @tv_group.command(name="info", description="Your temp channel info")
    async def info(self, ctx):
        channel = await self._mine(ctx)
        if channel:
            await utils.ok(ctx, "🔊 Temp channel",
                           f"{channel.mention} — {len(channel.members)} member(s), "
                           f"limit **{channel.user_limit or 'none'}**, "
                           f"bitrate **{channel.bitrate // 1000}kbps**.")

    @tv_group.command(name="lock", description="Lock your temp channel")
    async def lock(self, ctx):
        channel = await self._mine(ctx)
        if channel:
            await channel.set_permissions(ctx.guild.default_role, connect=False)
            await utils.ok(ctx, "🔒 Locked", f"{channel.mention} is locked.")

    @tv_group.command(name="unlock", description="Unlock your temp channel")
    async def unlock(self, ctx):
        channel = await self._mine(ctx)
        if channel:
            await channel.set_permissions(ctx.guild.default_role, connect=True)
            await utils.ok(ctx, "🔓 Unlocked", f"{channel.mention} is open.")

    @tv_group.command(name="limit", description="Set user limit (0 = none)")
    async def limit(self, ctx, amount: int):
        channel = await self._mine(ctx)
        if channel:
            await channel.edit(user_limit=max(0, min(amount, 99)))
            await utils.ok(ctx, "🔊 Limit", f"User limit: **{amount or 'none'}**.")

    @tv_group.command(name="rename", description="Rename your temp channel")
    async def rename(self, ctx, *, name: str):
        channel = await self._mine(ctx)
        if channel:
            await channel.edit(name=name[:90])
            await utils.ok(ctx, "🔊 Renamed", f"Channel is now **{name[:90]}**.")

    @tv_group.command(name="kick", description="Kick someone from your temp channel")
    async def kick(self, ctx, user: discord.User):
        channel = await self._mine(ctx)
        if not channel:
            return
        member = ctx.guild.get_member(user.id)
        if not member or member.voice is None or member.voice.channel != channel:
            return await utils.error(ctx, "That user is not in your channel.")
        await member.move_to(None, reason="Temp channel owner kick")
        await utils.ok(ctx, "🔊 Kicked", f"{member.mention} was disconnected.")

    @tv_group.command(name="ban", description="Ban someone from your temp channel")
    async def ban(self, ctx, user: discord.User):
        channel = await self._mine(ctx)
        if not channel:
            return
        member = ctx.guild.get_member(user.id)
        if member:
            await channel.set_permissions(member, connect=False)
            if member.voice and member.voice.channel == channel:
                await member.move_to(None)
        await utils.ok(ctx, "🔊 Banned", f"<@{user.id}> cannot join your channel.")

    @tv_group.command(name="unban", description="Unban someone from your temp channel")
    async def unban(self, ctx, user: discord.User):
        channel = await self._mine(ctx)
        if not channel:
            return
        member = ctx.guild.get_member(user.id)
        if member:
            await channel.set_permissions(member, connect=None)
        await utils.ok(ctx, "🔊 Unbanned", f"<@{user.id}> can join again.")

    @tv_group.command(name="permit", description="Allow someone into your locked channel")
    async def permit(self, ctx, user: discord.User):
        channel = await self._mine(ctx)
        if not channel:
            return
        member = ctx.guild.get_member(user.id)
        if member:
            await channel.set_permissions(member, connect=True, view_channel=True)
        await utils.ok(ctx, "🔊 Permitted", f"<@{user.id}> can join your channel.")

    @tv_group.command(name="bitrate", description="Set channel bitrate kbps")
    async def bitrate(self, ctx, kbps: int):
        channel = await self._mine(ctx)
        if channel:
            await channel.edit(bitrate=max(8000, min(kbps * 1000, 96000)))
            await utils.ok(ctx, "🔊 Bitrate", f"Bitrate: **{kbps}kbps**.")

    @tv_group.command(name="claim", description="Claim an ownerless temp channel")
    async def claim(self, ctx):
        if not await pro.require_guild(ctx):
            return
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await utils.error(ctx, "Join the temp channel first.")
        channel = ctx.author.voice.channel
        row = self.bot.db.one(
            "SELECT * FROM temp_voice_channels WHERE channel_id=?", (channel.id,))
        if not row:
            return await utils.error(ctx, "That is not a temp channel.")
        owner = ctx.guild.get_member(int(row["owner_id"]))
        if owner and owner.voice and owner.voice.channel == channel:
            return await utils.error(ctx, "The owner is still in the channel.")
        self.bot.db.execute(
            "UPDATE temp_voice_channels SET owner_id=? WHERE channel_id=?",
            (ctx.author.id, channel.id))
        await utils.ok(ctx, "🔊 Claimed", f"{channel.mention} is yours now.")

    @tv_group.command(name="transfer", description="Give your channel to someone")
    async def transfer(self, ctx, user: discord.User):
        channel = await self._mine(ctx)
        if not channel:
            return
        self.bot.db.execute(
            "UPDATE temp_voice_channels SET owner_id=? WHERE channel_id=?",
            (user.id, channel.id))
        await utils.ok(ctx, "🔊 Transferred", f"{channel.mention} now belongs to <@{user.id}>.")

    @tv_group.command(name="delete", description="Delete your temp channel")
    async def delete(self, ctx):
        channel = await self._mine(ctx)
        if channel:
            self.bot.db.execute(
                "DELETE FROM temp_voice_channels WHERE channel_id=?", (channel.id,))
            await channel.delete(reason="Owner deleted temp channel")
            await utils.ok(ctx, "🔊 Deleted", "Your temp channel was deleted.")

    # ------------------------------------------------------- setup (admin)
    DEFAULTS = {"j2c_channel": 0, "j2c_category": 0,
                "name_format": "{user}'s channel", "default_limit": 0}

    def _config(self, guild_id):
        return self.bot.db.get_config("tempvoice_config", guild_id, self.DEFAULTS)

    def _save(self, guild_id, config):
        return self.bot.db.set_config("tempvoice_config", guild_id, config)

    @tv_group.command(name="setup", description="Setup join-to-create (auto-creates if no channel given)")
    async def setup_cmd(self, ctx, channel: discord.VoiceChannel | None = None):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self._config(ctx.guild.id)
        if channel is None:
            category = await ctx.guild.create_category(
                "🔊 Temp Voice", reason="TempVoice setup by nyxora_xd bot")
            channel = await ctx.guild.create_voice_channel(
                "➕ Join to Create", category=category,
                reason="TempVoice setup")
            config["j2c_category"] = category.id
        elif channel.category is not None:
            config["j2c_category"] = channel.category.id
        config["j2c_channel"] = channel.id
        self._save(ctx.guild.id, config)
        await utils.ok(ctx, "🔊 TempVoice setup done",
                       f"Join **{channel.name}** and your personal channel "
                       f"will be created automatically.\n"
                       f"Controls: `/tempvoice lock`, `limit`, `rename`, `kick`.")

    @tv_group.command(name="config", description="Show TempVoice setup")
    async def config_cmd(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self._config(ctx.guild.id)
        j2c = ctx.guild.get_channel(int(config.get("j2c_channel") or 0))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔊 TempVoice config",
            pro.config_lines([
                ("Join-to-create", j2c.name if j2c else "Not set — run /tempvoice setup"),
                ("Name format", f"`{config.get('name_format')}`"),
                ("Default limit", str(config.get("default_limit") or "None")),
            ])))

    @tv_group.command(name="disable", description="Disable join-to-create")
    async def disable_cmd(self, ctx):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self._config(ctx.guild.id)
        config["j2c_channel"] = 0
        self._save(ctx.guild.id, config)
        await utils.ok(ctx, "🔊 TempVoice", "Join-to-create disabled.")

    @tv_group.command(name="nameformat", description="Temp channel name format, use {user}")
    async def nameformat_cmd(self, ctx, *, format_text: str):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self._config(ctx.guild.id)
        config["name_format"] = format_text[:100]
        self._save(ctx.guild.id, config)
        await utils.ok(ctx, "🔊 Name format", f"New channels: `{config['name_format']}`")

    @tv_group.command(name="defaultlimit", description="Default user limit for new temp channels")
    async def defaultlimit_cmd(self, ctx, amount: int):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self._config(ctx.guild.id)
        config["default_limit"] = max(0, min(amount, 99))
        self._save(ctx.guild.id, config)
        await utils.ok(ctx, "🔊 Default limit",
                       f"New temp channels: **{config['default_limit'] or 'none'}**")


async def setup(bot):
    await bot.add_cog(TempVoiceCog(bot))
