"""Image category: polished drawn cards + image toys."""
from __future__ import annotations

import random
import re
import textwrap

import discord
from discord.ext import commands
from PIL import Image, ImageDraw

from core import image_utils, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_bytes, guard_public_url

CD = commands.cooldown(1, 5, commands.BucketType.user)
WATERMARK = image_utils.WATERMARK

# Tiny 5x7 block font (rows top->bottom, '#' = filled) for /image asciify.
_FONT = {
    "A": ".###./#...#/#...#/#####/#...#/#...#/#...#", "B": "####./#...#/#...#/####./#...#/#...#/####.",
    "C": ".####/#..../#..../#..../#..../#..../.####", "D": "####./#...#/#...#/#...#/#...#/#...#/####.",
    "E": "#####/#..../#..../####./#..../#..../#####", "F": "#####/#..../#..../####./#..../#..../#....",
    "G": ".####/#..../#..../#.###/#...#/#...#/.###.", "H": "#...#/#...#/#...#/#####/#...#/#...#/#...#",
    "I": ".###./..#../..#../..#../..#../..#../.###.", "J": "..###/...#./...#./...#./...#./#..#./.##..",
    "K": "#...#/#..#./#.#../##.../#.#../#..#./#...#", "L": "#..../#..../#..../#..../#..../#..../#####",
    "M": "#...#/##.##/#.#.#/#.#.#/#...#/#...#/#...#", "N": "#...#/##..#/#.#.#/#..##/#...#/#...#/#...#",
    "O": ".###./#...#/#...#/#...#/#...#/#...#/.###.", "P": "####./#...#/#...#/####./#..../#..../#....",
    "Q": ".###./#...#/#...#/#...#/#.#.#/#..#./.##.#", "R": "####./#...#/#...#/####./#.#../#..#./#...#",
    "S": ".####/#..../#..../.###./....#/....#/####.", "T": "#####/..#../..#../..#../..#../..#../..#..",
    "U": "#...#/#...#/#...#/#...#/#...#/#...#/.###.", "V": "#...#/#...#/#...#/#...#/#...#/.#.#./..#..",
    "W": "#...#/#...#/#...#/#.#.#/#.#.#/##.##/#...#", "X": "#...#/.#.#./..#../..#../..#../.#.#./#...#",
    "Y": "#...#/#...#/.#.#./..#../..#../..#../..#..", "Z": "#####/....#/...#./..#../.#.../#..../#####",
    "0": ".###./#..##/#.#.#/##..#/#...#/#...#/.###.", "1": "..#../.##../..#../..#../..#../..#../.###.",
    "2": ".###./#...#/....#/...#./..#../.#.../#####", "3": "#####/...#./..#../...#./....#/#...#/.###.",
    "4": "...#./..##./.#.#./#..#/#####/...#./...#.", "5": "#####/#..../####./....#/....#/#...#/.###.",
    "6": "..#../.#.../#..../####./#...#/#...#/.###.", "7": "#####/....#/...#./..#../..#../..#../..#..",
    "8": ".###./#...#/#...#/.###./#...#/#...#/.###.", "9": ".###./#...#/#...#/.####/....#/...#./..#..",
    " ": "...../...../...../...../...../...../.....", "!": "..#../..#../..#../..#../..#../...../..#..",
    "?": ".###./#...#/....#/...#./..#../...../..#..", ".": "...../...../...../...../...../...../..#..",
    "'": "..#../..#../.#.../...../...../...../.....", "-": "...../...../...../#####/...../...../.....",
    ":": "...../..#../...../...../...../..#../.....",
}
_NAMED_COLORS = {"blurple": (88, 101, 242), "red": (237, 66, 69), "green": (87, 242, 135),
                 "blue": (52, 152, 219), "purple": (155, 89, 182), "pink": (235, 69, 158),
                 "orange": (230, 126, 34), "yellow": (254, 231, 92), "grey": (116, 127, 141),
                 "gray": (116, 127, 141), "black": (35, 39, 42), "white": (240, 240, 240)}


