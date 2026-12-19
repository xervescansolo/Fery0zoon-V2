"""Fun category: SFW action images, joke rates and original drawn cards."""
from __future__ import annotations

import hashlib
import random
import re
import time

import discord
from discord.ext import commands
from PIL import Image, ImageDraw

from core import image_utils, utils
from core.factory import hybrid_group
from config import settings
from core.http import fetch_json

# action -> (nekos.best category, phrase with {a}=author {t}=target, solo phrase)
ACTIONS: dict[str, tuple[str, str, str]] = {
    "baka": ("baka", "{a} calls {t} a baka!", "{a} is being a baka!"),
    "cuddle": ("cuddle", "{a} cuddles {t} 🥰", "{a} wants cuddles 🥰"),
    "feed": ("feed", "{a} feeds {t} 🍰", "{a} is having a snack 🍰"),
    "foxgirl": ("kitsune", "{a} shows {t} a foxgirl 🦊", "A foxgirl appears for {a} 🦊"),
    "hug": ("hug", "{a} hugs {t} 🤗", "{a} needs a hug 🤗"),
    "kiss": ("kiss", "{a} kisses {t} 💋", "{a} blows a kiss 💋"),
    "neko": ("neko", "{a} shows {t} a neko 🐱", "A neko appears for {a} 🐱"),
    "pat": ("pat", "{a} pats {t} 🖐️", "{a} pats the air 🖐️"),
    "poke": ("poke", "{a} pokes {t} 👉", "{a} pokes around 👉"),
    "slap": ("slap", "{a} slaps {t} 👋", "{a} slaps the air 👋"),
    "smug": ("smug", "{a} looks smugly at {t} 😏", "{a} is feeling smug 😏"),
    "tickle": ("tickle", "{a} tickles {t} 🤭", "{a} is ticklish 🤭"),
    "waifu": ("waifu", "{a} shows {t} a waifu 💖", "A waifu appears for {a} 💖"),
}

RIDDLES: list[tuple[str, str]] = [
    ("I speak without a mouth and hear without ears. I have no body, but I come alive with wind. What am I?", "An echo"),
    ("The more of me you take, the more you leave behind. What am I?", "Footsteps"),
    ("I have cities but no houses, forests but no trees, and rivers without water. What am I?", "A map"),
    ("What has keys but can't open a single lock?", "A piano"),
    ("What gets wetter the more it dries?", "A towel"),
    ("I am tall when I'm young and short when I'm old. What am I?", "A candle"),
    ("What has a head and a tail but no body?", "A coin"),
    ("What can you catch, but never throw?", "A cold"),
    ("The person who makes me has no need of me; the person who buys me has no use for me. What am I?", "A coffin"),
    ("What runs but never walks, has a mouth but never talks, has a bed but never sleeps?", "A river"),
    ("What belongs to you, but everyone else uses it more than you do?", "Your name"),
    ("Forward I'm heavy, but backward I'm not. What am I?", "The word 'ton'"),
]


def _stable_percent(*parts: object) -> int:
    seed = ":".join(str(p) for p in parts) + ":" + time.strftime("%Y-%m-%d")
    return int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % 101


def _bar(percent: int) -> str:
    filled = round(percent / 10)
    return "█" * filled + "░" * (10 - filled)


async def _group_help(ctx: commands.Context, group) -> None:
    if ctx.invoked_subcommand is None:
        names = ", ".join(f"`/{c.qualified_name}`" for c in group.commands)
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"/{group.qualified_name}",
            f"Pick a subcommand:\n{names}"))


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        current = ""
        for word in paragraph.split():
            trial = f"{current} {word}".strip()
            if draw.textlength(trial, font=font) <= max_width or not current:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or [""]


