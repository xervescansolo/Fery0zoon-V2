"""Social category: public pages only. Blocked/private content is reported as
blocked — results are never invented."""
from __future__ import annotations

import asyncio
import html as html_lib
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, quote_plus, urljoin, urlparse

import aiohttp
from discord.ext import commands

from core import utils
from core.factory import hybrid_group
from core.http import HEADERS, HttpError, fetch_json, guard_public_url

CD = commands.cooldown(1, 10, commands.BucketType.user)
_BROWSER_HEADERS = {**HEADERS, "User-Agent": "Mozilla/5.0 (compatible; Fery0zoonBot/2.0)"}


async def _fetch_page(url: str, max_bytes: int = 512 * 1024) -> tuple[int, str, str]:
    """GET a user-supplied public URL, re-guarding every redirect hop."""
    current = await guard_public_url(url)
    async with aiohttp.ClientSession(headers=_BROWSER_HEADERS,
                                     timeout=aiohttp.ClientTimeout(total=15)) as session:
        for _ in range(4):
            async with session.get(current, allow_redirects=False) as resp:
                if resp.status in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                    current = await guard_public_url(urljoin(current, resp.headers["Location"]))
                    continue
                body = await resp.content.read(max_bytes)
                return resp.status, body.decode("utf-8", "replace"), current
    raise HttpError("Too many redirects.")


