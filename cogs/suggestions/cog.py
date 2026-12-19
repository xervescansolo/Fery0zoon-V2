"""Suggestions with vote buttons, review and threads."""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {"enabled": True, "channel": 0, "log_channel": 0, "threads": True}


class VoteView(discord.ui.View):
    def __init__(self, cog, suggestion_id):
        super().__init__(timeout=None)
        self.cog, self.suggestion_id = cog, suggestion_id

    async def _vote(self, interaction, column):
        row = self.cog.bot.db.one("SELECT * FROM suggestions WHERE id=?",
                                  (self.suggestion_id,))
        if not row or row["status"] != "pending":
            return await interaction.response.send_message(
                "Voting is closed for this suggestion.", ephemeral=True)
        self.cog.bot.db.execute(
            f"UPDATE suggestions SET {column}={column}+1 WHERE id=?",
            (self.suggestion_id,))
        row = self.cog.bot.db.one("SELECT * FROM suggestions WHERE id=?",
                                  (self.suggestion_id,))
        embed = self.cog.suggestion_embed(row)
        await interaction.response.edit_message(
            view=utils.embed_to_layout([embed], view=self))

    @discord.ui.button(label="Upvote", style=discord.ButtonStyle.success,
                       custom_id="fery_suggest_up")
    async def up(self, interaction, button):
        await self._vote(interaction, "upvotes")

    @discord.ui.button(label="Downvote", style=discord.ButtonStyle.danger,
                       custom_id="fery_suggest_down")
    async def down(self, interaction, button):
        await self._vote(interaction, "downvotes")