def _parse_color(raw: str) -> tuple[int, int, int]:
    raw = (raw or "").strip().lower().lstrip("#")
    if raw in _NAMED_COLORS:
        return _NAMED_COLORS[raw]
    if re.fullmatch(r"[0-9a-f]{6}", raw):
        return tuple(int(raw[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    return _NAMED_COLORS["blurple"]


def _watermark(img: Image.Image) -> Image.Image:
    d = ImageDraw.Draw(img)
    d.text((img.width - 18, img.height - 14), "Fery0zoon",
           font=image_utils.font(22), fill=(150, 155, 170), anchor="rb")
    return img


def _clean(text: str) -> str:
    """Drop glyphs the card font cannot draw (emoji / fancy symbols -> tofu boxes)."""
    keep = []
    for ch in str(text):
        if ord(ch) in (10, 9) or 32 <= ord(ch) <= 0x24F or ch in "“”‘’–—•●○":
            keep.append(ch)
    return re.sub(r" {2,}", " ", "".join(keep)).strip() or "User"


async def _avatar_img(user, size: int) -> Image.Image:
    if user is not None:
        try:
            raw = await user.display_avatar.with_size(512).read()
            return image_utils.load_image(raw).convert("RGB").resize((size, size))
        except Exception as exc:
            print(f"[avatar] discord read failed: {type(exc).__name__}: {exc}")
        urls = []
        try:
            urls.append(str(user.display_avatar.replace(size=512, format="png").url))
        except Exception:
            pass
        av = getattr(user, "avatar", None)
        if av is not None:
            urls.append(f"https://cdn.discordapp.com/avatars/{user.id}/{av.key}.png?size=512")
            urls.append(str(av.url))
        for url in dict.fromkeys(urls):
            for _ in range(2):
                try:
                    raw = await fetch_bytes(url, timeout=30, headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                    return image_utils.load_image(raw).convert("RGB").resize((size, size))
                except Exception as exc:
                    print(f"[avatar] {url} failed: {type(exc).__name__}: {exc}")
    img = Image.new("RGB", (size, size), (88, 101, 242))
    name = _clean(getattr(user, "display_name", "U") or "U")
    ImageDraw.Draw(img).text((size / 2, size / 2), name[:1].upper(),
                             font=image_utils.font(size // 2), fill=(255, 255, 255), anchor="mm")
    return img


def _circle(img: Image.Image, av: Image.Image, xy, size: int, ring=None):
    av = av.resize((size, size))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size, size], fill=255)
    if ring:
        d = ImageDraw.Draw(img)
        d.ellipse([xy[0] - 5, xy[1] - 5, xy[0] + size + 5, xy[1] + size + 5], outline=ring, width=6)
    img.paste(av, xy, mask)


def _wrap_px(d, text, font, max_w):
    lines, cur = [], ""
    for word in _clean(text).split():
        trial = f"{cur} {word}".strip()
        if d.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    if cur:
        lines.append(cur)
    return lines


async def _paste_avatar(img: Image.Image, user: discord.User | None, xy=(720, 36), size=128) -> Image.Image:
    if user is None:
        return img
    try:
        av = await _avatar_img(user, size)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, size, size], fill=255)
        img.paste(av, xy, mask)
    except Exception:
        pass
    return img


class ImageCog(commands.Cog):
    category = "Image"

    def __init__(self, bot):
        self.bot = bot

    async def _send_card(self, ctx, img: Image.Image, title: str, filename="card.png"):
        embed = utils.make_embed(self.bot, ctx.author.id, _clean(title))
        embed.set_image(url=f"attachment://{filename}")
        await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img, filename))

    async def _fake(self, ctx, title, lines, user=None, accent=(88, 101, 242),
                    bg=(49, 51, 56), kind="panel", text="", author=None):
        await utils.defer(ctx)
        target = user or ctx.author
        av = await _avatar_img(target, 512)
        name = _clean(target.display_name)
        uname = _clean(getattr(target, "name", "") or "")
        if kind == "quote":
            img = Image.new("RGB", (1200, 630), (5, 5, 8))
            left = av.resize((630, 630))
            img.paste(left, (0, 0))
            fade = Image.new("L", (1200, 630), 0)
            fd = ImageDraw.Draw(fade)
            for x in range(300, 760):
                fd.line([(x, 0), (x, 630)], fill=int(255 * (x - 300) / 460))
            fd.rectangle([760, 0, 1200, 630], fill=255)
            img.paste(Image.new("RGB", (1200, 630), (5, 5, 8)), (0, 0), fade)
            d = ImageDraw.Draw(img)
            qfont = image_utils.font(54 if len(text) <= 90 else 42)
            qlines = _wrap_px(d, text, qfont, 560)[:6]
            y = 315 - (len(qlines) * 66) // 2 - 40
            for line in qlines:
                d.text((880, y), line, font=qfont, fill=(255, 255, 255), anchor="ma")
                y += 66
            d.text((880, y + 26), f"- {name}", font=image_utils.font(34),
                   fill=(220, 222, 230), anchor="ma")
            if uname:
                d.text((880, y + 76), f"@{uname}", font=image_utils.font(30),
                       fill=(130, 140, 255), anchor="ma")
            await self._send_card(ctx, _watermark(img), "Quote")
            return
        if kind in ("message", "convo", "reply"):
            rows = []
            if kind == "message":
                rows = [(target, av, text)]
            elif kind == "reply":
                rows = [(target, av, "…"), (author or ctx.author, None, text)]
            else:
                parts = [p.strip() for p in text.split("|") if p.strip()][:5] or [text]
                for i, part in enumerate(parts):
                    rows.append((target if i % 2 == 0 else (author or ctx.author),
                                 av if i % 2 == 0 else None, part))
            # measure
            tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
            heights = []
            for _u, _a, msg in rows:
                heights.append(max(96, 44 + 42 * max(1, len(_wrap_px(tmp, msg, image_utils.font(34), 780)))))
            img = Image.new("RGB", (1040, sum(heights) + 70), (49, 51, 56))
            d = ImageDraw.Draw(img)
            y = 36
            for (u, a, msg), h in zip(rows, heights):
                if a is None:
                    a = await _avatar_img(u, 256)
                _circle(img, a, (36, y), 80)
                d.text((140, y + 2), _clean(u.display_name), font=image_utils.font(36),
                       fill=(255, 255, 255))
                nw = d.textlength(_clean(u.display_name), font=image_utils.font(36))
                d.text((152 + nw, y + 12), "Today at 2:03 AM", font=image_utils.font(26),
                       fill=(148, 155, 164))
                ly = y + 50
                for line in _wrap_px(d, msg, image_utils.font(34), 780)[:6]:
                    d.text((140, ly), line, font=image_utils.font(34), fill=(219, 222, 225))
                    ly += 42
                y += h
            await self._send_card(ctx, _watermark(img), _clean(title))
            return
        if kind == "request":
            img = Image.new("RGB", (900, 420), (43, 45, 49))
            d = ImageDraw.Draw(img)
            _circle(img, av, (50, 60), 150)
            d.text((240, 84), name, font=image_utils.font(48), fill=(255, 255, 255))
            if uname:
                d.text((240, 146), f"@{uname}", font=image_utils.font(32), fill=(181, 186, 193))
            d.text((240, 198), _clean(text)[:60], font=image_utils.font(32), fill=(219, 222, 225))
            d.rounded_rectangle([50, 290, 420, 372], radius=14, fill=(35, 165, 90))
            d.text((235, 331), "Accept", font=image_utils.font(38), fill=(255, 255, 255), anchor="mm")
            d.rounded_rectangle([450, 290, 820, 372], radius=14, fill=(78, 80, 88))
            d.text((635, 331), "Ignore", font=image_utils.font(38), fill=(255, 255, 255), anchor="mm")
            await self._send_card(ctx, _watermark(img), "Friend request")
            return
        if kind == "vc":
            img = Image.new("RGB", (860, 520), (43, 45, 49))
            d = ImageDraw.Draw(img)
            d.text((44, 36), _clean(text)[:40] or "General Voice",
                   font=image_utils.font(44), fill=(255, 255, 255))
            author_av = await _avatar_img(author or ctx.author, 256)
            members = [(target, av, True), (author or ctx.author, author_av, False)]
            y = 130
            for u, a, speaking in members:
                _circle(img, a, (54, y), 92, ring=(35, 165, 90) if speaking else None)
                d.text((180, y + 26), _clean(u.display_name), font=image_utils.font(40),
                       fill=(255, 255, 255))
                y += 140
            d.rounded_rectangle([44, 430, 816, 492], radius=12, fill=(237, 66, 69))
            d.text((430, 461), "Disconnect", font=image_utils.font(34),
                   fill=(255, 255, 255), anchor="mm")
            await self._send_card(ctx, _watermark(img), "Voice channel")
            return
        # generic polished panel (apply / report / following)
        img = Image.new("RGB", (960, 150 + 64 * len(lines)), (43, 45, 49))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 14, img.height], fill=accent)
        _circle(img, av, (44, 34), 96)
        d.text((170, 52), _clean(title), font=image_utils.font(46), fill=(255, 255, 255))
        y = 168
        for line in lines:
            for part in _wrap_px(d, line, image_utils.font(36), 830)[:2]:
                d.text((52, y), part, font=image_utils.font(36), fill=(219, 222, 225))
                y += 50
            y += 14
        await self._send_card(ctx, _watermark(img), _clean(title))

    # ---- /generate -------------------------------------------------------
    @hybrid_group("generate", "Generate polished cards")
    async def generate(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Generate",
            "Pick a subcommand: among-us, fake-apply, fake-convo, fake-message, fake-quote, "
            "fake-reply, fake-report, fake-request, fake-tiktokfollowing, fake-vc, rip, "
            "spotifylyrics, tierlist."))

    @generate.command(name="among-us", description="Drawn Among Us-style role card (random role)")
    @CD
    async def gen_among_us(self, ctx, user: discord.User | None = None):
        await utils.defer(ctx)
        target = user or ctx.author
        impostor = random.random() < 0.3
        role = "IMPOSTOR" if impostor else "CREWMATE"
        color = (220, 40, 50) if impostor else (60, 200, 220)
        img = Image.new("RGB", (900, 520), (8, 8, 18))
        d = ImageDraw.Draw(img)
        for _ in range(90):  # stars
            x, y = random.randint(0, 899), random.randint(0, 519)
            d.ellipse([x, y, x + 3, y + 3], fill=(200, 200, 230))
        # Drawn bean crewmate: body, backpack, visor, legs.
        d.rounded_rectangle([330, 150, 570, 430], radius=110, fill=color)
        d.rounded_rectangle([295, 220, 345, 370], radius=24, fill=tuple(max(0, c - 45) for c in color))
        d.rounded_rectangle([395, 195, 545, 275], radius=40, fill=(170, 225, 235), outline=(30, 40, 60), width=6)
        d.rectangle([365, 410, 435, 470], fill=color)
        d.rectangle([465, 410, 535, 470], fill=color)
        d.text((450, 60), role, font=image_utils.font(64), fill=(255, 60, 60) if impostor else (120, 230, 255), anchor="ma")
        d.text((450, 482), target.display_name[:32], font=image_utils.font(30), fill=(255, 255, 255), anchor="ma")
        img = await _paste_avatar(img, target, xy=(36, 36), size=96)
        await self._send_card(ctx, _watermark(img), f"{target.display_name} is a {role.title()}")

    @generate.command(name="fake-apply", description="Application card")
    @CD
    async def gen_fake_apply(self, ctx, user: discord.User | None = None, *, text: str = "I would love to join the team!"):
        target = user or ctx.author
        await self._fake(ctx, "Application",
                         [f"Applicant: {target.display_name}", f"Why: {text[:220]}", "Status: Pending review"],
                         user=target, accent=(87, 242, 135))

    @generate.command(name="fake-convo", description="Conversation card")
    @CD
    async def gen_fake_convo(self, ctx, user: discord.User | None = None, *, text: str = "hey! | hello there!"):
        target = user or ctx.author
        parts = [p.strip() for p in text.split("|") if p.strip()] or [text]
        lines = [f"{(target.display_name if i % 2 == 0 else ctx.author.display_name)}: {p[:160]}"
                 for i, p in enumerate(parts[:5])]
        await self._fake(ctx, "Conversation", lines, user=target, kind="convo", text=text, author=ctx.author)

    @generate.command(name="fake-message", description="Message card")
    @CD
    async def gen_fake_message(self, ctx, user: discord.User | None = None, *, text: str = "Hello everyone!"):
        target = user or ctx.author
        await self._fake(ctx, "Message", [], user=target, kind="message", text=text[:400])

    @generate.command(name="fake-quote", description="Quote card")
    @CD
    async def gen_fake_quote(self, ctx, user: discord.User | None = None, *, text: str = "Stay curious."):
        target = user or ctx.author
        await self._fake(ctx, "Quote", [], user=target, kind="quote", text=text[:300])

    @generate.command(name="fake-reply", description="Reply card")
    @CD
    async def gen_fake_reply(self, ctx, user: discord.User | None = None, *, text: str = "Totally agree!"):
        target = user or ctx.author
        await self._fake(ctx, "Reply",
                         [f"Replying to {target.display_name}", f"{ctx.author.display_name}: {text[:260]}"],
                         user=target, kind="reply", text=text[:400], author=ctx.author)

    @generate.command(name="fake-report", description="Report card")
    @CD
    async def gen_fake_report(self, ctx, user: discord.User | None = None, *, text: str = "Breaking rules in chat"):
        target = user or ctx.author
        await self._fake(ctx, "Report",
                         [f"Reported: {target.display_name}", f"Reason: {text[:220]}",
                          f"Reported by: {ctx.author.display_name}", "Status: Under review"],
                         user=target, accent=(237, 66, 69))

    @generate.command(name="fake-request", description="Friend-request card")
    @CD
    async def gen_fake_request(self, ctx, user: discord.User | None = None, *, text: str = "sent you a friend request"):
        target = user or ctx.author
        await self._fake(ctx, "Friend request", [], user=target, kind="request", text=text[:180])

    @generate.command(name="fake-tiktokfollowing", description="Following-list card")
    @CD
    async def gen_fake_tiktok(self, ctx, user: discord.User | None = None, *, text: str = "creator_one, creator_two, creator_three"):
        target = user or ctx.author
        names = [n.strip().lstrip("@") for n in text.split(",") if n.strip()][:6]
        lines = [f"{target.display_name} is following:"] + [f"@ {n[:40]}" for n in names]
        await self._fake(ctx, "Following", lines, user=target, accent=(37, 244, 238))

    @generate.command(name="fake-vc", description="Voice-channel card")
    @CD
    async def gen_fake_vc(self, ctx, user: discord.User | None = None, *, text: str = "General Voice"):
        target = user or ctx.author
        await self._fake(ctx, "Voice channel", [], user=target, kind="vc", text=text[:60], author=ctx.author)

    @generate.command(name="rip", description="Drawn tombstone card")
    @CD
    async def gen_rip(self, ctx, user: discord.User | None = None, *, text: str = "Gone but not forgotten"):
        await utils.defer(ctx)
        target = user or ctx.author
        img = Image.new("RGB", (900, 620), (26, 34, 52))
        d = ImageDraw.Draw(img)
        d.ellipse([720, 50, 810, 140], fill=(240, 240, 210))  # moon
        d.rectangle([0, 500, 900, 620], fill=(30, 70, 40))
        d.rounded_rectangle([300, 110, 600, 530], radius=130, fill=(150, 155, 165), outline=(90, 95, 105), width=6)
        d.text((450, 165), "R.I.P.", font=image_utils.font(72), fill=(40, 42, 50), anchor="ma")
        d.text((450, 270), target.display_name[:26], font=image_utils.font(40), fill=(40, 42, 50), anchor="ma")
        y = 340
        for part in textwrap.wrap(text[:160], width=26)[:3]:
            d.text((450, y), part, font=image_utils.font(30), fill=(60, 62, 72), anchor="ma")
            y += 40
        img = await _paste_avatar(img, target, xy=(36, 36), size=96)
        await self._send_card(ctx, _watermark(img), f"R.I.P. {target.display_name}")

    @generate.command(name="spotifylyrics", description="Lyrics-style card with your own text")
    @CD
    async def gen_spotify_lyrics(self, ctx, track: str = "My Song", artist: str = "Unknown Artist",
                                 *, text: str = "Sing it loud, sing it proud"):
        await utils.defer(ctx)
        img = Image.new("RGB", (900, 620), (14, 14, 18))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 900, 10], fill=(30, 215, 96))
        y = 70
        for part in textwrap.wrap(text[:320], width=30)[:6]:
            d.text((60, y), part, font=image_utils.font(46), fill=(255, 255, 255))
            y += 62
        d.text((60, 500), track[:48], font=image_utils.font(36), fill=(30, 215, 96))
        d.text((60, 548), artist[:48], font=image_utils.font(30), fill=(180, 180, 190))
        await self._send_card(ctx, _watermark(img), "Lyrics card")

    @generate.command(name="tierlist", description="Tier list card from comma-separated names")
    @CD
    async def gen_tierlist(self, ctx, *, text: str = "Alpha, Bravo, Charlie, Delta, Echo"):
        await utils.defer(ctx)
        names = [n.strip() for n in text.split(",") if n.strip()][:24] or ["(empty)"]
        tiers = [("S", (255, 90, 90)), ("A", (255, 170, 80)), ("B", (255, 230, 110)), ("C", (140, 220, 140))]
        # Spread names across tiers in order (first names rank highest).
        buckets: list[list[str]] = [[] for _ in tiers]
        for i, name in enumerate(names):
            buckets[min(len(tiers) - 1, i * len(tiers) // max(1, len(names)))].append(name)
        img = Image.new("RGB", (1000, 130 * len(tiers) + 40), (22, 22, 28))
        d = ImageDraw.Draw(img)
        for row, ((label, color), bucket) in enumerate(zip(tiers, buckets)):
            y = 20 + row * 130
            d.rectangle([20, y, 140, y + 115], fill=color)
            d.text((80, y + 57), label, font=image_utils.font(56), fill=(20, 20, 20), anchor="mm")
            d.rectangle([150, y, 980, y + 115], fill=(38, 38, 48))
            x = 170
            for name in bucket:
                label_text = name[:18]
                w = d.textlength(label_text, font=image_utils.font(30)) + 36
                if x + w > 970:
                    break
                d.rounded_rectangle([x, y + 32, x + w, y + 84], radius=14, fill=(70, 74, 95))
                d.text((x + w / 2, y + 58), label_text, font=image_utils.font(30),
                       fill=(255, 255, 255), anchor="mm")
                x += w + 14
        await self._send_card(ctx, _watermark(img), "Tier list")

    # ---- /image ----------------------------------------------------------
    @hybrid_group("image", "Image toys: asciify, button, emojimix")
    async def image(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Image", "Pick a subcommand: asciify, button, emojimix."))

    @image.command(name="asciify", description="Turn text into ASCII block art")
    @CD
    async def img_asciify(self, ctx, *, text: str = "HELLO"):
        text = "".join(c for c in text.upper() if c in _FONT)[:24].strip() or "HELLO"
        rows = ["  ".join(_FONT[c].split("/")[r] for c in text) for r in range(7)]
        art = "\n".join(rows).replace("#", "█").replace(".", " ")
        if len(art) <= 1800:
            await utils.reply(ctx, f"```\n{art}\n```")
            return
        await utils.defer(ctx)  # long text: draw the same block font as an image
        cell = 14
        img = Image.new("RGB", (len(rows[0]) * cell + 40, 7 * cell + 40), (16, 16, 22))
        d = ImageDraw.Draw(img)
        for r, row in enumerate(rows):
            for c, ch in enumerate(row):
                if ch == "#":
                    d.rectangle([20 + c * cell, 20 + r * cell,
                                 20 + (c + 1) * cell - 2, 20 + (r + 1) * cell - 2], fill=(140, 230, 160))
        embed = utils.make_embed(self.bot, ctx.author.id, "ASCII art")
        embed.set_image(url="attachment://ascii.png")
        await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img, "ascii.png"))

    @image.command(name="button", description="Draw a button image with a label and color")
    @CD
    async def img_button(self, ctx, color: str = "blurple", *, label: str = "Click me"):
        await utils.defer(ctx)
        fill = _parse_color(color)
        img = Image.new("RGB", (760, 300), (30, 31, 40))
        d = ImageDraw.Draw(img)
        text = label[:40]
        w = min(680, max(240, d.textlength(text, font=image_utils.font(44)) + 110))
        x0 = (760 - w) / 2
        d.rounded_rectangle([x0, 95, x0 + w, 205], radius=22, fill=fill)
        lum = 0.299 * fill[0] + 0.587 * fill[1] + 0.114 * fill[2]
        d.text((380, 150), text, font=image_utils.font(44),
               fill=(20, 20, 20) if lum > 170 else (255, 255, 255), anchor="mm")
        embed = utils.make_embed(self.bot, ctx.author.id, "Button")
        embed.set_image(url="attachment://button.png")
        await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img, "button.png"))

    @image.command(name="emojimix", description="Combine two emojis into one drawn card")
    @CD
    async def img_emojimix(self, ctx, emoji1: str, emoji2: str):
        await utils.defer(ctx)
        img = Image.new("RGBA", (720, 460), (28, 29, 40, 255))
        d = ImageDraw.Draw(img)
        d.text((360, 36), "Emoji mix", font=image_utils.font(40), fill=(255, 255, 255), anchor="ma")
        custom = re.compile(r"<(a?):\w+:(\d+)>")
        for i, raw in enumerate((emoji1, emoji2)):
            cx = 210 + i * 300
            m = custom.fullmatch(raw.strip())
            pasted = False
            if m:  # custom Discord emoji: fetch from the Discord CDN and blend in
                ext = "gif" if m.group(1) else "png"
                url = f"https://cdn.discordapp.com/emojis/{m.group(2)}.{ext}?size=256"
                try:
                    await guard_public_url(url)
                    pic = image_utils.load_image(await fetch_bytes(url)).resize((220, 220))
                    img.alpha_composite(pic, (cx - 110, 130))
                    pasted = True
                except (HttpError, Exception):
                    pasted = False
            if not pasted:  # unicode emoji: draw the character itself, big
                d.text((cx, 240), raw.strip()[:4], font=image_utils.font(150), anchor="mm")
        d.text((360, 240), "+", font=image_utils.font(64), fill=(200, 200, 220), anchor="mm")
        embed = utils.make_embed(self.bot, ctx.author.id, "Emoji mix")
        embed.set_image(url="attachment://emojimix.png")
        await utils.reply(ctx, embed=embed, file=utils.pil_to_file(img.convert("RGB"), "emojimix.png"))


async def setup(bot):
    await bot.add_cog(ImageCog(bot))