class RespectView(discord.ui.View):
    def __init__(self, bot, author_id: int):
        super().__init__(timeout=300)
        self.bot = bot
        self.author_id = author_id
        self.pressers: set[int] = set()

    @discord.ui.button(label="Press F", style=discord.ButtonStyle.primary, emoji="🇫")
    async def press_f(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id in self.pressers:
            await interaction.response.send_message(
                "You already paid your respects.", ephemeral=True)
            return
        self.pressers.add(interaction.user.id)
        embed = utils.make_embed(
            self.bot, self.author_id, "🇫 Pay respects",
            f"**{len(self.pressers)}** "
            f"{'person has' if len(self.pressers) == 1 else 'people have'} paid respects.")
        await interaction.response.edit_message(view=utils.embed_to_layout([embed], view=self))


class FunCog(commands.Cog):
    category = "Fun"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="fun", description="Fun commands")
    async def fun(self, ctx: commands.Context):
        await _group_help(ctx, self.fun)

    # ---------------------------------------------------------------- action
    @fun.group(name="action", description="SFW anime action images")
    async def fun_action(self, ctx: commands.Context):
        await _group_help(ctx, self.fun_action)


_WAIFU_PICS = {"baka": "bully", "cuddle": "cuddle", "hug": "hug", "kiss": "kiss",
               "neko": "neko", "pat": "pat", "poke": "poke", "slap": "slap",
               "smug": "smug", "waifu": "waifu"}


async def _action_gif(action: str, category: str) -> str:
    """GIF URL from Giphy (optional key) -> nekos.best -> waifu.pics."""
    if settings.giphy_api_key:
        try:
            data = await fetch_json(
                "https://api.giphy.com/v1/gifs/search",
                params={"api_key": settings.giphy_api_key,
                        "q": f"anime {action}", "limit": 25,
                        "offset": random.randint(0, 20), "rating": "pg-13"},
                cache_ttl=0, timeout=20)
            items = (data or {}).get("data") or []
            random.shuffle(items)
            for item in items:
                url = (((item.get("images") or {}).get("original") or {}).get("url") or "")
                if url.startswith("https://"):
                    return url
        except Exception:
            pass
    for _ in range(2):
        try:
            data = await fetch_json(f"https://nekos.best/api/v2/{category}",
                                    cache_ttl=0, timeout=25)
            results = (data or {}).get("results") or []
            if results and isinstance(results[0], dict):
                url = str(results[0].get("url") or "")
                if url.startswith("https://"):
                    return url
        except Exception:
            continue
    wp = _WAIFU_PICS.get(action)
    if wp:
        try:
            data = await fetch_json(f"https://api.waifu.pics/sfw/{wp}",
                                    cache_ttl=0, timeout=20)
            url = str((data or {}).get("url") or "")
            if url.startswith("https://"):
                return url
        except Exception:
            pass
    return ""


def _make_action(action: str):
    category, phrase, solo = ACTIONS[action]

    @commands.cooldown(1, 5, commands.BucketType.user)
    async def callback(self: FunCog, ctx: commands.Context,
                       user: discord.User | None = None):
        await utils.defer(ctx)
        if user and user.id != ctx.author.id:
            text = phrase.format(a=ctx.author.mention, t=user.mention)
        else:
            text = solo.format(a=ctx.author.mention)
        try:
            image_url = await _action_gif(action, category)
        except Exception:
            image_url = ""
        if not image_url or len(image_url) > 2000:
            return await utils.error(
                ctx, "GIF load nahi hua is baar — ek minute me dobara try karo.")
        embed = utils.make_embed(ctx.bot, ctx.author.id, "", text)
        embed.set_image(url=image_url)
        await utils.reply(ctx, embed=embed)

    callback.__name__ = f"action_{action}"
    callback.__qualname__ = f"FunCog.action_{action}"
    return callback

for _action in ACTIONS:
    setattr(FunCog, f"action_{_action}",
            FunCog.fun_action.command(name=_action,
                                      description=f"{_action.title()} action image")(
                _make_action(_action)))


