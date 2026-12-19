"""AFK category: set an away status, auto-reply when pinged, auto-clear
when you speak again. Uses the existing ``afk`` table."""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

# Seconds after setting AFK before speaking auto-clears it (so the command
# message itself and an immediate follow-up do not cancel it instantly).
GRACE_SECONDS = 10


class AFKCog(commands.Cog):
    category = "AFK"

    def __init__(self, bot):
        self.bot = bot

    # ------------------------------------------------------------- helpers
    def _row(self, user_id: int) -> dict | None:
        return self.bot.db.one("SELECT * FROM afk WHERE user_id=?", (user_id,))

    def set_afk(self, user_id: int, reason: str) -> None:
        self.bot.db.execute(
            "INSERT INTO afk(user_id,reason,since) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason, "
            "since=excluded.since",
            (user_id, reason[:300], time.time()))

    def clear_afk(self, user_id: int) -> bool:
        cur = self.bot.db.execute("DELETE FROM afk WHERE user_id=?", (user_id,))
        return bool(cur.rowcount)

    # ------------------------------------------------------------ listener
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        # Speaking again clears your own AFK (after a short grace period).
        own = self._row(message.author.id)
        if own and time.time() - float(own.get("since") or 0) > GRACE_SECONDS:
            self.clear_afk(message.author.id)
            try:
                await message.channel.send(
                    f"👋 Welcome back {message.author.mention}! Your AFK is removed.",
                    delete_after=8)
            except Exception:
                pass
        # Reply when an AFK member is mentioned (not @everyone/@here).
        mentioned = [m for m in message.mentions if m.id != message.author.id]
        for member in mentioned[:3]:
            row = self._row(member.id)
            if not row:
                continue
            since = int(float(row.get("since") or time.time()))
            reason = (row.get("reason") or "AFK").strip() or "AFK"
            try:
                # Reply to the person who pinged them -- never ping the
                # AFK user again (that defeats being AFK).
                await message.reply(
                    f"🌙 **{member.display_name}** is currently AFK: "
                    f"**{utils.truncate(reason, 200)}** (since <t:{since}:R>)",
                    delete_after=15, mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                pass

    # ------------------------------------------------------------ commands
    @hybrid_group(name="afk", description="AFK status commands")
    async def afk_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "AFK")

    @afk_group.command(name="set", description="Set your AFK status with a reason")
    async def afk_set(self, ctx, *, reason: str = "AFK"):
        self.set_afk(ctx.author.id, reason)
        await utils.ok(ctx, "🌙 AFK set",
                       f"You are now AFK: **{utils.truncate(reason, 200)}**\n"
                       "I will tell people who ping you, and remove it when "
                       "you speak again.")

    @afk_group.command(name="remove", description="Remove your AFK status")
    async def afk_remove(self, ctx):
        if self.clear_afk(ctx.author.id):
            await utils.ok(ctx, "👋 AFK removed", "Welcome back!")
        else:
            await utils.error(ctx, "You are not AFK right now. Use `/afk set` first.")

    @afk_group.command(name="reason", description="Change your AFK reason")
    async def afk_reason(self, ctx, *, reason: str):
        if not self._row(ctx.author.id):
            return await utils.error(ctx, "You are not AFK. Use `/afk set` first.")
        self.set_afk(ctx.author.id, reason)
        await utils.ok(ctx, "🌙 AFK reason updated",
                       f"New reason: **{utils.truncate(reason, 200)}**")

    @afk_group.command(name="check", description="Check if a member is AFK")
    async def afk_check(self, ctx, user: discord.User):
        row = self._row(user.id)
        if not row:
            return await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🌙 AFK check",
                f"{user.mention} is not AFK."))
        since = int(float(row.get("since") or time.time()))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🌙 AFK check",
            f"{user.mention} is AFK: **{utils.truncate(row.get('reason') or 'AFK', 200)}**\n"
            f"Since <t:{since}:R> (<t:{since}:F>)"))

    @afk_group.command(name="list", description="List AFK members in this server")
    async def afk_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query("SELECT * FROM afk ORDER BY since ASC")
        lines = []
        for row in rows:
            member = ctx.guild.get_member(int(row["user_id"]))
            if member is None:
                continue
            since = int(float(row.get("since") or time.time()))
            lines.append(f"🌙 {member.mention} — "
                         f"{utils.truncate(row.get('reason') or 'AFK', 80)} "
                         f"(since <t:{since}:R>)")
        await pro.send_list(ctx, "🌙 AFK members", lines,
                            "Nobody in this server is AFK right now.")

    @afk_group.command(name="clear", description="Clear a member's AFK (moderators)")
    async def afk_clear(self, ctx, user: discord.User):
        if not await pro.require_perm(ctx, "manage_messages"):
            return
        if self.clear_afk(user.id):
            await utils.ok(ctx, "🌙 AFK cleared", f"Cleared AFK for {user.mention}.")
        else:
            await utils.error(ctx, f"{user.mention} is not AFK.")


async def setup(bot):
    await bot.add_cog(AFKCog(bot))
