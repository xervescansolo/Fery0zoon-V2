"""Shared helpers used by every category cog."""
from __future__ import annotations

import ast
import io
import json
import math
import operator
import re
from typing import Any
from urllib.parse import quote_plus

import discord
from discord.ext import commands

from config import BASE_DIR, settings
from core.http import HttpError, fetch_bytes, guard_public_url

DEFAULT_COLOR = 0x5865F2

CATEGORY_META: list[tuple[str, str, str]] = [
    # (category, emoji asset key, unicode fallback)
    ("Main", "main", "👑"), ("Embed", "embed", "🤖"), ("Giveaway", "giveaway", "🎁"),
    ("Utility", "utility", "⚙️"), ("Fun", "fun", "🪄"), ("Conversion", "conversion", "🔁"),
    ("Discord", "discord", "💬"), ("Telegram", "telegram", "✈️"), ("Search", "search", "🔎"),
    ("Web", "web", "🌐"), ("Media", "media", "⭐"), ("Image", "image", "🖼️"),
    ("Games", "games", "🎮"), ("Twitch", "twitch", "🟣"), ("LastFM", "lastfm", "🎧"),
    ("Spotify", "spotify", "🎵"), ("Social", "social", "👥"), ("AI", "ai", "🤖"),
    ("Seller", "seller", "🏷️"), ("Wallet", "wallet", "👛"), ("Crypto", "crypto", "🪙"),
    ("Economy", "economy", "💰"), ("Config", "config", "📜"),
    ("AFK", "afk", "🌙"), ("Moderation", "moderation", "🔨"),
    ("Automod", "automod", "🤖"), ("AntiNuke", "antinuke", "🛡️"),
    ("Logging", "logging", "📜"), ("Tickets", "tickets", "🎫"),
    ("Voice", "voice", "🎧"), ("Automations", "automations", "⚙️"),
    ("Leveling", "leveling", "⭐"), ("Applications", "applications", "📋"),
    ("Suggestions", "suggestions", "💡"), ("ModMail", "modmail", "✉️"),
    ("TempVoice", "tempvoice", "🔊"), ("Invites", "invites", "🔗"),
    ("OwnerPanel", "ownerpanel", "👑"), ("Tools", "tools", "🧰"),
    ("Music", "music", "🎵"),
]
CATEGORIES = [c for c, _, _ in CATEGORY_META]


_emoji_cache: tuple[float, dict] = (0.0, {})


def load_emojis() -> dict[str, str]:
    global _emoji_cache
    try:
        path = BASE_DIR / "emojis.json"
        mtime = path.stat().st_mtime
        if mtime != _emoji_cache[0]:
            data = json.loads(path.read_text(encoding="utf-8"))
            _emoji_cache = (mtime, data if isinstance(data, dict) else {})
        return _emoji_cache[1]
    except Exception:
        return {}


def emoji_for(key: str, fallback: str = "•") -> str:
    return load_emojis().get(key) or load_emojis().get(f"fery_{key}") or fallback