# ------------------------------------------------------------- rest of fun
# (Defined after the action loop so the group exists; attached below.)
async def _changemymind(self: FunCog, ctx: commands.Context, *, text: str = ""):
    text = text.strip()
    if not text:
        return await utils.error(ctx, "What opinion goes on the sign? "
                                      "e.g. `/fun changemymind Pineapple belongs on pizza`")
    img = Image.new("RGB", (1000, 640), (135, 190, 230))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 500, 1000, 640], fill=(90, 160, 90))          # grass
    d.ellipse([760, 40, 900, 180], fill=(255, 220, 90))          # sun
    d.rectangle([470, 360, 530, 560], fill=(120, 85, 50))        # pole
    d.rounded_rectangle([150, 90, 850, 380], radius=18, fill=(250, 248, 240),
                        outline=(40, 40, 40), width=6)           # sign
    font = image_utils.font(44)
    lines = _wrap(d, text[:220], font, 640)[:5]
    y = 235 - (len(lines) * 56) // 2
    for line in lines:
        w = d.textlength(line, font=font)
        d.text(((1000 - w) / 2, y), line, font=font, fill=(25, 25, 25))
        y += 56
    d.text((330, 560), "CHANGE MY MIND", font=image_utils.font(40), fill=(255, 255, 255))
    embed = utils.make_embed(ctx.bot, ctx.author.id, "Change my mind")
    embed.set_image(url="attachment://changemymind.png")
    await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img, "changemymind.png"))


async def _fake_message(self: FunCog, ctx: commands.Context, title: str, text: str):
    img = Image.new("RGB", (1040, 300), (49, 51, 56))
    d = ImageDraw.Draw(img)
    d.ellipse([36, 36, 136, 136], fill=(88, 101, 242))
    d.text((86, 86), "C", font=image_utils.font(58), fill=(255, 255, 255), anchor="mm")
    d.text((160, 44), "Clyde", font=image_utils.font(40), fill=(255, 255, 255))
    d.rounded_rectangle([292, 50, 376, 92], radius=8, fill=(88, 101, 242))
    d.text((334, 71), "APP", font=image_utils.font(28), fill=(255, 255, 255), anchor="mm")
    d.text((392, 56), "Today at 2:03 AM", font=image_utils.font(27), fill=(148, 155, 164))
    y = 112
    for line in _wrap(d, image_utils.clean_text(text)[:300], image_utils.font(36), 820)[:3]:
        d.text((160, y), line, font=image_utils.font(36), fill=(219, 222, 225))
        y += 48
    d.text((1004, 272), "Fery0zoon", font=image_utils.font(22), fill=(148, 155, 164), anchor="rb")
    embed = utils.make_embed(ctx.bot, ctx.author.id, "Clyde")
    card = img
    embed.set_image(url="attachment://fake.png")
    await utils.reply(ctx, embed=embed, file=utils.pil_to_file(card, "fake.png"))


async def _clyde(self: FunCog, ctx: commands.Context, *, text: str = ""):
    if not text.strip():
        return await utils.error(ctx, "What should Clyde say?")
    await _fake_message(self, ctx, "Clyde", text.strip())


async def _coinflip(self: FunCog, ctx: commands.Context):
    result = random.choice(["Heads 🪙", "Tails 🪙"])
    await utils.reply(ctx, embed=utils.make_embed(
        ctx.bot, ctx.author.id, "Coin flip", f"{ctx.author.mention} flipped **{result}**"))


async def _didyoumean(self: FunCog, ctx: commands.Context, query: str,
                      suggestion: str = ""):
    query = query.strip()
    suggestion = suggestion.strip() or query
    img = Image.new("RGB", (1000, 460), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([70, 70, 930, 170], radius=50, outline=(180, 180, 190), width=4)
    d.text((120, 98), utils.truncate(query, 42), font=image_utils.font(42), fill=(40, 40, 40))
    d.text((90, 230), "Did you mean:", font=image_utils.font(40), fill=(200, 60, 60))
    d.text((90, 295), utils.truncate(suggestion, 42), font=image_utils.font(48),
           fill=(30, 80, 200))
    d.text((720, 400), image_utils.WATERMARK, font=image_utils.font(26), fill=(255, 90, 90))
    embed = utils.make_embed(ctx.bot, ctx.author.id, "Did you mean…")
    embed.set_image(url="attachment://didyoumean.png")
    await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img, "didyoumean.png"))


