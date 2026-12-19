"""Owner panel: bot stats, premium, blacklist, announce broadcast."""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group


class OwnerPanelCog(commands.Cog):
    category = "OwnerPanel"

    def __init__(self, bot):
        self.bot = bot

    async def _owner(self, ctx):
        if utils.is_owner(self.bot, ctx.author.id):
            return True
        await utils.error(ctx, "Owner panel is owner-only.")
        return False

    @hybrid_group(name="ownerpanel", description="Owner control panel")
    async def panel(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "OwnerPanel")

    @panel.command(name="stats", description="Bot statistics")
    async def stats(self, ctx):
        if not await self._owner(ctx):
            return
        uptime = int(time.time() - self.bot.started_at)
        users = sum(g.member_count or 0 for g in self.bot.guilds)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👑 Owner panel — stats",
            f"Servers: **{len(self.bot.guilds)}**\nMembers reached: **{users:,}**\n"
            f"Commands: **{utils.total_commands(self.bot)}**\n"
            f"Latency: **{round(self.bot.latency * 1000)}ms**\n"
            f"Uptime: **{uptime // 3600}h {(uptime % 3600) // 60}m**\n"
            f"Version: **{settings.version}** by nyxora_xd"))

    @panel.command(name="servers", description="List servers the bot is in")
    async def servers(self, ctx):
        if not await self._owner(ctx):
            return
        lines = [f"**{g.name}** — {g.member_count or 0} members (`{g.id}`)"
                 for g in sorted(self.bot.guilds, key=lambda g: -(g.member_count or 0))[:20]]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👑 Servers", "\n".join(lines) or "None."))

    @panel.command(name="premium", description="Grant premium to a user")
    async def premium(self, ctx, user: discord.User, days: int = 30):
        if not await self._owner(ctx):
            return
        self.bot.db.grant_premium(user.id, days=max(1, days), detail="ownerpanel")
        await utils.ok(ctx, "👑 Premium", f"{user.mention} got **{days} days** premium.")

    @panel.command(name="premiumlifetime", description="Grant lifetime premium")
    async def premiumlifetime(self, ctx, user: discord.User):
        if not await self._owner(ctx):
            return
        self.bot.db.grant_premium(user.id, lifetime=True, detail="ownerpanel")
        await utils.ok(ctx, "👑 Premium", f"{user.mention} got **lifetime** premium.")

    @panel.command(name="premiumrevoke", description="Revoke premium")
    async def premiumrevoke(self, ctx, user: discord.User):
        if not await self._owner(ctx):
            return
        self.bot.db.revoke_premium(user.id)
        await utils.ok(ctx, "👑 Premium", f"Premium revoked for {user.mention}.")

    @panel.command(name="premiumlist", description="List premium users")
    async def premiumlist(self, ctx):
        if not await self._owner(ctx):
            return
        rows = self.bot.db.query(
            "SELECT user_id FROM users WHERE premium_lifetime=1"
            " OR premium_until>? LIMIT 25", (time.time(),))
        lines = [f"<@{r['user_id']}>" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👑 Premium users",
            "\n".join(lines) or "No premium users."))

    @panel.command(name="blacklist", description="Blacklist a user from the bot")
    async def blacklist(self, ctx, user: discord.User, *, reason: str = ""):
        if not await self._owner(ctx):
            return
        self.bot.db.execute(
            "INSERT INTO blacklist(user_id,reason,added_by,added_at) VALUES(?,?,?,?)"
            " ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason",
            (user.id, reason[:300], ctx.author.id, time.time()))
        await utils.ok(ctx, "👑 Blacklisted", f"{user.mention} is blacklisted.")

    @panel.command(name="unblacklist", description="Remove a blacklist")
    async def unblacklist(self, ctx, user: discord.User):
        if not await self._owner(ctx):
            return
        self.bot.db.execute("DELETE FROM blacklist WHERE user_id=?", (user.id,))
        await utils.ok(ctx, "👑 Unblacklisted", f"{user.mention} can use the bot again.")

    @panel.command(name="broadcast", description="Post to the announce channel")
    async def broadcast(self, ctx, *, text: str):
        if not await self._owner(ctx):
            return
        channel = self.bot.get_channel(settings.announce_channel_id)
        if channel is None:
            return await utils.error(
                ctx, "Set ANNOUNCE_CHANNEL_ID in .env first. "
                     "Broadcasts only go to that channel — never mass DMs.")
        embed = utils.make_embed(self.bot, ctx.author.id, "📣 Announcement",
                                 text[:3500])
        await channel.send(view=utils.embed_to_layout([embed]))
        await utils.ok(ctx, "👑 Broadcast", f"Posted in {channel.mention}.")

    @panel.command(name="userinfo", description="Bot data for a user")
    async def userinfo(self, ctx, user: discord.User):
        if not await self._owner(ctx):
            return
        premium = self.bot.db.is_premium(user.id)
        blacklisted = self.bot.db.is_blacklisted(user.id)
        eco = self.bot.db.eco(user.id)
        await utils.ok(ctx, "👑 User info",
                       f"{user.mention} (`{user.id}`)\nPremium: **{premium}**\n"
                       f"Blacklisted: **{blacklisted}**\n"
                       f"Coins: **{int(eco.get('coins', 0)):,}**")

    @panel.command(name="reloadinfo", description="How to reload/update the bot")
    async def reloadinfo(self, ctx):
        if not await self._owner(ctx):
            return
        await utils.ok(ctx, "👑 Reload",
                       "Pull the latest code, keep `.env`, `emojis.json`, root "
                       "`emoji.py` and `data/`, then restart `python main.py`. "
                       "Missing emojis sync automatically on startup.")

    @panel.command(name="leave", description="Leave a server by ID")
    async def leave(self, ctx, guild_id: str):
        if not await self._owner(ctx):
            return
        guild = self.bot.get_guild(int(guild_id)) if guild_id.isdigit() else None
        if guild is None:
            return await utils.error(ctx, "Bot is not in a server with that ID.")
        name = guild.name
        await guild.leave()
        await utils.ok(ctx, "👑 Left server", f"Left **{name}**.")

    @panel.command(name="sync", description="Re-sync slash commands")
    async def sync(self, ctx):
        if not await self._owner(ctx):
            return
        synced = await self.bot.tree.sync()
        await utils.ok(ctx, "👑 Synced", f"Synced **{len(synced)}** top-level commands.")

    @panel.command(name="emojistatus", description="Emoji sync status")
    async def emojistatus(self, ctx):
        if not await self._owner(ctx):
            return
        mapping = utils.load_emojis()
        await utils.ok(ctx, "👑 Emojis",
                       f"**{len(mapping)}** emojis mapped. Missing ones upload "
                       "automatically on startup (owner app emojis).")


async def setup(bot):
    await bot.add_cog(OwnerPanelCog(bot))
