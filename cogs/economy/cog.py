"""Economy category: virtual coins, bank, games, gifts, premium, juul.

Everything here is fully virtual currency with no real-money value.
Premium purchase is a manual invoice flow only: the bot never holds,
sends, or receives funds automatically.
"""
from __future__ import annotations

import json
import math
import random
import secrets
import time

import discord
from discord import app_commands
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.utils import error, fmt_coins, human_duration, make_embed, ok, reply

MIN_BET = 10
MAX_BET = 1_000_000
DAILY_COOLDOWN = 24 * 3600
BONUS_COOLDOWN = 6 * 3600
INTEREST_COOLDOWN = 7 * 24 * 3600
JOINBONUS_AMOUNT = 5000
MONTHLY_PREMIUM_PRICE = 50_000
GIFT_PRICE = 50_000
JUUL_FLAVORS = ["mint", "mango", "berry", "vanilla", "coffee", "melon", "cola", "grape"]


# ---------------------------------------------------------------- helpers
def parse_amount(text: str | int | None, available: int) -> int | None:
    """Parse 'all'/'max'/'half'/plain/'1k' amounts. None when invalid."""
    if text is None:
        return None
    t = str(text).strip().lower().replace(",", "").replace("_", "")
    if t in ("all", "max"):
        return int(available)
    if t == "half":
        return int(available) // 2
    mult = 1
    if t.endswith("k"):
        mult, t = 1_000, t[:-1]
    elif t.endswith("m"):
        mult, t = 1_000_000, t[:-1]
    try:
        value = int(float(t) * mult)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def mines_multiplier(total: int, mines: int, revealed: int) -> float:
    """Fair combinatorial multiplier with a small house edge."""
    if revealed <= 0:
        return 1.0
    safe = total - mines
    if revealed > safe:
        revealed = safe
    fair = math.comb(total, revealed) / math.comb(safe, revealed)
    return round(fair * 0.97, 4)


def tower_multiplier(rows_cleared: int) -> float:
    if rows_cleared <= 0:
        return 1.0
    return round(0.97 * (1.5 ** rows_cleared), 4)


def bank_upgrade_terms(capacity: int) -> tuple[int, int]:
    """(cost, capacity gain) — cost scales with current capacity."""
    level = max(0, (int(capacity) - 5000) // 5000)
    return 2500 * (level + 1), 5000


def _remaining(last: float, cooldown: int) -> float:
    return max(0.0, float(last or 0) + cooldown - time.time())


def _ready_text(last: float, cooldown: int) -> str:
    left = _remaining(last, cooldown)
    return "✅ Ready now" if left <= 0 else f"⏳ {human_duration(left)} left"


async def _check_bet(ctx: commands.Context, bet_text: str) -> int | None:
    eco = ctx.bot.db.eco(ctx.author.id)
    bet = parse_amount(bet_text, int(eco["wallet"]))
    if bet is None:
        await error(ctx, "Give a valid bet amount, e.g. `100`, `1k` or `all`.")
        return None
    if bet < MIN_BET:
        await error(ctx, f"Minimum bet is {fmt_coins(MIN_BET)}.")
        return None
    if bet > MAX_BET:
        await error(ctx, f"Maximum bet is {fmt_coins(MAX_BET)}.")
        return None
    if bet > int(eco["wallet"]):
        await error(ctx, f"You only have {fmt_coins(eco['wallet'])} in your wallet. "
                         "Earn more with `/eco daily` and `/eco bonus`.")
        return None
    return bet


def _record_game(bot, user_id: int, won: bool, profit: int) -> None:
    bot.db.bump_stat(user_id, "games_played")
    if won:
        bot.db.bump_stat(user_id, "games_won")
    if profit > 0:
        bot.db.bump_stat(user_id, "coins_won", profit)
    elif profit < 0:
        bot.db.bump_stat(user_id, "coins_lost", -profit)


def _group_help(ctx: commands.Context, title: str, group: commands.Group) -> discord.Embed:
    lines = [f"`/{c.qualified_name}` — {c.description or ''}" for c in group.commands]
    return make_embed(ctx.bot, ctx.author.id, title, "\n".join(sorted(lines)))


# ------------------------------------------------------------------- views
class CustomizeView(discord.ui.View):
    def __init__(self, cog: "Economy", owner_id: int):
        super().__init__(timeout=180)
        self.cog = cog
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This panel is not yours.", ephemeral=True)
            return False
        return True

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            view=utils.embed_to_layout([self.cog.customize_embed(self.owner_id)], view=self))

    @discord.ui.button(label="Toggle Secret Mode", style=discord.ButtonStyle.primary)
    async def toggle_secret(self, interaction: discord.Interaction, _button: discord.ui.Button):
        db = self.cog.bot.db
        current = bool(db.user(self.owner_id).get("secretmode"))
        db.set_user(self.owner_id, secretmode=0 if current else 1)
        await self._refresh(interaction)

    @discord.ui.button(label="Toggle Footer", style=discord.ButtonStyle.secondary)
    async def toggle_footer(self, interaction: discord.Interaction, _button: discord.ui.Button):
        db = self.cog.bot.db
        current = bool(db.user(self.owner_id).get("footer_enabled", 1))
        db.set_user(self.owner_id, footer_enabled=0 if current else 1)
        await self._refresh(interaction)

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.success)
    async def refresh(self, interaction: discord.Interaction, _button: discord.ui.Button):
        await self._refresh(interaction)