async def _drake(self: FunCog, ctx: commands.Context, *, text: str = ""):
    if "|" not in text:
        return await utils.error(ctx, "Use `top | bottom`, e.g. "
                                      "`/fun drake Doing homework | Playing games`")
    top, bottom = (part.strip() for part in text.split("|", 1))
    img = Image.new("RGB", (1000, 640), (245, 200, 120))
    d = ImageDraw.Draw(img)
    for i, (label, colour, mark) in enumerate(((top, (200, 60, 60), "✗"),
                                               (bottom, (50, 160, 80), "✓"))):
        y0 = i * 320
        d.rectangle([0, y0, 420, y0 + 320], fill=(250, 225, 170))
        d.ellipse([130, y0 + 60, 290, y0 + 220], fill=(240, 195, 150),
                  outline=(60, 40, 20), width=5)                 # head
        d.rectangle([110, y0 + 220, 310, y0 + 320], fill=(70, 90, 160))  # body
        d.text((330, y0 + 30), mark, font=image_utils.font(90), fill=colour)
        font = image_utils.font(42)
        lines = _wrap(d, label[:160], font, 500)[:4]
        y = y0 + 160 - (len(lines) * 52) // 2
        for line in lines:
            d.text((460, y), line, font=font, fill=(30, 25, 20))
            y += 52
    d.line([0, 320, 1000, 320], fill=(60, 40, 20), width=6)
    embed = utils.make_embed(ctx.bot, ctx.author.id, "Drake-style card (original drawing)")
    embed.set_image(url="attachment://drake.png")
    await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img, "drake.png"))


async def _rate(self: FunCog, ctx: commands.Context, kind: str,
                user: discord.User | None):
    target = user or ctx.author
    percent = _stable_percent(kind, target.id)
    label = "Gay rate" if kind == "gay" else "Simp rate"
    await utils.reply(ctx, embed=utils.make_embed(
        ctx.bot, ctx.author.id, f"{label} — {target.display_name}",
        f"**{percent}%**  `{_bar(percent)}`\n"
        "_Just a joke number for fun — it says nothing real about anyone._"))


async def _gayrate(self: FunCog, ctx: commands.Context, user: discord.User | None = None):
    await _rate(self, ctx, "gay", user)


async def _simprate(self: FunCog, ctx: commands.Context, user: discord.User | None = None):
    await _rate(self, ctx, "simp", user)


async def _puzzle(self: FunCog, ctx: commands.Context, number: int = 0):
    if number and not 1 <= number <= len(RIDDLES):
        return await utils.error(ctx, f"Puzzle numbers go from 1 to {len(RIDDLES)} "
                                      "(or 0 for a random one).")
    index = (number - 1) if number else random.randrange(len(RIDDLES))
    question, answer = RIDDLES[index]
    await utils.reply(ctx, embed=utils.make_embed(
        ctx.bot, ctx.author.id, f"🧩 Puzzle #{index + 1}",
        f"{question}\n\nAnswer (tap to reveal): ||{answer}||"))


async def _respect(self: FunCog, ctx: commands.Context):
    await utils.reply(ctx, embed=utils.make_embed(
        ctx.bot, ctx.author.id, "🇫 Pay respects",
        "**0** people have paid respects. Press the button to pay yours."),
        view=RespectView(ctx.bot, ctx.author.id))


async def _roll(self: FunCog, ctx: commands.Context, sides: int = 6):
    if not 2 <= sides <= 1000:
        return await utils.error(ctx, "A die needs between 2 and 1000 sides.")
    await utils.reply(ctx, embed=utils.make_embed(
        ctx.bot, ctx.author.id, f"🎲 d{sides}",
        f"{ctx.author.mention} rolled **{random.randint(1, sides)}**"))


