"""Giveaway category: button-entry giveaways stored in the giveaways table."""
from __future__ import annotations

import json
import random
import time

import discord
from discord.ext import commands, tasks

from core import utils
from core.factory import hybrid_group


def _participants(row: dict) -> list[int]:
    try:
        return [int(p) for p in json.loads(row.get("participants") or "[]")]
    except Exception:
        return []


def _winners(row: dict) -> list[int]:
    try:
        return [int(p) for p in json.loads(row.get("winner_ids") or "[]")]
    except Exception:
        return []


def giveaway_embed(bot, row: dict, ended: bool = False) -> discord.Embed:
    participants = _participants(row)
    winners = _winners(row)
    lines = [f"🎁 **Prize:** {row['prize']}",
             f"🏆 **Winners:** {row['winners']}",
             f"👥 **Entries:** {len(participants)}",
             f"👤 **Hosted by:** <@{row['creator_id']}>"]
    if ended:
        if winners:
            lines.append("🎉 **Winner(s):** " + ", ".join(f"<@{w}>" for w in winners))
        else:
            lines.append("😢 **Ended** — no valid entries, so no winner.")
        title = "🎉 Giveaway Ended"
        color = discord.Color.gold()
    else:
        lines.append(f"⏰ **Ends:** <t:{int(row['ends_at'])}:R> (<t:{int(row['ends_at'])}:F>)")
        lines.append("\nTap **Join Giveaway** below to enter!")
        title = "🎁 Giveaway"
        color = None
    embed = utils.make_embed(bot, row["creator_id"], title, "\n".join(lines), color=color)
    return embed


class GiveawayView(discord.ui.View):
    """Persistent join button; the giveaway id lives in the custom_id."""

    def __init__(self, cog, giveaway_id: int, ended: bool = False):
        super().__init__(timeout=None)
        self.cog = cog
        self.giveaway_id = giveaway_id
        markup = utils.emoji_for("giveaway", "🎉")
        try:
            btn_emoji = discord.PartialEmoji.from_str(markup)
        except Exception:
            btn_emoji = "🎉"
        button = discord.ui.Button(
            label="Giveaway Ended" if ended else "Join Giveaway",
            emoji=None if ended else btn_emoji,
            style=discord.ButtonStyle.secondary if ended else discord.ButtonStyle.success,
            custom_id=f"fery_giveaway_join:{giveaway_id}",
            disabled=ended)
        button.callback = self._on_join
        self.add_item(button)

    async def _on_join(self, interaction: discord.Interaction):
        bot = interaction.client
        row = bot.db.one("SELECT * FROM giveaways WHERE id=?", (self.giveaway_id,))
        if not row or row.get("ended"):
            await interaction.response.send_message("This giveaway has already ended.", ephemeral=True)
            return
        if time.time() >= float(row.get("ends_at") or 0):
            await interaction.response.send_message(
                "This giveaway's time is up — winners are being picked.", ephemeral=True)
            return
        participants = _participants(row)
        if interaction.user.id in participants:
            participants.remove(interaction.user.id)
            bot.db.execute("UPDATE giveaways SET participants=? WHERE id=?",
                           (json.dumps(participants), self.giveaway_id))
            row = bot.db.one("SELECT * FROM giveaways WHERE id=?", (self.giveaway_id,))
            await interaction.response.edit_message(view=utils.embed_to_layout([giveaway_embed(bot, row)], view=self))
            await interaction.followup.send("You left the giveaway.", ephemeral=True)
            return
        participants.append(interaction.user.id)
        bot.db.execute("UPDATE giveaways SET participants=? WHERE id=?",
                       (json.dumps(participants), self.giveaway_id))
        row = bot.db.one("SELECT * FROM giveaways WHERE id=?", (self.giveaway_id,))
        await interaction.response.edit_message(view=utils.embed_to_layout([giveaway_embed(bot, row)], view=self))
        await interaction.followup.send(
            f"🎉 You're in! Good luck for **{row['prize']}**.", ephemeral=True)


