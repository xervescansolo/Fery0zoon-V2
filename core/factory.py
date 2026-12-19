"""Hybrid command factories with User Install + Guild Install defaults.

Slash commands are user-installable and usable in guilds, bot DMs and
private/group channels unless a command restricts itself at runtime
(guild-only data, permissions, owner checks give friendly errors).
Prefix commands work wherever the bot is present.
"""
from __future__ import annotations

from discord import app_commands
from discord.ext import commands


def _installs(func):
    func = app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)(func)
    func = app_commands.allowed_installs(guilds=True, users=True)(func)
    return func


def hybrid_command(name: str, description: str, **kwargs):
    def deco(func):
        return commands.hybrid_command(name=name, description=description[:100], **kwargs)(_installs(func))

    return deco


def hybrid_group(name: str, description: str, **kwargs):
    def deco(func):
        return commands.hybrid_group(name=name, description=description[:100], **kwargs)(_installs(func))

    return deco
