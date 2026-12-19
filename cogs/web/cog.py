"""Web category: domain RDAP lookup, public paste creation, guarded download.

User-supplied URLs always go through core.http.guard_public_url and size
limits, so private/local hosts and non-http(s) links are blocked.
"""
from __future__ import annotations

import io
import re
from urllib.parse import quote, urlparse

import aiohttp
import discord
from discord.ext import commands

from core import utils
from core.factory import hybrid_group
from core.http import HEADERS, HttpError, fetch_bytes, fetch_json, guard_public_url

_MAX_PASTE_CHARS = 50_000
_MAX_DOWNLOAD = 2 * 1024 * 1024


def _sniff_type(raw: bytes, url: str) -> tuple[str, str]:
    """(content-type guess, file extension) from magic bytes / URL."""
    if raw.startswith(b"\x89PNG"):
        return "image/png", "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", "gif"
    if raw.startswith(b"%PDF"):
        return "application/pdf", "pdf"
    if raw.startswith(b"PK\x03\x04"):
        return "application/zip", "zip"
    head = raw[:512].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")):
        return "text/html", "html"
    if head.startswith((b"{", b"[")):
        return "application/json", "json"
    ext = urlparse(url).path.rsplit(".", 1)[-1].lower()
    if re.fullmatch(r"[a-z0-9]{1,8}", ext):
        return "application/octet-stream", ext
    return "application/octet-stream", "bin"


async def _post_paste(text: str) -> str:
    """Create a public paste; returns its URL or raises HttpError."""
    timeout = aiohttp.ClientTimeout(total=20)
    # dpaste.org public API: form field `content`, returns the paste URL.
    try:
        async with aiohttp.ClientSession(headers=HEADERS, timeout=timeout) as s:
            async with s.post("https://dpaste.org/api/",
                              data={"content": text, "format": "url"}) as r:
                body = (await r.text())[:500].strip()
                if r.status < 400 and body.startswith("http"):
                    return body.split()[0]
    except Exception:
        pass
    # ix.io fallback: form field `f:1`, returns the paste URL.
    try:
        async with aiohttp.ClientSession(headers=HEADERS, timeout=timeout) as s:
            async with s.post("https://ix.io/", data={"f:1": text}) as r:
                body = (await r.text())[:500].strip()
                if r.status < 400 and body.startswith("http"):
                    return body.split()[0]
    except Exception:
        pass
    raise HttpError("paste services unavailable")


