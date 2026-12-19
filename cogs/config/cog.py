"""Config category: per-user settings, footer, secret mode, announcements.

Only public receiving addresses / UPI IDs are ever stored. Private keys
and seed phrases are always refused.
"""
from __future__ import annotations

import re

import discord
from discord import app_commands
from discord.ext import commands

from config import settings
from core import utils
from core.factory import hybrid_group
from core.utils import error, make_embed, ok, reply


def _group_help(ctx: commands.Context, title: str, group: commands.Group) -> discord.Embed:
    lines = [f"`/{c.qualified_name}` — {c.description or ''}" for c in group.commands]
    return make_embed(ctx.bot, ctx.author.id, title, "\n".join(sorted(lines)))


class Config(commands.Cog):
    category = "Config"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="config", description="Configure your bot settings")
    async def config(self, ctx: commands.Context):
        u = self.bot.db.user(ctx.author.id)
        upi = self.bot.db.user_json(ctx.author.id, "upi_slots")
        lines = [
            f"**Secret mode:** {'on' if u.get('secretmode') else 'off'}",
            f"**Footer:** {'on' if u.get('footer_enabled', 1) else 'off'}"
            + (f" — `{u['footer_text']}`" if (u.get("footer_text") or "").strip()
               else f" — `{settings.footer}`"),
            f"**Embed color:** `{(u.get('color') or '').strip() or 'default'}`",
            f"**Timezone:** `{u.get('timezone') or 'UTC'}`",
            f"**LTC address:** `{(u.get('ltc_address') or '').strip() or 'not set'}`",
            f"**C2I rate:** `{u.get('c2i_rate') or 'not set'}` • "
            f"**I2C rate:** `{u.get('i2c_rate') or 'not set'}`",
            f"**Pay note:** `{(u.get('paynote') or '').strip() or 'not set'}`",
            "**UPI slots:** " + (", ".join(f"{k}: `{v}`" for k, v in sorted(upi.items()))
                                 if upi else "none set"),
            "",
            "**Commands:**",
        ]
        lines += [f"`/{c.qualified_name}` — {c.description or ''}"
                  for c in sorted(self.config.commands, key=lambda c: c.qualified_name)]
        await reply(ctx, embed=make_embed(self.bot, ctx.author.id,
                                          "📜 Your config", "\n".join(lines)))

    # ---------------------------------------------------------- announce
    @config.command(name="announce",
                    description="Post an announcement to the announce channel (owner only)")
    @app_commands.describe(message="Announcement text")
    async def config_announce(self, ctx: commands.Context, *, message: str):
        if not await utils.require_owner(ctx):
            return
        if not settings.announce_channel_id:
            return await error(
                ctx, "No announce channel is configured. The bot owner must set "
                     "`ANNOUNCE_CHANNEL_ID` in the bot's `.env` file and restart.")
        channel = self.bot.get_channel(settings.announce_channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(settings.announce_channel_id)
            except discord.HTTPException:
                channel = None
        if not isinstance(channel, discord.abc.Messageable):
            return await error(ctx, "I can't access the configured announce channel. "
                                    "Check `ANNOUNCE_CHANNEL_ID` and my permissions there.")
        embed = make_embed(self.bot, ctx.author.id,
                           f"📣 {settings.bot_name} announcement", message[:4000])
        try:
            sent = await channel.send(view=utils.embed_to_layout([embed]))
        except discord.HTTPException:
            return await error(ctx, "Discord refused the announcement post. "
                                    "Check my permissions in the announce channel.")
        await ok(ctx, "📣 Announcement posted",
                 f"Posted to {getattr(channel, 'mention', 'the announce channel')} "
                 f"([jump]({sent.jump_url})).")

    # -------------------------------------------------------- secretmode
    @config.command(name="secretmode",
                    description="Toggle secret mode (slash replies only visible to you)")
    @app_commands.describe(state="on/off — leave empty to toggle")
    @app_commands.choices(state=[
        app_commands.Choice(name="on", value="on"),
        app_commands.Choice(name="off", value="off"),
    ])
    async def config_secretmode(self, ctx: commands.Context, state: str | None = None):
        current = bool(self.bot.db.user(ctx.author.id).get("secretmode"))
        if state is None:
            new = not current
        elif state.strip().lower() in ("on", "true", "yes", "1"):
            new = True
        elif state.strip().lower() in ("off", "false", "no", "0"):
            new = False
        else:
            return await error(ctx, "Use `on`, `off`, or leave it empty to toggle.")
        self.bot.db.set_user(ctx.author.id, secretmode=1 if new else 0)
        await ok(ctx, "🕶️ Secret mode " + ("on" if new else "off"),
                 "Your slash-command replies will be hidden from others."
                 if new else "Your replies are public again.")

    # ------------------------------------------------------------ footer
    @config.group(name="footer", description="Custom embed footer (Premium)")
    async def config_footer(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "📜 Footer", self.config_footer))

    @config_footer.command(name="text", description="Set a custom footer text (Premium)")
    @app_commands.describe(text="Footer text (max 100 characters)")
    async def footer_text(self, ctx: commands.Context, *, text: str):
        if not await utils.require_premium(ctx):
            return
        text = text.strip()
        if not text:
            return await error(ctx, "Give some footer text, e.g. `/config footer text "
                                    "text:Thanks for using the bot!`")
        if len(text) > 100:
            return await error(ctx, "Footer text must be 100 characters or less.")
        self.bot.db.set_user(ctx.author.id, footer_text=text, footer_enabled=1)
        await ok(ctx, "📜 Footer updated", f"Your footer is now: `{text}`")

    @config_footer.command(name="remove", description="Remove the footer entirely (Premium)")
    async def footer_remove(self, ctx: commands.Context):
        if not await utils.require_premium(ctx):
            return
        self.bot.db.set_user(ctx.author.id, footer_enabled=0)
        await ok(ctx, "📜 Footer removed",
                 "Your embeds will have no footer. Use `/config footer reset` to bring it back.")

    @config_footer.command(name="reset", description="Reset footer to the default (Premium)")
    async def footer_reset(self, ctx: commands.Context):
        if not await utils.require_premium(ctx):
            return
        self.bot.db.set_user(ctx.author.id, footer_text="", footer_enabled=1)
        await ok(ctx, "📜 Footer reset", f"Your footer is back to `{settings.footer}`.")

    # --------------------------------------------------------------- set
    @config.group(name="set", description="Set addresses, rates, color and more")
    async def config_set(self, ctx: commands.Context):
        await reply(ctx, embed=_group_help(ctx, "📜 Config set", self.config_set))

    @config_set.command(name="address", description="Save your public LTC receiving address")
    @app_commands.describe(address="Your public LTC address (ltc1… / L… / M… / 3…)")
    async def set_address(self, ctx: commands.Context, address: str):
        address = address.strip()
        if utils.looks_like_private_key(address):
            return await error(
                ctx, "⛔ That looks like a **private key / seed phrase**. Never share "
                     "those with anyone — this bot will never store them. "
                     "Save only your **public** LTC receiving address.")
        if not utils.valid_ltc_address(address):
            return await error(ctx, "That doesn't look like a valid LTC address. "
                                    "It should start with `ltc1`, `L`, `M` or `3`.")
        self.bot.db.set_user(ctx.author.id, ltc_address=address)
        await ok(ctx, "📜 LTC address saved", f"Public address: `{address}`")

    @config_set.command(name="c2i", description="Set your crypto-to-INR rate")
    @app_commands.describe(rate="Rate, e.g. 85.5")
    async def set_c2i(self, ctx: commands.Context, rate: float):
        if rate <= 0:
            return await error(ctx, "Rate must be greater than 0.")
        self.bot.db.set_user(ctx.author.id, c2i_rate=rate)
        await ok(ctx, "📜 C2I rate saved", f"Crypto-to-INR rate: **{rate:g}**")

    @config_set.command(name="i2c", description="Set your INR-to-crypto rate")
    @app_commands.describe(rate="Rate, e.g. 88")
    async def set_i2c(self, ctx: commands.Context, rate: float):
        if rate <= 0:
            return await error(ctx, "Rate must be greater than 0.")
        self.bot.db.set_user(ctx.author.id, i2c_rate=rate)
        await ok(ctx, "📜 I2C rate saved", f"INR-to-crypto rate: **{rate:g}**")

    @config_set.command(name="color", description="Set your embed color (Premium)")
    @app_commands.describe(color="Hex color like #FF6600, or 'reset'")
    async def set_color(self, ctx: commands.Context, color: str):
        if not await utils.require_premium(ctx):
            return
        raw = color.strip()
        if raw.lower() == "reset":
            self.bot.db.set_user(ctx.author.id, color="")
            return await ok(ctx, "🎨 Color reset", "Your embeds use the default color again.")
        hexpart = raw.lstrip("#")
        if not re.fullmatch(r"[0-9a-fA-F]{6}", hexpart):
            return await error(ctx, "Give a 6-digit hex color, e.g. `#FF6600`, or `reset`.")
        value = f"#{hexpart.upper()}"
        self.bot.db.set_user(ctx.author.id, color=value)
        await reply(ctx, embed=make_embed(
            self.bot, ctx.author.id, "🎨 Color saved",
            f"Your embed color is now **{value}** (like this embed).",
            color=discord.Color(int(hexpart, 16))))

    @config_set.command(name="paynote", description="Set your payment note")
    @app_commands.describe(note="Note shown with your payment details, or 'clear'")
    async def set_paynote(self, ctx: commands.Context, *, note: str):
        note = note.strip()
        if note.lower() == "clear":
            self.bot.db.set_user(ctx.author.id, paynote="")
            return await ok(ctx, "📜 Pay note cleared", "Your payment note was removed.")
        if not note:
            return await error(ctx, "Give a note, e.g. `/config set paynote "
                                    "note:Send screenshot after paying`.")
        if len(note) > 200:
            return await error(ctx, "Pay note must be 200 characters or less.")
        self.bot.db.set_user(ctx.author.id, paynote=note)
        await ok(ctx, "📜 Pay note saved", f"Note: `{note}`")

    @config_set.command(name="privatekey",
                        description="Private keys are never accepted — read why")
    @app_commands.describe(value="Do NOT paste a real private key here")
    async def set_privatekey(self, ctx: commands.Context, value: str = ""):
        # Always refused. The value is never stored, echoed, or logged.
        await error(
            ctx, "⛔ **Never share your private key or seed phrase — with this bot "
                 "or anyone.**\n\n"
                 "Whoever has a private key fully controls the wallet and can drain it. "
                 f"{settings.bot_name} will never ask for, accept, or store one.\n\n"
                 "Instead, save a **watch-only public address** with "
                 "`/config set address` — public addresses are safe to share and are "
                 "all the bot needs to show your receiving details.\n\n"
                 "If you already pasted a real private key anywhere, move your funds "
                 "to a fresh wallet as soon as possible.")

    @config_set.command(name="upi", description="Save a UPI ID in slot 1-5")
    @app_commands.describe(slot="Slot number 1-5", upi_id="UPI ID like name@bank, or 'remove'")
    async def set_upi(self, ctx: commands.Context, slot: int, upi_id: str):
        if not 1 <= slot <= 5:
            return await error(ctx, "Slot must be between 1 and 5.")
        slots = self.bot.db.user_json(ctx.author.id, "upi_slots")
        upi_id = upi_id.strip()
        if upi_id.lower() in ("remove", "clear", "delete"):
            slots.pop(str(slot), None)
            self.bot.db.set_user_json(ctx.author.id, "upi_slots", slots)
            return await ok(ctx, "📜 UPI removed", f"Slot {slot} cleared.")
        if utils.looks_like_private_key(upi_id):
            return await error(ctx, "⛔ That looks like a private key / seed phrase. "
                                    "Never share those. Give a UPI ID like `name@bank`.")
        if not utils.valid_upi(upi_id):
            return await error(ctx, "That doesn't look like a valid UPI ID. "
                                    "Example: `yourname@okhdfcbank`.")
        slots[str(slot)] = upi_id
        self.bot.db.set_user_json(ctx.author.id, "upi_slots", slots)
        await ok(ctx, "📜 UPI saved", f"Slot {slot}: `{upi_id}`")


async def setup(bot):
    await bot.add_cog(Config(bot))