async def _ship(self: FunCog, ctx: commands.Context, user: discord.User,
                other: discord.User | None = None):
    first, second = (ctx.author, user) if other is None else (user, other)
    if first.id == second.id:
        return await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, "💘 Ship",
            f"{first.mention} × themselves: **100%** self-love. `{_bar(100)}`"))
    percent = _stable_percent("ship", *sorted((first.id, second.id)))
    name_a = re.sub(r"[^A-Za-z]", "", first.display_name) or "Love"
    name_b = re.sub(r"[^A-Za-z]", "", second.display_name) or "Bug"
    ship_name = (name_a[: max(1, len(name_a) // 2)] +
                 name_b[len(name_b) // 2:]).title()
    verdict = ("Soulmates 💍" if percent >= 90 else "Great match 💖" if percent >= 70
               else "Could work 💕" if percent >= 45 else "Just friends 🤝" if percent >= 25
               else "Oil and water 🧪")
    await utils.reply(ctx, embed=utils.make_embed(
        ctx.bot, ctx.author.id, f"💘 {ship_name}",
        f"{first.mention} × {second.mention}\n"
        f"**{percent}%**  `{_bar(percent)}`\n{verdict}\n"
        "_A joke score for fun, refreshed daily._"))


def _fake_tweet_card(handle: str, text: str) -> Image.Image:
    handle = re.sub(r"[^A-Za-z0-9_]", "", handle.lstrip("@"))[:15] or "user"
    img = Image.new("RGB", (1000, 560), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([48, 44, 148, 144], fill=(88, 101, 242))
    d.text((98, 94), handle[0].upper(), font=image_utils.font(54),
           fill=(255, 255, 255), anchor="mm")
    d.text((172, 52), handle, font=image_utils.font(42), fill=(255, 255, 255))
    d.text((172, 106), f"@{handle}", font=image_utils.font(32), fill=(113, 118, 123))
    d.text((940, 52), "X", font=image_utils.font(44), fill=(255, 255, 255), anchor="ma")
    y = 196
    for line in _wrap(d, image_utils.clean_text(text)[:280], image_utils.font(42), 880)[:5]:
        d.text((56, y), line, font=image_utils.font(42), fill=(231, 233, 234))
        y += 56
    d.line([56, 472, 944, 472], fill=(47, 51, 54), width=2)
    d.text((56, 492), "Reply    Repost    Like    Views", font=image_utils.font(30),
           fill=(113, 118, 123))
    d.text((944, 528), "Fery0zoon", font=image_utils.font(22), fill=(113, 118, 123), anchor="rb")
    return img


async def _tweet(self: FunCog, ctx: commands.Context, text: str, handle: str = "user"):
    if not text.strip():
        return await utils.error(ctx, "What should the post say?")
    embed = utils.make_embed(ctx.bot, ctx.author.id, "Tweet card")
    embed.set_image(url="attachment://tweet.png")
    await utils.reply(ctx, embed=embed,
                      file=utils.pil_to_file(_fake_tweet_card(handle, text.strip()),
                                             "tweet.png"))


async def _trumptweet(self: FunCog, ctx: commands.Context, text: str,
                      handle: str = "parodyuser"):
    # Generic parody card only; the handle is user-chosen and clearly watermarked.
    if not text.strip():
        return await utils.error(ctx, "What should the post say?")
    embed = utils.make_embed(ctx.bot, ctx.author.id, "Tweet card")
    embed.set_image(url="attachment://tweet.png")
    await utils.reply(ctx, embed=embed,
                      file=utils.pil_to_file(_fake_tweet_card(handle, text.strip()),
                                             "tweet.png"))


for _name, _func, _desc in (
    ("changemymind", _changemymind, "Drawn change-my-mind sign card"),
    ("clyde", _clyde, "Clyde message card"),
    ("coinflip", _coinflip, "Flip a coin"),
    ("didyoumean", _didyoumean, "Drawn search 'did you mean' card"),
    ("drake", _drake, "Two-panel drawn card: top | bottom"),
    ("gayrate", _gayrate, "Joke gay-rate percentage"),
    ("puzzle", _puzzle, "A riddle with a spoiler answer"),
    ("respect", _respect, "Press F to pay respects"),
    ("roll", _roll, "Roll a die"),
    ("ship", _ship, "Ship two users"),
    ("simprate", _simprate, "Joke simp-rate percentage"),
    ("trumptweet", _trumptweet, "Tweet card"),
    ("tweet", _tweet, "Tweet card"),
):
    _func.__name__ = f"fun_{_name}"
    _func.__qualname__ = f"FunCog.fun_{_name}"
    setattr(FunCog, f"fun_{_name}",
            FunCog.fun.command(name=_name, description=_desc)(_func))


async def setup(bot):
    cog = FunCog(bot)
    # Dynamic commands (setattr) miss cog injection; bind them manually
    # or discord.py shifts ctx/user and every action command crashes.
    for cmd in cog.walk_commands():
        if cmd.cog is None:
            cmd.cog = cog
    await bot.add_cog(cog)
