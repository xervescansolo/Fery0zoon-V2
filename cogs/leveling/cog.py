"""Leveling: XP from messages and voice, rank cards, level roles."""
from __future__ import annotations

import io
import random
import time

import discord
from discord.ext import commands, tasks
from PIL import Image, ImageDraw

from core import image_utils, pro, utils
from core.factory import hybrid_group

DEFAULTS = {"enabled": True, "xp_min": 15, "xp_max": 25, "cooldown": 60,
            "multiplier": 1.0, "voice_xp": 5, "announce_channel": 0,
            "level_roles": {}, "ignored_channels": [], "stack_roles": True}


def xp_for_level(level: int) -> int:
    return 5 * level * level + 50 * level + 100


def level_from_xp(xp: int) -> int:
    level = 0
    while xp >= xp_for_level(level + 1):
        level += 1
    return level


class LevelingCog(commands.Cog):
    category = "Leveling"

    def __init__(self, bot):
        self.bot = bot
        self._voice_tick.start()

    def cog_unload(self):
        self._voice_tick.cancel()

    def config(self, guild_id):
        return self.bot.db.get_config("leveling_config", guild_id, DEFAULTS)

    def save(self, guild_id, cfg):
        return self.bot.db.set_config("leveling_config", guild_id, cfg)

    def row(self, guild_id, user_id):
        r = self.bot.db.one(
            "SELECT * FROM leveling_xp WHERE guild_id=? AND user_id=?",
            (guild_id, user_id))
        return r or {"xp": 0, "level": 0, "messages": 0, "voice_minutes": 0,
                     "last_xp": 0}

    async def grant(self, member, amount, cfg):
        row = self.row(member.guild.id, member.id)
        xp = int(row["xp"]) + int(amount)
        old, new = int(row["level"]), level_from_xp(xp)
        self.bot.db.execute(
            "INSERT INTO leveling_xp(guild_id,user_id,xp,level,messages,voice_minutes,last_xp)"
            " VALUES(?,?,?,?,?,?,?) ON CONFLICT(guild_id,user_id) DO UPDATE SET"
            " xp=excluded.xp, level=excluded.level, last_xp=excluded.last_xp",
            (member.guild.id, member.id, xp, new, int(row["messages"]),
             int(row["voice_minutes"]), time.time()))
        if new > old:
            await self._on_level_up(member, new, cfg)
        return xp, new

    async def _on_level_up(self, member, level, cfg):
        roles = cfg.get("level_roles") or {}
        role_id = roles.get(str(level))
        if role_id:
            role = member.guild.get_role(int(role_id))
            if role:
                try:
                    await member.add_roles(role, reason=f"Reached level {level}")
                    if not cfg.get("stack_roles", True):
                        for lvl, rid in roles.items():
                            if int(lvl) < level:
                                old = member.guild.get_role(int(rid))
                                if old and old in member.roles:
                                    await member.remove_roles(old)
                except Exception:
                    pass
        ch_id = int(cfg.get("announce_channel") or 0)
        channel = member.guild.get_channel(ch_id) if ch_id else None
        if channel:
            try:
                await channel.send(
                    f"🎉 {member.mention} reached **level {level}**!",
                    allowed_mentions=discord.AllowedMentions(users=[member]))
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            return
        cfg = self.config(message.guild.id)
        if not cfg.get("enabled", True):
            return
        if message.channel.id in (cfg.get("ignored_channels") or []):
            return
        row = self.row(message.guild.id, message.author.id)
        if time.time() - float(row["last_xp"] or 0) < int(cfg.get("cooldown", 60)):
            return
        amount = random.randint(int(cfg["xp_min"]), int(cfg["xp_max"]))
        amount = int(amount * float(cfg.get("multiplier", 1.0)))
        self.bot.db.execute(
            "INSERT INTO leveling_xp(guild_id,user_id,messages) VALUES(?,?,1)"
            " ON CONFLICT(guild_id,user_id) DO UPDATE SET messages=messages+1",
            (message.guild.id, message.author.id))
        await self.grant(message.author, amount, cfg)

    @tasks.loop(minutes=1)
    async def _voice_tick(self):
        for guild in self.bot.guilds:
            cfg = self.config(guild.id)
            if not cfg.get("enabled", True):
                continue
            for vc in guild.voice_channels:
                if vc == guild.afk_channel:
                    continue
                humans = [m for m in vc.members if not m.bot and not m.voice.self_deaf]
                if len(humans) < 2:
                    continue
                for member in humans:
                    self.bot.db.execute(
                        "INSERT INTO leveling_xp(guild_id,user_id,voice_minutes)"
                        " VALUES(?,?,1) ON CONFLICT(guild_id,user_id) DO UPDATE SET"
                        " voice_minutes=voice_minutes+1", (guild.id, member.id))
                    await self.grant(member, int(cfg.get("voice_xp", 5)), cfg)

    @_voice_tick.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    @hybrid_group(name="level", description="Leveling system")
    async def level_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Leveling")

    async def _admin(self, ctx):
        return await pro.require_perm(ctx, "manage_guild")

    def _rank_card(self, member, row, rank):
        img = Image.new("RGB", (1000, 320), (24, 18, 38))
        d = ImageDraw.Draw(img, "RGBA")
        for i in range(320):
            d.line([(0, i), (1000, i)], fill=(24 + i // 8, 18, 38 + i // 10))
        d.rounded_rectangle([24, 24, 976, 296], radius=28, outline=(255, 190, 60), width=4)
        d.text((300, 52), image_utils.clean_text(member.display_name)[:24],
               font=image_utils.font(52), fill=(255, 255, 255))
        level, xp = int(row["level"]), int(row["xp"])
        cur, nxt = xp_for_level(level), xp_for_level(level + 1)
        d.text((300, 126), f"LEVEL {level}   RANK #{rank}",
               font=image_utils.font(38), fill=(255, 200, 90))
        d.text((300, 178), f"{xp:,} XP  •  {int(row['messages']):,} messages  •  "
               f"{int(row['voice_minutes']):,} voice min",
               font=image_utils.font(30), fill=(220, 220, 235))
        frac = max(0.0, min(1.0, (xp - cur) / max(1, nxt - cur)))
        d.rounded_rectangle([300, 232, 930, 268], radius=18, fill=(60, 52, 90))
        if frac > 0:
            d.rounded_rectangle([300, 232, 300 + int(630 * frac), 268],
                                radius=18, fill=(255, 170, 40))
        d.text((930, 282), f"{xp - cur:,} / {nxt - cur:,} XP",
               font=image_utils.font(26), fill=(200, 200, 215), anchor="ra")
        d.text((52, 282), "Fery0zoon™ - nyxora_xd", font=image_utils.font(24),
               fill=(170, 170, 190))
        return img

    @level_group.command(name="rank", description="Your rank card")
    async def rank(self, ctx, user: discord.User | None = None):
        if not await pro.require_guild(ctx):
            return
        member = ctx.guild.get_member((user or ctx.author).id) or (user or ctx.author)
        row = self.row(ctx.guild.id, member.id)
        ahead = self.bot.db.one(
            "SELECT COUNT(*) AS c FROM leveling_xp WHERE guild_id=? AND xp>?",
            (ctx.guild.id, int(row["xp"])))
        rank = int((ahead or {}).get("c", 0)) + 1
        img = self._rank_card(member, row, rank)
        try:
            raw = await member.display_avatar.with_size(256).read()
            avatar = image_utils.load_image(raw, 256).convert("RGBA")
            avatar = avatar.resize((210, 210))
            mask = Image.new("L", (210, 210), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, 210, 210], fill=255)
            img.paste(avatar, (52, 48), mask)
        except Exception:
            pass
        buf = io.BytesIO(); img.save(buf, "PNG"); buf.seek(0)
        await utils.reply(ctx, file=discord.File(buf, filename="rank-card.png"))

    @level_group.command(name="leaderboard", description="Top members by XP")
    async def leaderboard(self, ctx, page: int = 1):
        if not await pro.require_guild(ctx):
            return
        page = max(1, page)
        rows = self.bot.db.query(
            "SELECT * FROM leveling_xp WHERE guild_id=? ORDER BY xp DESC LIMIT 10 OFFSET ?",
            (ctx.guild.id, (page - 1) * 10))
        lines = []
        for i, r in enumerate(rows, (page - 1) * 10 + 1):
            lines.append(f"**#{i}** <@{r['user_id']}> — Level {r['level']} "
                         f"({int(r['xp']):,} XP)")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🏆 Level leaderboard",
            "\n".join(lines) or "No XP yet — start chatting!"))

    @level_group.command(name="xp", description="XP needed for a level")
    async def xp_cmd(self, ctx, level: int):
        level = max(0, min(level, 1000))
        await utils.ok(ctx, "⭐ XP table",
                       f"Level **{level}** needs **{xp_for_level(level):,} XP** total.")

    @level_group.command(name="give", description="Give XP to a member (admin)")
    async def give(self, ctx, user: discord.User, amount: int):
        if not await self._admin(ctx):
            return
        member = ctx.guild.get_member(user.id)
        if not member:
            return await utils.error(ctx, "That user is not in this server.")
        xp, level = await self.grant(member, max(0, amount), self.config(ctx.guild.id))
        await utils.ok(ctx, "⭐ XP given",
                       f"{member.mention} now has **{xp:,} XP** (level {level}).")

    @level_group.command(name="remove", description="Remove XP from a member (admin)")
    async def remove(self, ctx, user: discord.User, amount: int):
        if not await self._admin(ctx):
            return
        row = self.row(ctx.guild.id, user.id)
        xp = max(0, int(row["xp"]) - abs(amount))
        self.bot.db.execute(
            "INSERT INTO leveling_xp(guild_id,user_id,xp,level) VALUES(?,?,?,?)"
            " ON CONFLICT(guild_id,user_id) DO UPDATE SET xp=excluded.xp,"
            " level=excluded.level",
            (ctx.guild.id, user.id, xp, level_from_xp(xp)))
        await utils.ok(ctx, "⭐ XP removed", f"<@{user.id}> now has **{xp:,} XP**.")

    @level_group.command(name="reset", description="Reset a member's XP (admin)")
    async def reset(self, ctx, user: discord.User):
        if not await self._admin(ctx):
            return
        self.bot.db.execute(
            "DELETE FROM leveling_xp WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, user.id))
        await utils.ok(ctx, "⭐ XP reset", f"<@{user.id}> is back to level 0.")

    @level_group.command(name="setlevel", description="Set a member's level (admin)")
    async def setlevel(self, ctx, user: discord.User, level: int):
        if not await self._admin(ctx):
            return
        level = max(0, min(level, 1000))
        xp = xp_for_level(level)
        self.bot.db.execute(
            "INSERT INTO leveling_xp(guild_id,user_id,xp,level) VALUES(?,?,?,?)"
            " ON CONFLICT(guild_id,user_id) DO UPDATE SET xp=excluded.xp,"
            " level=excluded.level", (ctx.guild.id, user.id, xp, level))
        await utils.ok(ctx, "⭐ Level set", f"<@{user.id}> is now level **{level}**.")

    @level_group.command(name="setup", description="Setup leveling, optional level-up channel (admin)")
    async def setup_cmd(self, ctx, channel: discord.TextChannel | None = None):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        if channel is not None:
            cfg["announce_channel"] = channel.id
        self.save(ctx.guild.id, cfg)
        where = (f"Level-ups announce in {channel.mention}." if channel
                 else "Level-ups announce in the channel they happen in.")
        await utils.ok(ctx, "⭐ Leveling setup done",
                       f"Leveling is **on**. {where}\n"
                       "Tune it: `/level config`, `/level multiplier`, "
                       "`/level role`.")

    @level_group.command(name="enable", description="Enable leveling (admin)")
    async def enable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = True
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Leveling", "Enabled.")

    @level_group.command(name="disable", description="Disable leveling (admin)")
    async def disable(self, ctx):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["enabled"] = False
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Leveling", "Disabled.")

    @level_group.command(name="multiplier", description="Set XP multiplier (admin)")
    async def multiplier(self, ctx, value: float):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        cfg["multiplier"] = max(0.1, min(value, 10.0))
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Multiplier", f"XP multiplier is now **{cfg['multiplier']}x**.")

    @level_group.command(name="cooldown", description="Seconds between XP gains (admin)")
    async def cooldown(self, ctx, seconds: int):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        cfg["cooldown"] = max(0, min(seconds, 3600))
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Cooldown", f"XP cooldown is **{cfg['cooldown']}s**.")

    @level_group.command(name="xprange", description="Min/max XP per message (admin)")
    async def xprange(self, ctx, minimum: int, maximum: int):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        cfg["xp_min"] = max(1, minimum); cfg["xp_max"] = max(cfg["xp_min"], maximum)
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ XP range",
                       f"Messages give **{cfg['xp_min']}–{cfg['xp_max']} XP**.")

    @level_group.command(name="voicexp", description="XP per voice minute (admin)")
    async def voicexp(self, ctx, amount: int):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id); cfg["voice_xp"] = max(0, min(amount, 100))
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Voice XP", f"Voice gives **{cfg['voice_xp']} XP/min**.")

    @level_group.command(name="announce", description="Level-up announce channel (admin)")
    async def announce(self, ctx, channel: discord.TextChannel | None = None):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        cfg["announce_channel"] = channel.id if channel else 0
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Announce",
                       f"Level-ups announce in {channel.mention}." if channel
                       else "Level-up announcements off.")

    @level_group.command(name="role", description="Role reward for a level (admin)")
    async def role(self, ctx, level: int, role: discord.Role):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        cfg.setdefault("level_roles", {})[str(max(1, level))] = role.id
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Level role",
                       f"Level **{level}** grants {role.mention}.")

    @level_group.command(name="roleremove", description="Remove a level role (admin)")
    async def roleremove(self, ctx, level: int):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        (cfg.get("level_roles") or {}).pop(str(level), None)
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Level role", f"Level {level} role reward removed.")

    @level_group.command(name="roles", description="List level role rewards")
    async def roles(self, ctx):
        if not await pro.require_guild(ctx):
            return
        cfg = self.config(ctx.guild.id)
        lines = [f"Level **{lvl}** → <@&{rid}>"
                 for lvl, rid in sorted((cfg.get("level_roles") or {}).items(),
                                        key=lambda kv: int(kv[0]))]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "⭐ Level roles",
            "\n".join(lines) or "No level roles set. `/level role` adds one."))

    @level_group.command(name="ignore", description="Toggle XP in a channel (admin)")
    async def ignore(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        cfg = self.config(ctx.guild.id)
        ignored = cfg.setdefault("ignored_channels", [])
        if channel.id in ignored:
            ignored.remove(channel.id); state = "now gives XP"
        else:
            ignored.append(channel.id); state = "no longer gives XP"
        self.save(ctx.guild.id, cfg)
        await utils.ok(ctx, "⭐ Ignored channels", f"{channel.mention} {state}.")

    @level_group.command(name="config", description="Show leveling config")
    async def config_cmd(self, ctx):
        if not await pro.require_guild(ctx):
            return
        cfg = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "⭐ Leveling config", pro.config_lines([
                ("Enabled", pro.on_off(bool(cfg["enabled"]))),
                ("XP per message", f"{cfg['xp_min']}–{cfg['xp_max']}"),
                ("Cooldown", f"{cfg['cooldown']}s"),
                ("Multiplier", f"{cfg['multiplier']}x"),
                ("Voice XP", f"{cfg['voice_xp']}/min"),
                ("Announce", pro.channel_ref(ctx.guild, cfg.get("announce_channel"))),
                ("Level roles", str(len(cfg.get("level_roles") or {}))),
            ])))

    @level_group.command(name="stats", description="Server leveling stats")
    async def stats(self, ctx):
        if not await pro.require_guild(ctx):
            return
        row = self.bot.db.one(
            "SELECT COUNT(*) AS users, COALESCE(SUM(xp),0) AS xp,"
            " COALESCE(SUM(messages),0) AS msgs, COALESCE(MAX(level),0) AS top"
            " FROM leveling_xp WHERE guild_id=?", (ctx.guild.id,)) or {}
        await utils.ok(ctx, "⭐ Leveling stats",
                       f"Ranked members: **{row.get('users', 0)}**\n"
                       f"Total XP: **{int(row.get('xp', 0)):,}**\n"
                       f"Messages counted: **{int(row.get('msgs', 0)):,}**\n"
                       f"Highest level: **{row.get('top', 0)}**")

    @level_group.command(name="progress", description="Your progress to next level")
    async def progress(self, ctx):
        if not await pro.require_guild(ctx):
            return
        row = self.row(ctx.guild.id, ctx.author.id)
        level, xp = int(row["level"]), int(row["xp"])
        need = xp_for_level(level + 1) - xp
        await utils.ok(ctx, "⭐ Progress",
                       f"Level **{level}**, **{xp:,} XP** — "
                       f"**{need:,} XP** to level {level + 1}.")

    @level_group.command(name="top", description="Top 3 members")
    async def top(self, ctx):
        if not await pro.require_guild(ctx):
            return
        rows = self.bot.db.query(
            "SELECT * FROM leveling_xp WHERE guild_id=? ORDER BY xp DESC LIMIT 3",
            (ctx.guild.id,))
        medals = ["🥇", "🥈", "🥉"]
        lines = [f"{medals[i]} <@{r['user_id']}> — Level {r['level']}"
                 for i, r in enumerate(rows)]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🏆 Top members",
            "\n".join(lines) or "No XP yet."))


async def setup(bot):
    await bot.add_cog(LevelingCog(bot))
