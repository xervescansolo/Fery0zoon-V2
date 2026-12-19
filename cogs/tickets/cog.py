"""Tickets category: support ticket panel + channel tickets.

Panel button opens a private channel under a configured category with
support-role access; claim/close/reopen/transcript are built in.
"""
from __future__ import annotations

import io
import time

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {
    "category_id": 0,
    "support_role": 0,
    "limit": 1,
    "panel_message": "Need help? Click the button below to open a support ticket.",
    "log_channel": 0,
}


class TicketPanelView(discord.ui.View):
    """Persistent panel button; ticket creation lives in the cog."""

    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog
        markup = utils.emoji_for("ticket", "🎫")
        try:
            emoji = discord.PartialEmoji.from_str(markup)
        except Exception:
            emoji = "🎫"
        button = discord.ui.Button(label="Open Ticket", emoji=emoji,
                                   style=discord.ButtonStyle.primary,
                                   custom_id="fery_ticket_open")
        button.callback = self._on_open
        self.add_item(button)

    async def _on_open(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message(
                "Tickets only work inside a server.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        channel, error = await self.cog.create_ticket(
            interaction.guild, interaction.user, "Support ticket")
        if error:
            await interaction.followup.send(error, ephemeral=True)
        else:
            await interaction.followup.send(
                f"🎫 Your ticket is ready: {channel.mention}", ephemeral=True)


class RenameTicketModal(discord.ui.Modal, title="Rename ticket"):
    name = discord.ui.TextInput(label="New channel name", max_length=100,
                                placeholder="e.g. payment-issue")

    def __init__(self, cog):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction):
        row, error = self.cog._interaction_ticket(interaction, staff_only=True)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        new_name = str(self.name.value).strip().replace(" ", "-").lower()[:100]
        if not new_name.strip("-"):
            await interaction.response.send_message(
                "Give the ticket a real name first.", ephemeral=True)
            return
        try:
            await interaction.channel.edit(name=new_name)
        except discord.HTTPException as exc:
            await interaction.response.send_message(f"Rename failed: {exc}", ephemeral=True)
            return
        await interaction.response.send_message(
            f"🎫 Ticket renamed to **{interaction.channel.name}**.")


class TicketControlsView(discord.ui.View):
    """Quick-action buttons inside every ticket: close/claim/transcript/rename."""

    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog
        # Custom Fery0zoon emojis by asset key (universal only as fallback
        # before the first emoji sync): Claim/Rename have no entry in the
        # universal->custom map, so they must ask for the custom directly.
        specs = [
            ("Close", discord.ButtonStyle.danger, "lock", "🔒",
             "fery_ticket_close", self._close),
            ("Claim", discord.ButtonStyle.success, "hand", "🙋",
             "fery_ticket_claim", self._claim),
            ("Transcript", discord.ButtonStyle.secondary, "file_lines", "📄",
             "fery_ticket_transcript", self._transcript),
            ("Rename", discord.ButtonStyle.primary, "pen_to_square", "✏️",
             "fery_ticket_rename", self._rename),
        ]
        for label, style, key, fallback, custom_id, callback in specs:
            markup = utils.emoji_for(key, fallback)
            try:
                emoji = discord.PartialEmoji.from_str(markup)
            except Exception:
                emoji = fallback
            button = discord.ui.Button(label=label, style=style, emoji=emoji,
                                       custom_id=custom_id)
            button.callback = callback
            self.add_item(button)

    async def _close(self, interaction: discord.Interaction):
        row, error = self.cog._interaction_ticket(interaction)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        if row["status"] == "closed":
            await interaction.response.send_message(
                "This ticket is already closed.", ephemeral=True)
            return
        self.cog.bot.db.execute(
            "UPDATE tickets SET status='closed', closed_at=? WHERE id=?",
            (time.time(), row["id"]))
        owner = interaction.guild.get_member(int(row["user_id"]))
        if owner is not None:
            try:
                await interaction.channel.set_permissions(owner, send_messages=False)
            except Exception:
                pass
        await interaction.response.send_message(
            f"🔒 Ticket #{row['id']} closed by {interaction.user.mention}.\n"
            "Staff can `/ticket reopen`, `/ticket transcript` or `/ticket delete`.")
        await pro.log_event(self.cog.bot, interaction.guild, "🎫 Ticket closed",
                            f"Ticket #{row['id']} closed by {interaction.user.mention}",
                            kind="mod")

    async def _claim(self, interaction: discord.Interaction):
        row, error = self.cog._interaction_ticket(interaction, staff_only=True)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        if row["claimed_by"] and int(row["claimed_by"]) != interaction.user.id:
            await interaction.response.send_message(
                f"Already claimed by <@{row['claimed_by']}>.", ephemeral=True)
            return
        self.cog.bot.db.execute("UPDATE tickets SET claimed_by=? WHERE id=?",
                                (interaction.user.id, row["id"]))
        await interaction.response.send_message(
            f"🙋 {interaction.user.mention} claimed ticket #{row['id']}.")

    async def _transcript(self, interaction: discord.Interaction):
        row, error = self.cog._interaction_ticket(interaction, staff_only=True)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        text = await self.cog._transcript_text(interaction.channel)
        file = discord.File(io.BytesIO(text.encode("utf-8")),
                            filename=f"ticket-{row['id']}-transcript.txt")
        await interaction.followup.send(
            f"📄 Transcript for ticket #{row['id']} attached.",
            file=file, ephemeral=True)

    async def _rename(self, interaction: discord.Interaction):
        row, error = self.cog._interaction_ticket(interaction, staff_only=True)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        await interaction.response.send_modal(RenameTicketModal(self.cog))


