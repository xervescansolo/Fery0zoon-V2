"""Telegram category: public t.me page lookups only.

Everything here reads publicly visible pages (t.me / t.me/s / embed view)
or, when TELEGRAM_BOT_TOKEN is configured, the official Bot API. Private
chats, phone numbers and non-public IDs are never exposed: when Telegram
does not publish a value, the command says so instead of guessing.
"""
from __future__ import annotations

import html as html_lib
import io
import re
import unicodedata
from urllib.parse import quote, urlparse

import discord
from discord.ext import commands
from PIL import Image, ImageDraw

from config import settings
from core import image_utils, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json, fetch_text, guard_public_url

_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,63}$")
_TME_HOSTS = {"t.me", "telegram.me", "telegram.dog", "www.t.me"}


# ---------------------------------------------------------------- parsing --
def clean_username(raw: str) -> str:
    """Accept '@name', 'name' or a t.me/name link; return '' when invalid."""
    text = (raw or "").strip()
    if "://" in text or text.lower().startswith(("t.me/", "telegram.me/")):
        parsed = urlparse(text if "://" in text else f"https://{text}")
        if (parsed.hostname or "").lower() not in _TME_HOSTS:
            return ""
        parts = [p for p in parsed.path.split("/") if p]
        if parts and parts[0] == "s":
            parts = parts[1:]
        text = parts[0] if parts else ""
    text = text.lstrip("@").strip().strip("/")
    return text if _USERNAME_RE.match(text) else ""


