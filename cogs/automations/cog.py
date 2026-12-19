"""Automations category: welcome/farewell, auto-role, auto-react,
autopost, sticky messages, button reaction-roles, reminders and todos."""
from __future__ import annotations

import io
import time

import discord
from discord.ext import commands, tasks

from core import image_utils, pro, utils
from core.factory import hybrid_group

WELCOME_DEFAULTS = {
    "welcome_enabled": False, "welcome_channel": 0, "welcome_card": True,
    "welcome_message": "Welcome {user} to **{server}**! You are member #{count}.",
    "farewell_enabled": False, "farewell_channel": 0,
    "farewell_message": "**{user}** left **{server}**. We are now {count} members.",
    "autorole": 0, "autorole_bot": 0,
}


def _no_mass_mentions(text: str) -> str:
    return (text.replace("@everyone", "@\u200beveryone")
                .replace("@here", "@\u200bhere")
                .replace("<@&", "<@\u200b&"))


def render_template(template: str, member: discord.Member) -> str:
    guild = member.guild
    return (template
            .replace("{user}", member.mention)
            .replace("{username}", member.display_name)
            .replace("{server}", guild.name)
            .replace("{count}", str(guild.member_count or 0)))[:1900]


class ReactionRoleView(discord.ui.View):
    """Persistent button-role panel; bindings live in reaction_roles."""

    def __init__(self, cog, guild_id: int, rows: list[dict]):
        super().__init__(timeout=None)
        self.cog = cog
        for row in rows[:25]:
            emoji = None
            raw = (row.get("emoji") or "").strip()
            if raw:
                try:
                    emoji = discord.PartialEmoji.from_str(raw)
                except Exception:
                    emoji = raw[:2] or None
            button = discord.ui.Button(
                label=row["label"][:80], emoji=emoji,
                style=discord.ButtonStyle.secondary,
                custom_id=f"fery_rr:{row['id']}")
            button.callback = self._make_callback(int(row["id"]))
            self.add_item(button)

    def _make_callback(self, binding_id: int):
        async def callback(interaction: discord.Interaction):
            await self.cog.toggle_reaction_role(interaction, binding_id)
        return callback