def _og_meta(page: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for tag in re.findall(r"<meta[^>]+>", page, flags=re.I):
        key = re.search(r'(?:property|name)=["\']([^"\']+)["\']', tag, flags=re.I)
        val = re.search(r'content=["\']([^"\']*)["\']', tag, flags=re.I)
        if key and val:
            meta.setdefault(key.group(1).lower(), html_lib.unescape(val.group(1)))
    title = re.search(r"<title[^>]*>([^<]+)</title>", page, flags=re.I)
    if title:
        meta.setdefault("title", html_lib.unescape(title.group(1).strip()))
    return meta


def _host_ok(url: str, domains: tuple[str, ...]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in domains)


class SocialCog(commands.Cog):
    category = "Social"

    def __init__(self, bot):
        self.bot = bot
        self._scans: dict[int, asyncio.Task] = {}  # user_id -> running socialscan

    async def _og_card(self, ctx, url: str, domains: tuple[str, ...], label: str):
        if not _host_ok(url, domains):
            return await utils.error(ctx, f"Give a public {label} link "
                                          f"({' / '.join(domains)}).")
        await utils.defer(ctx)
        try:
            status, page, final_url = await _fetch_page(url)
        except HttpError as exc:
            return await utils.error(ctx, str(exc))
        except Exception:
            status, page, final_url = 0, "", url
        meta = _og_meta(page) if page else {}
        title = meta.get("og:title") or meta.get("title") or ""
        desc = meta.get("og:description") or meta.get("description") or ""
        image = meta.get("og:image") or ""
        if status != 200 or not (title or desc or image):
            embed = utils.make_embed(
                self.bot, ctx.author.id, f"{label} link",
                f"{url}\n\nThe public page could not be read "
                f"(HTTP {status or 'error'} — it may be private, login-walled, or blocking bots), "
                "so only the link is shown. Nothing was guessed.")
            return await utils.reply(ctx, embed=embed)
        embed = utils.make_embed(self.bot, ctx.author.id, utils.truncate(title, 240) or f"{label} post",
                                 (utils.truncate(desc, 900) + f"\n\n{final_url}").strip())
        if image.startswith("http"):
            embed.set_image(url=image)
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------- instagram
    @hybrid_group("instagram", "Instagram public links")
    async def instagram(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Instagram", "Pick a subcommand: repost."))

    @instagram.command(name="repost", description="Preview card for a public Instagram post/reel link")
    @CD
    async def instagram_repost(self, ctx, url: str):
        await self._og_card(ctx, url, ("instagram.com",), "Instagram")

    # ------------------------------------------------------------- pinterest
    @hybrid_group("pinterest", "Pinterest public pins and search")
    async def pinterest(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Pinterest", "Pick a subcommand: pin, search."))

    @pinterest.command(name="pin", description="Preview card for a public Pinterest pin link")
    @CD
    async def pinterest_pin(self, ctx, url: str):
        await self._og_card(ctx, url, ("pinterest.com", "pin.it"), "Pinterest")

    @pinterest.command(name="search", description="Pinterest search link + public preview images if readable")
    @CD
    async def pinterest_search(self, ctx, *, query: str):
        link = f"https://www.pinterest.com/search/pins/?q={quote_plus(query)}"
        await utils.defer(ctx)
        images: list[str] = []
        try:
            status, page, _ = await _fetch_page(link)
            if status == 200:
                seen: set[str] = set()
                for img in re.findall(r"https://i\.pinimg\.com/[^\"'\\ ]+\.(?:jpg|png|webp)", page):
                    if img not in seen and "/75x75" not in img:
                        seen.add(img)
                        images.append(img)
                    if len(images) >= 4:
                        break
        except Exception:
            images = []
        if not images:
            return await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, f"📌 Pinterest: {query[:60]}",
                f"Search: {link}\n\nPinterest blocked the public preview read, "
                "so no results are shown rather than inventing any."))
        embed = utils.make_embed(self.bot, ctx.author.id, f"📌 Pinterest: {query[:60]}",
                                 f"Search: {link}\nPreview images from the public page:")
        embed.set_image(url=images[0])
        extra = []
        for img in images[1:]:
            e = utils.make_embed(self.bot, ctx.author.id)
            e.set_image(url=img)
            extra.append(e)
        await utils.reply(ctx, embeds=[embed, *extra])

    # ---------------------------------------------------------------- sherlock
    @hybrid_group("sherlock", "Username scan controls")
    async def sherlock(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Sherlock", "Pick a subcommand: cancel."))

    @sherlock.command(name="cancel", description="Cancel your running social scan")
    async def sherlock_cancel(self, ctx):
        task = self._scans.get(ctx.author.id)
        if task and not task.done():
            task.cancel()
            await utils.ok(ctx, "🛑 Scan cancelling", "Your running social scan was cancelled.")
        else:
            await utils.error(ctx, "You have no running social scan.")

    # ------------------------------------------------------------------ social
    @hybrid_group("social", "Public username scan and Steam profiles")
    async def social(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Social", "Pick a subcommand: socialscan, steam."))

    _PLATFORMS = [
        ("GitHub", "https://github.com/{u}"), ("GitLab", "https://gitlab.com/{u}"),
        ("Reddit", "https://www.reddit.com/user/{u}"), ("Twitch", "https://www.twitch.tv/{u}"),
        ("YouTube", "https://www.youtube.com/@{u}"), ("TikTok", "https://www.tiktok.com/@{u}"),
        ("Instagram", "https://www.instagram.com/{u}"), ("X", "https://x.com/{u}"),
        ("Pinterest", "https://www.pinterest.com/{u}"), ("Steam", "https://steamcommunity.com/id/{u}"),
        ("Last.fm", "https://www.last.fm/user/{u}"), ("Spotify", "https://open.spotify.com/user/{u}"),
        ("SoundCloud", "https://soundcloud.com/{u}"), ("Telegram", "https://t.me/{u}"),
    ]

    async def _scan(self, username: str) -> list[tuple[str, str, str]]:
        semaphore = asyncio.Semaphore(6)

        async def check(session, name: str, template: str):
            url = template.format(u=quote(username))
            async with semaphore:
                try:
                    async with session.get(url, allow_redirects=True) as resp:
                        await resp.content.read(2048)
                        if resp.status == 200 and "/login" not in str(resp.url):
                            return name, "found", url
                        if resp.status in (404, 410):
                            return name, "not found", url
                        return name, f"unknown (HTTP {resp.status})", url
                except asyncio.CancelledError:
                    raise
                except Exception:
                    return name, "unknown (no response)", url

        async with aiohttp.ClientSession(headers=_BROWSER_HEADERS,
                                         timeout=aiohttp.ClientTimeout(total=10)) as session:
            return await asyncio.gather(*(check(session, n, t) for n, t in self._PLATFORMS))

    @social.command(name="socialscan", description="Check a username across public platforms (heuristic)")
    @CD
    async def social_socialscan(self, ctx, username: str):
        username = username.strip().lstrip("@")
        if not re.fullmatch(r"[\w.\-]{1,64}", username):
            return await utils.error(ctx, "Give a plain username (letters, numbers, . _ -).")
        if ctx.author.id in self._scans and not self._scans[ctx.author.id].done():
            return await utils.error(ctx, "You already have a scan running — "
                                          "cancel it with `/sherlock cancel`.")
        await utils.defer(ctx)
        task = asyncio.create_task(self._scan(username))
        self._scans[ctx.author.id] = task
        try:
            results = await task
        except asyncio.CancelledError:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🛑 Scan cancelled",
                f"The scan for `{username}` was cancelled."))
            return
        finally:
            self._scans.pop(ctx.author.id, None)
        icons = {"found": "✅", "not found": "❌"}
        lines = [f"{icons.get(state, '❓')} **{name}** — {state}"
                 + (f" · {url}" if state == "found" else "")
                 for name, state, url in results]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🔎 Social scan: {username}",
            "\n".join(lines) + "\n\n*Heuristic only: based on public profile-page status codes. "
                               "A 200 does not prove the account belongs to any person.*"))

    @social.command(name="steam", description="Public Steam profile by vanity name, ID, or link")
    @CD
    async def social_steam(self, ctx, profile: str):
        raw = profile.strip()
        m = re.search(r"steamcommunity\.com/(id|profiles)/([^/?#]+)", raw)
        if m:
            kind, value = m.group(1), m.group(2)
        elif re.fullmatch(r"\d{17}", raw):
            kind, value = "profiles", raw
        elif re.fullmatch(r"[\w.\-]{1,64}", raw):
            kind, value = "id", raw
        else:
            return await utils.error(ctx, "Give a Steam vanity name, 17-digit ID, or profile link.")
        url = f"https://steamcommunity.com/{kind}/{quote(value)}/?xml=1"
        await utils.defer(ctx)
        try:
            await guard_public_url(url)
            status, page, _ = await _fetch_page(url)
            root = ET.fromstring(page) if status == 200 else None
        except Exception:
            root = None
        if root is None or root.findtext("error"):
            return await utils.error(
                ctx, "That Steam profile could not be read — it may not exist or may be private.\n"
                     f"https://steamcommunity.com/{kind}/{value}")
        def field(tag):
            return (root.findtext(tag) or "").strip()
        lines = [f"State: {field('onlineState') or '—'}",
                 f"Status: {field('stateMessage') or '—'}",
                 f"Member since: {field('memberSince') or '—'}",
                 f"Location: {field('location') or '—'}",
                 f"VAC banned: {field('vacBanned') or '—'}",
                 f"SteamID64: {field('steamID64') or '—'}",
                 f"https://steamcommunity.com/{kind}/{value}"]
        embed = utils.make_embed(self.bot, ctx.author.id,
                                 f"🎮 {field('steamID') or value}", "\n".join(lines))
        if field("avatarFull"):
            embed.set_thumbnail(url=field("avatarFull"))
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------------ tiktok
    @hybrid_group("tiktok", "TikTok public links")
    async def tiktok(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "TikTok", "Pick a subcommand: country video, repost."))

    @tiktok.group(name="country", description="Public region info for a TikTok video")
    async def tiktok_country(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "TikTok country", "Pick a subcommand: video."))

    @tiktok_country.command(name="video", description="Region from public video page metadata, if exposed")
    @CD
    async def tiktok_country_video(self, ctx, url: str):
        if not _host_ok(url, ("tiktok.com",)):
            return await utils.error(ctx, "Give a public TikTok video link (tiktok.com).")
        await utils.defer(ctx)
        region = ""
        try:
            status, page, _ = await _fetch_page(url, max_bytes=1024 * 1024)
            if status == 200:
                for pattern in (r'"region"\s*:\s*"([A-Z]{2})"', r'"countryCode"\s*:\s*"([A-Z]{2})"',
                                r'"country"\s*:\s*"([A-Z]{2})"'):
                    m = re.search(pattern, page)
                    if m:
                        region = m.group(1)
                        break
        except Exception:
            region = ""
        if region:
            desc = (f"The public page metadata for this video exposes region code **{region}**.\n"
                    f"{url}\n\n*This is what the page itself reports; it can reflect the "
                    "uploader's region setting and is not verified beyond that.*")
        else:
            desc = (f"{url}\n\nTikTok does not publicly expose this video's country in the "
                    "page metadata we can read, so it can't be determined publicly. "
                    "We won't guess.")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🌍 TikTok video country", desc))

    @tiktok.command(name="repost", description="Preview card for a public TikTok video link")
    @CD
    async def tiktok_repost(self, ctx, url: str):
        await self._og_card(ctx, url, ("tiktok.com",), "TikTok")

    # ----------------------------------------------------------------------- x
    @hybrid_group("x", "X (Twitter) public posts")
    async def x(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "X", "Pick a subcommand: repost."))

    @x.command(name="repost", description="Preview card for a public X post link")
    @CD
    async def x_repost(self, ctx, url: str):
        if not _host_ok(url, ("x.com", "twitter.com")):
            return await utils.error(ctx, "Give a public X post link (x.com / twitter.com).")
        await utils.defer(ctx)
        m = re.search(r"/([^/?#]+)/status/(\d+)", urlparse(url).path)
        # 1) Official oEmbed (public posts only).
        try:
            data = await fetch_json("https://publish.twitter.com/oembed",
                                    params={"url": url, "omit_script": "true"})
            text = re.sub(r"<[^>]+>", " ", str((data or {}).get("html") or ""))
            text = re.sub(r"\s+", " ", html_lib.unescape(text)).strip()
            if text:
                return await utils.reply(ctx, embed=utils.make_embed(
                    self.bot, ctx.author.id, f"𝕏 {(data or {}).get('author_name', 'Post')}",
                    f"{utils.truncate(text, 1200)}\n\n{url}"))
        except HttpError:
            pass
        # 2) Public embed API fallback.
        if m:
            try:
                data = await fetch_json(f"https://api.vxtwitter.com/{quote(m.group(1))}/status/{m.group(2)}")
                if data and data.get("text"):
                    embed = utils.make_embed(
                        self.bot, ctx.author.id,
                        f"𝕏 {data.get('user_name', m.group(1))} (@{data.get('user_screen_name', m.group(1))})",
                        f"{utils.truncate(str(data['text']), 1200)}\n\n{url}")
                    media = data.get("mediaURLs") or []
                    if media:
                        embed.set_image(url=str(media[0]))
                    return await utils.reply(ctx, embed=embed)
            except HttpError:
                pass
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "𝕏 X link",
            f"{url}\n\nThe public post could not be read (it may be private, deleted, "
            "or blocking bots), so only the link is shown. Nothing was guessed."))


async def setup(bot):
    await bot.add_cog(SocialCog(bot))