class GiveawayCog(commands.Cog):
    category = "Giveaway"

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        # Re-register persistent views for still-active giveaways.
        try:
            rows = self.bot.db.query(
                "SELECT * FROM giveaways WHERE ended=0 AND message_id!=0")
            for row in rows:
                self.bot.add_view(GiveawayView(self, row["id"]),
                                  message_id=row["message_id"])
        except Exception:
            pass
        if not self._end_due.is_running():
            self._end_due.start()

    async def cog_unload(self):
        self._end_due.cancel()

    @tasks.loop(seconds=30)
    async def _end_due(self):
        try:
            rows = self.bot.db.query(
                "SELECT * FROM giveaways WHERE ended=0 AND ends_at<=?", (time.time(),))
            for row in rows:
                await self._finish(row)
        except Exception:
            pass

    @_end_due.before_loop
    async def _before_end_due(self):
        await self.bot.wait_until_ready()

    async def _finish(self, row: dict, forced_winner: int | None = None) -> list[int]:
        participants = _participants(row)
        if forced_winner is not None:
            winners = [forced_winner]
        elif participants:
            count = max(1, min(int(row.get("winners") or 1), len(participants)))
            winners = random.sample(participants, count)
        else:
            winners = []
        self.bot.db.execute("UPDATE giveaways SET ended=1, winner_ids=? WHERE id=?",
                            (json.dumps(winners), row["id"]))
        row = self.bot.db.one("SELECT * FROM giveaways WHERE id=?", (row["id"],))
        channel = self.bot.get_channel(row["channel_id"]) if row.get("channel_id") else None
        announced = False
        if channel is not None and row.get("guild_id"):
            try:
                message = await channel.fetch_message(row["message_id"])
                await message.edit(view=utils.embed_to_layout(
                    [giveaway_embed(self.bot, row, ended=True)],
                    view=GiveawayView(self, row["id"], ended=True)))
            except Exception:
                pass
            try:
                if winners:
                    mentions = ", ".join(f"<@{w}>" for w in winners)
                    await channel.send(
                        f"🎉 Congratulations {mentions}! You won **{row['prize']}** "
                        f"(giveaway #{row['id']}, hosted by <@{row['creator_id']}>).")
                else:
                    await channel.send(
                        f"😢 Giveaway #{row['id']} for **{row['prize']}** ended with no entries.")
                announced = True
            except Exception:
                pass
        if not announced:
            # DM/group giveaway (guild_id 0), a deleted channel, or a
            # channel the bot can no longer post in: DM the creator the
            # result so the winner announcement is never silently lost.
            try:
                creator = await self.bot.fetch_user(row["creator_id"])
                if winners:
                    mentions = ", ".join(f"<@{w}>" for w in winners)
                    await creator.send(
                        f"🎉 Giveaway #{row['id']} ended! Winner(s) of "
                        f"**{row['prize']}**: {mentions}")
                else:
                    await creator.send(
                        f"😢 Giveaway #{row['id']} for **{row['prize']}** "
                        "ended with no entries.")
            except Exception:
                pass
        return winners

    async def _start(self, ctx, prize: str, duration: str, winners: int,
                     channel: discord.TextChannel | None):
        seconds = utils.parse_duration(duration)
        if seconds < 30 or seconds > 30 * 86400:
            await utils.error(ctx, "Duration must be between 30 seconds and 30 days, "
                                   "e.g. `10m`, `1h30m`, `2d`.")
            return
        winners = max(1, min(winners, 20))
        target = channel or ctx.channel
        if isinstance(target, discord.TextChannel) and target.guild is not None:
            me = target.guild.me
            perms = target.permissions_for(me) if me else None
            if perms is not None and not (perms.send_messages and perms.embed_links):
                await utils.error(ctx, f"I need **Send Messages** and **Embed Links** permission in {target.mention}.")
                return
        ends_at = time.time() + seconds
        cur = self.bot.db.execute(
            "INSERT INTO giveaways(guild_id,channel_id,message_id,creator_id,prize,winners,ends_at,participants) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (ctx.guild.id if ctx.guild else 0,
             getattr(target, "id", 0), 0, ctx.author.id, prize[:200], winners, ends_at, "[]"))
        giveaway_id = cur.lastrowid
        row = self.bot.db.one("SELECT * FROM giveaways WHERE id=?", (giveaway_id,))
        try:
            if ctx.guild is None and ctx.interaction is not None:
                # DM / group DM (user install): the bot is not a member of
                # the chat, so channel.send is Forbidden. Post through the
                # interaction response instead, which Discord allows.
                message = await utils.reply(
                    ctx, embed=giveaway_embed(self.bot, row),
                    view=GiveawayView(self, giveaway_id), ephemeral=False)
                self.bot.db.execute(
                    "UPDATE giveaways SET message_id=?, channel_id=? WHERE id=?",
                    (message.id, target.id, giveaway_id))
                return
            message = await target.send(view=utils.embed_to_layout(
                [giveaway_embed(self.bot, row)], view=GiveawayView(self, giveaway_id)))
        except discord.Forbidden:
            self.bot.db.execute("DELETE FROM giveaways WHERE id=?", (giveaway_id,))
            await utils.error(ctx, "I don't have permission to post in that channel.")
            return
        except discord.HTTPException as exc:
            self.bot.db.execute("DELETE FROM giveaways WHERE id=?", (giveaway_id,))
            await utils.error(ctx, f"Could not post the giveaway: {exc}")
            return
        self.bot.db.execute("UPDATE giveaways SET message_id=?, channel_id=? WHERE id=?",
                            (message.id, target.id, giveaway_id))
        where = target.mention if isinstance(target, discord.TextChannel) else "this channel"
        await utils.ok(ctx, "🎁 Giveaway created",
                       f"Giveaway **#{giveaway_id}** for **{prize[:100]}** is live in {where}.\n"
                       f"Ends <t:{int(ends_at)}:R> • {winners} winner(s)\n"
                       f"[Jump to giveaway]({message.jump_url})")

    def _owned_row(self, ctx, giveaway_id) -> dict | None:
        # Accept the small giveaway ID (#3) or the Discord message ID of
        # the giveaway panel, whichever the user copied.
        try:
            gid = int(str(giveaway_id).strip().lstrip("#"))
        except (TypeError, ValueError):
            return None
        row = self.bot.db.one("SELECT * FROM giveaways WHERE id=?", (gid,))
        if row is None:
            row = self.bot.db.one(
                "SELECT * FROM giveaways WHERE message_id=?", (gid,))
        return row

    async def _require_creator_or_owner(self, ctx, row: dict) -> bool:
        if row["creator_id"] == ctx.author.id or utils.is_owner(self.bot, ctx.author.id):
            return True
        await utils.error(ctx, "Only the giveaway creator (or the bot owner) can do that.")
        return False

    @hybrid_group(name="giveaway", description="Host and manage giveaways")
    async def giveaway_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Giveaway")

    @giveaway_group.command(name="create", description="Create a giveaway (prize, duration like 1h, winners, channel)")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def giveaway_create(self, ctx, prize: str, duration: str = "1h", winners: int = 1,
                              channel: discord.TextChannel | None = None):
        await self._start(ctx, prize, duration, winners, channel)

    @giveaway_group.command(name="start", description="Start a giveaway in this channel")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def giveaway_start(self, ctx, prize: str, duration: str = "1h", winners: int = 1):
        await self._start(ctx, prize, duration, winners, None)

    @giveaway_group.command(name="end", description="End a giveaway now and pick winners")
    async def giveaway_end(self, ctx, giveaway_id: str):
        row = self._owned_row(ctx, giveaway_id)
        if not row:
            await utils.error(ctx, f"No giveaway with ID `{giveaway_id}`. See `/giveaway list`.")
            return
        if not await self._require_creator_or_owner(ctx, row):
            return
        if row.get("ended"):
            await utils.error(ctx, "That giveaway has already ended. Use `/giveaway reroll` for new winners.")
            return
        winners = await self._finish(row)
        if winners:
            await utils.ok(ctx, "🎉 Giveaway ended",
                           f"Winner(s) of **{row['prize']}**: "
                           + ", ".join(f"<@{w}>" for w in winners))
        else:
            await utils.ok(ctx, "😢 Giveaway ended",
                           f"Giveaway #{row['id']} ended with no entries, so there is no winner.")

    @giveaway_group.command(name="reroll", description="Pick new winner(s) for an ended giveaway")
    async def giveaway_reroll(self, ctx, giveaway_id: str):
        row = self._owned_row(ctx, giveaway_id)
        if not row:
            await utils.error(ctx, f"No giveaway with ID `{giveaway_id}`. See `/giveaway list`.")
            return
        if not await self._require_creator_or_owner(ctx, row):
            return
        if not row.get("ended"):
            await utils.error(ctx, "That giveaway is still running. End it first with `/giveaway end`.")
            return
        participants = _participants(row)
        if not participants:
            await utils.error(ctx, "That giveaway had no entries, so there is nobody to reroll.")
            return
        count = max(1, min(int(row.get("winners") or 1), len(participants)))
        winners = random.sample(participants, count)
        self.bot.db.execute("UPDATE giveaways SET winner_ids=? WHERE id=?",
                            (json.dumps(winners), row["id"]))
        row = self.bot.db.one("SELECT * FROM giveaways WHERE id=?", (row["id"],))
        channel = self.bot.get_channel(row["channel_id"]) if row.get("channel_id") else None
        if channel is not None:
            try:
                message = await channel.fetch_message(row["message_id"])
                await message.edit(view=utils.embed_to_layout(
                    [giveaway_embed(self.bot, row, ended=True)],
                    view=GiveawayView(self, row["id"], ended=True)))
            except Exception:
                pass
            try:
                await channel.send(
                    f"🔁 Reroll! New winner(s) of **{row['prize']}**: "
                    + ", ".join(f"<@{w}>" for w in winners))
            except Exception:
                pass
        await utils.ok(ctx, "🔁 Rerolled",
                       f"New winner(s) of **{row['prize']}**: "
                       + ", ".join(f"<@{w}>" for w in winners))

    @giveaway_group.command(name="list", description="List your active giveaways")
    async def giveaway_list(self, ctx):
        rows = self.bot.db.query(
            "SELECT * FROM giveaways WHERE creator_id=? AND ended=0 ORDER BY ends_at ASC LIMIT 25",
            (ctx.author.id,))
        if not rows:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🎁 Your giveaways",
                "You have no active giveaways. Start one with `/giveaway create`."))
            return
        lines = []
        for row in rows:
            lines.append(f"**#{row['id']}** — {utils.truncate(row['prize'], 60)} • "
                         f"{len(_participants(row))} entries • ends <t:{int(row['ends_at'])}:R>"
                         + (f" • <#{row['channel_id']}>" if row.get("channel_id") else ""))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🎁 Your active giveaways ({len(rows)})",
            "\n".join(lines)))

    @giveaway_group.command(name="win", description="Force a participant to win (creator/owner only)")
    async def giveaway_win(self, ctx, giveaway_id: str, user: discord.User):
        row = self._owned_row(ctx, giveaway_id)
        if not row:
            await utils.error(ctx, f"No giveaway with ID `{giveaway_id}`. See `/giveaway list`.")
            return
        if not await self._require_creator_or_owner(ctx, row):
            return
        if row.get("ended"):
            await utils.error(ctx, "That giveaway has already ended.")
            return
        if user.id not in _participants(row):
            await utils.error(ctx, f"{user.mention} has not entered giveaway #{row['id']}, "
                                   "so they cannot be made the winner.")
            return
        await self._finish(row, forced_winner=user.id)
        await utils.ok(ctx, "🎉 Winner chosen",
                       f"{user.mention} won **{row['prize']}** (giveaway #{row['id']}).")


async def setup(bot):
    await bot.add_cog(GiveawayCog(bot))