# Universal emoji -> custom Fery0zoon emoji asset key.
CUSTOM_EMOJI_MAP = {
    "🎁": "gift", "👑": "crown", "❌": "circle_xmark", "✅": "circle_check",
    "⏰": "clock", "🔐": "lock", "🔒": "lock", "🎉": "giveaway",
    "😀": "face_smile_wink", "⭐": "star", "🌟": "star", "💰": "money_bill_wave",
    "🪙": "coin", "🎮": "games", "🎵": "music", "🎧": "lastfm", "🔑": "key",
    "⚠️": "triangle_exclamation", "🛡️": "shield", "💎": "gem", "🔥": "fire",
    "❤️": "heart", "💖": "heart", "🏆": "medal", "🎲": "dice", "🖼️": "image",
    "📸": "camera", "🔎": "search", "🔍": "search", "⚙️": "gear", "👤": "user",
    "👥": "user", "💬": "comments", "📢": "announce", "📌": "location_dot",
    "📋": "clipboard", "✉️": "envelope", "📨": "envelope", "🚀": "rocket",
    "🐱": "cat", "🐾": "paw", "🦊": "paw", "🤖": "ai", "💸": "hand_holding_dollar",
    "🏦": "building", "👛": "wallet", "💳": "credit_card", "🛒": "cart_shopping",
    "🏷️": "tag", "🔗": "link", "⬇️": "download", "⬆️": "upload", "ℹ️": "circle_info",
    "❓": "circle_question", "🔔": "bell", "🎨": "palette", "✨": "wand",
    "🪄": "wand", "📺": "tv", "🎬": "film", "📱": "mobile_screen", "🌐": "earth_americas",
    "✈️": "plane", "🚗": "car", "⚡": "bolt", "💡": "lightbulb", "📚": "book_open",
    "🎓": "graduation_cap", "🧪": "flask", "🦠": "bug", "🐛": "bug", "☠️": "skull",
    "💀": "skull", "👻": "ghost", "🐉": "dragon", "🐸": "frog", "🐶": "dog",
    "📣": "announce", "📈": "chart_area", "📉": "chart_bar", "📊": "chart_bar",
    "🔁": "conversion",
    "💱": "conversion",
    "🚫": "ban",
    "📄": "file_lines",
    "🔋": "battery_full",
    "🟢": "circle_check", "🔴": "circle_xmark", "😏": "face_smile_wink",
    "😢": "face_sad_tear", "⛔": "ban", "🏓": "games",
    "📅": "calendar", "🧩": "puzzle_piece", "🙂": "face_smile_wink",
    "🥰": "face_grin_hearts", "🤗": "heart", "💋": "heart",
    "👉": "hand_point_right", "🤭": "face_grin_hearts",
    "💘": "heart", "🗂️": "folder_open",
    "🛑": "ban", "⏳": "hourglass_half", "🥇": "medal", "🥈": "medal", "🥉": "medal",
    "🎊": "giveaway", "🧑": "user", "👀": "eye", "🙈": "eye_slash",
    "🎤": "microphone",
    "🎸": "guitar",
    "♟️": "chess", "🃏": "dice", "🪙": "coin", "💵": "money_bill_wave",
    "💴": "money_bill_wave", "💶": "money_bill_wave", "💷": "money_bill_wave",
    "🔮": "gem",
    "🚀": "rocket", "🛸": "rocket", "🌍": "earth_americas", "🌎": "earth_americas",
    "🌏": "earth_americas", "🗺️": "map", "🧭": "compass", "⏱️": "stopwatch",
    "⌛": "hourglass_half", "🛍️": "bag_shopping",
    # Second full-code scan: every other universal emoji used in embeds.
    # Game-board squares, card suits and weather-condition icons are left
    # alone on purpose: swapping them would break the board / hide meaning.
    "📜": "rules", "🧾": "file_lines", "🏠": "building", "🎫": "tag",
    "📂": "folder_open", "🔢": "list", "🔄": "conversion", "📖": "book_open",
    "📦": "cube", "📍": "location_dot", "🗑️": "trash", "🧮": "calculator",
    "📰": "newspaper", "🎞️": "film", "🔊": "volume_high", "⬅️": "arrow_left",
    "➡️": "arrow_right", "➕": "plus", "🌙": "star", "🟣": "twitch",
    "🐙": "discord", "🪪": "certificate", "🎱": "dice", "💥": "bolt",
    "💿": "music", "🍎": "heart", "🍬": "gift", "🍰": "gift",
    "🤝": "heart", "💍": "gem", "💕": "heart", "😬": "face_surprise",
    "😐": "face_smile_wink", "😭": "face_sad_tear", "😎": "face_smile_wink",
    "🕶️": "eye", "👋": "hand_point_right", "🖐️": "hand_point_right",
    "✋": "hand_point_right", "🕐": "clock", "🕘": "clock", "👁️": "eye",
    "🍴": "star", "🌈": "palette", "⚔️": "shield", "🟠": "triangle_exclamation",
    "✓": "circle_check", "✗": "circle_xmark",
    "🎭": "mask", "🐌": "clock", "🔓": "lock_open", "📤": "upload",
    "⚙": "gear", "⚖": "scale_balanced", "🛡": "shield_halved",
    "🎙": "microphone", "🎟": "ticket", "🏷": "tag",
    "🗒": "clipboard_list", "✔": "circle_check", "✘": "circle_xmark",
    "➖": "minus", "➡": "arrow_right", "💣": "triangle_exclamation",
    "👁": "eye", "🗑": "trash", "🖼": "image", "✈": "plane",
    "✉": "envelope", "❤": "heart",
    "🎫": "ticket", "🎟️": "ticket", "🎧": "headset", "🎙️": "microphone",
    "🔇": "volume_xmark", "🔕": "bell_slash", "🧹": "broom",
    "🔨": "hammer", "⚖️": "scale_balanced", "🚨": "circle_exclamation",
    "📝": "pen_to_square", "🗒️": "clipboard_list", "🚪": "door_open",
    "🌙": "afk", "💤": "afk", "🛡️": "shield_halved", "🤖": "robot",
    "📥": "inbox", "🏷️": "tag", "⏲️": "stopwatch", "🔐": "lock",
    "👢": "user_xmark", "🔇": "volume_xmark", "🎚️": "sliders",
    "⏮️": "backward_step", "⏭️": "forward", "⏸️": "pause", "▶️": "play",
    "⏹️": "stop", "🔀": "shuffle", "🔉": "volume_low", "🎵": "music",
    "⏩": "forward", "⏪": "backward", "🎚️": "music", "🔴": "circle",
    "📌": "thumbtack", "🔁": "repeat", "⏰": "clock",
    "✏️": "pen_to_square", "✏": "pen_to_square", "🔤": "font",
    "🛠️": "screwdriver_wrench", "🛠": "screwdriver_wrench",
    "👍": "thumbs_up", "👎": "thumbs_down",
}