class Web(commands.Cog):
    """Domain lookup, pastes and guarded public downloads."""

    category = "Web"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="domain", description="Domain lookups")
    async def domain(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "🌐 Domain", "Use `domain lookup <domain>`."))

    @domain.command(name="lookup", description="RDAP registration info for a domain")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def domain_lookup(self, ctx: commands.Context, domain: str = ""):
        name = (domain or "").strip().lower()
        name = re.sub(r"^https?://", "", name).split("/")[0].split(":")[0].rstrip(".")
        if not re.fullmatch(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
                            r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", name):
            await utils.error(ctx, "Give a valid domain, e.g. `example.com`.")
            return
        await utils.defer(ctx)
        try:
            data = await fetch_json(f"https://rdap.org/domain/{quote(name)}",
                                    timeout=20)
        except HttpError:
            await utils.error(ctx, f"No RDAP record found for `{name}` — it may be "
                                   "unregistered, or its registry does not publish RDAP.")
            return
        if not isinstance(data, dict):
            await utils.error(ctx, f"RDAP returned unexpected data for `{name}`.")
            return
        embed = utils.make_embed(ctx.bot, ctx.author.id, f"🌐 {name}",
                                 "Registration data from RDAP (rdap.org).")
        status = data.get("status") or []
        if status:
            embed.add_field(name="Status",
                            value=utils.truncate(", ".join(map(str, status)), 300))
        events = {e.get("eventAction"): str(e.get("eventDate") or "")[:10]
                  for e in data.get("events") or [] if isinstance(e, dict)}
        for label, key in (("Registered", "registration"),
                           ("Expires", "expiration"),
                           ("Last changed", "last changed")):
            if events.get(key):
                embed.add_field(name=label, value=events[key])
        for entity in data.get("entities") or []:
            if not isinstance(entity, dict) or "registrar" not in (entity.get("roles") or []):
                continue
            registrar = ""
            for row in (entity.get("vcardArray") or [None, []])[1]:
                if isinstance(row, list) and len(row) >= 4 and row[0] == "fn":
                    registrar = str(row[3])
            embed.add_field(name="Registrar",
                            value=utils.truncate(registrar or "listed in RDAP", 200))
            break
        nameservers = [str(ns.get("ldhName")) for ns in data.get("nameservers") or []
                       if isinstance(ns, dict) and ns.get("ldhName")]
        if nameservers:
            embed.add_field(name="Nameservers", inline=False,
                            value=utils.truncate("\n".join(nameservers[:8]), 600))
        if data.get("handle"):
            embed.add_field(name="Registry handle", value=f"`{data['handle']}`")
        await utils.reply(ctx, embed=embed)

    @hybrid_group(name="web", description="Web tools")
    async def web(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "🌐 Web", "Use `web paste <text>`."))

    @web.command(name="paste", description="Create a public paste from text")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def web_paste(self, ctx: commands.Context, *, text: str = ""):
        body = text or ""
        if not body.strip():
            await utils.error(ctx, "Give the text to paste.")
            return
        if len(body) > _MAX_PASTE_CHARS:
            await utils.error(ctx, f"Paste is too large (max {_MAX_PASTE_CHARS:,} "
                                   "characters).")
            return
        await utils.defer(ctx)
        try:
            url = await _post_paste(body)
        except HttpError:
            # Fallback: hand the text back as a .txt attachment.
            buf = io.BytesIO(body.encode("utf-8"))
            embed = utils.make_embed(
                ctx.bot, ctx.author.id, "📋 Paste",
                "The public paste services (dpaste.org / ix.io) did not accept "
                "the paste, so your text is attached as a `.txt` file instead.")
            await utils.reply(ctx, embed=embed,
                              file=discord.File(buf, filename="paste.txt"))
            return
        embed = utils.make_embed(
            ctx.bot, ctx.author.id, "📋 Paste created",
            f"{url}\n\n⚠️ This paste is **public** — anyone with the link can "
            "read it. Do not paste passwords or private keys.")
        embed.add_field(name="Size", value=f"{len(body):,} characters")
        await utils.reply(ctx, embed=embed)

    @hybrid_group(name="website", description="Website tools")
    async def website(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await utils.reply(ctx, embed=utils.make_embed(
                ctx.bot, ctx.author.id, "🌐 Website",
                "Use `website download <url>`."))

    @website.command(name="download", description="Download a public URL as a file (max 2 MB)")
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def website_download(self, ctx: commands.Context, url: str = ""):
        target = (url or "").strip()
        if not target:
            await utils.error(ctx, "Give a public http(s) URL to download.")
            return
        await utils.defer(ctx)
        try:
            await guard_public_url(target)
            raw = await fetch_bytes(target, max_bytes=_MAX_DOWNLOAD, timeout=25)
        except HttpError as exc:
            await utils.error(
                ctx, f"Download blocked or failed: {exc} Only public http(s) "
                     "URLs up to 2 MB are allowed; private/local hosts are blocked.")
            return
        content_type, ext = _sniff_type(raw, target)
        base = urlparse(target).path.rstrip("/").rsplit("/", 1)[-1]
        base = re.sub(r"[^A-Za-z0-9_.-]", "_", base)[:60].strip("._") or "download"
        if "." not in base:
            base = f"{base}.{ext}"
        embed = utils.make_embed(
            ctx.bot, ctx.author.id, "⬇️ Download",
            f"Fetched from {utils.truncate(target, 300)}")
        embed.add_field(name="File", value=f"`{base}`")
        embed.add_field(name="Size", value=f"{len(raw):,} bytes")
        embed.add_field(name="Content type (detected)", value=content_type)
        await utils.reply(ctx, embed=embed,
                          file=discord.File(io.BytesIO(raw), filename=base))


async def setup(bot):
    await bot.add_cog(Web(bot))
