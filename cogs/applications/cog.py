"""Applications: staff forms with review workflow."""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {"enabled": True, "review_channel": 0, "accept_role": 0,
            "questions": ["Why do you want to join the team?",
                          "What experience do you have?",
                          "How active can you be each week?"],
            "cooldown_days": 7}


class ApplyModal(discord.ui.Modal, title="Staff application"):
    def __init__(self, cog, guild_id, questions):
        super().__init__()
        self.cog, self.guild_id = cog, guild_id
        self.fields = []
        for q in questions[:5]:
            field = discord.ui.TextInput(label=q[:45], style=discord.TextStyle.paragraph,
                                         max_length=1000)
            self.fields.append((q, field))
            self.add_item(field)

    async def on_submit(self, interaction):
        answers = "\n\n".join(f"**{q}**\n{f.value}" for q, f in self.fields)
        await self.cog.submit(interaction, self.guild_id, answers)


class ApplyView(discord.ui.View):
    def __init__(self, cog, guild_id):
        super().__init__(timeout=None)
        self.cog, self.guild_id = cog, guild_id

    @discord.ui.button(label="Apply", style=discord.ButtonStyle.success,
                       custom_id="fery_apply_open")
    async def apply(self, interaction, button):
        cfg = self.cog.config(self.guild_id)
        await interaction.response.send_modal(
            ApplyModal(self.cog, self.guild_id, cfg["questions"]))


