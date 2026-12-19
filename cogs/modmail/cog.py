"""ModMail: users DM the bot, staff reply from a private thread channel."""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {"enabled": True, "category": 0, "log_channel": 0, "guild_id": 0,
            "greeting": "Thanks for contacting staff. A moderator will reply here soon."}


class ModMailCog(commands.Cog):
    category = "ModMail"

    def __init__(self, bot):
        self.bot = bot

    def config(self, guild_id):
        return self.bot.db.get_config("modmail_config", guild_id, DEFAULTS)

    def save(self, guild_id, cfg):
        return self.bot.db.set_config("modmail_config", guild_id, cfg)

    def main_guild(self):
        for guild in self.bot.guilds:
            cfg = self.config(guild.id)
            if cfg.get("enabled", True) and int(cfg.get("category") or 0):
                return guild, cfg
        return None, None

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or message.guild is not None:
            return
        if message.content.startswith(("&", "+", "/")):
            return
        guild, cfg = self.main_guild()
        if guild is None:
            return
        thread = self.bot.db.one(
            "SELECT * FROM modmail_threads WHERE guild_id=? AND user_id=?"
            " AND status='open'", (guild.id, message.author.id))
        channel = guild.get_channel(int(thread["channel_id"])) if thread else None
        if channel is None:
            category = guild.get_channel(int(cfg["category"]))
            if category is None:
                return
            channel = await guild.create_text_channel(
                f"modmail-{message.author.name}"[:90], category=category,
                topic=f"ModMail thread for {message.author} ({message.author.id})")
            cur = self.bot.db.execute(
                "INSERT INTO modmail_threads(guild_id,user_id,channel_id,created_at)"
                " VALUES(?,?,?,?)", (guild.id, message.author.id, channel.id, time.time()))
            embed = utils.make_embed(self.bot, message.author.id,
                                     f"✉️ ModMail #{cur.lastrowid}",
                                     f"From {message.author.mention} (`{message.author.id}`)\n"
                                     "Reply with `/modmail reply`, close with `/modmail close`.")
            await channel.send(view=utils.embed_to_layout([embed]))
            try:
                await message.author.send(cfg.get("greeting") or DEFAULTS["greeting"])
            except Exception:
                pass
        files = []
        for att in message.attachments[:3]:
            try:
                files.append(await att.to_file())
            except Exception:
                pass
        await channel.send(f"**{message.author.display_name}:** {message.content[:1800]}",
                           files=files or None)

    @hybrid_group(name="modmail", description="ModMail staff tools")
    async def modmail_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "ModMail")

    async def _admin(self, ctx):
        return await pro.require_perm(ctx, "manage_guild")

    def _thread_here(self, ctx):
        return self.bot.db.one(
            "SELECT * FROM modmail_threads WHERE channel_id=? AND status='open'",
            (ctx.channel.id,))

    @modmail_group.command(name="setup", description="Set modmail category (admin)")
    async def setup_cmd(self, ctx, category: discord.CategoryChannel):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["category"] = category.id
        cfg["guild_id"] = ctx.guild.id; self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "✉️ ModMail",
                       f"Threads will open in **{category.name}**. Users DM the bot to start.")

    @modmail_group.command(name="enable", description="Enable modmail (admin)")
    async def enable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "✉️ ModMail", "Enabled.")

    @modmail_group.command(name="disable", description="Disable modmail (admin)")
    async def disable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = False
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "✉️ ModMail", "Disabled.")

    @modmail_group.command(name="greeting", description="Set DM greeting (admin)")
    async def greeting(self, ctx, *, text: str):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["greeting"] = text[:500]
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "✉️ Greeting updated", text[:500])

    @modmail_group.command(name="logchannel", description="Set log channel (admin)")
    async def logchannel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["log_channel"] = channel.id
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "✉️ ModMail logs", f"Logs go to {channel.mention}.")

    @modmail_group.command(name="reply", description="Reply to the user in this thread")
    async def reply(self, ctx, *, text: str):
        if not await pro.require_guild(ctx):
            return
        thread = self._thread_here(ctx)
        if not thread:
            return await utils.error(ctx, "Use this inside a modmail thread channel.")
        user = self.bot.get_user(int(thread["user_id"]))
        if user is None:
            try:
                user = await self.bot.fetch_user(int(thread["user_id"]))
            except Exception:
                return await utils.error(ctx, "Could not reach that user.")
        try:
            await user.send(f"**Staff reply:** {text[:1800]}")
        except Exception:
            return await utils.error(ctx, "That user has DMs closed.")
        await utils.ok(ctx, "✉️ Sent", text[:500])

    @modmail_group.command(name="close", description="Close this modmail thread")
    async def close(self, ctx, *, reason: str = ""):
        if not await pro.require_guild(ctx):
            return
        thread = self._thread_here(ctx)
        if not thread:
            return await utils.error(ctx, "Use this inside a modmail thread channel.")
        self.bot.db.execute("UPDATE modmail_threads SET status='closed' WHERE id=?",
                            (thread["id"],))
        cfg = self.config(ctx.guild.id)
        log = ctx.guild.get_channel(int(cfg.get("log_channel") or 0))
        if log:
            try:
                await log.send(f"✉️ ModMail #{thread['id']} closed by {ctx.author.mention}"
                               + (f" — {reason}" if reason else ""))
            except Exception:
                pass
        user = self.bot.get_user(int(thread["user_id"]))
        if user:
            try:
                await user.send("Your modmail thread was closed. "
                                "DM again any time to open a new one.")
            except Exception:
                pass
        await utils.ok(ctx, "✉️ Closed", "Thread closed; channel deletes in 5 seconds.")
        try:
            await ctx.channel.delete(reason="ModMail closed")
        except Exception:
            pass

    @modmail_group.command(name="open", description="List open threads (admin)")
    async def open_cmd(self, ctx):
        if not await self._admin(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM modmail_threads WHERE guild_id=? AND status='open'"
            " ORDER BY id DESC LIMIT 15", (ctx.guild.id,))
        lines = [f"**#{r['id']}** <@{r['user_id']}> in <#{r['channel_id']}>" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "✉️ Open modmail", "\n".join(lines) or "None open."))

    @modmail_group.command(name="stats", description="ModMail stats")
    async def stats(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT status, COUNT(*) AS c FROM modmail_threads WHERE guild_id=?"
            " GROUP BY status", (ctx.guild.id,))
        lines = [f"**{r['status']}**: {r['c']}" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "✉️ ModMail stats",
            "\n".join(lines) or "No threads yet."))

    @modmail_group.command(name="config", description="Show modmail config")
    async def config_cmd(self, ctx):
        if not await pro.require_guild(ctx):
            return
        cfg = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "✉️ ModMail config", pro.config_lines([
                ("Enabled", pro.on_off(bool(cfg["enabled"]))),
                ("Category", f"<#{cfg['category']}>" if cfg.get("category") else "not set"),
                ("Logs", pro.channel_ref(ctx.guild, cfg.get("log_channel"))),
            ])))


async def setup(bot):
    await bot.add_cog(ModMailCog(bot))
