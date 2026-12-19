"""Search category: GitHub, web/news/image search, encyclopedia, YouTube.

Only public APIs and public result pages are used. When a source blocks
the request or needs a key that is not configured, commands say so and
offer the direct search link instead of inventing results.
"""
from __future__ import annotations

import html as html_lib
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, quote_plus, unquote, urlparse, parse_qs

from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json, fetch_text

_GH_HEADERS = {"Accept": "application/vnd.github+json"}


def _clean_query(query: str) -> str:
    return " ".join((query or "").split())[:200]


async def _wikipedia_summary(query: str) -> dict | None:
    """Top Wikipedia search hit + its REST summary, or None."""
    try:
        search = await fetch_json(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": query,
                    "srlimit": 1, "format": "json"})
        hits = ((search or {}).get("query") or {}).get("search") or []
        if not hits:
            return None
        title = hits[0].get("title") or ""
        summary = await fetch_json(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title)}")
        if not isinstance(summary, dict) or not summary.get("extract"):
            return None
        return summary
    except HttpError:
        return None


async def _ddg_instant(query: str) -> dict:
    try:
        data = await fetch_json("https://api.duckduckgo.com/",
                                params={"q": query, "format": "json",
                                        "no_html": 1, "skip_disambig": 1})
        return data if isinstance(data, dict) else {}
    except HttpError:
        return {}