class _MinesTile(discord.ui.Button):
    def __init__(self, index: int):
        super().__init__(label="⬛", style=discord.ButtonStyle.secondary,
                         row=index // 5)
        self.index = index

    async def callback(self, interaction: discord.Interaction):
        await self.view.pick(interaction, self.index)


class MinesView(discord.ui.View):
    """5x5 grid. Discord allows 25 components per message, so the cashout
    button lives on a companion message (MinesControlView)."""

    def __init__(self, cog: "Economy", owner_id: int, bet: int, mines: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.owner_id = owner_id
        self.bet = bet
        self.mine_count = mines
        self.mines = set(random.sample(range(25), mines))
        self.revealed: set[int] = set()
        self.done = False
        self.message: discord.Message | None = None
        self.control_message: discord.Message | None = None
        self.control_view: MinesControlView | None = None
        for i in range(25):
            self.add_item(_MinesTile(i))

    @property
    def multiplier(self) -> float:
        return mines_multiplier(25, self.mine_count, len(self.revealed))

    @property
    def payout(self) -> int:
        return int(self.bet * self.multiplier)

    def embed(self, title: str, note: str = "") -> discord.Embed:
        nxt = mines_multiplier(25, self.mine_count, len(self.revealed) + 1)
        desc = (f"Bet: **{fmt_coins(self.bet)}** • Mines: **{self.mine_count}**\n"
                f"Safe tiles found: **{len(self.revealed)}**\n"
                f"Current multiplier: **{self.multiplier:.2f}x** "
                f"(cash out **{fmt_coins(self.payout)}**)\n"
                f"Next safe tile: **{nxt:.2f}x**")
        if note:
            desc += f"\n\n{note}"
        return make_embed(self.cog.bot, self.owner_id, title, desc)

    def _paint(self, reveal_all: bool = False) -> None:
        for item in self.children:
            if not isinstance(item, _MinesTile):
                continue
            if item.index in self.revealed:
                item.label, item.style, item.disabled = "💎", discord.ButtonStyle.success, True
            elif reveal_all and item.index in self.mines:
                item.label, item.style, item.disabled = "💣", discord.ButtonStyle.danger, True
            elif reveal_all or self.done:
                item.disabled = True

    async def _sync(self, interaction: discord.Interaction | None,
                    title: str, note: str = "", reveal_all: bool = False) -> None:
        self._paint(reveal_all)
        if interaction is not None and not interaction.response.is_done():
            await interaction.response.edit_message(view=utils.embed_to_layout([self.embed(title, note)], view=self))
        elif self.message is not None:
            try:
                await self.message.edit(view=utils.embed_to_layout([self.embed(title, note)], view=self))
            except discord.HTTPException:
                pass
        if self.control_view is not None:
            self.control_view.refresh_label()
        if self.control_message is not None:
            try:
                await self.control_message.edit(
                    content=("💰 Cash out any time with the button below."
                             if not self.done else "Game finished."),
                    view=self.control_view)
            except discord.HTTPException:
                pass

    async def pick(self, interaction: discord.Interaction, index: int) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This game is not yours.", ephemeral=True)
            return
        if self.done or index in self.revealed:
            await interaction.response.defer()
            return
        if index in self.mines:
            self.done = True
            _record_game(self.cog.bot, self.owner_id, False, -self.bet)
            await self._sync(interaction, "💣 Boom! Mine hit",
                             f"You lost **{fmt_coins(self.bet)}**.", reveal_all=True)
            self.stop()
            return
        self.revealed.add(index)
        if len(self.revealed) >= 25 - self.mine_count:
            await self._settle(interaction, "🏆 Board cleared!")
            return
        await self._sync(interaction, "💣 Mines")

    async def _settle(self, interaction: discord.Interaction | None, title: str) -> None:
        if self.done:
            return
        self.done = True
        payout = self.payout
        self.cog.bot.db.add_coins(self.owner_id, payout)
        _record_game(self.cog.bot, self.owner_id, payout > self.bet, payout - self.bet)
        await self._sync(interaction, title,
                         f"Cashed out **{fmt_coins(payout)}** "
                         f"({self.multiplier:.2f}x on {fmt_coins(self.bet)}).",
                         reveal_all=True)
        self.stop()

    async def cashout(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This game is not yours.", ephemeral=True)
            return
        await interaction.response.defer()
        await self._settle(None, "💰 Cashed out")

    async def on_timeout(self) -> None:
        if not self.done:
            await self._settle(None, "⏰ Mines timed out — auto cashout")


class MinesControlView(discord.ui.View):
    def __init__(self, game: MinesView):
        super().__init__(timeout=300)
        self.game = game
        self.cashout_button.label = f"Cash Out {fmt_coins(game.payout)}"

    def refresh_label(self) -> None:
        self.cashout_button.label = f"Cash Out {fmt_coins(self.game.payout)}"
        self.cashout_button.disabled = self.game.done

    @discord.ui.button(label="Cash Out", style=discord.ButtonStyle.success)
    async def cashout_button(self, interaction: discord.Interaction, _button: discord.ui.Button):
        await self.game.cashout(interaction)


class _TowerTile(discord.ui.Button):
    def __init__(self, index: int):
        super().__init__(label="🟦", style=discord.ButtonStyle.primary, row=0)
        self.index = index

    async def callback(self, interaction: discord.Interaction):
        await self.view.pick(interaction, self.index)


class TowerView(discord.ui.View):
    ROWS = 8
    TILES = 3

    def __init__(self, cog: "Economy", owner_id: int, bet: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.owner_id = owner_id
        self.bet = bet
        self.dragons = [random.randrange(self.TILES) for _ in range(self.ROWS)]
        self.cleared = 0
        self.done = False
        self.message: discord.Message | None = None
        for i in range(self.TILES):
            self.add_item(_TowerTile(i))
        self.cashout_button.label = f"Cash Out {fmt_coins(self.payout)}"

    @property
    def multiplier(self) -> float:
        return tower_multiplier(self.cleared)

    @property
    def payout(self) -> int:
        return int(self.bet * self.multiplier)

    def embed(self, title: str, note: str = "", reveal: bool = False) -> discord.Embed:
        rows = []
        for r in range(self.ROWS - 1, -1, -1):
            if r < self.cleared:
                cells = ["🐉" if c == self.dragons[r] else "🟩" for c in range(self.TILES)]
            elif r == self.cleared and not self.done:
                cells = ["❓"] * self.TILES
            elif reveal:
                cells = ["🐉" if c == self.dragons[r] else "⬛" for c in range(self.TILES)]
            else:
                cells = ["⬛"] * self.TILES
            rows.append("".join(cells) + f"  {tower_multiplier(r + 1):.2f}x")
        desc = "\n".join(rows)
        desc += (f"\n\nBet: **{fmt_coins(self.bet)}** • Rows cleared: "
                 f"**{self.cleared}/{self.ROWS}**\n"
                 f"Current: **{self.multiplier:.2f}x** = **{fmt_coins(self.payout)}**")
        if note:
            desc += f"\n\n{note}"
        return make_embed(self.cog.bot, self.owner_id, title, desc)

    def _finish_buttons(self) -> None:
        for item in self.children:
            item.disabled = True

    async def pick(self, interaction: discord.Interaction, index: int) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This game is not yours.", ephemeral=True)
            return
        if self.done:
            await interaction.response.defer()
            return
        if index == self.dragons[self.cleared]:
            self.done = True
            self._finish_buttons()
            _record_game(self.cog.bot, self.owner_id, False, -self.bet)
            await interaction.response.edit_message(
                view=utils.embed_to_layout([self.embed(
                    "🐉 The dragon got you!",
                    f"You lost **{fmt_coins(self.bet)}** on row "
                    f"{self.cleared + 1}.", reveal=True)], view=self))
            self.stop()
            return
        self.cleared += 1
        if self.cleared >= self.ROWS:
            await self._settle(interaction, "🏆 Tower conquered!")
            return
        self.cashout_button.label = f"Cash Out {fmt_coins(self.payout)}"
        await interaction.response.edit_message(
            view=utils.embed_to_layout([self.embed(
                "🐉 Dragon Tower", "Safe! Pick a tile on the next row, "
                "or cash out.")], view=self))

    async def _settle(self, interaction: discord.Interaction | None, title: str) -> None:
        if self.done:
            return
        self.done = True
        self._finish_buttons()
        payout = self.payout
        self.cog.bot.db.add_coins(self.owner_id, payout)
        _record_game(self.cog.bot, self.owner_id, payout > self.bet, payout - self.bet)
        embed = self.embed(title, f"Cashed out **{fmt_coins(payout)}** "
                           f"({self.multiplier:.2f}x).", reveal=True)
        if interaction is not None and not interaction.response.is_done():
            await interaction.response.edit_message(view=utils.embed_to_layout([embed], view=self))
        elif self.message is not None:
            try:
                await self.message.edit(view=utils.embed_to_layout([embed], view=self))
            except discord.HTTPException:
                pass
        self.stop()

    @discord.ui.button(label="Cash Out", style=discord.ButtonStyle.success, row=1)
    async def cashout_button(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This game is not yours.", ephemeral=True)
            return
        await self._settle(interaction, "💰 Cashed out")

    async def on_timeout(self) -> None:
        if not self.done:
            await self._settle(None, "⏰ Tower timed out — auto cashout")


class WagerRpsView(discord.ui.View):
    """Challenger escrowed up front; opponent escrows on accept."""

    def __init__(self, cog: "Economy", challenger: discord.abc.User,
                 opponent: discord.abc.User, bet: int):
        super().__init__(timeout=180)
        self.cog = cog
        self.challenger = challenger
        self.opponent = opponent
        self.bet = bet
        self.accepted = False
        self.done = False
        self.picks: dict[int, str] = {}
        self.message: discord.Message | None = None
        self._build_accept()

    def _build_accept(self) -> None:
        self.clear_items()
        accept = discord.ui.Button(label="Accept & Play", style=discord.ButtonStyle.success)
        decline = discord.ui.Button(label="Decline", style=discord.ButtonStyle.danger)
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        accept.callback = self._accept
        decline.callback = self._decline
        cancel.callback = self._cancel
        for b in (accept, decline, cancel):
            self.add_item(b)

    def _build_picks(self) -> None:
        self.clear_items()
        for label, value in (("🪨 Rock", "rock"), ("📄 Paper", "paper"),
                             ("✂️ Scissors", "scissors")):
            button = discord.ui.Button(label=label, style=discord.ButtonStyle.primary)

            async def _pick(interaction: discord.Interaction, v=value):
                await self._choose(interaction, v)

            button.callback = _pick
            self.add_item(button)

    def embed(self, title: str, note: str = "") -> discord.Embed:
        desc = (f"{self.challenger.mention} vs {self.opponent.mention}\n"
                f"Pot: **{fmt_coins(self.bet * 2)}** "
                f"({fmt_coins(self.bet)} each, held in escrow)")
        if note:
            desc += f"\n\n{note}"
        return make_embed(self.cog.bot, self.challenger.id, title, desc)

    async def _finish(self, interaction: discord.Interaction | None,
                      title: str, note: str) -> None:
        if self.done:
            return
        self.done = True
        for item in self.children:
            item.disabled = True
        embed = self.embed(title, note)
        if interaction is not None and not interaction.response.is_done():
            await interaction.response.edit_message(view=utils.embed_to_layout([embed], view=self))
        elif self.message is not None:
            try:
                await self.message.edit(view=utils.embed_to_layout([embed], view=self))
            except discord.HTTPException:
                pass
        self.stop()

    def _refund(self) -> None:
        self.cog.bot.db.add_coins(self.challenger.id, self.bet)
        if self.accepted:
            self.cog.bot.db.add_coins(self.opponent.id, self.bet)

    async def _accept(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message(
                "Only the challenged user can accept.", ephemeral=True)
            return
        eco = self.cog.bot.db.eco(self.opponent.id)
        if int(eco["wallet"]) < self.bet:
            await interaction.response.send_message(
                f"You need {fmt_coins(self.bet)} in your wallet to accept.",
                ephemeral=True)
            return
        self.cog.bot.db.add_coins(self.opponent.id, -self.bet)
        self.accepted = True
        self._build_picks()
        await interaction.response.edit_message(
            view=utils.embed_to_layout([self.embed(
                "✂️ Wager RPS",
                "Both players: pick rock, paper or scissors!")], view=self))

    async def _decline(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message(
                "Only the challenged user can decline.", ephemeral=True)
            return
        self._refund()
        await self._finish(interaction, "✂️ Wager declined",
                           f"{self.opponent.mention} declined. "
                           f"{fmt_coins(self.bet)} refunded to {self.challenger.mention}.")

    async def _cancel(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.challenger.id or self.accepted:
            await interaction.response.send_message(
                "Only the challenger can cancel before it is accepted.", ephemeral=True)
            return
        self._refund()
        await self._finish(interaction, "✂️ Wager cancelled",
                           f"{fmt_coins(self.bet)} refunded to {self.challenger.mention}.")

    async def _choose(self, interaction: discord.Interaction, value: str) -> None:
        if interaction.user.id not in (self.challenger.id, self.opponent.id):
            await interaction.response.send_message("You are not in this wager.",
                                                    ephemeral=True)
            return
        if self.done:
            await interaction.response.defer()
            return
        if interaction.user.id in self.picks:
            await interaction.response.send_message("You already picked!", ephemeral=True)
            return
        self.picks[interaction.user.id] = value
        if len(self.picks) < 2:
            await interaction.response.send_message(
                f"You picked **{value}**. Waiting for your opponent…", ephemeral=True)
            return
        a = self.picks[self.challenger.id]
        b = self.picks[self.opponent.id]
        beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
        show = (f"{self.challenger.mention} picked **{a}** • "
                f"{self.opponent.mention} picked **{b}**")
        if a == b:
            self._refund()
            await interaction.response.defer()
            await self._finish(None, "🤝 Draw", show + "\nBoth refunded.")
            return
        winner = self.challenger if beats[a] == b else self.opponent
        loser = self.opponent if winner is self.challenger else self.challenger
        self.cog.bot.db.add_coins(winner.id, self.bet * 2)
        _record_game(self.cog.bot, winner.id, True, self.bet)
        _record_game(self.cog.bot, loser.id, False, -self.bet)
        await interaction.response.defer()
        await self._finish(None, "🏆 Wager result",
                           show + f"\n{winner.mention} wins **{fmt_coins(self.bet * 2)}**!")

    async def on_timeout(self) -> None:
        if not self.done:
            self._refund()
            await self._finish(None, "⏰ Wager timed out",
                               "Escrowed coins were refunded to both players.")


# --------------------------------------------------------------------- cog
class Economy(commands.Cog):
    category = "Economy"

    def __init__(self, bot):
        self.bot = bot

    # ------------------------------------------------------------- bank
    @hybrid_group(name="bank", description="Bank: deposit, withdraw, interest, upgrade")
    async def bank(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "🏦 Bank", self.bank))

    @bank.command(name="deposit", description="Deposit coins into your bank")
    @app_commands.describe(amount="Amount to deposit, or 'all'")
    async def bank_deposit(self, ctx: commands.Context, amount: str):
        eco = self.bot.db.eco(ctx.author.id)
        value = parse_amount(amount, int(eco["wallet"]))
        if value is None or value <= 0:
            return await error(ctx, "Give a valid amount, e.g. `100` or `all`.")
        room = int(eco["bank_capacity"]) - int(eco["bank"])
        if room <= 0:
            return await error(ctx, "Your bank is full. Use `/bank upgrade` for more space.")
        value = min(value, int(eco["wallet"]), room)
        if value <= 0:
            return await error(ctx, "You have no coins in your wallet to deposit.")
        self.bot.db.set_eco(ctx.author.id, wallet=int(eco["wallet"]) - value,
                            bank=int(eco["bank"]) + value)
        await ok(ctx, "🏦 Deposited",
                 f"Deposited **{fmt_coins(value)}**.\n"
                 f"Wallet: **{fmt_coins(int(eco['wallet']) - value)}** • "
                 f"Bank: **{fmt_coins(int(eco['bank']) + value)}** / "
                 f"{fmt_coins(eco['bank_capacity'])}")

    @bank.command(name="withdraw", description="Withdraw coins from your bank")
    @app_commands.describe(amount="Amount to withdraw, or 'all'")
    async def bank_withdraw(self, ctx: commands.Context, amount: str):
        eco = self.bot.db.eco(ctx.author.id)
        value = parse_amount(amount, int(eco["bank"]))
        if value is None or value <= 0:
            return await error(ctx, "Give a valid amount, e.g. `100` or `all`.")
        value = min(value, int(eco["bank"]))
        if value <= 0:
            return await error(ctx, "Your bank is empty.")
        self.bot.db.set_eco(ctx.author.id, wallet=int(eco["wallet"]) + value,
                            bank=int(eco["bank"]) - value)
        await ok(ctx, "🏦 Withdrawn",
                 f"Withdrew **{fmt_coins(value)}**.\n"
                 f"Wallet: **{fmt_coins(int(eco['wallet']) + value)}** • "
                 f"Bank: **{fmt_coins(int(eco['bank']) - value)}** / "
                 f"{fmt_coins(eco['bank_capacity'])}")

    @bank.command(name="interest", description="Claim weekly bank interest (100 per 1000 banked)")
    async def bank_interest(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        left = _remaining(eco["last_interest"], INTEREST_COOLDOWN)
        if left > 0:
            return await error(ctx, f"Interest is weekly. Next claim in "
                                    f"**{human_duration(left)}**.")
        gain = (int(eco["bank"]) // 1000) * 100
        if gain <= 0:
            return await error(ctx, "You need at least **1,000 coins** in your bank to earn "
                                    "interest (100 coins per 1,000 banked, weekly).")
        room = max(0, int(eco["bank_capacity"]) - int(eco["bank"]))
        to_bank = min(gain, room)
        self.bot.db.set_eco(ctx.author.id, bank=int(eco["bank"]) + to_bank,
                            wallet=int(eco["wallet"]) + (gain - to_bank),
                            last_interest=time.time())
        note = "" if to_bank == gain else " (overflow went to your wallet — bank was full)"
        await ok(ctx, "🏦 Interest claimed",
                 f"You earned **{fmt_coins(gain)}** interest{note}.\n"
                 f"Bank: **{fmt_coins(int(eco['bank']) + to_bank)}** / "
                 f"{fmt_coins(eco['bank_capacity'])}")

    @bank.command(name="upgrade", description="Upgrade bank capacity (cost scales up)")
    async def bank_upgrade(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        cost, gain = bank_upgrade_terms(int(eco["bank_capacity"]))
        if int(eco["wallet"]) < cost:
            return await error(ctx, f"Next upgrade costs **{fmt_coins(cost)}** "
                                    f"(+{fmt_coins(gain)} capacity). "
                                    f"Your wallet: {fmt_coins(eco['wallet'])}.")
        self.bot.db.set_eco(ctx.author.id, wallet=int(eco["wallet"]) - cost,
                            bank_capacity=int(eco["bank_capacity"]) + gain)
        await ok(ctx, "🏦 Bank upgraded",
                 f"Paid **{fmt_coins(cost)}**. Capacity is now "
                 f"**{fmt_coins(int(eco['bank_capacity']) + gain)}**.")

    # -------------------------------------------------------- customize
    def customize_embed(self, user_id: int) -> discord.Embed:
        u = self.bot.db.user(user_id)
        premium = self.bot.db.is_premium(user_id)
        color = (u.get("color") or "").strip()
        footer_text = (u.get("footer_text") or "").strip()
        lines = [
            f"**Secret mode:** {'on (replies hidden)' if u.get('secretmode') else 'off'}",
            f"**Footer:** {'on' if u.get('footer_enabled', 1) else 'off'}"
            + (f" — `{footer_text}`" if footer_text else f" — `{settings.footer}`"),
            f"**Embed color:** `{color}`" if color else "**Embed color:** default",
            f"**Timezone:** `{u.get('timezone') or 'UTC'}`",
            f"**Premium:** {'yes 👑' if premium else 'no'}",
            "",
            "Use the buttons to toggle secret mode / footer.",
            "Premium: `/config footer text`, `/config set color`. "
            "Also see `/config secretmode`.",
        ]
        return make_embed(self.bot, user_id, "🎨 Your settings", "\n".join(lines))

    @hybrid_group(name="customize", description="Customize your bot settings")
    async def customize(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "🎨 Customize", self.customize))

    @customize.command(name="settings", description="View and toggle your user settings")
    async def customize_settings(self, ctx: commands.Context):
        await reply(ctx, embed=self.customize_embed(ctx.author.id),
                    view=CustomizeView(self, ctx.author.id))

    # -------------------------------------------------------------- eco
    @hybrid_group(name="eco", description="Economy: coins, games and rewards")
    async def eco(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "💰 Economy", self.eco))

    @eco.command(name="wallet", description="View your wallet and bank balance")
    async def eco_wallet(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        cost, gain = bank_upgrade_terms(int(eco["bank_capacity"]))
        await reply(ctx, embed=make_embed(
            self.bot, ctx.author.id, "👛 Wallet",
            f"Wallet: **{fmt_coins(eco['wallet'])}**\n"
            f"Bank: **{fmt_coins(eco['bank'])}** / {fmt_coins(eco['bank_capacity'])}\n"
            f"Total: **{fmt_coins(int(eco['wallet']) + int(eco['bank']))}**\n"
            f"Next bank upgrade: {fmt_coins(cost)} (+{fmt_coins(gain)} capacity)"))

    @eco.command(name="daily", description="Claim your daily coins")
    async def eco_daily(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        left = _remaining(eco["last_daily"], DAILY_COOLDOWN)
        if left > 0:
            return await error(ctx, f"Daily already claimed. Come back in "
                                    f"**{human_duration(left)}**.")
        amount = random.randint(500, 1000)
        if self.bot.db.is_premium(ctx.author.id):
            amount *= 2
        self.bot.db.set_eco(ctx.author.id, last_daily=time.time())
        balance = self.bot.db.add_coins(ctx.author.id, amount)
        self.bot.db.bump_stat(ctx.author.id, "dailies_claimed")
        await ok(ctx, "📅 Daily claimed",
                 f"You received **{fmt_coins(amount)}**"
                 f"{' (Premium 2x 👑)' if self.bot.db.is_premium(ctx.author.id) else ''}.\n"
                 f"Wallet: **{fmt_coins(balance)}**")

    @eco.command(name="bonus", description="Claim a random bonus (6h cooldown)")
    async def eco_bonus(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        left = _remaining(eco["last_bonus"], BONUS_COOLDOWN)
        if left > 0:
            return await error(ctx, f"Bonus is on cooldown. Try again in "
                                    f"**{human_duration(left)}**.")
        amount = random.randint(100, 750)
        if self.bot.db.is_premium(ctx.author.id):
            amount *= 2
        self.bot.db.set_eco(ctx.author.id, last_bonus=time.time())
        balance = self.bot.db.add_coins(ctx.author.id, amount)
        await ok(ctx, "🎁 Bonus claimed",
                 f"You received **{fmt_coins(amount)}**.\nWallet: **{fmt_coins(balance)}**")

    @eco.command(name="joinbonus", description="Claim your one-time join bonus")
    async def eco_joinbonus(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        if int(eco.get("joinbonus") or 0):
            return await error(ctx, "You already claimed your one-time join bonus.")
        self.bot.db.set_eco(ctx.author.id, joinbonus=1)
        balance = self.bot.db.add_coins(ctx.author.id, JOINBONUS_AMOUNT)
        await ok(ctx, "🎉 Join bonus",
                 f"Welcome to {settings.bot_name}! You received "
                 f"**{fmt_coins(JOINBONUS_AMOUNT)}**.\nWallet: **{fmt_coins(balance)}**")

    @eco.command(name="cooldowns", description="Check your economy cooldowns")
    async def eco_cooldowns(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        await reply(ctx, embed=make_embed(
            self.bot, ctx.author.id, "⏰ Cooldowns",
            f"**Daily:** {_ready_text(eco['last_daily'], DAILY_COOLDOWN)}\n"
            f"**Bonus:** {_ready_text(eco['last_bonus'], BONUS_COOLDOWN)}\n"
            f"**Bank interest:** {_ready_text(eco['last_interest'], INTEREST_COOLDOWN)}\n"
            f"**Join bonus:** {'claimed ✅' if eco.get('joinbonus') else '✅ Ready now'}"))

    @eco.command(name="leaderboard", description="Top 10 richest users (wallet + bank)")
    async def eco_leaderboard(self, ctx: commands.Context):
        rows = self.bot.db.query(
            "SELECT user_id, wallet, bank, (wallet + bank) AS total FROM economy "
            "ORDER BY total DESC LIMIT 10")
        if not rows:
            return await error(ctx, "Nobody has any coins yet. Be the first with `/eco daily`!")
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, row in enumerate(rows):
            rank = medals[i] if i < 3 else f"**{i + 1}.**"
            lines.append(f"{rank} <@{row['user_id']}> — **{fmt_coins(row['total'])}** "
                         f"(wallet {fmt_coins(row['wallet'])}, bank {fmt_coins(row['bank'])})")
        await reply(ctx, embed=make_embed(self.bot, ctx.author.id,
                                          "🏆 Economy leaderboard", "\n".join(lines)))

    @eco.command(name="stats", description="View your economy stats")
    async def eco_stats(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        stats = self.bot.db.eco_stats(ctx.author.id)
        premium = self.bot.db.is_premium(ctx.author.id)
        lines = [
            f"Wallet: **{fmt_coins(eco['wallet'])}** • Bank: **{fmt_coins(eco['bank'])}** "
            f"/ {fmt_coins(eco['bank_capacity'])}",
            f"Total: **{fmt_coins(int(eco['wallet']) + int(eco['bank']))}**",
            f"Premium: **{'yes 👑' if premium else 'no'}**",
            f"Games played: **{stats.get('games_played', 0):,}** • "
            f"won: **{stats.get('games_won', 0):,}**",
            f"Coins won: **{fmt_coins(stats.get('coins_won', 0))}** • "
            f"lost: **{fmt_coins(stats.get('coins_lost', 0))}**",
            f"Dailies claimed: **{stats.get('dailies_claimed', 0):,}**",
            f"Transferred out: **{fmt_coins(stats.get('transferred_out', 0))}** • "
            f"received: **{fmt_coins(stats.get('transferred_in', 0))}**",
        ]
        await reply(ctx, embed=make_embed(self.bot, ctx.author.id,
                                          "📊 Economy stats", "\n".join(lines)))

    @eco.command(name="transfer", description="Transfer coins to another user")
    @app_commands.describe(user="User to send coins to", amount="Amount, or 'all'")
    async def eco_transfer(self, ctx: commands.Context, user: discord.User, amount: str):
        if user.id == ctx.author.id:
            return await error(ctx, "You can't transfer coins to yourself.")
        if user.bot:
            return await error(ctx, "You can't transfer coins to a bot.")
        eco = self.bot.db.eco(ctx.author.id)
        value = parse_amount(amount, int(eco["wallet"]))
        if value is None or value <= 0:
            return await error(ctx, "Give a valid amount, e.g. `100` or `all`.")
        if value > int(eco["wallet"]):
            return await error(ctx, f"You only have {fmt_coins(eco['wallet'])} in your wallet.")
        self.bot.db.add_coins(ctx.author.id, -value)
        self.bot.db.add_coins(user.id, value)
        self.bot.db.bump_stat(ctx.author.id, "transferred_out", value)
        self.bot.db.bump_stat(user.id, "transferred_in", value)
        await ok(ctx, "💸 Transfer complete",
                 f"Sent **{fmt_coins(value)}** to {user.mention}.")

    @eco.command(name="coinflip", description="Bet on heads or tails")
    @app_commands.describe(bet="Bet amount, or 'all'", choice="heads or tails")
    @app_commands.choices(choice=[
        app_commands.Choice(name="heads", value="heads"),
        app_commands.Choice(name="tails", value="tails"),
    ])
    async def eco_coinflip(self, ctx: commands.Context, bet: str, choice: str):
        choice = choice.strip().lower()
        if choice not in ("heads", "tails"):
            return await error(ctx, "Pick `heads` or `tails`.")
        value = await _check_bet(ctx, bet)
        if value is None:
            return
        self.bot.db.add_coins(ctx.author.id, -value)
        result = random.choice(["heads", "tails"])
        emoji = "🪙" if result == "heads" else "🌙"
        if result == choice:
            balance = self.bot.db.add_coins(ctx.author.id, value * 2)
            _record_game(self.bot, ctx.author.id, True, value)
            await ok(ctx, f"{emoji} It's {result}!",
                     f"You won **{fmt_coins(value * 2)}** "
                     f"(+{fmt_coins(value)} profit).\nWallet: **{fmt_coins(balance)}**")
        else:
            _record_game(self.bot, ctx.author.id, False, -value)
            balance = self.bot.db.eco(ctx.author.id)["wallet"]
            await reply(ctx, embed=make_embed(
                self.bot, ctx.author.id, f"{emoji} It's {result}!",
                f"You picked {choice} and lost **{fmt_coins(value)}**.\n"
                f"Wallet: **{fmt_coins(balance)}**", color=discord.Color.red()))

    @eco.command(name="rps", description="Rock paper scissors against the bot, for coins")
    @app_commands.describe(bet="Bet amount, or 'all'", choice="rock, paper or scissors")
    @app_commands.choices(choice=[
        app_commands.Choice(name="rock", value="rock"),
        app_commands.Choice(name="paper", value="paper"),
        app_commands.Choice(name="scissors", value="scissors"),
    ])
    async def eco_rps(self, ctx: commands.Context, bet: str, choice: str):
        choice = choice.strip().lower()
        if choice not in ("rock", "paper", "scissors"):
            return await error(ctx, "Pick `rock`, `paper` or `scissors`.")
        value = await _check_bet(ctx, bet)
        if value is None:
            return
        self.bot.db.add_coins(ctx.author.id, -value)
        bot_choice = random.choice(["rock", "paper", "scissors"])
        icons = {"rock": "🪨", "paper": "📄", "scissors": "✂️"}
        beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
        show = (f"You: {icons[choice]} **{choice}** • "
                f"{settings.bot_name}: {icons[bot_choice]} **{bot_choice}**")
        if choice == bot_choice:
            balance = self.bot.db.add_coins(ctx.author.id, value)
            _record_game(self.bot, ctx.author.id, False, 0)
            await ok(ctx, "🤝 Draw", show + f"\nBet refunded. Wallet: **{fmt_coins(balance)}**")
        elif beats[choice] == bot_choice:
            balance = self.bot.db.add_coins(ctx.author.id, value * 2)
            _record_game(self.bot, ctx.author.id, True, value)
            await ok(ctx, "🏆 You win!", show + f"\nYou won **{fmt_coins(value * 2)}**.\n"
                     f"Wallet: **{fmt_coins(balance)}**")
        else:
            _record_game(self.bot, ctx.author.id, False, -value)
            balance = self.bot.db.eco(ctx.author.id)["wallet"]
            await reply(ctx, embed=make_embed(
                self.bot, ctx.author.id, "💀 You lose",
                show + f"\nYou lost **{fmt_coins(value)}**.\n"
                f"Wallet: **{fmt_coins(balance)}**", color=discord.Color.red()))

    @eco.command(name="mines", description="Mines: reveal safe tiles, avoid the mines, cash out")
    @app_commands.describe(bet="Bet amount, or 'all'",
                           mines="How many mines on the 5x5 board (1-24, default 3)")
    async def eco_mines(self, ctx: commands.Context, bet: str, mines: int = 3):
        if not 1 <= mines <= 24:
            return await error(ctx, "Mines must be between 1 and 24.")
        value = await _check_bet(ctx, bet)
        if value is None:
            return
        self.bot.db.add_coins(ctx.author.id, -value)
        game = MinesView(self, ctx.author.id, value, mines)
        control = MinesControlView(game)
        game.control_view = control
        game.message = await reply(ctx, embed=game.embed("💣 Mines"), view=game)
        game.control_message = await reply(
            ctx, content="💰 Cash out any time with the button below.", view=control)

    @eco.command(name="tower", description="Dragon Tower: climb 8 rows, dodge the dragon")
    @app_commands.describe(bet="Bet amount, or 'all'")
    async def eco_tower(self, ctx: commands.Context, bet: str):
        value = await _check_bet(ctx, bet)
        if value is None:
            return
        self.bot.db.add_coins(ctx.author.id, -value)
        game = TowerView(self, ctx.author.id, value)
        game.message = await reply(
            ctx, embed=game.embed("🐉 Dragon Tower",
                                  "Pick a tile on the bottom row. One tile per row "
                                  "hides a dragon!"), view=game)

    @eco.command(name="monthlypremium",
                 description=f"Convert {MONTHLY_PREMIUM_PRICE:,} coins into 30 days Premium")
    async def eco_monthlypremium(self, ctx: commands.Context):
        if self.bot.db.user(ctx.author.id).get("premium_lifetime"):
            return await error(ctx, "You already have lifetime Premium 👑")
        eco = self.bot.db.eco(ctx.author.id)
        if int(eco["wallet"]) < MONTHLY_PREMIUM_PRICE:
            return await error(ctx, f"30 days of Premium costs "
                                    f"**{fmt_coins(MONTHLY_PREMIUM_PRICE)}**. "
                                    f"Your wallet: {fmt_coins(eco['wallet'])}.")
        self.bot.db.add_coins(ctx.author.id, -MONTHLY_PREMIUM_PRICE)
        until = self.bot.db.grant_premium(ctx.author.id, days=30,
                                          detail="eco monthlypremium")
        await ok(ctx, "👑 Premium activated",
                 f"Paid **{fmt_coins(MONTHLY_PREMIUM_PRICE)}** for 30 days of Premium.\n"
                 f"Premium until <t:{int(until)}:F> (<t:{int(until)}:R>).")

    # ------------------------------------------------------------ gifts
    @hybrid_group(name="gifts", description="Premium gift codes")
    async def gifts(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "🎁 Gifts", self.gifts))

    @gifts.command(name="buy", description=f"Buy a 30-day Premium gift code for {GIFT_PRICE:,} coins")
    async def gifts_buy(self, ctx: commands.Context):
        eco = self.bot.db.eco(ctx.author.id)
        if int(eco["wallet"]) < GIFT_PRICE:
            return await error(ctx, f"A gift code costs **{fmt_coins(GIFT_PRICE)}**. "
                                    f"Your wallet: {fmt_coins(eco['wallet'])}.")
        code = "FERY-" + "-".join(
            "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4))
            for _ in range(3))
        self.bot.db.add_coins(ctx.author.id, -GIFT_PRICE)
        self.bot.db.execute(
            "INSERT INTO gift_keys(key, created_by, duration_days, lifetime, note, created_at) "
            "VALUES(?,?,30,0,?,?)", (code, ctx.author.id, "gifts buy", time.time()))
        dm_sent = True
        try:
            await ctx.author.send(view=utils.embed_to_layout([make_embed(
                self.bot, ctx.author.id, "🎁 Your Premium gift code",
                f"`{code}`\n\nRedeem with `/gifts redeem code:{code}` "
                f"(30 days Premium). Keep it secret — anyone with the code can redeem it.")]))
        except discord.HTTPException:
            dm_sent = False
        if dm_sent:
            await ok(ctx, "🎁 Gift code bought",
                     f"Paid **{fmt_coins(GIFT_PRICE)}**. Your 30-day Premium gift code "
                     "was sent to your DMs. Check `/gifts inventory` any time.")
        else:
            await reply(ctx, embed=make_embed(
                self.bot, ctx.author.id, "🎁 Gift code bought",
                f"Paid **{fmt_coins(GIFT_PRICE)}**. I couldn't DM you, so here is your "
                f"code (only you can see this):\n`{code}`\n"
                f"Redeem with `/gifts redeem`.", color=discord.Color.green()),
                ephemeral=True)

    @gifts.command(name="inventory", description="Gift codes you bought or redeemed")
    async def gifts_inventory(self, ctx: commands.Context):
        rows = self.bot.db.query(
            "SELECT * FROM gift_keys WHERE created_by=? OR redeemed_by=? "
            "ORDER BY created_at DESC LIMIT 20", (ctx.author.id, ctx.author.id))
        if not rows:
            return await reply(ctx, embed=make_embed(
                self.bot, ctx.author.id, "🎁 Gift inventory",
                "No gift codes yet. Buy one with `/gifts buy`."), ephemeral=True)
        lines = []
        for row in rows:
            if row["revoked"]:
                status = "revoked ❌"
            elif row["redeemed_by"]:
                status = (f"redeemed by <@{row['redeemed_by']}> "
                          f"<t:{int(row['redeemed_at'])}:R>")
            else:
                status = "unused ✅"
            kind = "lifetime" if row["lifetime"] else f"{row['duration_days']} days"
            mine = "bought" if row["created_by"] == ctx.author.id else "redeemed by you"
            lines.append(f"`{row['key']}` — {kind} Premium, {status} ({mine})")
        await reply(ctx, embed=make_embed(self.bot, ctx.author.id, "🎁 Gift inventory",
                                          "\n".join(lines)), ephemeral=True)

    @gifts.command(name="redeem", description="Redeem a Premium gift code")
    @app_commands.describe(code="The gift code, e.g. FERY-XXXX-XXXX-XXXX")
    async def gifts_redeem(self, ctx: commands.Context, code: str):
        code = code.strip().upper()
        row = self.bot.db.one("SELECT * FROM gift_keys WHERE key=?", (code,))
        if not row:
            return await error(ctx, "That code doesn't exist. Check for typos.")
        if row["revoked"]:
            return await error(ctx, "That code was revoked.")
        if row["redeemed_by"]:
            return await error(ctx, "That code was already redeemed.")
        self.bot.db.execute(
            "UPDATE gift_keys SET redeemed_by=?, redeemed_at=? WHERE key=?",
            (ctx.author.id, time.time(), code))
        if row["lifetime"]:
            self.bot.db.grant_premium(ctx.author.id, lifetime=True, detail="gift redeem")
            await ok(ctx, "👑 Lifetime Premium!",
                     "Gift redeemed — you now have lifetime Premium.")
        else:
            until = self.bot.db.grant_premium(ctx.author.id,
                                              days=int(row["duration_days"]),
                                              detail="gift redeem")
            await ok(ctx, "👑 Premium activated",
                     f"Gift redeemed for **{row['duration_days']} days** of Premium.\n"
                     f"Premium until <t:{int(until)}:F> (<t:{int(until)}:R>).")

    # ------------------------------------------------------------- juul
    def _juul(self, user_id: int) -> dict:
        try:
            data = json.loads(self.bot.db.eco(user_id).get("juul") or "{}")
        except Exception:
            data = {}
        data.setdefault("battery", 100)
        data.setdefault("name", "My Juul")
        data.setdefault("skin", "classic black")
        data.setdefault("flavor", "mint")
        data.setdefault("hits", 0)
        data.setdefault("charges", 0)
        return data

    def _save_juul(self, user_id: int, data: dict) -> None:
        self.bot.db.set_eco(user_id, juul=json.dumps(data))

    def _juul_embed(self, user_id: int, title: str, note: str = "") -> discord.Embed:
        j = self._juul(user_id)
        battery = max(0, min(100, int(j["battery"])))
        bar = "█" * (battery // 10) + "░" * (10 - battery // 10)
        desc = (f"**{j['name']}** ({j['skin']})\n"
                f"Flavor: **{j['flavor']}**\n"
                f"Battery: `{bar}` **{battery}%**\n"
                f"Total hits: **{int(j['hits']):,}** • Charges: **{int(j['charges']):,}**")
        if note:
            desc += f"\n\n{note}"
        return make_embed(self.bot, user_id, title, desc)

    @hybrid_group(name="juul", description="Your virtual juul: charge, customize, flavor, hit")
    async def juul(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "🔋 Juul", self.juul))

    @juul.command(name="stats", description="View your virtual juul")
    async def juul_stats(self, ctx: commands.Context):
        await reply(ctx, embed=self._juul_embed(ctx.author.id, "🔋 Your juul"))

    @juul.command(name="charge", description="Charge your virtual juul to 100%")
    async def juul_charge(self, ctx: commands.Context):
        j = self._juul(ctx.author.id)
        if int(j["battery"]) >= 100:
            return await reply(ctx, embed=self._juul_embed(
                ctx.author.id, "🔋 Already full", "Battery is already at 100%."))
        j["battery"] = 100
        j["charges"] = int(j["charges"]) + 1
        self._save_juul(ctx.author.id, j)
        await reply(ctx, embed=self._juul_embed(
            ctx.author.id, "🔋 Charged", "Fully charged and ready to go."))

    @juul.command(name="hit", description="Take a virtual hit (drains battery)")
    async def juul_hit(self, ctx: commands.Context):
        j = self._juul(ctx.author.id)
        if int(j["battery"]) <= 0:
            return await error(ctx, "Battery is dead. Charge it with `/juul charge`.")
        drain = random.randint(5, 12)
        j["battery"] = max(0, int(j["battery"]) - drain)
        j["hits"] = int(j["hits"]) + 1
        self._save_juul(ctx.author.id, j)
        puffs = random.choice(["💨 *puff*", "💨 *smooth cloud*", "💨 *tiny cloud*",
                               "💨 *big cloud*"])
        note = f"{puffs} — {j['flavor']} flavor, battery -{drain}%."
        if int(j["battery"]) == 0:
            note += "\nBattery empty! Time for `/juul charge`."
        await reply(ctx, embed=self._juul_embed(ctx.author.id, "💨 Hit", note))

    @juul.command(name="flavor", description="Set your juul flavor")
    @app_commands.describe(flavor="Flavor name")
    @app_commands.choices(flavor=[app_commands.Choice(name=f, value=f)
                                  for f in JUUL_FLAVORS])
    async def juul_flavor(self, ctx: commands.Context, flavor: str):
        flavor = flavor.strip().lower()
        if flavor not in JUUL_FLAVORS:
            return await error(ctx, "Pick a flavor: " + ", ".join(JUUL_FLAVORS))
        j = self._juul(ctx.author.id)
        j["flavor"] = flavor
        self._save_juul(ctx.author.id, j)
        await reply(ctx, embed=self._juul_embed(
            ctx.author.id, "🍬 Flavor set", f"Now tasting like **{flavor}**."))

    @juul.command(name="customize", description="Rename your juul and pick a skin")
    @app_commands.describe(name="New name (optional)", skin="Skin / color (optional)")
    async def juul_customize(self, ctx: commands.Context,
                             name: str | None = None, skin: str | None = None):
        if not name and not skin:
            return await reply(ctx, embed=self._juul_embed(
                ctx.author.id, "🎨 Customize your juul",
                "Give a `name` and/or `skin`, e.g. "
                "`/juul customize name:Cloudy skin:gold`."))
        j = self._juul(ctx.author.id)
        if name:
            j["name"] = name.strip()[:40]
        if skin:
            j["skin"] = skin.strip()[:40]
        self._save_juul(ctx.author.id, j)
        await reply(ctx, embed=self._juul_embed(ctx.author.id, "🎨 Juul customized"))

    # ---------------------------------------------------------- premium
    @hybrid_group(name="premium", description=f"{settings.bot_name} Premium")
    async def premium(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "👑 Premium", self.premium))

    @premium.command(name="buy", description="How to buy Premium (manual verification)")
    async def premium_buy(self, ctx: commands.Context):
        if self.bot.db.is_premium(ctx.author.id):
            u = self.bot.db.user(ctx.author.id)
            if u.get("premium_lifetime"):
                return await ok(ctx, "👑 You have lifetime Premium", "Nothing to buy!")
            until = float(u.get("premium_until") or 0)
            return await ok(ctx, "👑 You already have Premium",
                            f"Active until <t:{int(until)}:F> (<t:{int(until)}:R>). "
                            "Buying again extends it.")
        if not settings.premium_pay_address:
            return await error(
                ctx, "Premium payments are not configured yet. The bot owner must set "
                     "`PREMIUM_PAY_ADDRESS` (a public receiving address) in the bot's "
                     "`.env` file and restart the bot.\n\n"
                     "Meanwhile you can get Premium with coins: "
                     f"`/eco monthlypremium` ({fmt_coins(MONTHLY_PREMIUM_PRICE)} = 30 days).")
        note = settings.premium_pay_note or f"Premium for Discord ID {ctx.author.id}"
        embed = make_embed(
            self.bot, ctx.author.id, "👑 Premium invoice",
            f"**Price:** ${settings.premium_price_usd:g} for 30 days of "
            f"{settings.bot_name} Premium\n\n"
            f"**Pay to (public address):**\n`{settings.premium_pay_address}`\n\n"
            f"**Payment note:** `{note}`\n\n"
            "**How it works:**\n"
            "1. Send the payment to the address above from your own wallet.\n"
            "2. Send the transaction ID / screenshot to the bot owner.\n"
            "3. The owner verifies it manually and activates your Premium.\n\n"
            "The bot never holds your funds and never asks for private keys or "
            "seed phrases — never share those with anyone.\n\n"
            f"Prefer coins? `/eco monthlypremium` converts "
            f"{fmt_coins(MONTHLY_PREMIUM_PRICE)} into 30 days.")
        await reply(ctx, embed=embed, ephemeral=True)

    @premium.command(name="perks", description="What Premium gives you")
    async def premium_perks(self, ctx: commands.Context):
        active = self.bot.db.is_premium(ctx.author.id)
        await reply(ctx, embed=make_embed(
            self.bot, ctx.author.id, "👑 Premium perks",
            f"Your status: **{'Premium 👑' if active else 'free'}**\n\n"
            "• **2x coins** on `/eco daily` and `/eco bonus`\n"
            "• **Custom footer** text, or remove the footer "
            "(`/config footer text|remove|reset`)\n"
            "• **Custom embed color** (`/config set color`)\n"
            "• **Premium role** sync in servers (`/premium syncrole`)\n"
            "• Support the bot and unlock future Premium features first\n\n"
            f"Get it with `/premium buy`, `{fmt_coins(MONTHLY_PREMIUM_PRICE)}` coins "
            "via `/eco monthlypremium`, or a gift code via `/gifts redeem`."))

    @premium.command(name="syncrole", description="Sync your Premium role in this server")
    async def premium_syncrole(self, ctx: commands.Context):
        if not await utils.require_guild(ctx):
            return
        if not self.bot.db.is_premium(ctx.author.id):
            return await error(ctx, "You don't have Premium yet. See `/premium perks`.")
        role = discord.utils.find(
            lambda r: r.name.lower() == "premium", ctx.guild.roles)
        if role is None:
            return await error(ctx, "This server has no role named **Premium**. "
                                    "Ask a server admin to create one, then run this again.")
        me = ctx.guild.me
        if me is None or not me.guild_permissions.manage_roles:
            return await error(ctx, "I need the **Manage Roles** permission in this server "
                                    "to sync your Premium role.")
        if role >= me.top_role:
            return await error(ctx, f"The **{role.name}** role is above my highest role. "
                                    "Ask an admin to move my role above it.")
        member = ctx.author if isinstance(ctx.author, discord.Member) \
            else ctx.guild.get_member(ctx.author.id)
        if member is None:
            return await error(ctx, "I couldn't find you as a member of this server.")
        if role in member.roles:
            return await ok(ctx, "👑 Already synced",
                            f"You already have the **{role.name}** role.")
        try:
            await member.add_roles(role, reason=f"{settings.bot_name} Premium sync")
        except discord.HTTPException:
            return await error(ctx, "Discord refused the role change. "
                                    "Check my permissions and role position.")
        await ok(ctx, "👑 Role synced", f"You now have the **{role.name}** role.")

    # ----------------------------------------------------- subscription
    @hybrid_group(name="subscription", description="Manage Premium subscriptions (owner only)")
    async def subscription(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "👑 Subscriptions", self.subscription))

    @subscription.command(name="add", description="Grant Premium to a user (owner only)")
    @app_commands.describe(user="User to grant Premium",
                           days="Days of Premium (default 30)",
                           lifetime="Grant lifetime Premium instead")
    async def subscription_add(self, ctx: commands.Context, user: discord.User,
                               days: int = 30, lifetime: bool = False):
        if not await utils.require_owner(ctx):
            return
        if not lifetime and not 1 <= days <= 3650:
            return await error(ctx, "Days must be between 1 and 3650.")
        if lifetime:
            self.bot.db.grant_premium(user.id, lifetime=True, detail="subscription add")
            await ok(ctx, "👑 Premium granted",
                     f"{user.mention} now has **lifetime** Premium.")
        else:
            until = self.bot.db.grant_premium(user.id, days=days,
                                              detail="subscription add")
            await ok(ctx, "👑 Premium granted",
                     f"{user.mention} has Premium for **{days} days** "
                     f"(until <t:{int(until)}:F>).")

    @subscription.command(name="list", description="List Premium users (owner only)")
    async def subscription_list(self, ctx: commands.Context):
        if not await utils.require_owner(ctx):
            return
        rows = self.bot.db.query(
            "SELECT user_id, premium_until, premium_lifetime FROM users "
            "WHERE premium_lifetime=1 OR premium_until>? "
            "ORDER BY premium_lifetime DESC, premium_until DESC LIMIT 25",
            (time.time(),))
        if not rows:
            return await ok(ctx, "👑 Subscriptions", "No Premium users right now.")
        lines = []
        for row in rows:
            when = "lifetime 👑" if row["premium_lifetime"] \
                else f"until <t:{int(row['premium_until'])}:R>"
            lines.append(f"<@{row['user_id']}> — {when}")
        await reply(ctx, embed=make_embed(self.bot, ctx.author.id,
                                          f"👑 Premium users ({len(rows)})",
                                          "\n".join(lines)), ephemeral=True)

    @subscription.command(name="revoke", description="Revoke a user's Premium (owner only)")
    @app_commands.describe(user="User to revoke Premium from")
    async def subscription_revoke(self, ctx: commands.Context, user: discord.User):
        if not await utils.require_owner(ctx):
            return
        self.bot.db.revoke_premium(user.id, detail="subscription revoke")
        await ok(ctx, "👑 Premium revoked", f"Premium removed from {user.mention}.")

    # ------------------------------------------------------------ wager
    @hybrid_group(name="wager", description="Wager coins against other users")
    async def wager(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "⚔️ Wager", self.wager))

    @wager.command(name="rps", description="Challenge a user to rock paper scissors for coins")
    @app_commands.describe(user="User to challenge", bet="Bet amount each, or 'all'")
    async def wager_rps(self, ctx: commands.Context, user: discord.User, bet: str):
        if user.id == ctx.author.id:
            return await error(ctx, "You can't wager against yourself.")
        if user.bot:
            return await error(ctx, "Use `/eco rps` to play against the bot.")
        value = await _check_bet(ctx, bet)
        if value is None:
            return
        # Escrow the challenger's bet up front; refunded on decline/cancel/timeout.
        self.bot.db.add_coins(ctx.author.id, -value)
        view = WagerRpsView(self, ctx.author, user, value)
        view.message = await reply(
            ctx, content=f"{user.mention} — you've been challenged!",
            embed=view.embed("✂️ Wager challenge",
                             f"{user.mention}, accept to put up "
                             f"{fmt_coins(value)} and play. "
                             "Winner takes the whole pot!"),
            view=view)


async def setup(bot):
    await bot.add_cog(Economy(bot))
