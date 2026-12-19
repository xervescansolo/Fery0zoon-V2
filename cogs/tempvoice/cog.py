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
        try:
            interface = await ctx.guild.create_text_channel(
                "🎙️-voice-panel", category=channel.category,
                reason="TempVoice panel")
            await interface.send(
                embed=utils.customise_embed(_panel_embed(self.bot, ctx.guild)),
                view=utils.customise_view(TempVoicePanel(self)))
        except Exception:
            pass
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

    @tv_group.command(name="panel", description="Post the voice control panel here")
    async def panel_cmd(self, ctx):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        await utils.reply(ctx, embed=_panel_embed(self.bot, ctx.guild),
                          view=TempVoicePanel(self))

    @tv_group.command(name="defaultlimit", description="Default user limit for new temp channels")
    async def defaultlimit_cmd(self, ctx, amount: int):
        if not await pro.require_perm(ctx, "manage_guild"):
            return
        config = self._config(ctx.guild.id)
        config["default_limit"] = max(0, min(amount, 99))
        self._save(ctx.guild.id, config)
        await utils.ok(ctx, "🔊 Default limit",
                       f"New temp channels: **{config['default_limit'] or 'none'}**")


# ------------------------------------------------------------ control panel
def _panel_embed(bot, guild):
    return utils.make_embed(
        bot, 0, "🎙️ Voice Channel Control Panel",
        "Join **➕ Join to Create** to get your own voice channel, then "
        "control it with the buttons below.\n\n"
        "🔒 Lock / 🔓 Unlock • 🙈 Hide / 👁️ Unhide\n"
        "👥 Limit • ✏️ Rename • 🎧 Bitrate\n"
        "📨 Invite • 🔨 Ban • ✅ Permit\n"
        "👑 Claim • 🔄 Transfer • 🗑️ Delete")


class _TextModal(discord.ui.Modal):
    label = "Value"
    placeholder = ""

    def __init__(self, cog, channel):
        super().__init__(title=self.title_text)
        self.cog = cog
        self.channel = channel
        self.field = discord.ui.TextInput(
            label=self.label, placeholder=self.placeholder, required=True)
        self.add_item(self.field)


class LimitModal(_TextModal):
    title_text = "Set User Limit"; label = "Limit (0 = none)"; placeholder = "5"
    async def on_submit(self, interaction):
        try:
            amount = max(0, min(int(self.field.value), 99))
        except ValueError:
            return await interaction.response.send_message("Number dalo vro.", ephemeral=True)
        await self.channel.edit(user_limit=amount)
        await interaction.response.send_message(f"👥 Limit: **{amount or 'none'}**", ephemeral=True)


class RenameModal(_TextModal):
    title_text = "Rename Channel"; label = "New name"; placeholder = "My Lounge"
    async def on_submit(self, interaction):
        await self.channel.edit(name=self.field.value[:90])
        await interaction.response.send_message("✏️ Renamed.", ephemeral=True)


class BitrateModal(_TextModal):
    title_text = "Set Bitrate"; label = "Bitrate kbps (8-96)"; placeholder = "64"
    async def on_submit(self, interaction):
        try:
            kbps = max(8, min(int(self.field.value), 96))
        except ValueError:
            return await interaction.response.send_message("Number dalo vro.", ephemeral=True)
        await self.channel.edit(bitrate=kbps * 1000)
        await interaction.response.send_message(f"🎧 Bitrate: **{kbps}kbps**", ephemeral=True)


class MemberModal(_TextModal):
    label = "Member ID or @mention"; placeholder = "123456789012345678"
    action = "permit"
    async def on_submit(self, interaction):
        raw = "".join(c for c in self.field.value if c.isdigit())
        member = interaction.guild.get_member(int(raw)) if raw else None
        if member is None:
            return await interaction.response.send_message("Member nahi mila.", ephemeral=True)
        if self.action == "ban":
            await self.channel.set_permissions(member, connect=False)
            if member.voice and member.voice.channel == self.channel:
                await member.move_to(None)
            msg = f"🔨 {member.mention} banned from your channel."
        elif self.action == "transfer":
            self.cog.bot.db.execute(
                "UPDATE temp_voice_channels SET owner_id=? WHERE channel_id=?",
                (member.id, self.channel.id))
            msg = f"🔄 Ownership transferred to {member.mention}."
        elif self.action == "invite":
            await self.channel.set_permissions(member, connect=True, view_channel=True)
            try:
                await member.send(f"📨 You were invited to **{self.channel.name}** "
                                  f"in **{interaction.guild.name}**.")
            except Exception:
                pass
            msg = f"📨 {member.mention} invited."
        else:
            await self.channel.set_permissions(member, connect=True, view_channel=True)
            msg = f"✅ {member.mention} permitted."
        await interaction.response.send_message(msg, ephemeral=True)


class BanModal(MemberModal):
    title_text = "Ban a Member"; action = "ban"
class PermitModal(MemberModal):
    title_text = "Permit a Member"; action = "permit"
class InviteModal(MemberModal):
    title_text = "Invite a Member"; action = "invite"
class TransferModal(MemberModal):
    title_text = "Transfer Ownership"; action = "transfer"


