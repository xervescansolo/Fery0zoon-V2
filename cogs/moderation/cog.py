"""Moderation category: ban/kick/timeout/warn/purge/lock/roles/channels
with permission + role-hierarchy checks and a stored case history."""
from __future__ import annotations

import asyncio
import datetime
import time

import discord
from discord.ext import commands, tasks

from core import pro, utils
from core.factory import hybrid_group


class ModerationCog(commands.Cog):
    category = "Moderation"

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        if not self._tempban_loop.is_running():
            self._tempban_loop.start()

    async def cog_unload(self):
        self._tempban_loop.cancel()

    @tasks.loop(minutes=1)
    async def _tempban_loop(self):
        """Lift expired temp-bans recorded in mod_cases."""
        try:
            rows = self.bot.db.query(
                "SELECT * FROM mod_cases WHERE action='tempban' AND active=1 "
                "AND expires_at>0 AND expires_at<=?", (time.time(),))
            for row in rows:
                self.bot.db.execute(
                    "UPDATE mod_cases SET active=0 WHERE id=?", (row["id"],))
                guild = self.bot.get_guild(int(row["guild_id"]))
                if guild is None:
                    continue
                try:
                    await guild.unban(discord.Object(id=int(row["user_id"])),
                                      reason="Temp-ban expired")
                    await pro.log_event(
                        self.bot, guild, "🔨 Temp-ban expired",
                        f"<@{row['user_id']}> was unbanned automatically "
                        f"(case #{row['id']}).")
                except Exception:
                    pass
        except Exception:
            pass

    @_tempban_loop.before_loop
    async def _before_tempban(self):
        await self.bot.wait_until_ready()

    async def _dm(self, user: discord.abc.User, text: str) -> None:
        try:
            await user.send(text)
        except Exception:
            pass

    async def _done(self, ctx, title: str, desc: str, case_id: int = 0):
        if case_id:
            desc += f"\nCase **#{case_id}**"
        await utils.ok(ctx, title, desc)

    # ------------------------------------------------------------ commands
    @hybrid_group(name="mod", description="Moderation commands")
    async def mod_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Moderation")

    @hybrid_group(name="server", description="Server management (roles/channels/cases)")
    async def server_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Moderation")

    @mod_group.command(name="ban", description="Ban a member (optional message delete days)")
    async def mod_ban(self, ctx, user: discord.Member, delete_days: int = 0,
                      *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "ban_members"):
            return
        if not await pro.check_hierarchy(ctx, user, "ban"):
            return
        await self._dm(user, f"🔨 You were banned from **{ctx.guild.name}**: {reason}")
        try:
            await ctx.guild.ban(user, reason=f"{ctx.author}: {reason}"[:512],
                                delete_message_days=max(0, min(delete_days, 7)))
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Ban failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id,
                               "ban", reason)
        await pro.log_event(self.bot, ctx.guild, "🔨 Member banned",
                            f"{user.mention} (`{user.id}`) by {ctx.author.mention}\n"
                            f"**Reason:** {reason} • Case #{case}",
                            color=discord.Color.red())
        await self._done(ctx, "🔨 Banned", f"{user.mention} was banned.\n**Reason:** {reason}", case)

    @mod_group.command(name="hackban", description="Ban a user ID who is not in the server")
    async def mod_hackban(self, ctx, user_id: str, *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "ban_members"):
            return
        if not user_id.isdigit():
            return await utils.error(ctx, "Give a numeric Discord user ID.")
        try:
            await ctx.guild.ban(discord.Object(id=int(user_id)),
                                reason=f"{ctx.author}: {reason}"[:512])
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Ban failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, int(user_id),
                               ctx.author.id, "hackban", reason)
        await self._done(ctx, "🔨 Banned", f"User `{user_id}` was banned.\n**Reason:** {reason}", case)

    @mod_group.command(name="tempban", description="Ban a member for a duration (e.g. 7d)")
    async def mod_tempban(self, ctx, user: discord.Member, duration: str,
                          *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "ban_members"):
            return
        if not await pro.check_hierarchy(ctx, user, "ban"):
            return
        seconds = utils.parse_duration(duration)
        if seconds < 60:
            return await utils.error(ctx, "Duration must be at least 1 minute, e.g. `1d`, `12h`.")
        await self._dm(user, f"🔨 You were temp-banned from **{ctx.guild.name}** "
                             f"for {utils.human_duration(seconds)}: {reason}")
        try:
            await ctx.guild.ban(user, reason=f"{ctx.author}: {reason}"[:512])
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Ban failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id,
                               "tempban", reason, expires_at=time.time() + seconds)
        await self._done(ctx, "🔨 Temp-banned",
                         f"{user.mention} banned for {utils.human_duration(seconds)}.\n"
                         f"**Reason:** {reason}", case)

    @mod_group.command(name="softban", description="Ban + unban to clear a member's messages")
    async def mod_softban(self, ctx, user: discord.Member, *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "ban_members"):
            return
        if not await pro.check_hierarchy(ctx, user, "ban"):
            return
        try:
            await ctx.guild.ban(user, reason=f"{ctx.author}: {reason}"[:512],
                                delete_message_days=7)
            await ctx.guild.unban(user, reason="Soft-ban")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Soft-ban failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id,
                               "softban", reason)
        await self._done(ctx, "🔨 Soft-banned",
                         f"{user.mention} was soft-banned (messages cleared, can rejoin).", case)

    @mod_group.command(name="unban", description="Unban a user by ID")
    async def mod_unban(self, ctx, user_id: str, *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "ban_members"):
            return
        if not user_id.isdigit():
            return await utils.error(ctx, "Give a numeric Discord user ID.")
        try:
            await ctx.guild.unban(discord.Object(id=int(user_id)),
                                  reason=f"{ctx.author}: {reason}"[:512])
        except discord.NotFound:
            return await utils.error(ctx, "That user is not banned here.")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Unban failed: {exc}")
        self.bot.db.execute(
            "UPDATE mod_cases SET active=0 WHERE guild_id=? AND user_id=? AND active=1",
            (ctx.guild.id, int(user_id)))
        case = pro.record_case(self.bot, ctx.guild.id, int(user_id),
                               ctx.author.id, "unban", reason)
        await self._done(ctx, "✅ Unbanned", f"User `{user_id}` was unbanned.", case)

    @mod_group.command(name="kick", description="Kick a member from the server")
    async def mod_kick(self, ctx, user: discord.Member, *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "kick_members"):
            return
        if not await pro.check_hierarchy(ctx, user, "kick"):
            return
        await self._dm(user, f"👢 You were kicked from **{ctx.guild.name}**: {reason}")
        try:
            await ctx.guild.kick(user, reason=f"{ctx.author}: {reason}"[:512])
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Kick failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id,
                               "kick", reason)
        await pro.log_event(self.bot, ctx.guild, "👢 Member kicked",
                            f"{user.mention} (`{user.id}`) by {ctx.author.mention}\n"
                            f"**Reason:** {reason} • Case #{case}",
                            color=discord.Color.orange())
        await self._done(ctx, "👢 Kicked", f"{user.mention} was kicked.\n**Reason:** {reason}", case)

    @mod_group.command(name="timeout", description="Timeout a member (e.g. 10m, 1h, 7d)")
    async def mod_timeout(self, ctx, user: discord.Member, duration: str,
                          *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        if not await pro.check_hierarchy(ctx, user, "timeout"):
            return
        seconds = utils.parse_duration(duration)
        if seconds < 10 or seconds > 28 * 86400:
            return await utils.error(ctx, "Duration must be 10 seconds to 28 days, e.g. `10m`.")
        until = discord.utils.utcnow() + datetime.timedelta(seconds=seconds)
        try:
            await user.timeout(until, reason=f"{ctx.author}: {reason}"[:512])
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Timeout failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id,
                               "timeout", reason, expires_at=time.time() + seconds)
        await self._done(ctx, "⏰ Timed out",
                         f"{user.mention} timed out for {utils.human_duration(seconds)}.\n"
                         f"**Reason:** {reason}", case)

    @mod_group.command(name="untimeout", description="Remove a member's timeout")
    async def mod_untimeout(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        try:
            await user.timeout(None, reason=f"{ctx.author}: timeout removed")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id, "untimeout")
        await self._done(ctx, "✅ Timeout removed", f"{user.mention} can speak again.", case)

    @mod_group.command(name="warn", description="Warn a member (stored + DM'd)")
    async def mod_warn(self, ctx, user: discord.Member, *, reason: str = "No reason given"):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        if not await pro.check_hierarchy(ctx, user, "warn"):
            return
        cur = self.bot.db.execute(
            "INSERT INTO warnings(guild_id,user_id,moderator_id,reason,at) VALUES(?,?,?,?,?)",
            (ctx.guild.id, user.id, ctx.author.id, reason[:500], time.time()))
        case = pro.record_case(self.bot, ctx.guild.id, user.id, ctx.author.id,
                               "warn", reason)
        count = len(self.bot.db.query(
            "SELECT id FROM warnings WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, user.id)))
        await self._dm(user, f"⚠️ You were warned in **{ctx.guild.name}**: {reason} "
                             f"(warning #{count})")
        await pro.log_event(self.bot, ctx.guild, "⚠️ Member warned",
                            f"{user.mention} by {ctx.author.mention}\n"
                            f"**Reason:** {reason} • Warning #{count} • Case #{case}",
                            color=discord.Color.gold())
        await self._done(ctx, "⚠️ Warned",
                         f"{user.mention} warned (total {count}).\n**Reason:** {reason}", case)

    @mod_group.command(name="warnings", description="List a member's warnings")
    async def mod_warnings(self, ctx, user: discord.User):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        rows = self.bot.db.query(
            "SELECT * FROM warnings WHERE guild_id=? AND user_id=? ORDER BY at DESC",
            (ctx.guild.id, user.id))
        lines = [f"**#{r['id']}** {utils.truncate(r['reason'] or 'No reason', 120)} — "
                 f"by <@{r['moderator_id']}> <t:{int(r['at'])}:R>" for r in rows]
        await pro.send_list(ctx, f"⚠️ Warnings for {user}", lines,
                            f"{user.mention} has no warnings.")

    @mod_group.command(name="clearwarnings", description="Clear all warnings for a member")
    async def mod_clearwarnings(self, ctx, user: discord.User):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        cur = self.bot.db.execute(
            "DELETE FROM warnings WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, user.id))
        await utils.ok(ctx, "✅ Warnings cleared",
                       f"Removed {cur.rowcount} warning(s) for {user.mention}.")

    @mod_group.command(name="purge", description="Bulk-delete recent messages (1-200)")
    async def mod_purge(self, ctx, amount: int = 10):
        if not await pro.require_perm(ctx, "manage_messages"):
            return
        amount = max(1, min(amount, 200))
        try:
            deleted = await ctx.channel.purge(limit=amount)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Purge failed: {exc}")
        await utils.ok(ctx, "🧹 Purged", f"Deleted **{len(deleted)}** message(s).")

    @mod_group.command(name="purgeuser", description="Delete a member's recent messages here")
    async def mod_purgeuser(self, ctx, user: discord.User, amount: int = 50):
        if not await pro.require_perm(ctx, "manage_messages"):
            return
        amount = max(1, min(amount, 200))
        try:
            deleted = await ctx.channel.purge(
                limit=amount, check=lambda m: m.author.id == user.id)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Purge failed: {exc}")
        await utils.ok(ctx, "🧹 Purged",
                       f"Deleted **{len(deleted)}** message(s) from {user.mention}.")

    @mod_group.command(name="purgebots", description="Delete recent bot messages here")
    async def mod_purgebots(self, ctx, amount: int = 50):
        if not await pro.require_perm(ctx, "manage_messages"):
            return
        amount = max(1, min(amount, 200))
        try:
            deleted = await ctx.channel.purge(
                limit=amount, check=lambda m: m.author.bot)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Purge failed: {exc}")
        await utils.ok(ctx, "🧹 Purged", f"Deleted **{len(deleted)}** bot message(s).")

    @mod_group.command(name="slowmode", description="Set channel slowmode (e.g. 5s, 1m, 0 = off)")
    async def mod_slowmode(self, ctx, duration: str = "0"):
        if not await pro.require_perm(ctx, "manage_channels"):
            return
        seconds = utils.parse_duration(duration)
        if seconds > 21600:
            return await utils.error(ctx, "Slowmode max is 6 hours.")
        try:
            await ctx.channel.edit(slowmode_delay=seconds)
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🐌 Slowmode",
                       "Slowmode is now **off**." if seconds == 0 else
                       f"Slowmode set to **{utils.human_duration(seconds)}**.")

    @mod_group.command(name="lock", description="Lock a channel for @everyone")
    async def mod_lock(self, ctx, channel: discord.TextChannel | None = None):
        if not await pro.require_perm(ctx, "manage_channels"):
            return
        target = channel or ctx.channel
        try:
            await target.set_permissions(ctx.guild.default_role, send_messages=False,
                                         reason=f"Locked by {ctx.author}")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Lock failed: {exc}")
        await utils.ok(ctx, "🔒 Locked", f"{target.mention} is locked for @everyone.")

    @mod_group.command(name="unlock", description="Unlock a channel for @everyone")
    async def mod_unlock(self, ctx, channel: discord.TextChannel | None = None):
        if not await pro.require_perm(ctx, "manage_channels"):
            return
        target = channel or ctx.channel
        try:
            await target.set_permissions(ctx.guild.default_role, send_messages=None,
                                         reason=f"Unlocked by {ctx.author}")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Unlock failed: {exc}")
        await utils.ok(ctx, "🔓 Unlocked", f"{target.mention} is unlocked.")

    @mod_group.command(name="lockdown", description="Lock all text channels (emergency)")
    async def mod_lockdown(self, ctx):
        if not await pro.require_perm(ctx, "administrator"):
            return
        done = 0
        for channel in ctx.guild.text_channels:
            try:
                await channel.set_permissions(ctx.guild.default_role,
                                              send_messages=False,
                                              reason=f"Lockdown by {ctx.author}")
                done += 1
            except Exception:
                pass
        pro.record_case(self.bot, ctx.guild.id, ctx.author.id, ctx.author.id, "lockdown")
        await pro.log_event(self.bot, ctx.guild, "🔒 Server lockdown",
                            f"{ctx.author.mention} locked {done} channel(s).",
                            color=discord.Color.red())
        await utils.ok(ctx, "🔒 Lockdown", f"Locked **{done}** text channel(s). "
                                           "Use `/mod unlockdown` to undo.")

    @mod_group.command(name="unlockdown", description="Unlock all text channels")
    async def mod_unlockdown(self, ctx):
        if not await pro.require_perm(ctx, "administrator"):
            return
        done = 0
        for channel in ctx.guild.text_channels:
            try:
                await channel.set_permissions(ctx.guild.default_role,
                                              send_messages=None,
                                              reason=f"Unlockdown by {ctx.author}")
                done += 1
            except Exception:
                pass
        await utils.ok(ctx, "🔓 Unlockdown", f"Unlocked **{done}** text channel(s).")

    @mod_group.command(name="nick", description="Change a member's nickname")
    async def mod_nick(self, ctx, user: discord.Member, *, nickname: str = ""):
        if not await pro.require_perm(ctx, "manage_nicknames"):
            return
        if not await pro.check_hierarchy(ctx, user, "rename"):
            return
        try:
            await user.edit(nick=nickname[:32] or None,
                            reason=f"{ctx.author}: nickname change")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "📝 Nickname",
                       f"{user.mention}'s nickname is now "
                       f"**{nickname[:32] or '(reset)'}**.")

    @mod_group.command(name="roleadd", description="Add a role to a member")
    async def mod_roleadd(self, ctx, user: discord.Member, role: discord.Role):
        if not await pro.require_perm(ctx, "manage_roles"):
            return
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await utils.error(ctx, "That role is at or above your highest role.")
        if role >= ctx.guild.me.top_role:
            return await utils.error(ctx, "That role is at or above my highest role.")
        try:
            await user.add_roles(role, reason=f"{ctx.author}: role add")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "✅ Role added", f"{role.mention} added to {user.mention}.")

    @mod_group.command(name="roleremove", description="Remove a role from a member")
    async def mod_roleremove(self, ctx, user: discord.Member, role: discord.Role):
        if not await pro.require_perm(ctx, "manage_roles"):
            return
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await utils.error(ctx, "That role is at or above your highest role.")
        if role >= ctx.guild.me.top_role:
            return await utils.error(ctx, "That role is at or above my highest role.")
        try:
            await user.remove_roles(role, reason=f"{ctx.author}: role remove")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "✅ Role removed", f"{role.mention} removed from {user.mention}.")

    @mod_group.command(name="temprole", description="Give a role for a duration (e.g. 1d)")
    async def mod_temprole(self, ctx, user: discord.Member, role: discord.Role,
                           duration: str):
        if not await pro.require_perm(ctx, "manage_roles"):
            return
        seconds = utils.parse_duration(duration)
        if seconds < 10:
            return await utils.error(ctx, "Duration must be at least 10 seconds, e.g. `1d`.")
        if role >= ctx.guild.me.top_role:
            return await utils.error(ctx, "That role is at or above my highest role.")
        try:
            await user.add_roles(role, reason=f"{ctx.author}: temp role")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "⏰ Temp role",
                       f"{role.mention} given to {user.mention} for "
                       f"{utils.human_duration(seconds)}.")

        async def remove_later():
            await asyncio.sleep(min(seconds, 7 * 86400))
            try:
                member = ctx.guild.get_member(user.id)
                if member is not None:
                    await member.remove_roles(role, reason="Temp role expired")
            except Exception:
                pass

        asyncio.create_task(remove_later())

    @mod_group.command(name="note", description="Add a private mod note about a member")
    async def mod_note(self, ctx, user: discord.User, *, note: str):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        self.bot.db.execute(
            "INSERT INTO mod_notes(guild_id,user_id,moderator_id,note,at) VALUES(?,?,?,?,?)",
            (ctx.guild.id, user.id, ctx.author.id, note[:500], time.time()))
        await utils.ok(ctx, "🗒️ Note saved", f"Note saved for {user.mention}.")

    @mod_group.command(name="notes", description="List mod notes about a member")
    async def mod_notes(self, ctx, user: discord.User):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        rows = self.bot.db.query(
            "SELECT * FROM mod_notes WHERE guild_id=? AND user_id=? ORDER BY at DESC",
            (ctx.guild.id, user.id))
        lines = [f"**#{r['id']}** {utils.truncate(r['note'], 150)} — "
                 f"by <@{r['moderator_id']}> <t:{int(r['at'])}:R>" for r in rows]
        await pro.send_list(ctx, f"🗒️ Notes for {user}", lines,
                            f"No notes for {user.mention}.")

    @server_group.command(name="history", description="A member's moderation case history")
    async def mod_history(self, ctx, user: discord.User):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        rows = self.bot.db.query(
            "SELECT * FROM mod_cases WHERE guild_id=? AND user_id=? ORDER BY at DESC LIMIT 50",
            (ctx.guild.id, user.id))
        lines = [f"**#{r['id']}** `{r['action']}` — "
                 f"{utils.truncate(r['reason'] or 'No reason', 100)} "
                 f"by <@{r['moderator_id']}> <t:{int(r['at'])}:R>" for r in rows]
        await pro.send_list(ctx, f"📋 History for {user}", lines,
                            f"{user.mention} has a clean history.")

    @server_group.command(name="case", description="View one moderation case by ID")
    async def mod_case(self, ctx, case_id: int):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        row = self.bot.db.one(
            "SELECT * FROM mod_cases WHERE id=? AND guild_id=?", (case_id, ctx.guild.id))
        if not row:
            return await utils.error(ctx, f"No case `#{case_id}` in this server.")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"📋 Case #{row['id']}",
            pro.config_lines([
                ("Action", f"`{row['action']}`"),
                ("User", f"<@{row['user_id']}> (`{row['user_id']}`)"),
                ("Moderator", f"<@{row['moderator_id']}>"),
                ("Reason", row["reason"] or "No reason"),
                ("When", f"<t:{int(row['at'])}:F>"),
                ("Active", pro.on_off(bool(row["active"]))),
            ])))

    @server_group.command(name="reason", description="Change the reason on a case")
    async def mod_reason(self, ctx, case_id: int, *, reason: str):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        cur = self.bot.db.execute(
            "UPDATE mod_cases SET reason=? WHERE id=? AND guild_id=?",
            (reason[:500], case_id, ctx.guild.id))
        if not cur.rowcount:
            return await utils.error(ctx, f"No case `#{case_id}` in this server.")
        await utils.ok(ctx, "📝 Reason updated", f"Case #{case_id} reason updated.")

    @server_group.command(name="check", description="Quick moderation summary for a member")
    async def mod_check(self, ctx, user: discord.Member):
        if not await pro.require_perm(ctx, "moderate_members"):
            return
        warns = len(self.bot.db.query(
            "SELECT id FROM warnings WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, user.id)))
        cases = len(self.bot.db.query(
            "SELECT id FROM mod_cases WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, user.id)))
        timed = user.timed_out_until
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🛡️ Mod check — {user}",
            pro.config_lines([
                ("Warnings", str(warns)), ("Cases", str(cases)),
                ("Timed out", f"until <t:{int(timed.timestamp())}:R>" if timed else "No"),
                ("Top role", user.top_role.mention),
                ("Joined", f"<t:{int(user.joined_at.timestamp())}:R>"
                 if user.joined_at else "Unknown"),
                ("Account created", f"<t:{int(user.created_at.timestamp())}:R>"),
            ])))

    @server_group.command(name="dehoist", description="Rename members whose name starts with symbols")
    async def mod_dehoist(self, ctx):
        if not await pro.require_perm(ctx, "manage_nicknames"):
            return
        changed = 0
        for member in ctx.guild.members:
            name = member.display_name
            if name and not name[0].isalnum() and member.top_role < ctx.guild.me.top_role:
                cleaned = name.lstrip("!@#$%^&*()-_=+[]{}|;:'\",.<>/?`~ ").strip()
                if cleaned and cleaned != name:
                    try:
                        await member.edit(nick=cleaned[:32], reason="Dehoist")
                        changed += 1
                    except Exception:
                        pass
        await utils.ok(ctx, "🧹 Dehoist", f"Renamed **{changed}** hoisted member(s).")

    @server_group.command(name="rolecreate", description="Create a role (name + optional hex color)")
    async def mod_rolecreate(self, ctx, name: str, color: str = ""):
        if not await pro.require_perm(ctx, "manage_roles"):
            return
        colour = discord.Color.default()
        raw = color.strip().lstrip("#")
        if len(raw) == 6:
            try:
                colour = discord.Color(int(raw, 16))
            except ValueError:
                return await utils.error(ctx, "Color must be a hex code like `5865F2`.")
        try:
            role = await ctx.guild.create_role(
                name=name[:100], color=colour, reason=f"{ctx.author}: role create")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "✅ Role created", f"{role.mention} created.")

    @server_group.command(name="roledelete", description="Delete a role")
    async def mod_roledelete(self, ctx, role: discord.Role):
        if not await pro.require_perm(ctx, "manage_roles"):
            return
        if role >= ctx.guild.me.top_role:
            return await utils.error(ctx, "That role is at or above my highest role.")
        name = role.name
        try:
            await role.delete(reason=f"{ctx.author}: role delete")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🗑️ Role deleted", f"Role **{name}** deleted.")

    @server_group.command(name="rolecolor", description="Change a role's color (hex)")
    async def mod_rolecolor(self, ctx, role: discord.Role, color: str):
        if not await pro.require_perm(ctx, "manage_roles"):
            return
        raw = color.strip().lstrip("#")
        if len(raw) != 6:
            return await utils.error(ctx, "Color must be a hex code like `5865F2`.")
        try:
            await role.edit(color=discord.Color(int(raw, 16)),
                            reason=f"{ctx.author}: role color")
        except (ValueError, discord.HTTPException) as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🎨 Role color", f"{role.mention} color updated.")

    @server_group.command(name="channelcreate", description="Create a text channel")
    async def mod_channelcreate(self, ctx, name: str):
        if not await pro.require_perm(ctx, "manage_channels"):
            return
        try:
            channel = await ctx.guild.create_text_channel(
                name[:100], reason=f"{ctx.author}: channel create")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "✅ Channel created", f"{channel.mention} created.")

    @server_group.command(name="channeldelete", description="Delete a text channel")
    async def mod_channeldelete(self, ctx, channel: discord.TextChannel):
        if not await pro.require_perm(ctx, "manage_channels"):
            return
        name = channel.name
        try:
            await channel.delete(reason=f"{ctx.author}: channel delete")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "🗑️ Channel deleted", f"**#{name}** deleted.")

    @server_group.command(name="channeltopic", description="Set a channel's topic")
    async def mod_channeltopic(self, ctx, channel: discord.TextChannel, *, topic: str = ""):
        if not await pro.require_perm(ctx, "manage_channels"):
            return
        try:
            await channel.edit(topic=topic[:1024] or None,
                               reason=f"{ctx.author}: topic change")
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Failed: {exc}")
        await utils.ok(ctx, "📝 Topic set", f"{channel.mention} topic updated.")


async def setup(bot):
    await bot.add_cog(ModerationCog(bot))
