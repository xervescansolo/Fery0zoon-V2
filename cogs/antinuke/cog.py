"""AntiNuke category: raid/nuke protection.

Watches audit-log-backed destructive actions (mass ban/kick, channel and
role deletion/creation, webhook creation, dangerous permission grants,
unauthorised bot adds). When an actor crosses a threshold inside the
window, the configured punishment runs: strip roles, kick, or ban.
Server owner, the bot itself, whitelisted users and extra owners are
always exempt.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

ACTIONS = ("ban", "kick", "channel_delete", "channel_create",
           "role_delete", "role_create", "webhook_create", "bot_add",
           "admin_grant")
DEFAULTS = {
    "enabled": False,
    "punishment": "strip",  # strip | kick | ban
    "window": 60,
    "thresholds": {action: 3 for action in ACTIONS},
    "extra_owners": [],
    "log_channel": 0,
    "panic": False,
}


class AntiNukeCog(commands.Cog):
    category = "AntiNuke"

    def __init__(self, bot):
        self.bot = bot
        self._events: dict[tuple[int, int, str], deque] = defaultdict(deque)

    def config(self, guild_id: int) -> dict:
        config = self.bot.db.get_config("antinuke_config", guild_id, DEFAULTS)
        merged = dict(DEFAULTS["thresholds"])
        merged.update(config.get("thresholds") or {})
        config["thresholds"] = merged
        return config

    def save(self, guild_id: int, config: dict) -> dict:
        return self.bot.db.set_config("antinuke_config", guild_id, config)

    def is_whitelisted(self, guild: discord.Guild, user_id: int,
                       config: dict | None = None) -> bool:
        if user_id in (guild.owner_id, self.bot.user.id if self.bot.user else 0):
            return True
        config = config or self.config(guild.id)
        if user_id in config.get("extra_owners", []):
            return True
        row = self.bot.db.one(
            "SELECT user_id FROM antinuke_whitelist WHERE guild_id=? AND user_id=?",
            (guild.id, user_id))
        return row is not None

    def record_event(self, guild_id: int, actor_id: int, action: str,
                     config: dict, now: float | None = None) -> bool:
        """Record one destructive action; True when threshold is crossed."""
        now = now if now is not None else time.time()
        key = (guild_id, actor_id, action)
        events = self._events[key]
        events.append(now)
        window = float(config.get("window", 60))
        while events and now - events[0] > window:
            events.popleft()
        threshold = int(config.get("thresholds", {}).get(action, 3))
        if len(events) >= threshold:
            events.clear()
            return True
        return False

    async def _actor(self, guild: discord.Guild, action: discord.AuditLogAction,
                     target_id: int | None = None) -> discord.Member | None:
        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                if target_id is not None and getattr(entry.target, "id", None) != target_id:
                    continue
                if entry.user is not None:
                    return guild.get_member(entry.user.id)
        except Exception:
            pass
        return None

    async def _handle(self, guild: discord.Guild, actor: discord.Member | None,
                      action: str, detail: str):
        if actor is None:
            return
        config = self.config(guild.id)
        if not config.get("enabled") and not config.get("panic"):
            return
        if self.is_whitelisted(guild, actor.id, config):
            return
        threshold = 1 if config.get("panic") else None
        crossed = self.record_event(guild.id, actor.id, action,
                                    {**config, "thresholds": {
                                        **config["thresholds"],
                                        action: threshold or config["thresholds"].get(action, 3)}})
        if not crossed:
            return
        await self._punish(guild, actor, config, action, detail)

    async def _punish(self, guild: discord.Guild, actor: discord.Member,
                      config: dict, action: str, detail: str):
        punishment = config.get("punishment", "strip")
        reason = f"AntiNuke: {action} threshold crossed ({detail})"
        done = "logged only"
        try:
            if punishment == "ban" and guild.me.guild_permissions.ban_members \
                    and actor.top_role < guild.me.top_role:
                await guild.ban(actor, reason=reason)
                done = "banned"
            elif punishment == "kick" and guild.me.guild_permissions.kick_members \
                    and actor.top_role < guild.me.top_role:
                await guild.kick(actor, reason=reason)
                done = "kicked"
            elif guild.me.guild_permissions.manage_roles:
                roles = [r for r in actor.roles
                         if r != guild.default_role and r < guild.me.top_role
                         and not r.managed]
                if roles:
                    await actor.remove_roles(*roles, reason=reason)
                done = f"stripped {len(roles)} role(s)"
        except Exception:
            done = "punishment failed (check my role position/permissions)"
        pro.record_case(self.bot, guild.id, actor.id, self.bot.user.id,
                        f"antinuke:{action}", reason)
        text = (f"🛡️ **AntiNuke triggered**\n{actor.mention} (`{actor.id}`) — "
                f"**{action}** ({detail})\n**Action taken:** {done}")
        log_id = int(config.get("log_channel") or 0)
        channel = guild.get_channel(log_id) if log_id else None
        if channel is not None:
            try:
                await channel.send(view=utils.embed_to_layout([utils.make_embed(
                    self.bot, actor.id, "🛡️ AntiNuke", text,
                    color=discord.Color.red())]))
                return
            except Exception:
                pass
        await pro.log_event(self.bot, guild, "🛡️ AntiNuke", text,
                            color=discord.Color.red(), kind="server")

    # ------------------------------------------------------------ listeners
    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.abc.User):
        actor = await self._actor(guild, discord.AuditLogAction.ban, user.id)
        await self._handle(guild, actor, "ban", f"banned {user}")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        actor = await self._actor(member.guild, discord.AuditLogAction.kick, member.id)
        if actor is not None:
            await self._handle(member.guild, actor, "kick", f"kicked {member}")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        actor = await self._actor(channel.guild,
                                  discord.AuditLogAction.channel_delete, channel.id)
        await self._handle(channel.guild, actor, "channel_delete",
                           f"deleted #{channel.name}")

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        actor = await self._actor(channel.guild,
                                  discord.AuditLogAction.channel_create, channel.id)
        await self._handle(channel.guild, actor, "channel_create",
                           f"created #{channel.name}")

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        actor = await self._actor(role.guild, discord.AuditLogAction.role_delete, role.id)
        await self._handle(role.guild, actor, "role_delete", f"deleted role {role.name}")

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        actor = await self._actor(role.guild, discord.AuditLogAction.role_create, role.id)
        await self._handle(role.guild, actor, "role_create", f"created role {role.name}")

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: discord.abc.GuildChannel):
        actor = await self._actor(channel.guild,
                                  discord.AuditLogAction.webhook_create)
        await self._handle(channel.guild, actor, "webhook_create",
                           f"webhook in #{channel.name}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if not member.bot:
            return
        actor = await self._actor(member.guild, discord.AuditLogAction.bot_add, member.id)
        await self._handle(member.guild, actor, "bot_add", f"added bot {member}")

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        gained = [r for r in after.roles if r not in before.roles
                  and r.permissions.administrator]
        if not gained:
            return
        actor = await self._actor(after.guild,
                                  discord.AuditLogAction.member_role_update, after.id)
        if actor is not None and actor.id != after.id:
            await self._handle(after.guild, actor, "admin_grant",
                               f"gave admin role to {after}")

    # ------------------------------------------------------------ commands
    @hybrid_group(name="antinuke", description="AntiNuke protection")
    async def antinuke_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "AntiNuke")

    async def _admin(self, ctx, owner_only: bool = False) -> bool:
        # Server owner, bot owner and extra owners manage AntiNuke.
        # Adding/removing extra owners stays server-owner-only, so an
        # extra owner can never lock the real owner out.
        if not await pro.require_guild(ctx):
            return False
        if ctx.author.id == ctx.guild.owner_id or utils.is_owner(ctx.bot, ctx.author.id):
            return True
        if not owner_only:
            config = self.config(ctx.guild.id)
            if ctx.author.id in config.get("extra_owners", []):
                return True
        await utils.error(
            ctx, "Only the **server owner**" +
            ("" if owner_only else " or an **extra owner**") +
            " can view or change AntiNuke settings.")
        return False

    @antinuke_group.command(name="config", description="Show AntiNuke configuration")
    async def antinuke_config(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        thresholds = "\n".join(f"• `{a}`: {config['thresholds'][a]}"
                               for a in ACTIONS)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🛡️ AntiNuke config",
            pro.config_lines([
                ("Enabled", pro.on_off(bool(config["enabled"]))),
                ("Panic mode", pro.on_off(bool(config["panic"]))),
                ("Punishment", f"`{config['punishment']}`"),
                ("Window", f"{config['window']}s"),
                ("Log channel", pro.channel_ref(ctx.guild, config.get("log_channel"))),
                ("Extra owners", str(len(config["extra_owners"]))),
            ]) + f"\n\n**Thresholds (per window):**\n{thresholds}"))

    @antinuke_group.command(name="enable", description="Enable AntiNuke protection")
    async def antinuke_enable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ AntiNuke on",
                       "Protection enabled. Make sure my role is near the top "
                       "and I have **View Audit Log** permission.")

    @antinuke_group.command(name="disable", description="Disable AntiNuke protection")
    async def antinuke_disable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["enabled"] = False
        config["panic"] = False
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ AntiNuke off", "Protection disabled.")

    @antinuke_group.command(name="panic", description="Panic mode: punish on the FIRST destructive action")
    async def antinuke_panic(self, ctx, state: bool):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["panic"] = state
        if state:
            config["enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ Panic mode",
                       f"Panic mode is {pro.on_off(state)}."
                       + (" Any single destructive action is punished instantly."
                          if state else ""))

    @antinuke_group.command(name="punishment", description="Set punishment: strip, kick or ban")
    async def antinuke_punishment(self, ctx, punishment: str):
        if not await self._admin(ctx):
            return
        punishment = punishment.lower()
        if punishment not in ("strip", "kick", "ban"):
            return await utils.error(ctx, "Pick `strip`, `kick` or `ban`.")
        config = self.config(ctx.guild.id)
        config["punishment"] = punishment
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ Punishment", f"Set to **{punishment}**.")

    @antinuke_group.command(name="threshold", description="Set a threshold, e.g. ban 3")
    async def antinuke_threshold(self, ctx, action: str, limit: int):
        if not await self._admin(ctx):
            return
        action = action.lower()
        if action not in ACTIONS:
            return await utils.error(
                ctx, "Actions: " + ", ".join(f"`{a}`" for a in ACTIONS))
        config = self.config(ctx.guild.id)
        config["thresholds"][action] = max(1, min(limit, 50))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ Threshold",
                       f"`{action}` triggers at **{config['thresholds'][action]}** "
                       f"actions per {config['window']}s.")

    @antinuke_group.command(name="window", description="Set the detection window in seconds")
    async def antinuke_window(self, ctx, seconds: int):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["window"] = max(10, min(seconds, 3600))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ Window", f"Detection window: **{config['window']}s**.")

    @antinuke_group.command(name="whitelistadd", description="Whitelist a trusted user")
    async def antinuke_whitelistadd(self, ctx, user: discord.User):
        if not await self._admin(ctx):
            return
        self.bot.db.execute(
            "INSERT OR IGNORE INTO antinuke_whitelist(guild_id,user_id,added_by,at) "
            "VALUES(?,?,?,?)", (ctx.guild.id, user.id, ctx.author.id, time.time()))
        await utils.ok(ctx, "🛡️ Whitelist", f"{user.mention} is now whitelisted.")

    @antinuke_group.command(name="whitelistremove", description="Remove a user from the whitelist")
    async def antinuke_whitelistremove(self, ctx, user: discord.User):
        if not await self._admin(ctx):
            return
        cur = self.bot.db.execute(
            "DELETE FROM antinuke_whitelist WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, user.id))
        await utils.ok(ctx, "🛡️ Whitelist",
                       f"{user.mention} removed." if cur.rowcount
                       else f"{user.mention} was not whitelisted.")

    @antinuke_group.command(name="whitelist", description="List whitelisted users")
    async def antinuke_whitelist(self, ctx):
        if not await self._admin(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM antinuke_whitelist WHERE guild_id=?", (ctx.guild.id,))
        lines = [f"🛡️ <@{r['user_id']}> — added by <@{r['added_by']}> "
                 f"<t:{int(r['at'])}:R>" for r in rows]
        await pro.send_list(ctx, "🛡️ AntiNuke whitelist", lines,
                            "Nobody is whitelisted yet.")

    @antinuke_group.command(name="extraowneradd", description="Add an extra owner (full exemption)")
    async def antinuke_extraowneradd(self, ctx, user: discord.User):
        if not await self._admin(ctx, owner_only=True):
            return
        config = self.config(ctx.guild.id)
        if user.id not in config["extra_owners"]:
            config["extra_owners"].append(user.id)
            self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👑 Extra owner", f"{user.mention} is now an extra owner.")

    @antinuke_group.command(name="extraownerremove", description="Remove an extra owner")
    async def antinuke_extraownerremove(self, ctx, user: discord.User):
        if not await self._admin(ctx, owner_only=True):
            return
        config = self.config(ctx.guild.id)
        if user.id in config["extra_owners"]:
            config["extra_owners"].remove(user.id)
            self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👑 Extra owner", f"{user.mention} removed from extra owners.")

    @antinuke_group.command(name="logchannel", description="Set the AntiNuke alert channel")
    async def antinuke_logchannel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["log_channel"] = channel.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🛡️ AntiNuke log", f"Alerts go to {channel.mention}.")

    @antinuke_group.command(name="check", description="Check if a user is exempt from AntiNuke")
    async def antinuke_check(self, ctx, user: discord.User):
        if not await self._admin(ctx):
            return
        exempt = self.is_whitelisted(ctx.guild, user.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🛡️ AntiNuke check",
            f"{user.mention} is **{'exempt ✅' if exempt else 'not exempt ❌'}**."))

    @antinuke_group.command(name="reset", description="Reset AntiNuke config to defaults")
    async def antinuke_reset(self, ctx):
        if not await self._admin(ctx, owner_only=True):
            return
        self.save(ctx.guild.id, {**DEFAULTS, "thresholds": dict(DEFAULTS["thresholds"])})
        await utils.ok(ctx, "🛡️ AntiNuke reset", "Configuration reset (disabled).")


async def setup(bot):
    await bot.add_cog(AntiNukeCog(bot))