def customise_emojis(text: str) -> str:
    """Swap universal emojis for uploaded custom ones where mapped."""
    if not text:
        return text
    mapping = load_emojis()
    if not mapping:
        return text
    for uni, key in CUSTOM_EMOJI_MAP.items():
        markup = (mapping.get(key) or mapping.get(f"fery_{key}")
                  or mapping.get(f"fery_{key}_anim")
                  or (mapping.get("fery_lastfm") if key == "music" else None)
                  or (mapping.get("fery_volume_high") if key == "music" else None))
        if markup and uni in text:
            text = text.replace(uni + "\ufe0f", markup).replace(uni, markup)
    return text


def customise_embed(embed):
    """Swap universal emojis in EVERY part of an embed, fields included.

    make_embed() only covers title/description at creation time; fields,
    footer and author are usually added afterwards, so reply() runs this
    right before sending. Safe to call twice (already-swapped markup has
    no universal emoji left to replace).
    """
    if embed is None:
        return embed
    try:
        if getattr(embed, "title", None):
            embed.title = customise_emojis(embed.title)
        if getattr(embed, "description", None):
            embed.description = customise_emojis(embed.description)
        for i, field in enumerate(list(getattr(embed, "fields", []) or [])):
            embed.set_field_at(
                i,
                name=customise_emojis(field.name or ""),
                value=customise_emojis(field.value or ""),
                inline=field.inline,
            )
        footer = getattr(embed, "footer", None)
        if footer is not None and getattr(footer, "text", None):
            embed.set_footer(text=customise_emojis(footer.text),
                             icon_url=getattr(footer, "icon_url", None) or None)
        author = getattr(embed, "author", None)
        if author is not None and getattr(author, "name", None):
            embed.set_author(name=customise_emojis(author.name),
                             url=getattr(author, "url", None) or None,
                             icon_url=getattr(author, "icon_url", None) or None)
    except Exception:
        pass
    return embed


def category_emoji(category: str) -> str:
    for name, key, fallback in CATEGORY_META:
        if name == category:
            return emoji_for(key, fallback)
    return "•"


def user_color(bot, user_id: int) -> discord.Color:
    try:
        raw = (bot.db.user(user_id).get("color") or "").strip().lstrip("#")
        if re.fullmatch(r"[0-9a-fA-F]{6}", raw):
            return discord.Color(int(raw, 16))
    except Exception:
        pass
    return discord.Color(DEFAULT_COLOR)


class FeryEmbed(discord.Embed):
    """Embed that swaps universal emojis for custom ones as parts are added.

    reply() already runs customise_embed() before sending, but button
    panels, polls and giveaways edit/send their embeds directly, bypassing
    reply() -- their fields kept universal emojis. Customising inside
    add_field/set_footer/set_author covers every send path, because every
    embed in the bot is created through make_embed().
    """

    def add_field(self, *, name, value, inline=True):
        return super().add_field(name=customise_emojis(str(name)),
                                 value=customise_emojis(str(value)),
                                 inline=inline)

    def insert_field_at(self, index, *, name, value, inline=True):
        return super().insert_field_at(index, name=customise_emojis(str(name)),
                                       value=customise_emojis(str(value)),
                                       inline=inline)

    def set_field_at(self, index, *, name, value, inline=True):
        return super().set_field_at(index, name=customise_emojis(str(name)),
                                    value=customise_emojis(str(value)),
                                    inline=inline)

    def set_footer(self, *, text=None, icon_url=None):
        return super().set_footer(
            text=customise_emojis(text) if text else text, icon_url=icon_url)

    def set_author(self, *, name, url=None, icon_url=None):
        return super().set_author(name=customise_emojis(str(name)), url=url,
                                  icon_url=icon_url)


