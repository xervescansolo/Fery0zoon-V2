"""Fery0zoon™ — user-install + guild-install Discord app.

Run:  python main.py   (set DISCORD_TOKEN etc. in .env first)
"""
from __future__ import annotations

import asyncio
import sys

try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass
import itertools
import logging
import time

import discord
from discord.ext import commands, tasks

from config import settings
from core import console, utils
from core.db import Database
from handler import load_all

console.setup_logging()
log = logging.getLogger("fery0zoon")


def prefix_for(bot, message: discord.Message):
    prefix = settings.prefix
    if message.guild:
        prefix = bot.db.guild_prefix(message.guild.id, settings.prefix)
    return commands.when_mentioned_or(prefix)(bot, message)


class FeryBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.moderation = True  # ban/unban + audit-log driven protection
        intents.voice_states = True
        intents.reactions = True
        super().__init__(command_prefix=prefix_for, intents=intents, help_command=None,
                         activity=discord.Streaming(name="Fery0zoon V2 | /help", url=settings.stream_url))
        self.db = Database(settings.data_dir)
        self.started_at = time.time()
        self.status_cycle = itertools.cycle(settings.status_texts or ["Fery0zoon V2 | /help"])

    async def setup_hook(self):
        console.banner(settings.bot_name, settings.version)
        # Upload any missing application emojis first, then load + sync.
        # Failures only warn; the bot always continues starting.
        from core.emoji_sync import sync_application_emojis

        await sync_application_emojis(self)
        loaded = await load_all(self)
        console.ok(f"Loaded {len(loaded)} cog files, "
                   f"{utils.total_commands(self)} commands")
        if settings.sync_on_start:
            console.step("🔄", "Syncing slash commands…", "cyan")
            synced = await self.tree.sync()
            console.ok(f"Synced {len(synced)} top-level slash commands "
                       "(subcommands live inside their groups)")
        self.rotate_status.start()

    @tasks.loop(minutes=5)
    async def rotate_status(self):
        try:
            await self.change_presence(activity=discord.Streaming(name=next(self.status_cycle), url=settings.stream_url))
        except Exception:
            pass

    @rotate_status.before_loop
    async def _before_status(self):
        await self.wait_until_ready()

    async def on_ready(self):
        console.ok(f"Logged in as {self.user} "
                   f"({self.user.id if self.user else '?'}) — "
                   f"{len(self.guilds)} server(s), "
                   f"{utils.total_commands(self)} commands ready")

    async def on_command_error(self, ctx: commands.Context, error: Exception):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.CommandOnCooldown):
            await utils.error(ctx, f"Slow down, try again in {error.retry_after:.1f}s.")
        elif isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument)):
            await utils.error(ctx, f"Usage: `{settings.prefix}{ctx.command.qualified_name}` "
                                   f"— check `/help` for this category.")
        elif isinstance(error, commands.CheckFailure):
            await utils.error(ctx, "You can't use this command here.")
        elif isinstance(error, commands.HybridCommandError):
            await self.on_command_error(ctx, error.original)
        else:
            log.exception("Command error in %s", ctx.command, exc_info=error)
            await utils.error(ctx, "Something went wrong running that command.")

    async def on_app_command_error(self, interaction: discord.Interaction, error: Exception):
        original = getattr(error, "original", error)
        if isinstance(original, commands.CommandOnCooldown):
            message = f"Slow down, try again in {original.retry_after:.1f}s."
        elif isinstance(original, (commands.MissingRequiredArgument, commands.BadArgument)):
            message = "Check the command options and try again — see /help."
        elif isinstance(original, commands.CheckFailure):
            message = "You can't use this command here."
        else:
            log.exception("Slash command error", exc_info=error)
            message = "Something went wrong running that command."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except Exception:
            pass


def build_bot() -> FeryBot:
    bot = FeryBot()

    @bot.check
    async def blacklist_check(ctx: commands.Context) -> bool:
        if utils.is_owner(bot, ctx.author.id):
            return True
        if bot.db.is_blacklisted(ctx.author.id):
            await utils.error(ctx, "You are blacklisted from using this bot.")
            return False
        return True

    async def interaction_check(interaction: discord.Interaction) -> bool:
        if utils.is_owner(bot, interaction.user.id):
            return True
        if bot.db.is_blacklisted(interaction.user.id):
            try:
                await interaction.response.send_message(
                    "You are blacklisted from using this bot.", ephemeral=True)
            except Exception:
                pass
            return False
        return True

    bot.tree.interaction_check = interaction_check
    return bot


async def amain():
    if not settings.token:
        raise SystemExit("DISCORD_TOKEN is missing. Copy .env.example to .env and fill it in.")
    bot = build_bot()
    async with bot:
        await bot.start(settings.token)


if __name__ == "__main__":
    asyncio.run(amain())