class SuggestionsCog(commands.Cog):
    category = "Suggestions"

    def __init__(self, bot):
        self.bot = bot

    def config(self, guild_id):
        return self.bot.db.get_config("suggestions_config", guild_id, DEFAULTS)

    def save(self, guild_id, cfg):
        return self.bot.db.set_config("suggestions_config", guild_id, cfg)

    def suggestion_embed(self, row):
        return utils.make_embed(
            self.bot, int(row["user_id"]),
            f"💡 Suggestion #{row['id']} ({row['status']})",
            f"{row['text']}\n\n👍 **{row['upvotes']}**  •  👎 **{row['downvotes']}**\n"
            f"By <@{row['user_id']}>")

    @hybrid_group(name="suggest", description="Server suggestions")
    async def suggest_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Suggestions")

    async def _admin(self, ctx):
        return await pro.require_perm(ctx, "manage_guild")

    @suggest_group.command(name="new", description="Post a suggestion")
    async def new(self, ctx, *, text: str):
        if not await pro.require_guild(ctx):
            return
        cfg = self.config(ctx.guild.id)
        if not cfg.get("enabled", True):
            return await utils.error(ctx, "Suggestions are disabled here.")
        cur = self.bot.db.execute(
            "INSERT INTO suggestions(guild_id,user_id,text,created_at) VALUES(?,?,?,?)",
            (ctx.guild.id, ctx.author.id, text[:1000], time.time()))
        sid = cur.lastrowid
        row = self.bot.db.one("SELECT * FROM suggestions WHERE id=?", (sid,))
        channel = ctx.guild.get_channel(int(cfg.get("channel") or 0)) or ctx.channel
        msg = await channel.send(view=utils.embed_to_layout(
            [self.suggestion_embed(row)], view=VoteView(self, sid)))
        self.bot.db.execute("UPDATE suggestions SET message_id=? WHERE id=?",
                            (msg.id, sid))
        if cfg.get("threads", True):
            try:
                await msg.create_thread(name=f"Suggestion #{sid} discussion")
            except Exception:
                pass
        await utils.ok(ctx, "💡 Suggestion posted",
                       f"**#{sid}** is live in {channel.mention}.")

    @suggest_group.command(name="setup", description="Set suggestions channel (admin)")
    async def setup_cmd(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["channel"] = channel.id
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "💡 Suggestions", f"Suggestions go to {channel.mention}.")

    @suggest_group.command(name="enable", description="Enable suggestions (admin)")
    async def enable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "💡 Suggestions", "Enabled.")

    @suggest_group.command(name="disable", description="Disable suggestions (admin)")
    async def disable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = False
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "💡 Suggestions", "Disabled.")

    @suggest_group.command(name="threads", description="Toggle discussion threads (admin)")
    async def threads(self, ctx, enabled: bool):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["threads"] = bool(enabled)
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "💡 Threads", f"Discussion threads: **{enabled}**.")

    async def _set_status(self, ctx, sid, status):
        row = self.bot.db.one("SELECT * FROM suggestions WHERE id=? AND guild_id=?",
                              (sid, ctx.guild.id))
        if not row:
            return await utils.error(ctx, "No suggestion with that ID here.")
        self.bot.db.execute("UPDATE suggestions SET status=? WHERE id=?", (status, sid))
        member = ctx.guild.get_member(int(row["user_id"]))
        if member:
            try:
                await member.send(f"Your suggestion #{sid} in **{ctx.guild.name}** "
                                  f"was **{status}**.")
            except Exception:
                pass
        await utils.ok(ctx, "💡 Suggestion", f"**#{sid}** marked **{status}**.")

    @suggest_group.command(name="approve", description="Approve a suggestion (admin)")
    async def approve(self, ctx, suggestion_id: int):
        if await self._admin(ctx):
            await self._set_status(ctx, suggestion_id, "approved")

    @suggest_group.command(name="deny", description="Deny a suggestion (admin)")
    async def deny(self, ctx, suggestion_id: int):
        if await self._admin(ctx):
            await self._set_status(ctx, suggestion_id, "denied")

    @suggest_group.command(name="consider", description="Mark as under consideration (admin)")
    async def consider(self, ctx, suggestion_id: int):
        if await self._admin(ctx):
            await self._set_status(ctx, suggestion_id, "considered")

    @suggest_group.command(name="implemented", description="Mark as implemented (admin)")
    async def implemented(self, ctx, suggestion_id: int):
        if await self._admin(ctx):
            await self._set_status(ctx, suggestion_id, "implemented")

    @suggest_group.command(name="list", description="Recent suggestions")
    async def list_cmd(self, ctx, status: str = "pending"):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM suggestions WHERE guild_id=? AND status=?"
            " ORDER BY id DESC LIMIT 10", (ctx.guild.id, status.lower()))
        lines = [f"**#{r['id']}** {r['text'][:80]} (👍{r['upvotes']} 👎{r['downvotes']})"
                 for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"💡 {status.title()} suggestions",
            "\n".join(lines) or "None."))

    @suggest_group.command(name="top", description="Most upvoted suggestions")
    async def top(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM suggestions WHERE guild_id=? ORDER BY upvotes DESC LIMIT 10",
            (ctx.guild.id,))
        lines = [f"**#{r['id']}** {r['text'][:80]} (👍{r['upvotes']})" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "💡 Top suggestions", "\n".join(lines) or "None yet."))

    @suggest_group.command(name="mine", description="Your suggestions")
    async def mine(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM suggestions WHERE guild_id=? AND user_id=?"
            " ORDER BY id DESC LIMIT 10", (ctx.guild.id, ctx.author.id))
        lines = [f"**#{r['id']}** [{r['status']}] {r['text'][:80]}" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "💡 Your suggestions",
            "\n".join(lines) or "You have not suggested anything yet."))

    @suggest_group.command(name="view", description="View a suggestion")
    async def view(self, ctx, suggestion_id: int):
        if not await pro.require_guild(ctx):
            return
        row = self.bot.db.one("SELECT * FROM suggestions WHERE id=? AND guild_id=?",
                              (suggestion_id, ctx.guild.id))
        if not row:
            return await utils.error(ctx, "No suggestion with that ID here.")
        await utils.reply(ctx, embed=self.suggestion_embed(row))

    @suggest_group.command(name="stats", description="Suggestion stats")
    async def stats(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT status, COUNT(*) AS c FROM suggestions WHERE guild_id=?"
            " GROUP BY status", (ctx.guild.id,))
        lines = [f"**{r['status']}**: {r['c']}" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "💡 Suggestion stats",
            "\n".join(lines) or "No suggestions yet."))


async def setup(bot):
    await bot.add_cog(SuggestionsCog(bot))
