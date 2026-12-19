"""Shared helpers for the professional server-management categories.

Permission + hierarchy checks, per-guild config access, moderation case
recording and log dispatch. Every guild-only command errors cleanly in
DMs / user-install instead of crashing.
"""
from __future__ import annotations

import time

import discord
from discord.ext import commands

from core import utils

PERM_LABELS = {
    "administrator": "Administrator", "ban_members": "Ban Members",
    "kick_members": "Kick Members", "moderate_members": "Timeout Members",
    "manage_messages": "Manage Messages", "manage_channels": "Manage Channels",
    "manage_roles": "Manage Roles", "manage_guild": "Manage Server",
    "manage_nicknames": "Manage Nicknames", "mute_members": "Mute Members",
    "deafen_members": "Deafen Members", "move_members": "Move Members",
    "view_audit_log": "View Audit Log",
}


async def require_guild(ctx: commands.Context) -> bool:
    if ctx.guild is not None and isinstance(ctx.author, discord.Member):
        return True
    await utils.error(
        ctx, "This command only works inside a server where the bot is added. "
             "It cannot run in DMs or user-install chats.")
    return False


async def require_perm(ctx: commands.Context, perm: str) -> bool:
    """Guild + invoker permission + bot permission check, friendly errors."""
    if not await require_guild(ctx):
        return False
    label = PERM_LABELS.get(perm, perm.replace("_", " ").title())
    if not getattr(ctx.author.guild_permissions, perm, False) \
            and not utils.is_owner(ctx.bot, ctx.author.id):
        await utils.error(ctx, f"You need the **{label}** permission to use this command.")
        return False
    me = ctx.guild.me
    if me is None or not getattr(me.guild_permissions, perm, False):
        await utils.error(
            ctx, f"I need the **{label}** permission in this server first. "
                 "Ask a server admin to grant it to my role.")
        return False
    return True


async def check_hierarchy(ctx: commands.Context, target: discord.Member,
                          action: str = "moderate") -> bool:
    """Invoking member and the bot must both outrank the target."""
    if target.id == ctx.author.id:
        await utils.error(ctx, f"You cannot {action} yourself.")
        return False
    if target.id == ctx.bot.user.id:
        await utils.error(ctx, f"You cannot {action} me. Nice try though.")
        return False
    if target.id == ctx.guild.owner_id:
        await utils.error(ctx, f"You cannot {action} the server owner.")
        return False
    if ctx.author.id != ctx.guild.owner_id \
            and not utils.is_owner(ctx.bot, ctx.author.id) \
            and target.top_role >= ctx.author.top_role:
        await utils.error(
            ctx, f"You cannot {action} {target.mention} — their highest role "
                 "is equal to or above yours.")
        return False
    me = ctx.guild.me
    if me is not None and target.top_role >= me.top_role:
        await utils.error(
            ctx, f"I cannot {action} {target.mention} — move my role above "
                 "their highest role first.")
        return False
    return True


def record_case(bot, guild_id: int, user_id: int, moderator_id: int,
                action: str, reason: str = "", expires_at: float = 0) -> int:
    cur = bot.db.execute(
        "INSERT INTO mod_cases(guild_id,user_id,moderator_id,action,reason,at,expires_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (guild_id, user_id, moderator_id, action, reason[:500], time.time(), expires_at))
    return int(cur.lastrowid or 0)


async def log_event(bot, guild: discord.Guild | None, title: str,
                    description: str, color: discord.Color | int | None = None,
                    kind: str = "mod") -> None:
    """Send to the configured log channel via the Logging cog, if loaded."""
    if guild is None:
        return
    cog = bot.get_cog("LoggingCog")
    if cog is not None:
        try:
            await cog.send_log(guild, title, description, color=color, kind=kind)
        except Exception:
            pass


def on_off(value: bool) -> str:
    return "✅ On" if value else "❌ Off"


def channel_ref(guild: discord.Guild, channel_id) -> str:
    try:
        cid = int(channel_id or 0)
    except (TypeError, ValueError):
        cid = 0
    return f"<#{cid}>" if cid and guild.get_channel(cid) else "Not set"


def role_ref(guild: discord.Guild, role_id) -> str:
    try:
        rid = int(role_id or 0)
    except (TypeError, ValueError):
        rid = 0
    return f"<@&{rid}>" if rid and guild.get_role(rid) else "Not set"


def config_lines(pairs: list[tuple[str, str]]) -> str:
    return "\n".join(f"**{k}:** {v}" for k, v in pairs)


async def send_list(ctx: commands.Context, title: str, lines: list[str],
                    empty: str, per_page: int = 20) -> None:
    if not lines:
        await utils.reply(ctx, embed=utils.make_embed(ctx.bot, ctx.author.id, title, empty))
        return
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)]
    embeds = []
    for i, page in enumerate(pages[:6]):
        suffix = f" (page {i + 1}/{len(pages)})" if len(pages) > 1 else ""
        embeds.append(utils.make_embed(ctx.bot, ctx.author.id, title + suffix,
                                       "\n".join(page)[:3900]))
    await utils.reply(ctx, embeds=embeds[:2])
    for start in range(2, len(embeds), 2):
        await ctx.send(view=utils.embed_to_layout(embeds[start:start + 2]))