class TicketsCog(commands.Cog):
    category = "Tickets"

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(TicketPanelView(self))
        self.bot.add_view(TicketControlsView(self))

    def config(self, guild_id: int) -> dict:
        return self.bot.db.get_config("ticket_config", guild_id, DEFAULTS)

    def save(self, guild_id: int, config: dict) -> dict:
        return self.bot.db.set_config("ticket_config", guild_id, config)

    def _ticket_row(self, channel_id: int) -> dict | None:
        return self.bot.db.one(
            "SELECT * FROM tickets WHERE channel_id=? ORDER BY id DESC LIMIT 1",
            (channel_id,))

    def _is_staff(self, member: discord.Member, config: dict) -> bool:
        if member.guild_permissions.manage_channels:
            return True
        role_id = int(config.get("support_role") or 0)
        return bool(role_id and any(r.id == role_id for r in member.roles))


    def _interaction_ticket(self, interaction, staff_only: bool = False):
        """Resolve ticket + permission for a button/modal interaction."""
        if interaction.guild is None:
            return None, "Tickets only work inside a server."
        row = self._ticket_row(interaction.channel.id)
        if row is None:
            return None, "This channel is not a ticket."
        config = self.config(interaction.guild.id)
        if staff_only and not self._is_staff(interaction.user, config):
            return None, "Only support staff can do that."
        if interaction.user.id != row["user_id"] and not self._is_staff(interaction.user, config):
            return None, "Only the ticket owner or support staff can do that."
        return row, None

    async def create_ticket(self, guild: discord.Guild, user: discord.Member,
                            subject: str):
        """Returns (channel, None) or (None, error_message)."""
        config = self.config(guild.id)
        open_count = len(self.bot.db.query(
            "SELECT id FROM tickets WHERE guild_id=? AND user_id=? AND status='open'",
            (guild.id, user.id)))
        if open_count >= int(config.get("limit", 1)):
            return None, (f"You already have {open_count} open ticket(s) "
                          f"(limit {config.get('limit', 1)}).")
        category = guild.get_channel(int(config.get("category_id") or 0))
        if not isinstance(category, discord.CategoryChannel):
            category = None
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                              attach_files=True),
            guild.me: discord.PermissionOverwrite(view_channel=True,
                                                  send_messages=True,
                                                  manage_channels=True),
        }
        support = guild.get_role(int(config.get("support_role") or 0))
        if support is not None:
            overwrites[support] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, attach_files=True)
        cur = self.bot.db.execute(
            "INSERT INTO tickets(guild_id,user_id,subject,created_at) VALUES(?,?,?,?)",
            (guild.id, user.id, subject[:200], time.time()))
        ticket_id = int(cur.lastrowid or 0)
        try:
            channel = await guild.create_text_channel(
                f"ticket-{ticket_id:04d}", category=category,
                overwrites=overwrites, topic=f"Ticket #{ticket_id} • {user} • {subject[:80]}",
                reason=f"Ticket opened by {user}")
        except discord.HTTPException as exc:
            self.bot.db.execute("DELETE FROM tickets WHERE id=?", (ticket_id,))
            return None, f"Could not create the ticket channel: {exc}"
        self.bot.db.execute("UPDATE tickets SET channel_id=? WHERE id=?",
                            (channel.id, ticket_id))
        created = int(time.time())
        embed = utils.make_embed(
            self.bot, user.id, f"🎫 Ticket #{ticket_id}",
            "Support will be with you soon. Please describe your issue "
            "in detail below.")
        embed.add_field(name="Opened by", value=f"{user.mention} (`{user.id}`)", inline=True)
        embed.add_field(name="Subject", value=utils.truncate(subject, 200), inline=True)
        embed.add_field(name="Status", value="🟢 Open", inline=True)
        embed.add_field(name="Claimed by", value="Not claimed yet", inline=True)
        embed.add_field(
            name="Support",
            value=support.mention if support else
            "Not set yet — run `/ticket setsupportrole` so staff get pinged",
            inline=True)
        embed.add_field(name="Created", value=f"<t:{created}:F> (<t:{created}:R>)", inline=True)
        welcome = f"{user.mention} Welcome!" + (f" {support.mention}" if support else "")
        mentions = discord.AllowedMentions(
            users=True, roles=True, everyone=False)
        try:
            await channel.send(
                view=utils.embed_to_layout([embed], content=welcome,
                                           view=TicketControlsView(self)),
                allowed_mentions=mentions)
        except Exception:
            # Never leave an empty ticket: plain welcome (pings for sure)
            # + details + the same quick buttons.
            try:
                await channel.send(
                    f"{welcome}\n🎫 **Ticket #{ticket_id}** — {subject[:200]}\n"
                    "Support will be with you soon. Please describe your "
                    "issue in detail below.",
                    view=TicketControlsView(self),
                    allowed_mentions=mentions)
            except Exception:
                pass
        await pro.log_event(self.bot, guild, "🎫 Ticket opened",
                            f"Ticket #{ticket_id} by {user.mention} in {channel.mention}",
                            kind="mod")
        return channel, None

    async def _transcript_text(self, channel: discord.TextChannel) -> str:
        lines = [f"Transcript of #{channel.name} ({channel.id})",
                 f"Guild: {channel.guild.name}", ""]
        async for msg in channel.history(limit=500, oldest_first=True):
            stamp = msg.created_at.strftime("%Y-%m-%d %H:%M")
            content = msg.content or ""
            if msg.attachments:
                content += " [attachments: " + ", ".join(
                    a.url for a in msg.attachments) + "]"
            lines.append(f"[{stamp}] {msg.author}: {content}")
        return "\n".join(lines)

    # ------------------------------------------------------------ commands
    @hybrid_group(name="ticket", description="Support tickets")
    async def ticket_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Tickets")

    async def _admin(self, ctx) -> bool:
        return await pro.require_perm(ctx, "manage_guild")

    async def _current_ticket(self, ctx, staff_only: bool = False):
        """Resolve the ticket for this channel, or error + return None."""
        if not await pro.require_guild(ctx):
            return None
        row = self._ticket_row(ctx.channel.id)
        if row is None:
            await utils.error(ctx, "This channel is not a ticket.")
            return None
        config = self.config(ctx.guild.id)
        if staff_only and not self._is_staff(ctx.author, config):
            await utils.error(ctx, "Only support staff can do that.")
            return None
        if ctx.author.id != row["user_id"] and not self._is_staff(ctx.author, config):
            await utils.error(ctx, "Only the ticket owner or support staff can do that.")
            return None
        return row

    @ticket_group.command(name="setup", description="Setup tickets: category + panel (admin)")
    async def setup_cmd(self, ctx, panel_channel: discord.TextChannel | None = None,
                        support_role: discord.Role | None = None):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        category = ctx.guild.get_channel(int(config.get("category_id") or 0))
        if not isinstance(category, discord.CategoryChannel):
            try:
                category = await ctx.guild.create_category(
                    "🎫 Tickets", reason="Ticket setup by nyxora_xd bot")
            except discord.HTTPException as exc:
                return await utils.error(ctx, f"Could not create category: {exc}")
            config["category_id"] = category.id
        if support_role is not None:
            config["support_role"] = support_role.id
        self.save(ctx.guild.id, config)
        target = panel_channel or ctx.channel
        embed = utils.make_embed(
            self.bot, ctx.author.id, "🎫 Support Tickets",
            config.get("panel_message") or DEFAULTS["panel_message"])
        try:
            await target.send(view=utils.embed_to_layout(
                [embed], view=TicketPanelView(self)))
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Could not post panel: {exc}")
        role = ctx.guild.get_role(int(config.get("support_role") or 0))
        await utils.ok(ctx, "🎫 Tickets setup done",
                       f"Panel is live in {target.mention}. New tickets open "
                       f"under **{category.name}**.\n"
                       f"Support role: {role.mention if role else 'not set — `/ticket setsupportrole`'}. "
                       "Tune it: `/ticket config`, `/ticket setlimit`.")

    @ticket_group.command(name="panel", description="Post the ticket panel in a channel")
    async def ticket_panel(self, ctx, channel: discord.TextChannel | None = None):
        if not await self._admin(ctx):
            return
        target = channel or ctx.channel
        config = self.config(ctx.guild.id)
        embed = utils.make_embed(
            self.bot, ctx.author.id, "🎫 Support Tickets",
            config.get("panel_message") or DEFAULTS["panel_message"])
        try:
            await target.send(view=utils.embed_to_layout(
                [embed], view=TicketPanelView(self)))
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Could not post panel: {exc}")
        await utils.ok(ctx, "🎫 Panel posted", f"Ticket panel is live in {target.mention}.")

    @ticket_group.command(name="open", description="Open a support ticket")
    async def ticket_open(self, ctx, *, subject: str = "Support ticket"):
        if not await pro.require_guild(ctx):
            return
        channel, error = await self.create_ticket(ctx.guild, ctx.author, subject)
        if error:
            return await utils.error(ctx, error)
        await utils.ok(ctx, "🎫 Ticket opened", f"Your ticket: {channel.mention}")

    @ticket_group.command(name="close", description="Close this ticket")
    async def ticket_close(self, ctx, *, reason: str = "Solved"):
        row = await self._current_ticket(ctx)
        if row is None:
            return
        if row["status"] == "closed":
            return await utils.error(ctx, "This ticket is already closed.")
        self.bot.db.execute(
            "UPDATE tickets SET status='closed', closed_at=? WHERE id=?",
            (time.time(), row["id"]))
        owner = ctx.guild.get_member(int(row["user_id"]))
        if owner is not None:
            try:
                await ctx.channel.set_permissions(owner, send_messages=False)
            except Exception:
                pass
        await utils.ok(ctx, "🎫 Ticket closed",
                       f"Ticket #{row['id']} closed: {reason}\n"
                       "Staff can `/ticket reopen`, `/ticket transcript` "
                       "or `/ticket delete`.")
        await pro.log_event(self.bot, ctx.guild, "🎫 Ticket closed",
                            f"Ticket #{row['id']} closed by {ctx.author.mention}: {reason}",
                            kind="mod")

    @ticket_group.command(name="reopen", description="Reopen a closed ticket")
    async def ticket_reopen(self, ctx):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        if row["status"] == "open":
            return await utils.error(ctx, "This ticket is already open.")
        self.bot.db.execute(
            "UPDATE tickets SET status='open', closed_at=0 WHERE id=?", (row["id"],))
        owner = ctx.guild.get_member(int(row["user_id"]))
        if owner is not None:
            try:
                await ctx.channel.set_permissions(owner, send_messages=True)
            except Exception:
                pass
        await utils.ok(ctx, "🎫 Ticket reopened", f"Ticket #{row['id']} is open again.")

    @ticket_group.command(name="claim", description="Claim this ticket as support")
    async def ticket_claim(self, ctx):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        self.bot.db.execute("UPDATE tickets SET claimed_by=? WHERE id=?",
                            (ctx.author.id, row["id"]))
        await utils.ok(ctx, "🎫 Claimed",
                       f"{ctx.author.mention} claimed ticket #{row['id']}.")

    @ticket_group.command(name="unclaim", description="Unclaim this ticket")
    async def ticket_unclaim(self, ctx):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        self.bot.db.execute("UPDATE tickets SET claimed_by=0 WHERE id=?", (row["id"],))
        await utils.ok(ctx, "🎫 Unclaimed", f"Ticket #{row['id']} is unclaimed.")

    @ticket_group.command(name="add", description="Add a member to this ticket")
    async def ticket_add(self, ctx, user: discord.Member):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        try:
            await ctx.channel.set_permissions(
                user, view_channel=True, send_messages=True, attach_files=True)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎫 Member added", f"{user.mention} added to the ticket.")

    @ticket_group.command(name="remove", description="Remove a member from this ticket")
    async def ticket_remove(self, ctx, user: discord.Member):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        try:
            await ctx.channel.set_permissions(user, overwrite=None)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎫 Member removed", f"{user.mention} removed from the ticket.")

    @ticket_group.command(name="rename", description="Rename this ticket channel")
    async def ticket_rename(self, ctx, *, name: str):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        try:
            await ctx.channel.edit(name=name[:100].replace(" ", "-").lower())
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎫 Renamed", f"Ticket channel renamed to **{ctx.channel.name}**.")

    @ticket_group.command(name="transcript", description="Get a text transcript of this ticket")
    async def ticket_transcript(self, ctx):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        await utils.defer(ctx)
        text = await self._transcript_text(ctx.channel)
        file = discord.File(io.BytesIO(text.encode("utf-8")),
                            filename=f"ticket-{row['id']}-transcript.txt")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎫 Transcript",
            f"Transcript for ticket #{row['id']} attached."),
            file=file)

    @ticket_group.command(name="delete", description="Delete this ticket channel (staff)")
    async def ticket_delete(self, ctx):
        row = await self._current_ticket(ctx, staff_only=True)
        if row is None:
            return
        self.bot.db.execute(
            "UPDATE tickets SET status='deleted', closed_at=? WHERE id=?",
            (time.time(), row["id"]))
        await pro.log_event(self.bot, ctx.guild, "🎫 Ticket deleted",
                            f"Ticket #{row['id']} deleted by {ctx.author.mention}",
                            kind="mod")
        try:
            await ctx.channel.delete(reason=f"Ticket deleted by {ctx.author}")
        except discord.HTTPException as exc:
            await utils.error(ctx, f"Delete failed: {exc}")

    @ticket_group.command(name="list", description="List open tickets in this server")
    async def ticket_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM tickets WHERE guild_id=? AND status='open' ORDER BY id",
            (ctx.guild.id,))
        lines = []
        for r in rows:
            claimed = f" • claimed by <@{r['claimed_by']}>" if r["claimed_by"] else ""
            lines.append(f"🎫 **#{r['id']}** <#{r['channel_id']}> — <@{r['user_id']}> "
                         f"{utils.truncate(r['subject'] or '', 50)}{claimed}")
        await pro.send_list(ctx, "🎫 Open tickets", lines, "No open tickets.")

    @ticket_group.command(name="config", description="Show ticket configuration")
    async def ticket_config(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        category = ctx.guild.get_channel(int(config.get("category_id") or 0))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎫 Ticket config",
            pro.config_lines([
                ("Category", category.name if category else "Not set (top level)"),
                ("Support role", pro.role_ref(ctx.guild, config.get("support_role"))),
                ("Open limit per user", str(config.get("limit", 1))),
                ("Panel message", utils.truncate(config.get("panel_message", ""), 120)),
            ])))

    @ticket_group.command(name="setcategory", description="Set the category new tickets go under")
    async def ticket_setcategory(self, ctx, category: discord.CategoryChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["category_id"] = category.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎫 Ticket category", f"New tickets go under **{category.name}**.")

    @ticket_group.command(name="setsupportrole", description="Set the support staff role")
    async def ticket_setsupportrole(self, ctx, role: discord.Role):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["support_role"] = role.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎫 Support role", f"{role.mention} can now handle tickets.")

    @ticket_group.command(name="setlimit", description="Set max open tickets per user")
    async def ticket_setlimit(self, ctx, limit: int):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["limit"] = max(1, min(limit, 10))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎫 Ticket limit",
                       f"Users can have **{config['limit']}** open ticket(s).")

    @ticket_group.command(name="setmessage", description="Set the ticket panel message")
    async def ticket_setmessage(self, ctx, *, message: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["panel_message"] = message[:1000]
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎫 Panel message", "Updated. Re-post the panel to apply.")


async def setup(bot):
    await bot.add_cog(TicketsCog(bot))