class Search(commands.Cog):
    """Public search: GitHub, web, news, images, encyclopedia, YouTube."""

    category = "Search"

    def __init__(self, bot):
        self.bot = bot

    # ------------------------------------------------------------- github --
    @hybrid_group(name="github", description="Public GitHub lookups")
    async def github(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "🐙 GitHub",
                "Subcommands: `2email` (publicly listed email), `repo`."))

    @github.command(name="2email", description="Publicly listed email of a GitHub user")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def github_2email(self, ctx: commands.Context, username: str = ""):
        user = (username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", user):
            await utils.error(ctx, "Give a valid GitHub username.")
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"https://api.github.com/users/{quote(user)}",
                                    headers=_GH_HEADERS)
        except HttpError:
            await utils.error(ctx, f"GitHub user `{user}` was not found, or the "
                                   "GitHub API is rate-limiting right now.")
            return
        email = (data or {}).get("email")
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"🐙 {user}",
                                 utils.truncate(str(data.get("bio") or ""), 400))
        embed.add_field(name="Profile", value=str(data.get("html_url") or ""))
        if email:
            embed.add_field(name="Publicly listed email", value=f"`{email}`")
            embed.set_footer(text="Shown because the user lists it publicly on GitHub.")
        else:
            embed.add_field(
                name="Email", inline=False,
                value="Not public — this user does not list an email on their "
                      "GitHub profile, so there is nothing to show.")
        if data.get("avatar_url"):
            embed.set_thumbnail(url=str(data["avatar_url"]))
        await utils.reply(ctx, embed=embed)

    @github.command(name="repo", description="Public GitHub repository info")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def github_repo(self, ctx: commands.Context, repo: str = ""):
        slug = (repo or "").strip().strip("/")
        slug = re.sub(r"^https?://github\.com/", "", slug)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug):
            await utils.error(ctx, "Give a repo as `owner/name`, e.g. `python/cpython`.")
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"https://api.github.com/repos/{slug}",
                                    headers=_GH_HEADERS)
        except HttpError:
            await utils.error(ctx, f"Repo `{slug}` was not found (or it is private), "
                                   "or the GitHub API is rate-limiting right now.")
            return
        embed = utils.make_embed(
            ctx.bot, ctx.author.id, f"🐙 {data.get('full_name') or slug}",
            utils.truncate(str(data.get("description") or "No description."), 600))
        embed.add_field(name="⭐ Stars", value=utils.fmt_num(data.get("stargazers_count") or 0))
        embed.add_field(name="🍴 Forks", value=utils.fmt_num(data.get("forks_count") or 0))
        embed.add_field(name="🐛 Open issues",
                        value=utils.fmt_num(data.get("open_issues_count") or 0))
        embed.add_field(name="Language", value=str(data.get("language") or "—"))
        embed.add_field(name="License",
                        value=str((data.get("license") or {}).get("spdx_id") or "—"))
        embed.add_field(name="Default branch", value=str(data.get("default_branch") or "—"))
        embed.add_field(name="Updated", value=str(data.get("pushed_at") or "—")[:10])
        embed.add_field(name="Link", value=str(data.get("html_url") or ""), inline=False)
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------- search --
    @hybrid_group(name="search", description="Search the public web")
    async def search(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "🔎 Search",
                "Subcommands: `ai overview`, `grokipedia`, `images`, "
                "`news`, `text`."))

    @search.group(name="ai", description="AI-style overview of a topic")
    async def search_ai(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "🤖 Search AI",
                "Use `ai overview <query>`."))

    @search_ai.command(name="overview", description="Overview of a topic from public sources")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def ai_overview(self, ctx: commands.Context, *, query: str = ""):
        query = _clean_query(query)
        if not query:
            await utils.error(ctx, "Give a topic to overview.")
            return
        await utils.defer(ctx)
        instant = await _ddg_instant(query)
        wiki = await _wikipedia_summary(query)
        parts, sources = [], []
        if instant.get("AbstractText"):
            parts.append(str(instant["AbstractText"]))
            if instant.get("AbstractURL"):
                sources.append(f"DuckDuckGo instant answer: {instant['AbstractURL']}")
        if wiki and wiki.get("extract"):
            if not parts or wiki["extract"][:80] not in parts[0]:
                parts.append(str(wiki["extract"]))
            page = ((wiki.get("content_urls") or {}).get("desktop") or {}).get("page")
            if page:
                sources.append(f"Wikipedia: {page}")
        if not parts:
            await utils.error(
                ctx, f"No public overview sources found for “{query}”. "
                     f"Try a direct search: {utils.search_url('duckduckgo', query)}")
            return
        source_text = "\n\n".join(parts)[:3500]
        key = (settings.openai_api_key or "").strip()
        if key:
            try:
                data = await fetch_json(
                    "https://api.openai.com/v1/chat/completions", method="POST",
                    headers={"Authorization": f"Bearer {key}"}, cache_ttl=0, timeout=30,
                    json_body={"model": settings.openai_model, "temperature": 0.3,
                               "messages": [
                                   {"role": "system",
                                    "content": "Summarize only the provided source "
                                               "text in 3-5 sentences. Do not add "
                                               "facts that are not in it."},
                                   {"role": "user",
                                    "content": f"Topic: {query}\n\n{source_text}"}]})
                summary = (data["choices"][0]["message"]["content"] or "").strip()
                if not summary:
                    raise HttpError("empty")
                title = f"🤖 AI overview: {utils.truncate(query, 60)}"
                body = summary
                note = f"Summarized by {settings.openai_model} from the sources below."
            except Exception:
                title = f"📋 Overview: {utils.truncate(query, 60)}"
                body = source_text
                note = ("Extractive overview (the AI summary call failed, so the "
                        "source text is shown as-is).")
        else:
            title = f"📋 Overview: {utils.truncate(query, 60)}"
            body = source_text
            note = ("Extractive overview from public sources — no AI key is "
                    "configured (set OPENAI_API_KEY for an AI-written summary).")
        embed = utils.make_embed(ctx.bot, ctx.author.id, title,
                                 utils.truncate(body, 3400))
        embed.add_field(name="How this was made", value=note, inline=False)
        if sources:
            embed.add_field(name="Sources", value=utils.truncate("\n".join(sources), 800),
                            inline=False)
        await utils.reply(ctx, embed=embed)

    @search.command(name="grokipedia", description="Encyclopedia summary search")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def grokipedia(self, ctx: commands.Context, *, query: str = ""):
        query = _clean_query(query)
        if not query:
            await utils.error(ctx, "Give a topic to look up.")
            return
        await utils.defer(ctx)
        wiki = await _wikipedia_summary(query)
        if not wiki:
            await utils.error(
                ctx, f"No encyclopedia article found for “{query}”. "
                     f"Search manually: {utils.search_url('wikipedia', query)}")
            return
        page = ((wiki.get("content_urls") or {}).get("desktop") or {}).get("page") or ""
        embed = utils.make_embed(
            ctx.bot, ctx.author.id, f"📚 {wiki.get('title') or query}",
            utils.truncate(str(wiki.get("extract") or ""), 3000))
        if wiki.get("description"):
            embed.add_field(name="About", value=utils.truncate(str(wiki["description"]), 200))
        if page:
            embed.add_field(name="Source", value=f"Wikipedia — {page}", inline=False)
        thumb = (wiki.get("thumbnail") or {}).get("source")
        if thumb:
            embed.set_thumbnail(url=str(thumb))
        await utils.reply(ctx, embed=embed)

    @search.command(name="images", description="Image search results / links")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def images(self, ctx: commands.Context, *, query: str = ""):
        query = _clean_query(query)
        if not query:
            await utils.error(ctx, "Give something to search images for.")
            return
        await utils.defer(ctx)
        q = quote_plus(query)
        links = (f"[Google Images](https://www.google.com/search?tbm=isch&q={q})\n"
                 f"[Bing Images](https://www.bing.com/images/search?q={q})\n"
                 f"[DuckDuckGo Images](https://duckduckgo.com/?q={q}&iax=images&ia=images)")
        key = (settings.unsplash_access_key or "").strip()
        if key:
            try:
                data = await fetch_json(
                    "https://api.unsplash.com/search/photos",
                    params={"query": query, "per_page": 5},
                    headers={"Authorization": f"Client-ID {key}"})
                results = (data or {}).get("results") or []
                if results:
                    embed = utils.make_embed(
                        ctx.bot, ctx.author.id,
                        f"🖼️ Images: {utils.truncate(query, 60)}",
                        "Top Unsplash results:\n" + "\n".join(
                            f"• [{utils.truncate(r.get('alt_description') or 'photo', 60)}]"
                            f"({(r.get('links') or {}).get('html') or ''}) "
                            f"by {(r.get('user') or {}).get('name') or 'unknown'}"
                            for r in results))
                    first = ((results[0].get("urls") or {}).get("regular") or "")
                    if first.startswith("https://"):
                        embed.set_image(url=first)
                    embed.add_field(name="More image search", value=links, inline=False)
                    await utils.reply(ctx, embed=embed)
                    return
            except HttpError:
                pass  # fall through to link results with an honest note
            note = ("Unsplash returned no usable results, so here are direct "
                    "image-search links instead (no fake thumbnails).")
        else:
            note = ("No UNSPLASH_ACCESS_KEY is configured, so here are direct "
                    "image-search links (no fake thumbnails).")
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"🖼️ Images: {utils.truncate(query, 60)}", note)
        embed.add_field(name="Search images", value=links, inline=False)
        await utils.reply(ctx, embed=embed)

    @search.command(name="news", description="Latest news headlines for a topic")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def news(self, ctx: commands.Context, *, query: str = ""):
        query = _clean_query(query)
        if not query:
            await utils.error(ctx, "Give a news topic.")
            return
        await utils.defer(ctx)
        url = ("https://news.google.com/rss/search?q=" + quote_plus(query) +
               "&hl=en-US&gl=US&ceid=US:en")
        try:
            raw = await fetch_text(url, max_bytes=512 * 1024, timeout=20)
            root = ET.fromstring(raw)
        except Exception:
            await utils.error(ctx, "Google News RSS could not be read right now. "
                                   f"Try: https://news.google.com/search?q={quote_plus(query)}")
            return
        lines = []
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            source = (item.findtext("source") or "").strip()
            date = (item.findtext("pubDate") or "").strip()[:25]
            if title and link:
                lines.append(f"• [{utils.truncate(title, 110)}]({link})"
                             + (f"\n  {source} · {date}" if source or date else ""))
            if len(lines) >= 8:
                break
        if not lines:
            await utils.error(ctx, f"No news headlines found for “{query}”.")
            return
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"📰 News: {utils.truncate(query, 60)}",
                                 utils.truncate("\n".join(lines), 3900))
        embed.set_footer(text="Source: Google News RSS")
        await utils.reply(ctx, embed=embed)

    @search.command(name="text", description="Web search results")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def text(self, ctx: commands.Context, *, query: str = ""):
        query = _clean_query(query)
        if not query:
            await utils.error(ctx, "Give something to search for.")
            return
        await utils.defer(ctx)
        results: list[tuple[str, str, str]] = []
        try:
            page = await fetch_text(
                f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
                max_bytes=512 * 1024, timeout=20)
            for match in re.finditer(
                    r'(?is)<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>'
                    r'(?:.*?<a[^>]+class="result__snippet"[^>]*>(.*?)</a>)?', page):
                href = html_lib.unescape(match.group(1))
                if "uddg=" in href:  # DDG redirect wrapper
                    href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
                title = re.sub(r"<[^>]+>", "", html_lib.unescape(match.group(2))).strip()
                snippet = re.sub(r"<[^>]+>", "",
                                 html_lib.unescape(match.group(3) or "")).strip()
                if title and href.startswith("http"):
                    results.append((title, href, snippet))
                if len(results) >= 6:
                    break
        except HttpError:
            results = []
        instant = await _ddg_instant(query)
        if not results and not instant.get("AbstractText"):
            await utils.error(
                ctx, "DuckDuckGo returned no readable results (it may be "
                     "rate-limiting automated requests). "
                     f"Search directly: {utils.search_url('duckduckgo', query)}")
            return
        lines = []
        if instant.get("AbstractText"):
            lines.append(f"**Instant answer:** "
                         f"{utils.truncate(str(instant['AbstractText']), 500)}")
            if instant.get("AbstractURL"):
                lines.append(f"Source: {instant['AbstractURL']}")
        for title, href, snippet in results:
            lines.append(f"• [{utils.truncate(title, 90)}]({href})"
                         + (f"\n  {utils.truncate(snippet, 160)}" if snippet else ""))
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"🔎 {utils.truncate(query, 70)}",
                                 utils.truncate("\n".join(lines), 3900))
        embed.set_footer(text="Source: DuckDuckGo")
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------ youtube --
    @hybrid_group(name="youtube", description="YouTube search")
    async def youtube(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "▶️ YouTube", "Use `youtube search <query>`."))

    @youtube.command(name="search", description="Search YouTube videos")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def youtube_search(self, ctx: commands.Context, *, query: str = ""):
        query = _clean_query(query)
        if not query:
            await utils.error(ctx, "Give something to search YouTube for.")
            return
        await utils.defer(ctx)
        results: list[tuple[str, str, str]] = []
        # Public Invidious instances first, then a public Piped API.
        for host in ("yewtu.be", "inv.nadeko.net", "invidious.nerdvpn.de"):
            try:
                data = await fetch_json(
                    f"https://{host}/api/v1/search",
                    params={"q": query, "type": "video"}, timeout=8, cache_ttl=120)
                for item in data or []:
                    if isinstance(item, dict) and item.get("videoId"):
                        results.append((
                            str(item.get("title") or "video"),
                            f"https://www.youtube.com/watch?v={item['videoId']}",
                            str(item.get("author") or "")))
                    if len(results) >= 6:
                        break
            except HttpError:
                continue
            if results:
                break
        if not results:
            try:
                data = await fetch_json(
                    "https://pipedapi.kavin.rocks/search",
                    params={"q": query, "filter": "videos"}, timeout=8, cache_ttl=120)
                for item in (data or {}).get("items") or []:
                    url = str(item.get("url") or "")
                    if url.startswith("/watch"):
                        results.append((str(item.get("title") or "video"),
                                        f"https://www.youtube.com{url}",
                                        str(item.get("uploaderName") or "")))
                    if len(results) >= 6:
                        break
            except HttpError:
                pass
        link = utils.search_url("youtube", query)
        if not results:
            embed = utils.make_embed(
                ctx.bot, ctx.author.id, f"▶️ YouTube: {utils.truncate(query, 60)}",
                "The public Invidious/Piped instances did not answer, so no "
                "results could be fetched (nothing invented). "
                f"Search on YouTube directly: {link}")
            await utils.reply(ctx, embed=embed)
            return
        lines = [f"• [{utils.truncate(t, 90)}]({u})" + (f" — {a}" if a else "")
                 for t, u, a in results]
        embed = utils.make_embed(ctx.bot, ctx.author.id,
                                 f"▶️ YouTube: {utils.truncate(query, 60)}",
                                 utils.truncate("\n".join(lines), 3900))
        embed.add_field(name="More results", value=link, inline=False)
        await utils.reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(Search(bot))