class ApplicationsCog(commands.Cog):
    category = "Applications"

    def __init__(self, bot):
        self.bot = bot

    def config(self, guild_id):
        return self.bot.db.get_config("applications_config", guild_id, DEFAULTS)

    def save(self, guild_id, cfg):
        return self.bot.db.set_config("applications_config", guild_id, cfg)

    async def submit(self, interaction, guild_id, answers):
        if not self.config(guild_id).get("enabled", True):
            return await interaction.response.send_message(
                "Applications are closed right now.", ephemeral=True)
        cfg = self.config(guild_id)
        recent = self.bot.db.one(
            "SELECT * FROM applications WHERE guild_id=? AND user_id=?"
            " ORDER BY id DESC LIMIT 1", (guild_id, interaction.user.id))
        if recent and time.time() - float(recent["created_at"]) < cfg["cooldown_days"] * 86400:
            return await interaction.response.send_message(
                f"You already applied recently — wait {cfg['cooldown_days']} days "
                "between applications.", ephemeral=True)
        cur = self.bot.db.execute(
            "INSERT INTO applications(guild_id,user_id,answers,created_at)"
            " VALUES(?,?,?,?)", (guild_id, interaction.user.id, answers[:4000], time.time()))
        app_id = cur.lastrowid
        guild = self.bot.get_guild(guild_id)
        channel = guild.get_channel(int(cfg.get("review_channel") or 0)) if guild else None
        if channel:
            embed = utils.make_embed(self.bot, interaction.user.id,
                                     f"📋 Application #{app_id}",
                                     f"From {interaction.user.mention}\n\n{answers[:3500]}")
            try:
                await channel.send(view=utils.embed_to_layout([embed]))
            except Exception:
                pass
        await interaction.response.send_message(
            f"✅ Application **#{app_id}** submitted. Staff will review it soon.",
            ephemeral=True)

    @hybrid_group(name="apply", description="Staff applications")
    async def apply_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Applications")

    async def _admin(self, ctx):
        return await pro.require_perm(ctx, "manage_guild")

    @apply_group.command(name="setup", description="Setup applications + post panel here (admin)")
    async def setup_cmd(self, ctx, review_channel: discord.TextChannel | None = None):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        if review_channel is not None:
            cfg["review_channel"] = review_channel.id
        elif not cfg.get("review_channel"):
            cfg["review_channel"] = ctx.channel.id
        self.save(ctx.guild.id, cfg)
        embed = utils.make_embed(self.bot, ctx.author.id, "📋 Staff applications",
                                 "Want to join the team? Tap **Apply** and answer "
                                 "a few questions.")
        try:
            await ctx.channel.send(view=utils.embed_to_layout(
                [embed], view=ApplyView(self, ctx.guild.id)))
        except discord.HTTPException as exc:
            return await utils.error(ctx, f"Could not post panel: {exc}")
        review = ctx.guild.get_channel(int(cfg["review_channel"]))
        await utils.ok(ctx, "📋 Applications setup done",
                       f"Panel is live here. Reviews go to "
                       f"{review.mention if review else 'the review channel'}.\n"
                       "Tune it: `/apply config`, `/apply addquestion`, "
                       "`/apply acceptrole`.")

    @apply_group.command(name="config", description="Show application setup (admin)")
    async def config_cmd(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        role = ctx.guild.get_role(int(cfg.get("accept_role") or 0))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "📋 Applications config",
            pro.config_lines([
                ("Enabled", pro.on_off(bool(cfg.get("enabled", True)))),
                ("Review channel", pro.channel_ref(ctx.guild, cfg.get("review_channel"))),
                ("Accept role", role.mention if role else "None"),
                ("Questions", str(len(cfg.get("questions") or []))),
                ("Cooldown", f"{cfg.get('cooldown_days', 7)} days"),
            ])))

    @apply_group.command(name="enable", description="Open applications (admin)")
    async def enable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Applications", "Applications are **open**.")

    @apply_group.command(name="disable", description="Close applications (admin)")
    async def disable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = False
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Applications", "Applications are **closed**.")

    @apply_group.command(name="panel", description="Post the apply panel (admin)")
    async def panel(self, ctx, channel: discord.TextChannel | None = None):
        if not await self._admin(ctx):
            return
        target = channel or ctx.channel
        embed = utils.make_embed(self.bot, ctx.author.id, "📋 Staff applications",
                                 "Want to join the team? Tap **Apply** and answer "
                                 "a few questions.")
        await target.send(view=utils.embed_to_layout(
            [embed], view=ApplyView(self, ctx.guild.id)))
        await utils.ok(ctx, "📋 Panel posted", f"Apply panel is live in {target.mention}.")

    @apply_group.command(name="start", description="Apply with text answers")
    async def start(self, ctx, *, answers: str):
        if not await pro.require_guild(ctx):
            return
        cfg = self.config(ctx.guild.id)
        if not cfg.get("enabled", True):
            return await utils.error(ctx, "Applications are closed right now.")
        cur = self.bot.db.execute(
            "INSERT INTO applications(guild_id,user_id,answers,created_at)"
            " VALUES(?,?,?,?)", (ctx.guild.id, ctx.author.id, answers[:4000], time.time()))
        channel = ctx.guild.get_channel(int(cfg.get("review_channel") or 0))
        if channel:
            embed = utils.make_embed(self.bot, ctx.author.id,
                                     f"📋 Application #{cur.lastrowid}",
                                     f"From {ctx.author.mention}\n\n{answers[:3500]}")
            try:
                await channel.send(view=utils.embed_to_layout([embed]))
            except Exception:
                pass
        await utils.ok(ctx, "📋 Submitted",
                       f"Application **#{cur.lastrowid}** sent for review.")

    @apply_group.command(name="questions", description="Show application questions")
    async def questions(self, ctx):
        if not await pro.require_guild(ctx):
            return
        cfg = self.config(ctx.guild.id)
        lines = [f"**{i}.** {q}" for i, q in enumerate(cfg["questions"], 1)]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "📋 Questions", "\n".join(lines)))

    @apply_group.command(name="addquestion", description="Add a question (admin, max 5)")
    async def addquestion(self, ctx, *, question: str):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        if len(cfg["questions"]) >= 5:
            return await utils.error(ctx, "Max 5 questions. Remove one first.")
        cfg["questions"].append(question[:200]); self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Question added", question[:200])

    @apply_group.command(name="removequestion", description="Remove question by number (admin)")
    async def removequestion(self, ctx, number: int):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        if not 1 <= number <= len(cfg["questions"]):
            return await utils.error(ctx, "No question with that number.")
        removed = cfg["questions"].pop(number - 1); self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Removed", removed)

    @apply_group.command(name="reviewchannel", description="Set review channel (admin)")
    async def reviewchannel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["review_channel"] = channel.id
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Review channel", f"Applications go to {channel.mention}.")

    @apply_group.command(name="acceptrole", description="Role given on accept (admin)")
    async def acceptrole(self, ctx, role: discord.Role | None = None):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["accept_role"] = role.id if role else 0
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Accept role",
                       f"Accepted applicants get {role.mention}." if role else "No accept role.")

    @apply_group.command(name="pending", description="Pending applications (admin)")
    async def pending(self, ctx):
        if not await self._admin(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM applications WHERE guild_id=? AND status='pending'"
            " ORDER BY id LIMIT 15", (ctx.guild.id,))
        lines = [f"**#{r['id']}** <@{r['user_id']}>" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "📋 Pending applications",
            "\n".join(lines) or "None pending. 🎉"))

    @apply_group.command(name="view", description="View an application (admin)")
    async def view(self, ctx, app_id: int):
        if not await self._admin(ctx):
            return
        row = self.bot.db.one("SELECT * FROM applications WHERE id=? AND guild_id=?",
                              (app_id, ctx.guild.id))
        if not row:
            return await utils.error(ctx, "No application with that ID here.")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"📋 Application #{app_id} ({row['status']})",
            f"From <@{row['user_id']}>\n\n{row['answers'][:3500]}"))

    async def _review(self, ctx, app_id, status):
        row = self.bot.db.one("SELECT * FROM applications WHERE id=? AND guild_id=?",
                              (app_id, ctx.guild.id))
        if not row:
            return await utils.error(ctx, "No application with that ID here.")
        self.bot.db.execute(
            "UPDATE applications SET status=?, reviewed_by=? WHERE id=?",
            (status, ctx.author.id, app_id))
        member = ctx.guild.get_member(int(row["user_id"]))
        if status == "accepted" and member:
            cfg = self.config(ctx.guild.id)
            role = ctx.guild.get_role(int(cfg.get("accept_role") or 0))
            if role:
                try:
                    await member.add_roles(role, reason="Application accepted")
                except Exception:
                    pass
        if member:
            try:
                await member.send(f"Your application in **{ctx.guild.name}** "
                                  f"was **{status}**.")
            except Exception:
                pass
        await utils.ok(ctx, "📋 Reviewed", f"Application #{app_id} **{status}**.")

    @apply_group.command(name="accept", description="Accept an application (admin)")
    async def accept(self, ctx, app_id: int):
        if await self._admin(ctx):
            await self._review(ctx, app_id, "accepted")

    @apply_group.command(name="deny", description="Deny an application (admin)")
    async def deny(self, ctx, app_id: int):
        if await self._admin(ctx):
            await self._review(ctx, app_id, "denied")

    @apply_group.command(name="mine", description="Your latest application status")
    async def mine(self, ctx):
        if not await pro.require_guild(ctx):
            return
        row = self.bot.db.one(
            "SELECT * FROM applications WHERE guild_id=? AND user_id=?"
            " ORDER BY id DESC LIMIT 1", (ctx.guild.id, ctx.author.id))
        if not row:
            return await utils.ok(ctx, "📋 Applications", "You have not applied yet.")
        await utils.ok(ctx, "📋 Your application",
                       f"**#{row['id']}** — status: **{row['status']}**")

    @apply_group.command(name="cooldown", description="Days between applications (admin)")
    async def cooldown(self, ctx, days: int):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["cooldown_days"] = max(0, min(days, 90))
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "📋 Cooldown", f"Apply cooldown: **{cfg['cooldown_days']} days**.")

    @apply_group.command(name="stats", description="Application stats")
    async def stats(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT status, COUNT(*) AS c FROM applications WHERE guild_id=?"
            " GROUP BY status", (ctx.guild.id,))
        lines = [f"**{r['status']}**: {r['c']}" for r in rows]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "📋 Application stats",
            "\n".join(lines) or "No applications yet."))


async def setup(bot):
    await bot.add_cog(ApplicationsCog(bot))