def strip_tags(fragment: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", fragment or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def og_data(page: str) -> dict[str, str]:
    """OpenGraph / twitter meta tags, either attribute order."""
    out: dict[str, str] = {}
    for tag in re.findall(r"(?is)<meta\b[^>]*>", page):
        key = re.search(r'(?:property|name)\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        val = re.search(r'content\s*=\s*["\']([^"\']*)["\']', tag, re.I)
        if key and val:
            out.setdefault(key.group(1).lower(), html_lib.unescape(val.group(1)).strip())
    title = re.search(r"(?is)<title>(.*?)</title>", page)
    if title:
        out.setdefault("title", strip_tags(title.group(1)))
    return out


def page_extra(page: str) -> str:
    """The '12 345 subscribers' / 'bot' line on a t.me profile page."""
    match = re.search(r'(?is)class="tgme_page_extra"[^>]*>(.*?)</div>', page)
    return strip_tags(match.group(1)) if match else ""


def parse_posts(page: str, channel: str, limit: int = 8) -> list[dict[str, str]]:
    """Recent public posts from a t.me/s/{channel} page."""
    posts: list[dict[str, str]] = []
    chunks = re.split(r'(?=<div class="tgme_widget_message_wrap)', page)
    for chunk in chunks:
        post_id = re.search(r'data-post="([^"]+)"', chunk)
        if not post_id:
            continue
        body = re.search(
            r'(?is)class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', chunk)
        when = re.search(r'<time[^>]+datetime="([^"]+)"', chunk)
        views = re.search(r'(?is)tgme_widget_message_views"[^>]*>(.*?)</span>', chunk)
        posts.append({
            "id": post_id.group(1),
            "url": f"https://t.me/{post_id.group(1)}",
            "text": strip_tags(body.group(1)) if body else "",
            "date": when.group(1)[:16].replace("T", " ") if when else "",
            "views": strip_tags(views.group(1)) if views else "",
        })
    return posts[-limit:][::-1]


async def fetch_page(url: str) -> str:
    await guard_public_url(url)
    return await fetch_text(url, max_bytes=1024 * 1024, timeout=20)


def profile_embed(ctx, username: str, page: str, title_prefix: str) -> discord.Embed:
    og = og_data(page)
    name = og.get("og:title") or username
    desc = og.get("og:description") or ""
    extra = page_extra(page)
    embed = utils.make_embed(
        ctx.bot, ctx.author.id, f"{title_prefix}: {utils.truncate(name, 80)}",
        utils.truncate(desc, 900) or "No public description on the t.me page.")
    embed.add_field(name="Username", value=f"[@{username}](https://t.me/{username})")
    if extra:
        embed.add_field(name="Public stats", value=utils.truncate(extra, 200))
    image = og.get("og:image") or ""
    if image.startswith("https://"):
        embed.set_thumbnail(url=image)
    return embed


async def bot_api(method: str, params: dict | None = None) -> dict:
    """Official Bot API call with the configured token (never echoed)."""
    token = (settings.telegram_bot_token or "").strip()
    if not token:
        raise HttpError("no-token")
    data = await fetch_json(f"https://api.telegram.org/bot{token}/{method}",
                            params=params or {}, cache_ttl=0, timeout=15)
    if not isinstance(data, dict) or not data.get("ok"):
        raise HttpError("Telegram Bot API rejected the request.")
    return data.get("result") or {}


class Telegram(commands.Cog):
    """Public Telegram lookups via t.me pages and the Bot API."""

    category = "Telegram"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="telegram", description="Public Telegram lookups")
    async def telegram(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            names = ", ".join(sorted(c.name for c in self.telegram.commands))
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "✈️ Telegram",
                f"Public-data lookups only. Subcommands: {names}"))

    async def _profile(self, ctx, raw: str) -> tuple[str, str] | None:
        """Resolve + fetch a t.me profile page, or send a clear error."""
        username = clean_username(raw)
        if not username:
            await utils.error(ctx, "Give a valid Telegram username or t.me link, "
                                   "e.g. `telegram` or `@telegram`.")
            return None
        await utils.defer(ctx)
        try:
            page = await fetch_page(f"https://t.me/{quote(username)}")
        except HttpError as exc:
            await utils.error(ctx, f"Could not fetch the public page for "
                                   f"@{username}: {exc}")
            return None
        if "tgme_page" not in page and "og:title" not in page:
            await utils.error(ctx, f"No public t.me page found for @{username}. "
                                   "It may not exist, or Telegram blocked the lookup.")
            return None
        return username, page

    async def _channel_posts(self, ctx, raw: str, title: str, text_only: bool):
        username = clean_username(raw)
        if not username:
            await utils.error(ctx, "Give a public channel username or t.me link.")
            return
        await utils.defer(ctx)
        try:
            page = await fetch_page(f"https://t.me/s/{quote(username)}")
        except HttpError as exc:
            await utils.error(ctx, f"Could not fetch t.me/s/{username}: {exc}")
            return
        posts = parse_posts(page, username)
        if not posts:
            await utils.error(
                ctx, f"No public posts could be read for @{username}. Only public "
                     "channels expose a t.me/s preview; private groups/chats do not.")
            return
        lines = []
        for post in posts:
            meta = " · ".join(x for x in (post["date"],
                                          f"👁 {post['views']}" if post["views"] else "") if x)
            body = utils.truncate(post["text"] or "(media / no text)", 280 if text_only else 180)
            head = f"[{post['id'].split('/')[-1]}]({post['url']})"
            lines.append(f"{head} {meta}\n{body}" if meta else f"{head}\n{body}")
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"{title}: @{username}",
                                 utils.truncate("\n\n".join(lines), 3900))
        embed.set_footer(text=f"{settings.bot_name} · public preview t.me/s/{username}")
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------ commands --
    @telegram.command(name="archive", description="Recent public posts of a channel")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def archive(self, ctx: commands.Context, channel: str = ""):
        await self._channel_posts(ctx, channel, "🗂️ Channel archive", text_only=False)

    @telegram.command(name="history", description="Recent public messages of a channel")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def history(self, ctx: commands.Context, channel: str = ""):
        await self._channel_posts(ctx, channel, "🕘 Recent messages", text_only=True)

    @telegram.command(name="avatars", description="Public profile photo of a Telegram user/channel")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def avatars(self, ctx: commands.Context, username: str = ""):
        got = await self._profile(ctx, username)
        if not got:
            return
        name, page = got
        image = og_data(page).get("og:image") or ""
        if not image.startswith("https://"):
            await utils.error(ctx, f"@{name} has no public profile photo on t.me.")
            return
        embed = utils.make_embed(
            ctx.bot, ctx.author.id, f"🖼️ @{name}",
            "Public profile photo from the t.me page (Telegram only publishes "
            "the current photo publicly, not a full avatar history).")
        embed.set_image(url=image)
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="bot", description="Look up a public Telegram bot")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def telegram_bot(self, ctx: commands.Context, username: str = ""):
        name = clean_username(username)
        if name and not name.lower().endswith("bot"):
            await utils.error(ctx, "Telegram bot usernames end in `bot`, "
                                   f"e.g. `@BotFather`. `@{name}` does not.")
            return
        got = await self._profile(ctx, username)
        if not got:
            return
        name, page = got
        embed = profile_embed(ctx, name, page, "🤖 Telegram bot")
        embed.add_field(name="Open in Telegram",
                        value=f"[t.me/{name}](https://t.me/{name})")
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="connections", description="Public links found on a t.me page")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def connections(self, ctx: commands.Context, username: str = ""):
        got = await self._profile(ctx, username)
        if not got:
            return
        name, page = got
        hrefs = [html_lib.unescape(h) for h in
                 re.findall(r'href=["\'](https?://[^"\']+)["\']', page, re.I)]
        external, telegram_links = [], []
        for href in hrefs:
            host = (urlparse(href).hostname or "").lower()
            if host in _TME_HOSTS:
                other = clean_username(href)
                if other and other.lower() != name.lower():
                    telegram_links.append(f"[@{other}](https://t.me/{other})")
            elif host and not host.endswith(("telegram.org", "telegram.com")):
                external.append(href)
        external = list(dict.fromkeys(external))[:10]
        telegram_links = list(dict.fromkeys(telegram_links))[:10]
        if not external and not telegram_links:
            await utils.error(ctx, f"No public links were found on the t.me page "
                                   f"of @{name}.")
            return
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"🔗 Connections: @{name}",
                                 "Links publicly listed on the t.me page only.")
        if external:
            embed.add_field(name="External links", inline=False,
                            value=utils.truncate("\n".join(external), 1000))
        if telegram_links:
            embed.add_field(name="Telegram links", inline=False,
                            value=utils.truncate("\n".join(telegram_links), 1000))
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="emoji", description="Inspect an emoji: codepoints, name, large render")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def emoji(self, ctx: commands.Context, *, emoji: str = ""):
        text = (emoji or "").strip()
        if not text:
            await utils.error(ctx, "Give an emoji to inspect, e.g. `🔥`.")
            return
        text = text.split()[0][:16]
        rows = []
        for char in text:
            try:
                label = unicodedata.name(char)
            except ValueError:
                label = "UNKNOWN"
            rows.append(f"`U+{ord(char):04X}` {char} — {label.title()} "
                        f"({unicodedata.category(char)})")
        # Telegram-style large render card.
        canvas = Image.new("RGB", (640, 640), (24, 32, 46))
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle([24, 24, 616, 616], radius=48,
                               fill=(35, 46, 66), outline=(80, 170, 235), width=4)
        rendered = False
        try:
            from PIL import ImageFont
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109)
            # Noto Color Emoji is a bitmap strike font: render small, upscale.
            layer = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
            ImageDraw.Draw(layer).text((20, 20), text, font=font, embedded_color=True)
            layer = layer.resize((420, 420), Image.NEAREST)
            canvas.paste(layer, (110, 80), layer)
            rendered = True
        except Exception:
            draw.text((270, 240), text, font=image_utils.font(120),
                      fill=(255, 255, 255))
        draw.text((48, 548), " ".join(f"U+{ord(c):04X}" for c in text)[:40],
                  font=image_utils.font(30), fill=(180, 210, 240))
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"😀 Emoji {text}",
                                 "\n".join(rows[:12]))
        if not rendered:
            embed.set_footer(text="Color emoji font unavailable on this host; "
                                  "codepoints above are still exact.")
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        buf.seek(0)
        embed.set_image(url="attachment://emoji.png")
        await utils.reply(ctx, embed=embed,
                          file=discord.File(buf, filename="emoji.png"))

    @telegram.command(name="giftinfo", description="Public info for a Telegram gift / NFT page")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def giftinfo(self, ctx: commands.Context, link: str = ""):
        raw = (link or "").strip()
        if not raw:
            await utils.error(ctx, "Give a public t.me gift link, e.g. "
                                   "`https://t.me/nft/PlushPepe-1`.")
            return
        if "://" in raw or raw.lower().startswith(("t.me/", "telegram.me/")):
            url = raw if "://" in raw else f"https://{raw}"
            if (urlparse(url).hostname or "").lower() not in _TME_HOSTS:
                await utils.error(ctx, "Only public t.me gift/page links are supported.")
                return
        else:  # bare gift slug
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", raw):
                await utils.error(ctx, "That does not look like a gift slug or t.me link.")
                return
            url = f"https://t.me/nft/{quote(raw)}"
        await utils.defer(ctx)
        try:
            page = await fetch_page(url)
        except HttpError as exc:
            await utils.error(ctx, f"Could not fetch that gift page: {exc}")
            return
        og = og_data(page)
        if not og.get("og:title"):
            await utils.error(ctx, "No public gift data found at that link. It may "
                                   "not exist, or Telegram blocked the lookup.")
            return
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"🎁 {utils.truncate(og['og:title'], 90)}",
                                 utils.truncate(og.get("og:description") or "", 900))
        embed.add_field(name="Link", value=url)
        if (og.get("og:image") or "").startswith("https://"):
            embed.set_image(url=og["og:image"])
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="group", description="Public info for a Telegram group/channel")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def group(self, ctx: commands.Context, username: str = ""):
        got = await self._profile(ctx, username)
        if not got:
            return
        name, page = got
        embed = profile_embed(ctx, name, page, "👥 Telegram")
        extra = page_extra(page).lower()
        kind = ("channel" if "subscriber" in extra else
                "group" if "member" in extra else
                "bot" if "bot" in extra else "user / unknown")
        embed.add_field(name="Type (from public page)", value=kind)
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="id", description="Resolve a Telegram username to its numeric ID")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def id_cmd(self, ctx: commands.Context, username: str = ""):
        name = clean_username(username)
        if not name:
            await utils.error(ctx, "Give a valid Telegram username or t.me link.")
            return
        await utils.defer(ctx)
        if (settings.telegram_bot_token or "").strip():
            try:
                chat = await bot_api("getChat", {"chat_id": f"@{name}"})
                embed = utils.make_embed(ctx.bot, ctx.author.id, f"🪪 @{name}",
                                         "Resolved via the official Bot API.")
                embed.add_field(name="Numeric ID", value=f"`{chat.get('id')}`")
                embed.add_field(name="Type", value=str(chat.get("type") or "unknown"))
                title = chat.get("title") or chat.get("first_name") or ""
                if title:
                    embed.add_field(name="Name", value=utils.truncate(str(title), 100))
                await utils.reply(ctx, embed=embed)
                return
            except HttpError:
                pass  # fall through to the public-page explanation
        got = await self._profile(ctx, name)
        if not got:
            return
        _, page = got
        embed = profile_embed(ctx, name, page, "🪪 Telegram")
        embed.add_field(
            name="Numeric ID", inline=False,
            value="❌ Could not be resolved: Telegram does not publish numeric "
                  "IDs on t.me pages. Set `TELEGRAM_BOT_TOKEN` in the bot's "
                  "`.env` so the Bot API can resolve public chats the bot "
                  "can access; otherwise the ID stays private.")
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="me", description="Identity of the configured Telegram bot")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def me(self, ctx: commands.Context):
        if not (settings.telegram_bot_token or "").strip():
            await utils.error(ctx, utils.missing_key(ctx, "TELEGRAM_BOT_TOKEN"))
            return
        await utils.defer(ctx)
        try:
            info = await bot_api("getMe")
        except HttpError as exc:
            await utils.error(ctx, f"Bot API getMe failed: {exc} "
                                   "Check that TELEGRAM_BOT_TOKEN is valid.")
            return
        embed = utils.make_embed(ctx.bot, ctx.author.id, "🤖 Configured Telegram bot",
                                 "Identity from the official Bot API `getMe`.")
        embed.add_field(name="Name", value=str(info.get("first_name") or "—"))
        if info.get("username"):
            embed.add_field(name="Username",
                            value=f"[@{info['username']}](https://t.me/{info['username']})")
        embed.add_field(name="Numeric ID", value=f"`{info.get('id')}`")
        embed.add_field(name="Can join groups",
                        value="yes" if info.get("can_join_groups") else "no")
        embed.add_field(name="Reads all group messages",
                        value="yes" if info.get("can_read_all_group_messages") else "no")
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="message", description="Read a public Telegram channel message")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def message(self, ctx: commands.Context, link: str = ""):
        raw = (link or "").strip()
        match = re.search(r"(?:t\.me/|telegram\.me/)?(?:s/)?([A-Za-z][A-Za-z0-9_]{2,})/(\d+)",
                          raw)
        if not match:
            await utils.error(ctx, "Give a public message link like "
                                   "`https://t.me/durov/123`.")
            return
        channel, post_id = match.group(1), match.group(2)
        await utils.defer(ctx)
        url = f"https://t.me/{quote(channel)}/{post_id}?embed=1&mode=tme"
        try:
            page = await fetch_page(url)
        except HttpError as exc:
            await utils.error(ctx, f"Could not fetch that message: {exc}")
            return
        posts = parse_posts(page, channel, limit=1)
        og = og_data(page)
        text = (posts[0]["text"] if posts else "") or og.get("og:description") or ""
        if not text and not og.get("og:title"):
            await utils.error(ctx, "No public message data found. The post may be "
                                   "deleted, private, or Telegram blocked the lookup.")
            return
        embed = utils.make_embed(
            ctx.bot, ctx.author.id,
            f"💬 @{channel} · post {post_id}",
            utils.truncate(text or "(media / no text)", 3500))
        embed.add_field(name="Link", value=f"https://t.me/{channel}/{post_id}")
        if posts and posts[0]["date"]:
            embed.add_field(name="Date (UTC)", value=posts[0]["date"])
        if posts and posts[0]["views"]:
            embed.add_field(name="Views", value=posts[0]["views"])
        photo = re.search(r"background-image:url\(['\"](https://[^'\"]+)['\"]\)", page)
        image = photo.group(1) if photo else og.get("og:image") or ""
        if image.startswith("https://"):
            embed.set_image(url=image)
        await utils.reply(ctx, embed=embed)

    @telegram.command(name="whois", description="Combined public Telegram profile lookup")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def whois(self, ctx: commands.Context, username: str = ""):
        got = await self._profile(ctx, username)
        if not got:
            return
        name, page = got
        embed = profile_embed(ctx, name, page, "🔎 Telegram whois")
        extra = page_extra(page).lower()
        kind = ("channel" if "subscriber" in extra else
                "group" if "member" in extra else
                "bot" if "bot" in extra else "user / unknown")
        embed.add_field(name="Type (from public page)", value=kind)
        # Numeric ID only when the Bot API can legitimately resolve it.
        if (settings.telegram_bot_token or "").strip():
            try:
                chat = await bot_api("getChat", {"chat_id": f"@{name}"})
                embed.add_field(name="Numeric ID (Bot API)", value=f"`{chat.get('id')}`")
            except HttpError:
                embed.add_field(name="Numeric ID", value="not resolvable via Bot API")
        else:
            embed.add_field(name="Numeric ID",
                            value="not public (needs TELEGRAM_BOT_TOKEN)")
        # Recent public posts, when this is a public channel.
        try:
            posts = parse_posts(await fetch_page(f"https://t.me/s/{quote(name)}"),
                                name, limit=3)
        except HttpError:
            posts = []
        if posts:
            embed.add_field(
                name="Latest public posts", inline=False,
                value=utils.truncate("\n".join(
                    f"[{p['id'].split('/')[-1]}]({p['url']}) "
                    f"{utils.truncate(p['text'] or '(media)', 90)}" for p in posts), 1000))
        hrefs = {html_lib.unescape(h) for h in
                 re.findall(r'href=["\'](https?://[^"\']+)["\']', page, re.I)
                 if (urlparse(h).hostname or "").lower() not in _TME_HOSTS
                 and not (urlparse(h).hostname or "").lower().endswith("telegram.org")}
        if hrefs:
            embed.add_field(name="Public external links", inline=False,
                            value=utils.truncate("\n".join(sorted(hrefs)[:5]), 800))
        await utils.reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(Telegram(bot))