class TempVoicePanel(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    def _owned(self, interaction):
        row = self.cog.bot.db.one(
            "SELECT * FROM temp_voice_channels WHERE owner_id=? AND guild_id=?",
            (interaction.user.id, interaction.guild.id))
        if not row:
            return None
        return interaction.guild.get_channel(int(row["channel_id"]))

    async def _need(self, interaction):
        channel = self._owned(interaction)
        if channel is None:
            await interaction.response.send_message(
                "Pehle ➕ Join to Create join karke apna channel banao.",
                ephemeral=True)
        return channel

    @discord.ui.button(label="Lock", emoji="🔒", style=discord.ButtonStyle.secondary, custom_id="fery_tv:lock", row=0)
    async def lock_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await ch.set_permissions(interaction.guild.default_role, connect=False)
            await interaction.response.send_message("🔒 Locked.", ephemeral=True)

    @discord.ui.button(label="Unlock", emoji="🔓", style=discord.ButtonStyle.secondary, custom_id="fery_tv:unlock", row=0)
    async def unlock_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await ch.set_permissions(interaction.guild.default_role, connect=True)
            await interaction.response.send_message("🔓 Unlocked.", ephemeral=True)

    @discord.ui.button(label="Hide", emoji="🙈", style=discord.ButtonStyle.secondary, custom_id="fery_tv:hide", row=0)
    async def hide_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await ch.set_permissions(interaction.guild.default_role, view_channel=False)
            await interaction.response.send_message("🙈 Hidden.", ephemeral=True)

    @discord.ui.button(label="Unhide", emoji="👁️", style=discord.ButtonStyle.secondary, custom_id="fery_tv:unhide", row=0)
    async def unhide_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await ch.set_permissions(interaction.guild.default_role, view_channel=True)
            await interaction.response.send_message("👁️ Visible.", ephemeral=True)

    @discord.ui.button(label="Limit", emoji="👥", style=discord.ButtonStyle.secondary, custom_id="fery_tv:limit", row=1)
    async def limit_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(LimitModal(self.cog, ch))

    @discord.ui.button(label="Rename", emoji="✏️", style=discord.ButtonStyle.secondary, custom_id="fery_tv:rename", row=1)
    async def rename_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(RenameModal(self.cog, ch))

    @discord.ui.button(label="Bitrate", emoji="🎧", style=discord.ButtonStyle.secondary, custom_id="fery_tv:bitrate", row=1)
    async def bitrate_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(BitrateModal(self.cog, ch))

    @discord.ui.button(label="Invite", emoji="📨", style=discord.ButtonStyle.secondary, custom_id="fery_tv:invite", row=1)
    async def invite_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(InviteModal(self.cog, ch))

    @discord.ui.button(label="Ban", emoji="🔨", style=discord.ButtonStyle.secondary, custom_id="fery_tv:ban", row=2)
    async def ban_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(BanModal(self.cog, ch))

    @discord.ui.button(label="Permit", emoji="✅", style=discord.ButtonStyle.secondary, custom_id="fery_tv:permit", row=2)
    async def permit_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(PermitModal(self.cog, ch))

    @discord.ui.button(label="Claim", emoji="👑", style=discord.ButtonStyle.secondary, custom_id="fery_tv:claim", row=2)
    async def claim_b(self, interaction, button):
        voice = interaction.user.voice
        if not voice or not voice.channel:
            return await interaction.response.send_message(
                "Pehle temp channel join karo.", ephemeral=True)
        ch = voice.channel
        row = self.cog.bot.db.one(
            "SELECT * FROM temp_voice_channels WHERE channel_id=?", (ch.id,))
        if not row:
            return await interaction.response.send_message(
                "Ye temp channel nahi hai.", ephemeral=True)
        owner = interaction.guild.get_member(int(row["owner_id"]))
        if owner and owner.voice and owner.voice.channel == ch:
            return await interaction.response.send_message(
                "Owner abhi channel me hai.", ephemeral=True)
        self.cog.bot.db.execute(
            "UPDATE temp_voice_channels SET owner_id=? WHERE channel_id=?",
            (interaction.user.id, ch.id))
        await interaction.response.send_message("👑 Channel claimed.", ephemeral=True)

    @discord.ui.button(label="Transfer", emoji="🔄", style=discord.ButtonStyle.secondary, custom_id="fery_tv:transfer", row=2)
    async def transfer_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            await interaction.response.send_modal(TransferModal(self.cog, ch))

    @discord.ui.button(label="Delete", emoji="🗑️", style=discord.ButtonStyle.danger, custom_id="fery_tv:delete", row=3)
    async def delete_b(self, interaction, button):
        ch = await self._need(interaction)
        if ch:
            self.cog.bot.db.execute(
                "DELETE FROM temp_voice_channels WHERE channel_id=?", (ch.id,))
            await interaction.response.send_message("🗑️ Deleted.", ephemeral=True)
            await ch.delete(reason="Owner deleted temp channel")


async def setup(bot):
    cog = TempVoiceCog(bot)
    await bot.add_cog(cog)
    bot.add_view(TempVoicePanel(cog))