class AutomationsCog(commands.Cog):
    category = "Automations"

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        # Re-register persistent reaction-role panels.
        try:
            rows = self.bot.db.query(
                "SELECT * FROM reaction_roles WHERE message_id!=0")
            by_message: dict[int, list[dict]] = {}
            for row in rows:
                by_message.setdefault(int(row["message_id"]), []).append(row)
            for message_id, bindings in by_message.items():
                self.bot.add_view(
                    ReactionRoleView(self, int(bindings[0]["guild_id"]), bindings),
                    message_id=message_id)
        except Exception:
            pass
        if not self._scheduler.is_running():
            self._scheduler.start()

    async def cog_unload(self):
        self._scheduler.cancel()

    def config(self, guild_id: int) -> dict:
        return self.bot.db.get_config("welcome_config", guild_id, WELCOME_DEFAULTS)

    def save(self, guild_id: int, config: dict) -> dict:
        return self.bot.db.set_config("welcome_config", guild_id, config)

    # ------------------------------------------------------------ scheduler
    @tasks.loop(seconds=30)
    async def _scheduler(self):
        now = time.time()
        try:
            for row in self.bot.db.query(
                    "SELECT * FROM reminders WHERE done=0 AND remind_at<=?", (now,)):
                self.bot.db.execute("UPDATE reminders SET done=1 WHERE id=?",
                                    (row["id"],))
                text = f"⏰ Reminder: **{utils.truncate(row['text'], 300)}**"
                sent = False
                if row.get("channel_id"):
                    channel = self.bot.get_channel(int(row["channel_id"]))
                    if channel is not None:
                        try:
                            await channel.send(f"<@{row['user_id']}> {text}")
                            sent = True
                        except Exception:
                            pass
                if not sent:
                    try:
                        user = await self.bot.fetch_user(int(row["user_id"]))
                        await user.send(text)
                    except Exception:
                        pass
            for row in self.bot.db.query(
                    "SELECT * FROM autoposts WHERE enabled=1 AND next_at<=?", (now,)):
                self.bot.db.execute(
                    "UPDATE autoposts SET next_at=? WHERE id=?",
                    (now + int(row["interval_seconds"]), row["id"]))
                channel = self.bot.get_channel(int(row["channel_id"]))
                if channel is not None:
                    try:
                        await channel.send(utils.truncate(row["message"], 1900))
                    except Exception:
                        pass
        except Exception:
            pass

    @_scheduler.before_loop
    async def _before_scheduler(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------ listeners
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        config = self.config(member.guild.id)
        role_id = int(config.get("autorole_bot" if member.bot else "autorole") or 0)
        if role_id:
            role = member.guild.get_role(role_id)
            if role is not None:
                try:
                    await member.add_roles(role, reason="Auto-role")
                except Exception:
                    pass
        if config.get("welcome_enabled") and not member.bot:
            channel = member.guild.get_channel(int(config.get("welcome_channel") or 0))
            if channel is not None:
                text = render_template(
                    config.get("welcome_message") or WELCOME_DEFAULTS["welcome_message"],
                    member)
                try:
                    # Only the new member may be pinged ({user}); a template
                    # containing @everyone/@here/a role must never mass-ping
                    # on every join.
                    mentions = discord.AllowedMentions(
                        everyone=False, roles=False, users=[member])
                    if config.get("welcome_card", True):
                        card_file = await self._welcome_card_file(member)
                        await channel.send(text, file=card_file,
                                           allowed_mentions=mentions)
                    else:
                        await channel.send(text, allowed_mentions=mentions)
                except Exception:
                    try:
                        await channel.send(
                            text, allowed_mentions=discord.AllowedMentions(
                                everyone=False, roles=False, users=[member]))
                    except Exception:
                        pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        config = self.config(member.guild.id)
        if config.get("farewell_enabled") and not member.bot:
            channel = member.guild.get_channel(int(config.get("farewell_channel") or 0))
            if channel is not None:
                try:
                    await channel.send(
                        render_template(
                            config.get("farewell_message")
                            or WELCOME_DEFAULTS["farewell_message"], member),
                        allowed_mentions=discord.AllowedMentions.none())
                except Exception:
                    pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        # Auto-react bindings.
        try:
            rows = self.bot.db.query(
                "SELECT * FROM autoreacts WHERE guild_id=? AND "
                "(channel_id=0 OR channel_id=?)",
                (message.guild.id, message.channel.id))
            for row in rows[:5]:
                keyword = (row.get("keyword") or "").lower()
                if keyword and keyword not in message.content.lower():
                    continue
                try:
                    await message.add_reaction(row["emoji"])
                except Exception:
                    pass
        except Exception:
            pass
        # Sticky message: repost at the bottom, delete the previous copy.
        try:
            sticky = self.bot.db.one(
                "SELECT * FROM sticky_messages WHERE guild_id=? AND channel_id=?",
                (message.guild.id, message.channel.id))
            if sticky and int(sticky.get("last_message_id") or 0) != message.id:
                old_id = int(sticky.get("last_message_id") or 0)
                sent = await message.channel.send(
                    f"📌 {utils.truncate(sticky['message'], 1800)}")
                self.bot.db.execute(
                    "UPDATE sticky_messages SET last_message_id=? "
                    "WHERE guild_id=? AND channel_id=?",
                    (sent.id, message.guild.id, message.channel.id))
                if old_id:
                    try:
                        old = await message.channel.fetch_message(old_id)
                        await old.delete()
                    except Exception:
                        pass
        except Exception:
            pass

    async def toggle_reaction_role(self, interaction: discord.Interaction,
                                   binding_id: int):
        row = self.bot.db.one("SELECT * FROM reaction_roles WHERE id=?",
                              (binding_id,))
        if row is None or interaction.guild is None \
                or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This role button is no longer active.", ephemeral=True)
            return
        role = interaction.guild.get_role(int(row["role_id"]))
        if role is None:
            await interaction.response.send_message(
                "That role no longer exists.", ephemeral=True)
            return
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role, reason="Reaction role")
                text = f"Removed {role.mention}."
            else:
                await interaction.user.add_roles(role, reason="Reaction role")
                text = f"Gave you {role.mention}."
        except discord.HTTPException as exc:
            text = f"Could not change roles: {exc}"
        await interaction.response.send_message(text, ephemeral=True)

    # ------------------------------------------------------------ commands
    @hybrid_group(name="welcome", description="Welcome message setup")
    async def welcome_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    async def _admin(self, ctx) -> bool:
        return await pro.require_perm(ctx, "manage_guild")

    @welcome_group.command(name="setup", description="Set welcome channel and enable")
    async def welcome_setup(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["welcome_channel"] = channel.id
        config["welcome_enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Welcome", f"Welcomes go to {channel.mention}.")

    @welcome_group.command(name="message", description="Set welcome message ({user} {server} {count})")
    async def welcome_message(self, ctx, *, message: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["welcome_message"] = message[:1000]
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Welcome message", "Updated.")

    @welcome_group.command(name="enable", description="Enable welcome messages")
    async def welcome_enable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["welcome_enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Welcome", "Enabled.")

    @welcome_group.command(name="disable", description="Disable welcome messages")
    async def welcome_disable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["welcome_enabled"] = False
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Welcome", "Disabled.")

    async def _welcome_card_file(self, member) -> discord.File:
        raw = None
        try:
            raw = await member.display_avatar.with_size(512).read()
        except Exception:
            pass
        img = image_utils.welcome_card(raw, member.display_name, member.guild.name,
                                       member.guild.member_count or 0)
        buf = io.BytesIO(); img.save(buf, "PNG"); buf.seek(0)
        return discord.File(buf, filename="welcome-card.png")

    @welcome_group.command(name="card", description="Turn the boarding-pass welcome card on or off")
    async def welcome_card(self, ctx, enabled: bool):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["welcome_card"] = bool(enabled)
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎫 Welcome card",
                       "Boarding-pass card ON — new members get it automatically."
                       if enabled else "Welcome card OFF — text message only.")

    @welcome_group.command(name="test", description="Preview the welcome message and card")
    async def welcome_test(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        # Preview must never ping: neutralise mass/role mentions in the
        # template (the real join send uses AllowedMentions instead).
        text = _no_mass_mentions(render_template(
            config.get("welcome_message")
            or WELCOME_DEFAULTS["welcome_message"], ctx.author))
        if config.get("welcome_card", True):
            card_file = await self._welcome_card_file(ctx.author)
            await utils.reply(ctx, text, file=card_file)
        else:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "👋 Welcome preview", text))

    @welcome_group.command(name="config", description="Show welcome/farewell/autorole config")
    async def welcome_config(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👋 Automation config",
            pro.config_lines([
                ("Welcome", f"{pro.on_off(bool(config['welcome_enabled']))} "
                            f"{pro.channel_ref(ctx.guild, config.get('welcome_channel'))}"),
                ("Farewell", f"{pro.on_off(bool(config['farewell_enabled']))} "
                             f"{pro.channel_ref(ctx.guild, config.get('farewell_channel'))}"),
                ("Auto-role", pro.role_ref(ctx.guild, config.get("autorole"))),
                ("Auto-role (bots)", pro.role_ref(ctx.guild, config.get("autorole_bot"))),
            ])))

    @hybrid_group(name="farewell", description="Farewell message setup")
    async def farewell_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @farewell_group.command(name="setup", description="Set farewell channel and enable")
    async def farewell_setup(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["farewell_channel"] = channel.id
        config["farewell_enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Farewell", f"Farewells go to {channel.mention}.")

    @farewell_group.command(name="message", description="Set farewell message ({user} {server} {count})")
    async def farewell_message(self, ctx, *, message: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["farewell_message"] = message[:1000]
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Farewell message", "Updated.")

    @farewell_group.command(name="enable", description="Enable farewell messages")
    async def farewell_enable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["farewell_enabled"] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Farewell", "Enabled.")

    @farewell_group.command(name="disable", description="Disable farewell messages")
    async def farewell_disable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["farewell_enabled"] = False
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "👋 Farewell", "Disabled.")

    @farewell_group.command(name="test", description="Preview the farewell message")
    async def farewell_test(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👋 Farewell preview",
            render_template(config.get("farewell_message")
                            or WELCOME_DEFAULTS["farewell_message"], ctx.author)))

    @hybrid_group(name="autorole", description="Auto-role on join")
    async def autorole_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @autorole_group.command(name="set", description="Set the role new members get")
    async def autorole_set(self, ctx, role: discord.Role):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["autorole"] = role.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎭 Auto-role", f"New members get {role.mention}.")

    @autorole_group.command(name="setbot", description="Set the role new bots get")
    async def autorole_setbot(self, ctx, role: discord.Role):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["autorole_bot"] = role.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎭 Auto-role", f"New bots get {role.mention}.")

    @autorole_group.command(name="remove", description="Turn off auto-role")
    async def autorole_remove(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["autorole"] = 0
        config["autorole_bot"] = 0
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🎭 Auto-role", "Turned off.")

    @autorole_group.command(name="show", description="Show auto-role settings")
    async def autorole_show(self, ctx):
        if not await pro.require_guild(ctx):
            return
        config = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🎭 Auto-role",
            pro.config_lines([
                ("Members", pro.role_ref(ctx.guild, config.get("autorole"))),
                ("Bots", pro.role_ref(ctx.guild, config.get("autorole_bot"))),
            ])))

    @hybrid_group(name="autoreact", description="Auto-reactions")
    async def autoreact_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @autoreact_group.command(name="add", description="Auto-react in a channel (optional keyword)")
    async def autoreact_add(self, ctx, channel: discord.TextChannel, emoji: str,
                            keyword: str = ""):
        if not await self._admin(ctx):
            return
        self.bot.db.execute(
            "INSERT INTO autoreacts(guild_id,channel_id,keyword,emoji,created_by) "
            "VALUES(?,?,?,?,?)",
            (ctx.guild.id, channel.id, keyword[:100], emoji[:64], ctx.author.id))
        await utils.ok(ctx, "✨ Auto-react",
                       f"I will react {emoji} in {channel.mention}"
                       + (f" when a message contains `{keyword}`." if keyword else "."))

    @autoreact_group.command(name="list", description="List auto-react bindings")
    async def autoreact_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM autoreacts WHERE guild_id=? ORDER BY id", (ctx.guild.id,))
        lines = [f"**#{r['id']}** {r['emoji']} in <#{r['channel_id']}>"
                 + (f" on `{r['keyword']}`" if r["keyword"] else " on every message")
                 for r in rows]
        await pro.send_list(ctx, "✨ Auto-react", lines, "No auto-react bindings yet.")

    @autoreact_group.command(name="remove", description="Remove an auto-react binding by ID")
    async def autoreact_remove(self, ctx, binding_id: int):
        if not await self._admin(ctx):
            return
        cur = self.bot.db.execute(
            "DELETE FROM autoreacts WHERE id=? AND guild_id=?",
            (binding_id, ctx.guild.id))
        await utils.ok(ctx, "✨ Auto-react",
                       "Removed." if cur.rowcount else "No binding with that ID.")

    @autoreact_group.command(name="clear", description="Remove all auto-react bindings")
    async def autoreact_clear(self, ctx):
        if not await self._admin(ctx):
            return
        cur = self.bot.db.execute("DELETE FROM autoreacts WHERE guild_id=?",
                                  (ctx.guild.id,))
        await utils.ok(ctx, "✨ Auto-react", f"Removed {cur.rowcount} binding(s).")

    @hybrid_group(name="autopost", description="Scheduled recurring messages")
    async def autopost_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @autopost_group.command(name="create", description="Post a message every interval (e.g. 1h)")
    async def autopost_create(self, ctx, channel: discord.TextChannel,
                              interval: str, *, message: str):
        if not await self._admin(ctx):
            return
        seconds = utils.parse_duration(interval)
        if seconds < 300:
            return await utils.error(ctx, "Interval must be at least 5 minutes, e.g. `1h`.")
        cur = self.bot.db.execute(
            "INSERT INTO autoposts(guild_id,channel_id,message,interval_seconds,"
            "next_at,created_by) VALUES(?,?,?,?,?,?)",
            (ctx.guild.id, channel.id, message[:1900], seconds,
             time.time() + seconds, ctx.author.id))
        await utils.ok(ctx, "🔁 Autopost",
                       f"Autopost **#{cur.lastrowid}** will post in {channel.mention} "
                       f"every {utils.human_duration(seconds)}.")

    @autopost_group.command(name="list", description="List autoposts")
    async def autopost_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM autoposts WHERE guild_id=? ORDER BY id", (ctx.guild.id,))
        lines = [f"**#{r['id']}** <#{r['channel_id']}> every "
                 f"{utils.human_duration(r['interval_seconds'])} "
                 f"({pro.on_off(bool(r['enabled']))}) — "
                 f"{utils.truncate(r['message'], 60)}" for r in rows]
        await pro.send_list(ctx, "🔁 Autoposts", lines, "No autoposts yet.")

    @autopost_group.command(name="delete", description="Delete an autopost by ID")
    async def autopost_delete(self, ctx, autopost_id: int):
        if not await self._admin(ctx):
            return
        cur = self.bot.db.execute(
            "DELETE FROM autoposts WHERE id=? AND guild_id=?",
            (autopost_id, ctx.guild.id))
        await utils.ok(ctx, "🔁 Autopost",
                       "Deleted." if cur.rowcount else "No autopost with that ID.")

    @autopost_group.command(name="toggle", description="Enable/disable an autopost")
    async def autopost_toggle(self, ctx, autopost_id: int, state: bool):
        if not await self._admin(ctx):
            return
        cur = self.bot.db.execute(
            "UPDATE autoposts SET enabled=? WHERE id=? AND guild_id=?",
            (1 if state else 0, autopost_id, ctx.guild.id))
        await utils.ok(ctx, "🔁 Autopost",
                       f"Autopost is {pro.on_off(state)}." if cur.rowcount
                       else "No autopost with that ID.")

    @hybrid_group(name="sticky", description="Sticky messages")
    async def sticky_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @sticky_group.command(name="set", description="Set a sticky message in this channel")
    async def sticky_set(self, ctx, *, message: str):
        if not await pro.require_perm(ctx, "manage_messages"):
            return
        sent = await ctx.channel.send(f"📌 {utils.truncate(message, 1800)}")
        self.bot.db.execute(
            "INSERT INTO sticky_messages(guild_id,channel_id,message,last_message_id) "
            "VALUES(?,?,?,?) ON CONFLICT(guild_id,channel_id) DO UPDATE SET "
            "message=excluded.message, last_message_id=excluded.last_message_id",
            (ctx.guild.id, ctx.channel.id, message[:1800], sent.id))
        await utils.ok(ctx, "📌 Sticky set", "It will stay at the bottom of this channel.")

    @sticky_group.command(name="remove", description="Remove this channel's sticky message")
    async def sticky_remove(self, ctx):
        if not await pro.require_perm(ctx, "manage_messages"):
            return
        cur = self.bot.db.execute(
            "DELETE FROM sticky_messages WHERE guild_id=? AND channel_id=?",
            (ctx.guild.id, ctx.channel.id))
        await utils.ok(ctx, "📌 Sticky",
                       "Removed." if cur.rowcount else "No sticky message here.")

    @sticky_group.command(name="list", description="List sticky messages in this server")
    async def sticky_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM sticky_messages WHERE guild_id=?", (ctx.guild.id,))
        lines = [f"📌 <#{r['channel_id']}> — {utils.truncate(r['message'], 80)}"
                 for r in rows]
        await pro.send_list(ctx, "📌 Sticky messages", lines, "No sticky messages.")

    @hybrid_group(name="reactionrole", description="Button reaction roles")
    async def reactionrole_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @reactionrole_group.command(name="create", description="Post a button-role panel")
    async def rr_create(self, ctx, channel: discord.TextChannel, *,
                        title: str = "Pick your roles"):
        if not await self._admin(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM reaction_roles WHERE guild_id=? AND channel_id=? "
            "AND message_id=0 ORDER BY id", (ctx.guild.id, channel.id))
        if not rows:
            return await utils.error(
                ctx, "Add bindings first with `/reactionrole add`, then create the panel.")
        embed = utils.make_embed(self.bot, ctx.author.id, f"🎭 {title}",
                                 "Click a button to toggle the role.")
        try:
            message = await channel.send(view=utils.embed_to_layout(
                [embed], view=ReactionRoleView(self, ctx.guild.id, rows)))
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Could not post panel: {exc}")
        for row in rows:
            self.bot.db.execute(
                "UPDATE reaction_roles SET message_id=? WHERE id=?",
                (message.id, row["id"]))
        await utils.ok(ctx, "🎭 Reaction roles",
                       f"Panel posted in {channel.mention} with {len(rows)} role(s).")

    @reactionrole_group.command(name="add", description="Add a role button binding for a channel")
    async def rr_add(self, ctx, channel: discord.TextChannel, role: discord.Role,
                     label: str, emoji: str = ""):
        if not await self._admin(ctx):
            return
        if role >= ctx.guild.me.top_role:
            return await utils.error(ctx, "That role is at or above my highest role.")
        cur = self.bot.db.execute(
            "INSERT INTO reaction_roles(guild_id,channel_id,role_id,label,emoji,"
            "created_by) VALUES(?,?,?,?,?,?)",
            (ctx.guild.id, channel.id, role.id, label[:80], emoji[:64], ctx.author.id))
        await utils.ok(ctx, "🎭 Reaction role",
                       f"Binding **#{cur.lastrowid}**: {label} → {role.mention}. "
                       "Post it with `/reactionrole create`.")

    @reactionrole_group.command(name="list", description="List reaction-role bindings")
    async def rr_list(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM reaction_roles WHERE guild_id=? ORDER BY id", (ctx.guild.id,))
        lines = [f"**#{r['id']}** {r['emoji']} {r['label']} → <@&{r['role_id']}> "
                 f"in <#{r['channel_id']}>" for r in rows]
        await pro.send_list(ctx, "🎭 Reaction roles", lines, "No bindings yet.")

    @reactionrole_group.command(name="remove", description="Remove a reaction-role binding")
    async def rr_remove(self, ctx, binding_id: int):
        if not await self._admin(ctx):
            return
        cur = self.bot.db.execute(
            "DELETE FROM reaction_roles WHERE id=? AND guild_id=?",
            (binding_id, ctx.guild.id))
        await utils.ok(ctx, "🎭 Reaction role",
                       "Removed." if cur.rowcount else "No binding with that ID.")

    @hybrid_group(name="remind", description="Personal reminders")
    async def remind_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @remind_group.command(name="set", description="Remind you after a duration (e.g. 10m)")
    async def remind_set(self, ctx, duration: str, *, text: str):
        seconds = utils.parse_duration(duration)
        if seconds < 10 or seconds > 365 * 86400:
            return await utils.error(ctx, "Duration must be 10 seconds to 1 year, e.g. `10m`.")
        channel_id = ctx.channel.id if ctx.guild else 0
        cur = self.bot.db.execute(
            "INSERT INTO reminders(user_id,channel_id,guild_id,text,remind_at,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (ctx.author.id, channel_id, ctx.guild.id if ctx.guild else 0,
             text[:500], time.time() + seconds, time.time()))
        await utils.ok(ctx, "⏰ Reminder set",
                       f"Reminder **#{cur.lastrowid}** in {utils.human_duration(seconds)}: "
                       f"{utils.truncate(text, 150)}")

    @remind_group.command(name="list", description="List your pending reminders")
    async def remind_list(self, ctx):
        rows = self.bot.db.query(
            "SELECT * FROM reminders WHERE user_id=? AND done=0 ORDER BY remind_at",
            (ctx.author.id,))
        lines = [f"**#{r['id']}** <t:{int(r['remind_at'])}:R> — "
                 f"{utils.truncate(r['text'], 100)}" for r in rows]
        await pro.send_list(ctx, "⏰ Your reminders", lines, "No pending reminders.")

    @remind_group.command(name="delete", description="Delete a reminder by ID")
    async def remind_delete(self, ctx, reminder_id: int):
        cur = self.bot.db.execute(
            "DELETE FROM reminders WHERE id=? AND user_id=?",
            (reminder_id, ctx.author.id))
        await utils.ok(ctx, "⏰ Reminder",
                       "Deleted." if cur.rowcount else "No reminder with that ID.")

    @remind_group.command(name="clear", description="Clear all your reminders")
    async def remind_clear(self, ctx):
        cur = self.bot.db.execute(
            "DELETE FROM reminders WHERE user_id=? AND done=0", (ctx.author.id,))
        await utils.ok(ctx, "⏰ Reminders", f"Cleared {cur.rowcount} reminder(s).")

    @hybrid_group(name="todo", description="Personal todo list")
    async def todo_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automations")

    @todo_group.command(name="add", description="Add a todo item")
    async def todo_add(self, ctx, *, text: str):
        cur = self.bot.db.execute(
            "INSERT INTO todos(user_id,text,created_at) VALUES(?,?,?)",
            (ctx.author.id, text[:300], time.time()))
        await utils.ok(ctx, "📋 Todo added",
                       f"**#{cur.lastrowid}** {utils.truncate(text, 150)}")

    @todo_group.command(name="list", description="List your todos")
    async def todo_list(self, ctx):
        rows = self.bot.db.query(
            "SELECT * FROM todos WHERE user_id=? ORDER BY done, id", (ctx.author.id,))
        lines = [f"{'✅' if r['done'] else '⬜'} **#{r['id']}** "
                 f"{utils.truncate(r['text'], 120)}" for r in rows]
        await pro.send_list(ctx, "📋 Your todos", lines,
                            "No todos yet. Add with `/todo add`.")

    @todo_group.command(name="done", description="Mark a todo done")
    async def todo_done(self, ctx, todo_id: int):
        cur = self.bot.db.execute(
            "UPDATE todos SET done=1 WHERE id=? AND user_id=?",
            (todo_id, ctx.author.id))
        await utils.ok(ctx, "📋 Todo",
                       "Marked done. Nice work!" if cur.rowcount
                       else "No todo with that ID.")

    @todo_group.command(name="remove", description="Remove a todo")
    async def todo_remove(self, ctx, todo_id: int):
        cur = self.bot.db.execute(
            "DELETE FROM todos WHERE id=? AND user_id=?", (todo_id, ctx.author.id))
        await utils.ok(ctx, "📋 Todo",
                       "Removed." if cur.rowcount else "No todo with that ID.")

    @todo_group.command(name="clear", description="Clear finished todos")
    async def todo_clear(self, ctx):
        cur = self.bot.db.execute(
            "DELETE FROM todos WHERE user_id=? AND done=1", (ctx.author.id,))
        await utils.ok(ctx, "📋 Todos", f"Cleared {cur.rowcount} finished item(s).")


async def setup(bot):
    await bot.add_cog(AutomationsCog(bot))