def customise_view(view):
    """Swap mapped universal button emojis for custom ones, in place.

    Buttons whose emoji has no custom equivalent (rock, scissors, cookie,
    the F flag) keep their universal emoji on purpose -- it carries the
    meaning of the button.
    """
    if view is None:
        return view
    try:
        mapping = load_emojis()
        for item in getattr(view, "children", []) or []:
            emoji = getattr(item, "emoji", None)
            if emoji is None:
                continue
            key = CUSTOM_EMOJI_MAP.get(str(emoji)) or CUSTOM_EMOJI_MAP.get(
                str(emoji).rstrip("\ufe0f"))
            markup = (mapping.get(key) or mapping.get(f"fery_{key}")
                  or mapping.get(f"fery_{key}_anim")
                  or (mapping.get("fery_lastfm") if key == "music" else None)
                  or (mapping.get("fery_volume_high") if key == "music" else None)) if key else None
            if markup:
                try:
                    item.emoji = discord.PartialEmoji.from_str(markup)
                except Exception:
                    pass
    except Exception:
        pass
    return view


def make_embed(bot, user_id: int, title: str = "", description: str = "",
               color: discord.Color | int | None = None) -> discord.Embed:
    embed = FeryEmbed(
        title=customise_emojis(title)[:256] or None,
        description=customise_emojis(description)[:4096] or None,
        color=color if color is not None else user_color(bot, user_id),
    )
    try:
        u = bot.db.user(user_id)
        if u.get("footer_enabled", 1):
            footer = (u.get("footer_text") or "").strip() if bot.db.is_premium(user_id) else ""
            embed.set_footer(text=footer or settings.footer)
    except Exception:
        embed.set_footer(text=settings.footer)
    return embed


def is_secret(bot, user_id: int) -> bool:
    try:
        return bool(bot.db.user(user_id).get("secretmode"))
    except Exception:
        return False


async def defer(ctx: commands.Context, ephemeral: bool | None = None) -> None:
    if ctx.interaction and not ctx.interaction.response.is_done():
        eph = is_secret(ctx.bot, ctx.author.id) if ephemeral is None else ephemeral
        try:
            await ctx.defer(ephemeral=eph)
        except Exception:
            pass


def embed_to_layout(embeds, content=None, view=None, files=None):
    """Render panels Fery0zoon-style: Components V2 container, no embed box.

    Title becomes a ## heading, description/fields plain markdown inside
    a container with the embed colour as accent, footer as small text,
    images as a media gallery, and any buttons/selects from `view` move
    into action rows inside the container.
    """
    ui = discord.ui
    layout = ui.LayoutView(timeout=getattr(view, "timeout", None) if view else None)
    all_files = list(files or [])
    for embed in embeds:
        customise_embed(embed)
        items = []
        if content:
            items.append(ui.TextDisplay(customise_emojis(content)[:2000]))
            content = None
        if embed.author and embed.author.name:
            items.append(ui.TextDisplay(f"-# {embed.author.name}"))
        head = []
        if embed.title:
            head.append(ui.TextDisplay(f"## {embed.title}"))
        if embed.description:
            head.append(ui.TextDisplay(embed.description[:3500]))
        if head and embed.thumbnail and embed.thumbnail.url:
            try:
                items.append(ui.Section(
                    *head, accessory=ui.Thumbnail(embed.thumbnail.url)))
            except Exception:
                items.extend(head)
        else:
            items.extend(head)
        for field in embed.fields:
            items.append(ui.TextDisplay(f"**{field.name}**\n{field.value}"[:1500]))
        gallery = []
        if embed.image and embed.image.url:
            gallery.append(discord.MediaGalleryItem(embed.image.url))
        for f in all_files:
            gallery.append(discord.MediaGalleryItem(f"attachment://{f.filename}"))
        all_files = []
        if gallery:
            items.append(ui.MediaGallery(*gallery[:10]))
        if embed.footer and embed.footer.text:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(f"-# {embed.footer.text}"))
        if not items:
            items.append(ui.TextDisplay("-# Fery0zoon™"))
        layout.add_item(ui.Container(*items, accent_color=embed.color))
    if content:
        layout.add_item(ui.Container(ui.TextDisplay(customise_emojis(content)[:2000])))
    if view is not None:
        customise_view(view)
        # Move interactive children into the layout, preserving callbacks.
        rows, row = [], []
        for item in list(getattr(view, "children", []) or []):
            if isinstance(item, ui.Select) or len(row) >= 5:
                if row:
                    rows.append(row); row = []
                rows.append([item])
            else:
                row.append(item)
        if row:
            rows.append(row)
        for r in rows:
            layout.add_item(ui.ActionRow(*r))
        # Keep the original view's timeout behaviour for persistent views.
        layout.timeout = getattr(view, "timeout", None)
    return layout


