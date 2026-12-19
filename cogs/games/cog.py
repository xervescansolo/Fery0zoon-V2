"""Games category: button games. Only the players in a game can act in it."""
from __future__ import annotations

import asyncio
import random

import discord
from discord.ext import commands

from core import utils
from core.factory import hybrid_group

CD = commands.cooldown(1, 5, commands.BucketType.user)


async def _deny(interaction: discord.Interaction, msg="This isn't your game."):
    await interaction.response.send_message(msg, ephemeral=True)


def _disable(view: discord.ui.View):
    for item in view.children:
        item.disabled = True  # type: ignore[attr-defined]


# ---------------------------------------------------------------- blackjack
_RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
_SUITS = ["♠", "♥", "♦", "♣"]


def _hand_value(hand: list[str]) -> int:
    total, aces = 0, 0
    for card in hand:
        rank = card[:-1]
        if rank == "A":
            aces += 1
            total += 11
        elif rank in ("J", "Q", "K"):
            total += 10
        else:
            total += int(rank)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total


class BlackjackView(discord.ui.View):
    """Each player plays their own hand against the dealer."""

    def __init__(self, bot, players: list[discord.abc.User]):
        super().__init__(timeout=180)
        self.bot = bot
        self.deck = [f"{r}{s}" for r in _RANKS for s in _SUITS]
        random.shuffle(self.deck)
        self.players = players
        self.hands = {p.id: [self.deck.pop(), self.deck.pop()] for p in players}
        self.done = {p.id: _hand_value(self.hands[p.id]) == 21 for p in players}
        self.dealer = [self.deck.pop(), self.deck.pop()]
        self.finished = all(self.done.values())
        if self.finished:
            self._dealer_play()
            _disable(self)

    def _dealer_play(self):
        while _hand_value(self.dealer) < 17:
            self.dealer.append(self.deck.pop())

    def embed(self) -> discord.Embed:
        dv = _hand_value(self.dealer)
        dealer_line = (" ".join(self.dealer) + f"  (**{dv}**)" if self.finished
                       else f"{self.dealer[0]} 🂠")
        lines = [f"**Dealer:** {dealer_line}"]
        for p in self.players:
            v = _hand_value(self.hands[p.id])
            state = ""
            if self.finished:
                state = (" — 🏆 win" if v <= 21 and (dv > 21 or v > dv)
                         else " — 🤝 push" if v == dv and v <= 21 else " — 💥 lose")
            elif self.done[p.id]:
                state = " — bust" if v > 21 else " — standing"
            lines.append(f"**{p.display_name}:** {' '.join(self.hands[p.id])}  (**{v}**){state}")
        title = "🃏 Blackjack — finished" if self.finished else "🃏 Blackjack"
        return utils.make_embed(self.bot, self.players[0].id, title, "\n".join(lines))

    async def _act(self, interaction: discord.Interaction, hit: bool):
        if interaction.user.id not in self.hands:
            return await _deny(interaction)
        if self.finished or self.done[interaction.user.id]:
            return await _deny(interaction, "Your hand is already finished.")
        if hit:
            self.hands[interaction.user.id].append(self.deck.pop())
            if _hand_value(self.hands[interaction.user.id]) >= 21:
                self.done[interaction.user.id] = True
        else:
            self.done[interaction.user.id] = True
        if all(self.done.values()):
            self.finished = True
            self._dealer_play()
            _disable(self)
            self.stop()
        await interaction.response.edit_message(view=utils.embed_to_layout([self.embed()], view=self))

    @discord.ui.button(label="Hit", style=discord.ButtonStyle.primary, emoji="🃏")
    async def hit(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._act(interaction, True)

    @discord.ui.button(label="Stand", style=discord.ButtonStyle.secondary, emoji="✋")
    async def stand(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._act(interaction, False)

    async def on_timeout(self):
        _disable(self)


# ------------------------------------------------------------------- cookie
class CookieView(discord.ui.View):
    def __init__(self, bot, author_id: int):
        super().__init__(timeout=60)
        self.bot, self.author_id = bot, author_id
        self.ready = False
        self.winner: discord.abc.User | None = None

    @discord.ui.button(label="Grab the cookie!", style=discord.ButtonStyle.success, emoji="🍪", disabled=True)
    async def grab(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.ready or self.winner is not None:
            return await _deny(interaction, "Too soon — wait for GO!")
        self.winner = interaction.user
        _disable(self)
        self.stop()
        await interaction.response.edit_message(
            view=utils.embed_to_layout([utils.make_embed(
                self.bot, self.author_id, "🍪 Cookie race",
                f"🏆 {interaction.user.mention} grabbed the cookie first!")], view=self))

    async def on_timeout(self):
        _disable(self)


# ---------------------------------------------------------------------- rps
_BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
_RPS_EMOJI = {"rock": "🪨", "paper": "📄", "scissors": "✂️"}


class RpsView(discord.ui.View):
    """Vs bot: author picks. Vs user: opponent accepts, then both pick hidden."""

    def __init__(self, bot, author: discord.abc.User, opponent: discord.abc.User | None):
        super().__init__(timeout=120)
        self.bot, self.author, self.opponent = bot, author, opponent
        self.accepted = opponent is None
        self.picks: dict[int, str] = {}
        if opponent is None:
            self.picks[-1] = random.choice(list(_BEATS))  # bot's hidden pick
            self.remove_item(self.accept)
        else:
            for item in (self.rock, self.paper, self.scissors):
                item.disabled = True

    def embed(self, result: str = "") -> discord.Embed:
        if result:
            desc = result
        elif not self.accepted:
            desc = f"{self.opponent.mention}, {self.author.mention} challenges you to Rock Paper Scissors!"
        else:
            who = "the bot" if self.opponent is None else self.opponent.display_name
            desc = f"{self.author.display_name} vs {who} — pick one (hidden until both pick)."
        return utils.make_embed(self.bot, self.author.id, "✂️ Rock Paper Scissors", desc)

    @discord.ui.button(label="Accept challenge", style=discord.ButtonStyle.success, emoji="✅", row=0)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.opponent is None or interaction.user.id != self.opponent.id:
            return await _deny(interaction, "Only the challenged player can accept.")
        self.accepted = True
        button.disabled = True
        for item in (self.rock, self.paper, self.scissors):
            item.disabled = False
        await interaction.response.edit_message(view=utils.embed_to_layout([self.embed()], view=self))

    async def _pick(self, interaction: discord.Interaction, choice: str):
        allowed = {self.author.id} | ({self.opponent.id} if self.opponent else set())
        if interaction.user.id not in allowed:
            return await _deny(interaction)
        if not self.accepted:
            return await _deny(interaction, "Waiting for the challenge to be accepted.")
        if interaction.user.id in self.picks:
            return await _deny(interaction, "You already picked.")
        self.picks[interaction.user.id] = choice
        other_id = -1 if self.opponent is None else self.opponent.id
        if self.author.id in self.picks and other_id in self.picks:
            a, b = self.picks[self.author.id], self.picks[other_id]
            b_name = "Bot" if self.opponent is None else self.opponent.display_name
            if a == b:
                verdict = "🤝 It's a tie!"
            elif _BEATS[a] == b:
                verdict = f"🏆 {self.author.display_name} wins!"
            else:
                verdict = f"🏆 {b_name} wins!"
            _disable(self)
            self.stop()
            await interaction.response.edit_message(view=utils.embed_to_layout([self.embed(
                f"{self.author.display_name}: {_RPS_EMOJI[a]} {a}\n"
                f"{b_name}: {_RPS_EMOJI[b]} {b}\n\n{verdict}")], view=self))
        else:
            await interaction.response.send_message(
                f"You picked {_RPS_EMOJI[choice]} {choice}. Waiting for the other player…",
                ephemeral=True)

    @discord.ui.button(label="Rock", emoji="🪨", style=discord.ButtonStyle.primary, row=1)
    async def rock(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._pick(interaction, "rock")

    @discord.ui.button(label="Paper", emoji="📄", style=discord.ButtonStyle.primary, row=1)
    async def paper(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._pick(interaction, "paper")

    @discord.ui.button(label="Scissors", emoji="✂️", style=discord.ButtonStyle.primary, row=1)
    async def scissors(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._pick(interaction, "scissors")

    async def on_timeout(self):
        _disable(self)


# -------------------------------------------------------------------- snake
class SnakeView(discord.ui.View):
    SIZE = 8

    def __init__(self, bot, author: discord.abc.User):
        super().__init__(timeout=300)
        self.bot, self.author = bot, author
        self.snake = [(4, 4), (4, 5)]
        self.direction = (0, -1)
        self.score = 0
        self.over = False
        self.food = self._place_food()

    def _place_food(self) -> tuple[int, int]:
        free = [(x, y) for x in range(self.SIZE) for y in range(self.SIZE)
                if (x, y) not in self.snake]
        return random.choice(free) if free else (-1, -1)

    def embed(self) -> discord.Embed:
        rows = []
        for y in range(self.SIZE):
            row = ""
            for x in range(self.SIZE):
                if (x, y) == self.snake[0]:
                    row += "🟩"
                elif (x, y) in self.snake:
                    row += "🟢"
                elif (x, y) == self.food:
                    row += "🍎"
                else:
                    row += "⬛"
            rows.append(row)
        title = "🐍 Snake — game over" if self.over else "🐍 Snake"
        return utils.make_embed(self.bot, self.author.id, title,
                                "\n".join(rows) + f"\nScore: **{self.score}** — press a direction to move.")

    async def _move(self, interaction: discord.Interaction, dx: int, dy: int):
        if interaction.user.id != self.author.id:
            return await _deny(interaction)
        if self.over:
            return await _deny(interaction, "Game over — start a new one.")
        if (dx, dy) != (-self.direction[0], -self.direction[1]) or len(self.snake) == 1:
            self.direction = (dx, dy)
        head = (self.snake[0][0] + self.direction[0], self.snake[0][1] + self.direction[1])
        if not (0 <= head[0] < self.SIZE and 0 <= head[1] < self.SIZE) or head in self.snake[:-1]:
            self.over = True
            _disable(self)
            self.stop()
        else:
            self.snake.insert(0, head)
            if head == self.food:
                self.score += 1
                self.food = self._place_food()
                if self.food == (-1, -1):
                    self.over = True
                    _disable(self)
                    self.stop()
            else:
                self.snake.pop()
        await interaction.response.edit_message(view=utils.embed_to_layout([self.embed()], view=self))

    @discord.ui.button(label="⬆️", style=discord.ButtonStyle.primary, row=0)
    async def up(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, 0, -1)

    @discord.ui.button(label="⬅️", style=discord.ButtonStyle.primary, row=1)
    async def left(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, -1, 0)

    @discord.ui.button(label="⬇️", style=discord.ButtonStyle.primary, row=1)
    async def down(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, 0, 1)

    @discord.ui.button(label="➡️", style=discord.ButtonStyle.primary, row=1)
    async def right(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, 1, 0)

    async def on_timeout(self):
        _disable(self)


# ---------------------------------------------------------------- tictactoe
_WINS = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def _ttt_winner(board: list[str]) -> str | None:
    for a, b, c in _WINS:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a]
    return "draw" if all(board) else None


def _minimax(board: list[str], turn: str) -> tuple[int, int]:
    winner = _ttt_winner(board)
    if winner == "O":
        return 1, -1
    if winner == "X":
        return -1, -1
    if winner == "draw":
        return 0, -1
    best_score = -2 if turn == "O" else 2
    best_move = -1
    for i in range(9):
        if not board[i]:
            board[i] = turn
            score, _ = _minimax(board, "X" if turn == "O" else "O")
            board[i] = ""
            if (turn == "O" and score > best_score) or (turn == "X" and score < best_score):
                best_score, best_move = score, i
    return best_score, best_move


class TicTacToeView(discord.ui.View):
    def __init__(self, bot, author: discord.abc.User, opponent: discord.abc.User | None):
        super().__init__(timeout=180)
        self.bot, self.author, self.opponent = bot, author, opponent
        self.board = [""] * 9
        self.turn_id = author.id  # author is X, opponent/bot is O
        self.over = False
        for i in range(9):
            btn = discord.ui.Button(label="·", style=discord.ButtonStyle.secondary, row=i // 3)
            btn.callback = self._make_callback(i)
            self.add_item(btn)

    def _make_callback(self, index: int):
        async def callback(interaction: discord.Interaction):
            await self._play(interaction, index)
        return callback

    def embed(self) -> discord.Embed:
        o_name = "Bot" if self.opponent is None else self.opponent.display_name
        winner = _ttt_winner(self.board)
        if winner == "X":
            desc = f"🏆 {self.author.display_name} (❌) wins!"
        elif winner == "O":
            desc = f"🏆 {o_name} (⭕) wins!"
        elif winner == "draw":
            desc = "🤝 It's a draw!"
        else:
            turn_name = self.author.display_name if self.turn_id == self.author.id else o_name
            desc = f"{self.author.display_name} ❌ vs {o_name} ⭕ — {turn_name}'s turn."
        return utils.make_embed(self.bot, self.author.id, "❌ Tic Tac Toe ⭕", desc)

    def _refresh(self):
        for i, item in enumerate(self.children):
            mark = self.board[i]
            item.label = {"X": "❌", "O": "⭕"}.get(mark, "·")  # type: ignore[attr-defined]
            item.disabled = bool(mark) or self.over  # type: ignore[attr-defined]

    async def _play(self, interaction: discord.Interaction, index: int):
        players = {self.author.id} | ({self.opponent.id} if self.opponent else set())
        if interaction.user.id not in players:
            return await _deny(interaction)
        if self.over or self.board[index]:
            return await _deny(interaction, "That spot is taken.")
        if interaction.user.id != self.turn_id:
            return await _deny(interaction, "It's not your turn.")
        self.board[index] = "X" if interaction.user.id == self.author.id else "O"
        if _ttt_winner(self.board):
            self.over = True
        elif self.opponent is None:  # bot replies (mostly minimax, sometimes random)
            empties = [i for i in range(9) if not self.board[i]]
            move = random.choice(empties) if random.random() < 0.25 else _minimax(self.board[:], "O")[1]
            self.board[move] = "O"
            if _ttt_winner(self.board):
                self.over = True
        else:
            self.turn_id = self.opponent.id if self.turn_id == self.author.id else self.author.id
        self._refresh()
        if self.over:
            self.stop()
        await interaction.response.edit_message(view=utils.embed_to_layout([self.embed()], view=self))

    async def on_timeout(self):
        _disable(self)


class GamesCog(commands.Cog):
    category = "Games"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group("games", "Button games: blackjack, cookie, rps, snake, tictactoe")
    async def games(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Games",
            "Pick a subcommand: blackjack, cookie, rps, snake, tictactoe."))

    @games.command(name="blackjack", description="Blackjack vs the dealer (optional opponent joins)")
    @CD
    async def games_blackjack(self, ctx, opponent: discord.User | None = None):
        players = [ctx.author] + ([opponent] if opponent and opponent.id != ctx.author.id
                                   and not opponent.bot else [])
        view = BlackjackView(self.bot, players)
        await utils.reply(ctx, embed=view.embed(), view=view)

    @games.command(name="cookie", description="Cookie race: first to click after GO wins")
    @CD
    async def games_cookie(self, ctx):
        view = CookieView(self.bot, ctx.author.id)
        msg = await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🍪 Cookie race", "Get ready… **3**"), view=view)
        for n in (2, 1):
            await asyncio.sleep(1)
            try:
                await msg.edit(view=utils.embed_to_layout([utils.make_embed(
                    self.bot, ctx.author.id, "🍪 Cookie race", f"Get ready… **{n}**")], view=view))
            except Exception:
                return
        await asyncio.sleep(1)
        view.ready = True
        view.grab.disabled = False
        try:
            await msg.edit(view=utils.embed_to_layout([utils.make_embed(
                self.bot, ctx.author.id, "🍪 Cookie race", "**GO!** Click the cookie!")], view=view))
        except Exception:
            pass

    @games.command(name="rps", description="Rock paper scissors vs the bot or a challenged user")
    @CD
    async def games_rps(self, ctx, opponent: discord.User | None = None):
        if opponent and (opponent.id == ctx.author.id or opponent.bot):
            opponent = None
        view = RpsView(self.bot, ctx.author, opponent)
        await utils.reply(ctx, embed=view.embed(), view=view)

    @games.command(name="snake", description="Snake on an 8x8 button grid")
    @CD
    async def games_snake(self, ctx):
        view = SnakeView(self.bot, ctx.author)
        await utils.reply(ctx, embed=view.embed(), view=view)

    @games.command(name="tictactoe", description="Tic tac toe vs a user or the bot")
    @CD
    async def games_tictactoe(self, ctx, opponent: discord.User | None = None):
        if opponent and (opponent.id == ctx.author.id or opponent.bot):
            opponent = None
        view = TicTacToeView(self.bot, ctx.author, opponent)
        await utils.reply(ctx, embed=view.embed(), view=view)


async def setup(bot):
    await bot.add_cog(GamesCog(bot))
