"""Invite tracking: who invited whom, leaderboards, fake/left counts."""
from __future__ import annotations

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {"enabled": True, "log_channel": 0, "welcome_message":
            "{user} joined using {inviter}'s invite ({count} invites)."}


class InvitesCog(commands.Cog):
    category = "Invites"

    def __init__(self, bot):
        self.bot = bot
        self.cache: dict[int, dict[str, int]] = {}

    def config(self, guild_id):
        return self.bot.db.get_config("invites_config", guild_id, DEFAULTS)

    def save(self, guild_id, cfg):
        return self.bot.db.set_config("invites_config", guild_id, cfg)

    async def snapshot(self, guild):
        try:
            invites = await guild.invites()
            self.cache[guild.id] = {i.code: i.uses or 0 for i in invites}
            return invites
        except Exception:
            return []

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            await self.snapshot(guild)

    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        if invite.guild:
            self.cache.setdefault(invite.guild.id, {})[invite.code] = invite.uses or 0

    @commands.Cog.listener()
    async def on_invite_delete(self, invite):
        if invite.guild:
            self.cache.get(invite.guild.id, {}).pop(invite.code, None)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        guild = member.guild
        cfg = self.config(guild.id)
        if not cfg.get("enabled", True):
            return
        before = self.cache.get(guild.id, {})
        invites = await self.snapshot(guild)
        inviter = None
        for invite in invites:
            if (invite.uses or 0) > before.get(invite.code, 0):
                inviter = invite.inviter
                break
        if inviter is None:
            return
        fake = 1 if (discord.utils.utcnow() - member.created_at).days < 7 else 0
        self.bot.db.execute(
            "INSERT INTO invite_counts(guild_id,user_id,regular,fake) VALUES(?,?,1,?)"
            " ON CONFLICT(guild_id,user_id) DO UPDATE SET regular=regular+1,"
            " fake=fake+excluded.fake", (guild.id, inviter.id, fake))
        self.bot.db.execute(
            "INSERT INTO invite_counts(guild_id,user_id) VALUES(?,?)"
            " ON CONFLICT(guild_id,user_id) DO NOTHING", (guild.id, member.id))
        log = guild.get_channel(int(cfg.get("log_channel") or 0))
        if log:
            row = self.counts(guild.id, inviter.id)
            text = (cfg.get("welcome_message") or DEFAULTS["welcome_message"])
            text = (text.replace("{user}", member.mention)
                    .replace("{inviter}", inviter.mention)
                    .replace("{count}", str(row["regular"])))
            try:
                await log.send(text[:1900],
                               allowed_mentions=discord.AllowedMentions(
                                   users=[member, inviter]))
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        self.bot.db.execute(
            "UPDATE invite_counts SET left_count=left_count+1"
            " WHERE guild_id=? AND user_id IN (SELECT user_id FROM invite_counts"
            " WHERE guild_id=?)", (member.guild.id, member.guild.id))

    def counts(self, guild_id, user_id):
        row = self.bot.db.one(
            "SELECT * FROM invite_counts WHERE guild_id=? AND user_id=?",
            (guild_id, user_id))
        return row or {"regular": 0, "left_count": 0, "fake": 0}

    @hybrid_group(name="invites", description="Invite tracking")
    async def invites_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Invites")

    async def _admin(self, ctx):
        return await pro.require_perm(ctx, "manage_guild")

    @invites_group.command(name="count", description="Invite count for a member")
    async def count(self, ctx, user: discord.User | None = None):
        if not await pro.require_guild(ctx):
            return
        target = user or ctx.author
        row = self.counts(ctx.guild.id, target.id)
        total = int(row["regular"]) - int(row["left_count"]) - int(row["fake"])
        await utils.ok(ctx, "🔗 Invites",
                       f"{target.mention}: **{total}** total "
                       f"({row['regular']} joined, {row['left_count']} left, "
                       f"{row['fake']} fake)")

    @invites_group.command(name="leaderboard", description="Top inviters")
    async def leaderboard(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM invite_counts WHERE guild_id=?"
            " ORDER BY (regular-left_count-fake) DESC LIMIT 10", (ctx.guild.id,))
        lines = [f"**#{i}** <@{r['user_id']}> — "
                 f"{int(r['regular']) - int(r['left_count']) - int(r['fake'])} invites"
                 for i, r in enumerate(rows, 1)]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔗 Invite leaderboard",
            "\n".join(lines) or "No invites tracked yet."))

    @invites_group.command(name="add", description="Add invites to a member (admin)")
    async def add(self, ctx, user: discord.User, amount: int):
        if not await self._admin(ctx):
            return
        self.bot.db.execute(
            "INSERT INTO invite_counts(guild_id,user_id,regular) VALUES(?,?,?)"
            " ON CONFLICT(guild_id,user_id) DO UPDATE SET regular=regular+excluded.regular",
            (ctx.guild.id, user.id, amount))
        await utils.ok(ctx, "🔗 Invites", f"Added **{amount}** invites to {user.mention}.")

    @invites_group.command(name="remove", description="Remove invites (admin)")
    async def remove(self, ctx, user: discord.User, amount: int):
        if not await self._admin(ctx):
            return
        self.bot.db.execute(
            "INSERT INTO invite_counts(guild_id,user_id,regular) VALUES(?,?,?)"
            " ON CONFLICT(guild_id,user_id) DO UPDATE SET"
            " regular=MAX(0, regular-excluded.regular)",
            (ctx.guild.id, user.id, abs(amount)))
        await utils.ok(ctx, "🔗 Invites", f"Removed **{abs(amount)}** invites.")

    @invites_group.command(name="reset", description="Reset invite counts (admin)")
    async def reset(self, ctx, user: discord.User | None = None):
        if not await self._admin(ctx):
            return
        if user:
            self.bot.db.execute(
                "DELETE FROM invite_counts WHERE guild_id=? AND user_id=?",
                (ctx.guild.id, user.id))
            await utils.ok(ctx, "🔗 Invites", f"Reset {user.mention}'s invites.")
        else:
            self.bot.db.execute("DELETE FROM invite_counts WHERE guild_id=?",
                                (ctx.guild.id,))
            await utils.ok(ctx, "🔗 Invites", "All invite counts reset.")

    @invites_group.command(name="logchannel", description="Invite log channel (admin)")
    async def logchannel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["log_channel"] = channel.id
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "🔗 Invite logs", f"Logs go to {channel.mention}.")

    @invites_group.command(name="message", description="Join message template (admin)")
    async def message(self, ctx, *, text: str):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["welcome_message"] = text[:500]
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "🔗 Join message", text[:500])

    @invites_group.command(name="setup", description="Setup invite tracking, optional log channel (admin)")
    async def setup_cmd(self, ctx, log_channel: discord.TextChannel | None = None):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        if log_channel is not None:
            cfg["log_channel"] = log_channel.id
        self.save(ctx.guild.id, cfg)
        await self.snapshot(ctx.guild)
        where = (f"Join logs go to {log_channel.mention}." if log_channel
                 else "No log channel yet — `/invites logchannel` to add one.")
        await utils.ok(ctx, "🔗 Invites setup done",
                       f"Invite tracking is **on**. {where}\n"
                       "Check: `/invites config`, `/invites leaderboard`.")

    @invites_group.command(name="config", description="Show invite tracking setup (admin)")
    async def config_cmd(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔗 Invites config",
            pro.config_lines([
                ("Enabled", pro.on_off(bool(cfg.get("enabled", True)))),
                ("Log channel", pro.channel_ref(ctx.guild, cfg.get("log_channel"))),
                ("Join message", (cfg.get("welcome_message") or "Default")[:120]),
            ])))

    @invites_group.command(name="enable", description="Enable invite tracking (admin)")
    async def enable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        self.save(ctx.guild.id, cfg)
        await self.snapshot(ctx.guild)
        await utils.ok(ctx, "🔗 Invites", "Tracking enabled.")

    @invites_group.command(name="disable", description="Disable invite tracking (admin)")
    async def disable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = False
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "🔗 Invites", "Tracking disabled.")

    @invites_group.command(name="links", description="Server invite links")
    async def links(self, ctx):
        if not await pro.require_guild(ctx):
            return
        invites = await self.snapshot(ctx.guild)
        lines = [f"`{i.code}` — {i.uses or 0} uses by "
                 f"{i.inviter.mention if i.inviter else 'unknown'}"
                 for i in invites[:15]]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔗 Invite links",
            "\n".join(lines) or "No active invites (or missing Manage Server)."))


async def setup(bot):
    await bot.add_cog(InvitesCog(bot))