async def reply(ctx: commands.Context, content: str | None = None, *,
                embed: discord.Embed | None = None, embeds: list | None = None,
                file: discord.File | None = None, files: list | None = None,
                view: discord.ui.View | None = None, ephemeral: bool | None = None,
                delete_after: float | None = None):
    kwargs: dict[str, Any] = {}
    all_embeds = ([embed] if embed is not None else []) + list(embeds or [])
    all_files = ([file] if file is not None else []) + list(files or [])
    if all_embeds:
        try:
            kwargs["view"] = embed_to_layout(all_embeds[:10], content, view, all_files)
            if all_files:
                kwargs["files"] = all_files[:10]
        except Exception:
            kwargs = {}
            if content:
                kwargs["content"] = customise_emojis(content)[:2000]
            kwargs["embeds"] = [customise_embed(e) for e in all_embeds[:10]]
            if all_files:
                kwargs["files"] = all_files[:10]
            if view is not None:
                kwargs["view"] = customise_view(view)
    else:
        if content:
            kwargs["content"] = customise_emojis(content)[:2000]
        if all_files:
            kwargs["files"] = all_files[:10]
        if view is not None:
            kwargs["view"] = customise_view(view)
    if delete_after:
        kwargs["delete_after"] = delete_after
    if ctx.interaction:
        eph = is_secret(ctx.bot, ctx.author.id) if ephemeral is None else ephemeral
        kwargs["ephemeral"] = bool(eph)
        # delete_after is not supported on interaction responses
        kwargs.pop("delete_after", None)
    return await ctx.send(**kwargs)


async def error(ctx: commands.Context, message: str):
    return await reply(ctx, embed=make_embed(ctx.bot, ctx.author.id, "❌ Error", message,
                                             color=discord.Color.red()))


async def ok(ctx: commands.Context, title: str, description: str = ""):
    return await reply(ctx, embed=make_embed(ctx.bot, ctx.author.id, title, description,
                                             color=discord.Color.green()))


def is_owner(bot, user_id: int) -> bool:
    return user_id in settings.owner_ids or user_id in settings.dev_ids


async def require_owner(ctx: commands.Context) -> bool:
    if is_owner(ctx.bot, ctx.author.id):
        return True
    await error(ctx, "This command is owner/dev only.")
    return False


async def require_guild(ctx: commands.Context) -> bool:
    if ctx.guild is not None:
        return True
    await error(ctx, "This command needs a server where the bot is added. "
                     "In DMs / user-install, server data is not available.")
    return False


async def require_premium(ctx: commands.Context) -> bool:
    if ctx.bot.db.is_premium(ctx.author.id) or is_owner(ctx.bot, ctx.author.id):
        return True
    await error(ctx, f"This is a {settings.bot_name} Premium feature. See `/premium perks`.")
    return False


def missing_key(ctx: commands.Context, env_name: str) -> str:
    return (f"This command needs an API key. Set `{env_name}` in the bot's `.env` file "
            f"and restart the bot.")


def fmt_num(value: float | int) -> str:
    try:
        v = float(value)
    except Exception:
        return str(value)
    if abs(v) >= 1000:
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{v:.6f}".rstrip("0").rstrip(".") or "0"


def fmt_coins(value: int) -> str:
    return f"{int(value):,} coins"


def parse_duration(text: str) -> int:
    """'10m', '1h30m', '2d', '90s' or plain seconds -> seconds (0 if invalid)."""
    text = (text or "").strip().lower()
    if text.isdigit():
        return int(text)
    total = 0
    for amount, unit in re.findall(r"(\d+)\s*([smhdw])", text):
        total += int(amount) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
    return total


def human_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    if seconds < 86400:
        return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
    return f"{seconds // 86400}d {(seconds % 86400) // 3600}h"


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round, "sin": math.sin, "cos": math.cos,
          "tan": math.tan, "log": math.log, "log10": math.log10, "floor": math.floor,
          "ceil": math.ceil, "pi": math.pi, "e": math.e}


