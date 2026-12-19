"""AI category: sourced web answers, safe image generation, ElevenLabs TTS."""
from __future__ import annotations

import asyncio
import io
import re
from urllib.parse import quote_plus

import aiohttp
import discord
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.http import HEADERS, HttpError, fetch_json, guard_public_url

CD = commands.cooldown(1, 15, commands.BucketType.user)
# Simple prompt guard: explicit / minor-related image prompts are refused.
_BLOCKED_PROMPT = re.compile(
    r"\b(nude|naked|nsfw|porn\w*|erotic|sex\w*|hentai|fetish|topless|"
    r"child\w*|kid|minor|underage|teen\w*|loli\w*|schoolgirl|schoolboy)\b", re.I)


class AiCog(commands.Cog):
    category = "AI"

    def __init__(self, bot):
        self.bot = bot

    # ---------------------------------------------------------------------- ai
    @hybrid_group("ai", "AI answers with sources")
    async def ai(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "AI", "Pick a subcommand: perplexity."))

    @ai.command(name="perplexity", description="Web search summary with labelled sources")
    @CD
    async def ai_perplexity(self, ctx, *, query: str):
        await utils.defer(ctx)
        sources: list[tuple[str, str, str]] = []  # (title, url, snippet)
        try:
            ddg = await fetch_json("https://api.duckduckgo.com/",
                                   params={"q": query, "format": "json", "no_html": 1,
                                           "skip_disambig": 1})
            if (ddg or {}).get("AbstractText"):
                sources.append((ddg.get("Heading") or query, ddg.get("AbstractURL") or "",
                                ddg["AbstractText"]))
            for topic in ((ddg or {}).get("RelatedTopics") or [])[:4]:
                if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                    sources.append((topic["Text"].split(" - ")[0][:80], topic["FirstURL"], topic["Text"]))
        except HttpError:
            pass
        try:
            wiki = await fetch_json("https://en.wikipedia.org/w/api.php",
                                    params={"action": "opensearch", "search": query,
                                            "limit": 3, "format": "json"})
            titles, urls = (wiki[1] if len(wiki) > 1 else []), (wiki[3] if len(wiki) > 3 else [])
            for title, url in zip(titles, urls):
                if any(url == s[1] for s in sources):
                    continue
                snippet = ""
                try:
                    summary = await fetch_json(
                        f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote_plus(title)}")
                    snippet = str((summary or {}).get("extract") or "")
                except HttpError:
                    pass
                sources.append((title, url, snippet))
        except (HttpError, TypeError, IndexError):
            pass
        sources = [s for s in sources if s[1]][:6]
        if not sources:
            return await utils.error(
                ctx, f"No public sources found for `{query}`. "
                     f"Try a web search: https://duckduckgo.com/?q={quote_plus(query)}")
        answer = ""
        if settings.openai_api_key:
            context = "\n\n".join(f"[{i}] {t}: {snip[:600]}" for i, (t, _, snip) in enumerate(sources, 1))
            try:
                data = await fetch_json(
                    "https://api.openai.com/v1/chat/completions", method="POST", cache_ttl=0,
                    timeout=40, headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json_body={"model": settings.openai_model, "temperature": 0.2,
                               "messages": [
                                   {"role": "system", "content":
                                    "Answer using ONLY the numbered sources. Cite like [1]. "
                                    "If the sources don't answer it, say so."},
                                   {"role": "user", "content": f"Question: {query}\n\nSources:\n{context}"}]})
                answer = str(data["choices"][0]["message"]["content"]).strip()
            except Exception:
                answer = ""
        if not answer:  # extractive fallback: the sources' own snippets, labelled as such
            answer = "\n\n".join(f"[{i}] {utils.truncate(snip, 400)}"
                                 for i, (_, _, snip) in enumerate(sources, 1) if snip)
            answer = answer or "Sources found below, but no readable summary text was returned."
        source_lines = "\n".join(f"[{i}] [{utils.truncate(t, 70)}]({u})"
                                 for i, (t, u, _) in enumerate(sources, 1))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🔎 {query[:80]}",
            f"{utils.truncate(answer, 2600)}\n\n**Sources**\n{source_lines}"))

    # ----------------------------------------------------------------- imagine
    @hybrid_group("imagine", "Safe AI image generation")
    async def imagine(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "Imagine",
            "Pick a subcommand: flux, grok, imagen, uncensored. "
            "All use the same safe generation model and filters."))

    async def _imagine(self, ctx, prompt: str, label: str):
        if _BLOCKED_PROMPT.search(prompt):
            return await utils.error(
                ctx, "That prompt was refused by the safety filter "
                     "(explicit or minor-related content is not allowed).")
        await utils.defer(ctx)
        # Free image API first (no key, no billing): Pollinations Flux.
        import random as _random
        from urllib.parse import quote as _quote
        url = ("https://image.pollinations.ai/prompt/" + _quote(prompt[:500])
               + f"?width=1024&height=1024&nologo=true&seed={_random.randint(1, 999999)}")
        try:
            timeout = aiohttp.ClientTimeout(total=120)
            async with aiohttp.ClientSession(timeout=timeout, headers=HEADERS) as session:
                for _attempt in range(2):
                    async with session.get(url) as resp:
                        ctype = resp.headers.get("Content-Type", "")
                        data = await resp.read()
                        if resp.status == 200 and ctype.startswith("image/") and len(data) > 5000:
                            embed = utils.make_embed(
                                self.bot, ctx.author.id, f"🎨 {label}",
                                f"Prompt: {utils.truncate(prompt, 300)}")
                            embed.set_image(url="attachment://imagine.jpg")
                            return await utils.reply(
                                ctx, embed=embed,
                                file=discord.File(io.BytesIO(data), filename="imagine.jpg"))
                        if resp.status in (429, 402) and _attempt == 0:
                            await asyncio.sleep(20)  # free tier: 1 image / 45s
                            continue
                        if resp.status in (429, 402):
                            return await utils.error(
                                ctx, "Free image limit hit for a moment — wait ~45 seconds "
                                     "and try again.")
                        break
        except Exception:
            pass
        # Fallback: Replicate, only if a token is configured.
        if settings.replicate_api_token:
            return await self._imagine_replicate(ctx, prompt, label)
        return await utils.error(
            ctx, "Image generation is busy right now — please try again in a minute.")

    async def _imagine_replicate(self, ctx, prompt: str, label: str):
        if _BLOCKED_PROMPT.search(prompt):
            return await utils.error(
                ctx, "That prompt was refused by the safety filter "
                     "(explicit or minor-related content is not allowed).")
        if not settings.replicate_api_token:
            return await utils.error(ctx, utils.missing_key(ctx, "REPLICATE_API_TOKEN"))
        await utils.defer(ctx)
        headers = {"Authorization": f"Bearer {settings.replicate_api_token}"}
        try:
            prediction = await fetch_json(
                "https://api.replicate.com/v1/models/black-forest-labs/flux-schnell/predictions",
                method="POST", cache_ttl=0, timeout=30, headers=headers,
                json_body={"input": {"prompt": prompt[:1000], "aspect_ratio": "1:1",
                                     "output_format": "png", "num_outputs": 1}})
            get_url = ((prediction or {}).get("urls") or {}).get("get") or ""
            for _ in range(30):  # poll up to ~90s
                status = (prediction or {}).get("status")
                if status in ("succeeded", "failed", "canceled") or not get_url:
                    break
                await asyncio.sleep(3)
                await guard_public_url(get_url)
                prediction = await fetch_json(get_url, cache_ttl=0, timeout=20, headers=headers)
        except HttpError as exc:
            if "402" in str(exc):
                return await utils.error(
                    ctx, "Image generation needs Replicate billing/credit on the "
                         "bot owner's Replicate account (HTTP 402). Add a payment "
                         "method or credit at replicate.com, then try again.")
            return await utils.error(ctx, f"Image generation failed: {exc}")
        output = (prediction or {}).get("output")
        image_url = output[0] if isinstance(output, list) and output else output
        if (prediction or {}).get("status") != "succeeded" or not isinstance(image_url, str):
            detail = str((prediction or {}).get("error") or "no image was returned")
            return await utils.error(ctx, f"Image generation failed: {utils.truncate(detail, 300)}")
        embed = utils.make_embed(
            self.bot, ctx.author.id, f"🎨 {label}",
            f"Prompt: {utils.truncate(prompt, 300)}\n"
            "*Generated with the same safe Flux model and safety filters for every imagine command.*")
        embed.set_image(url=image_url)
        await utils.reply(ctx, embed=embed)

    @imagine.command(name="flux", description="Generate an image with Flux (safe filters apply)")
    @CD
    async def imagine_flux(self, ctx, *, prompt: str):
        await self._imagine(ctx, prompt, "Flux")

    @imagine.command(name="grok", description="Generate an image (same safe model/filters as flux)")
    @CD
    async def imagine_grok(self, ctx, *, prompt: str):
        await self._imagine(ctx, prompt, "Grok-style (safe Flux)")

    @imagine.command(name="imagen", description="Generate an image (same safe model/filters as flux)")
    @CD
    async def imagine_imagen(self, ctx, *, prompt: str):
        await self._imagine(ctx, prompt, "Imagen-style (safe Flux)")

    @imagine.command(name="uncensored", description="Same safe generation — safety filters still apply")
    @CD
    async def imagine_uncensored(self, ctx, *, prompt: str):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "ℹ️ Same safe filters",
            "There is no uncensored mode: this uses the exact same safe model "
            "and safety filters as `/imagine flux`."))
        await self._imagine(ctx, prompt, "Uncensored (same safe Flux)")

    # --------------------------------------------------------------------- tts
    @hybrid_group("tts", "Text to speech")
    async def tts(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "TTS", "Pick a subcommand: elevenlabs."))

    @tts.command(name="elevenlabs", description="ElevenLabs text-to-speech (max 500 characters)")
    @CD
    async def tts_elevenlabs(self, ctx, voice_id: str = "", *, text: str):
        if not settings.elevenlabs_api_key:
            return await utils.error(ctx, utils.missing_key(ctx, "ELEVENLABS_API_KEY"))
        voice = (voice_id or settings.elevenlabs_voice_id or "").strip()
        if not voice:
            return await utils.error(
                ctx, "No voice set. Pass a `voice_id` or set `ELEVENLABS_VOICE_ID` in `.env`.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", voice):
            return await utils.error(ctx, "That doesn't look like a valid ElevenLabs voice ID.")
        text = text.strip()
        if not text:
            return await utils.error(ctx, "Give some text to speak.")
        if len(text) > 500:
            return await utils.error(ctx, f"Text is too long ({len(text)} chars, max 500).")
        await utils.defer(ctx)
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}"
        try:
            async with aiohttp.ClientSession(
                    headers={**HEADERS, "xi-api-key": settings.elevenlabs_api_key,
                             "Accept": "audio/mpeg"},
                    timeout=aiohttp.ClientTimeout(total=60)) as session:
                async with session.post(url, json={"text": text,
                                                   "model_id": "eleven_multilingual_v2"}) as resp:
                    body = await resp.content.read(8 * 1024 * 1024 + 1)
                    if resp.status >= 400:
                        return await utils.error(
                            ctx, f"ElevenLabs returned HTTP {resp.status}. "
                                 "Check the API key, voice ID, and remaining credits.")
        except Exception as exc:
            return await utils.error(ctx, f"TTS request failed: {type(exc).__name__}")
        if len(body) > 8 * 1024 * 1024 or not body:
            return await utils.error(ctx, "ElevenLabs returned no usable audio.")
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🔊 ElevenLabs TTS", utils.truncate(text, 300)),
            file=discord.File(io.BytesIO(body), filename="tts.mp3"))


async def setup(bot):
    await bot.add_cog(AiCog(bot))