def safe_math(expression: str) -> float:
    if len(expression) > 200:
        raise ValueError("Expression too long.")
    tree = ast.parse(expression.replace("^", "**"), mode="eval")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent too large.")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Name) and node.id in _FUNCS and not callable(_FUNCS[node.id]):
            return _FUNCS[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and callable(_FUNCS.get(node.func.id)):
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise ValueError("Unsupported expression.")

    result = ev(tree)
    if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
        raise ValueError("Result is not a finite number.")
    return result


# ---- address / id validation (public addresses only) ----
def valid_eth_address(a: str) -> bool:
    return bool(re.fullmatch(r"0x[0-9a-fA-F]{40}", (a or "").strip()))


def valid_btc_address(a: str) -> bool:
    a = (a or "").strip()
    return bool(re.fullmatch(r"(bc1[a-z0-9]{25,60}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})", a))


def valid_ltc_address(a: str) -> bool:
    a = (a or "").strip()
    return bool(re.fullmatch(r"(ltc1[a-z0-9]{25,60}|[LM3][a-km-zA-HJ-NP-Z1-9]{26,33})", a))


def valid_sol_address(a: str) -> bool:
    return bool(re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", (a or "").strip()))


def valid_upi(a: str) -> bool:
    return bool(re.fullmatch(r"[\w.\-]{2,}@[a-zA-Z]{2,}", (a or "").strip()))


def looks_like_private_key(text: str) -> bool:
    t = (text or "").strip()
    if re.fullmatch(r"(0x)?[0-9a-fA-F]{64}", t):
        return True
    words = t.split()
    return len(words) in (12, 15, 18, 21, 24) and all(w.isalpha() and w.islower() for w in words)


def qr_file(text: str, filename: str = "qr.png") -> discord.File:
    import qrcode

    img = qrcode.make(text)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return discord.File(buf, filename=filename)


def search_url(engine: str, query: str) -> str:
    q = quote_plus(query)
    return {
        "google": f"https://www.google.com/search?q={q}",
        "youtube": f"https://www.youtube.com/results?search_query={q}",
        "github": f"https://github.com/search?q={q}",
        "wikipedia": f"https://en.wikipedia.org/w/index.php?search={q}",
        "spotify": f"https://open.spotify.com/search/{q}",
        "duckduckgo": f"https://duckduckgo.com/?q={q}",
        "pinterest": f"https://www.pinterest.com/search/pins/?q={q}",
        "twitch": f"https://www.twitch.tv/search?term={q}",
        "lastfm": f"https://www.last.fm/search?q={q}",
    }.get(engine, f"https://duckduckgo.com/?q={q}")


async def get_image_bytes(ctx: commands.Context, attachment: discord.Attachment | None = None,
                          url: str = "", user: discord.User | None = None) -> bytes:
    if attachment is not None:
        if attachment.size > 8 * 1024 * 1024:
            raise HttpError("Image is too large (max 8 MB).")
        return await attachment.read()
    if ctx.message and ctx.message.attachments:
        att = ctx.message.attachments[0]
        if att.size > 8 * 1024 * 1024:
            raise HttpError("Image is too large (max 8 MB).")
        return await att.read()
    if url:
        await guard_public_url(url)
        return await fetch_bytes(url)
    target = user or ctx.author
    return await fetch_bytes(str(target.display_avatar.replace(size=512, format="png").url))


def pil_to_file(img, filename: str = "image.png", fmt: str = "PNG", **save_kw) -> discord.File:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **save_kw)
    buf.seek(0)
    return discord.File(buf, filename=filename)


def truncate(text: str, limit: int = 1000) -> str:
    text = str(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def snowflake_time(snowflake: int) -> float:
    return ((int(snowflake) >> 22) + 1420070400000) / 1000.0


def registry(bot) -> dict[str, list[commands.Command]]:
    """Category -> leaf commands, from loaded cogs (each cog sets .category)."""
    out: dict[str, list[commands.Command]] = {c: [] for c in CATEGORIES}
    seen: set[str] = set()
    for cog in bot.cogs.values():
        category = getattr(cog, "category", None)
        if category not in out:
            continue
        for cmd in cog.walk_commands():
            if isinstance(cmd, commands.Group):
                continue
            if cmd.qualified_name in seen:
                continue
            seen.add(cmd.qualified_name)
            out[category].append(cmd)
    for cmds in out.values():
        cmds.sort(key=lambda c: c.qualified_name)
    return out


def total_commands(bot) -> int:
    return sum(len(v) for v in registry(bot).values())
