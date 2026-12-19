"""Runtime configuration, loaded from environment / .env.

The only credential in code is the shared public Lavalink node
password (also in .env.example) so music works out of the box;
set LAVALINK_* in .env to use your own node instead.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except Exception:
    pass


def _ids(value: str) -> set[int]:
    out: set[int] = set()
    for part in (value or "").replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return out


def _int(value: str, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    bot_name: str = os.getenv("BOT_NAME", "Fery0zoon™")
    version: str = os.getenv("BOT_VERSION", "V2")
    prefix: str = os.getenv("PREFIX", "&")
    token: str = os.getenv("DISCORD_TOKEN", "")
    client_id: int = _int(os.getenv("CLIENT_ID", "0"))
    owner_ids: set[int] = field(default_factory=lambda: _ids(os.getenv("OWNER_IDS", "")))
    dev_ids: set[int] = field(default_factory=lambda: _ids(os.getenv("DEV_IDS", "")))
    support_server_url: str = os.getenv("SUPPORT_SERVER_URL", "")
    support_channel_id: int = _int(os.getenv("SUPPORT_CHANNEL_ID", "0"))
    announce_channel_id: int = _int(os.getenv("ANNOUNCE_CHANNEL_ID", "0"))
    bug_channel_id: int = _int(os.getenv("BUG_CHANNEL_ID", "0"))
    donation_url: str = os.getenv("DONATION_URL", "")
    premium_price_usd: float = float(os.getenv("PREMIUM_PRICE_USD", "5") or 5)
    premium_pay_address: str = os.getenv("PREMIUM_PAY_ADDRESS", "")
    premium_pay_note: str = os.getenv("PREMIUM_PAY_NOTE", "")
    data_dir: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    stream_url: str = os.getenv("STREAM_URL", "https://www.twitch.tv/discord")
    lavalink_host: str = os.getenv("LAVALINK_HOST", "")
    lavalink_port: int = _int(os.getenv("LAVALINK_PORT", "2333"), 2333)
    lavalink_password: str = os.getenv("LAVALINK_PASSWORD", "")
    lavalink_secure: bool = os.getenv("LAVALINK_SECURE", "0") in ("1", "true", "True")

    def __post_init__(self) -> None:
        # Default public Lavalink node: used only when .env sets no
        # LAVALINK_HOST at all, so a fresh copy (or an old .env with
        # the lines missing/empty) gets working music immediately.
        # Any host set in .env wins completely, with its own
        # port/password/secure values.
        if not self.lavalink_host.strip():
            self.lavalink_host = "lavalinkv4.serenetia.com"
            self.lavalink_port = 443
            self.lavalink_password = 'https://dsc.gg/ajidevserver'
            self.lavalink_secure = True
    sync_on_start: bool = os.getenv("SYNC_ON_START", "1") not in ("0", "false", "False")
    status_texts: list[str] = field(
        default_factory=lambda: [
            s.strip()
            for s in os.getenv(
                "STATUS_TEXTS", "Fery0zoon™ | /help,Productivity in your DMs,/help for commands"
            ).split(",")
            if s.strip()
        ]
    )

    # Optional API keys (commands explain which one is missing).
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    elevenlabs_api_key: str = os.getenv("ELEVENLABS_API_KEY", "")
    elevenlabs_voice_id: str = os.getenv("ELEVENLABS_VOICE_ID", "")
    virustotal_api_key: str = os.getenv("VIRUSTOTAL_API_KEY", "")
    unsplash_access_key: str = os.getenv("UNSPLASH_ACCESS_KEY", "")
    lastfm_api_key: str = os.getenv("LASTFM_API_KEY", "")
    spotify_client_id: str = os.getenv("SPOTIFY_CLIENT_ID", "")
    spotify_client_secret: str = os.getenv("SPOTIFY_CLIENT_SECRET", "")
    twitch_client_id: str = os.getenv("TWITCH_CLIENT_ID", "")
    twitch_client_secret: str = os.getenv("TWITCH_CLIENT_SECRET", "")
    replicate_api_token: str = os.getenv("REPLICATE_API_TOKEN", "")
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    giphy_api_key: str = os.getenv("GIPHY_API_KEY", "")

    @property
    def footer(self) -> str:
        return os.getenv("BOT_FOOTER", f"{self.bot_name} - nyxora_xd")

    @property
    def install_url(self) -> str:
        if not self.client_id:
            return ""
        return (
            "https://discord.com/oauth2/authorize"
            f"?client_id={self.client_id}&integration_type=1&scope=applications.commands"
        )

    @property
    def guild_invite_url(self) -> str:
        if not self.client_id:
            return ""
        # Permissions for the full feature set: moderation, automod,
        # antinuke (audit log), tickets, voice and temp channels.
        perms = (
            (1 << 1)    # kick members
            + (1 << 2)  # ban members
            + (1 << 4)  # manage channels
            + (1 << 5)  # manage server
            + (1 << 6)  # add reactions
            + (1 << 7)  # view audit log
            + (1 << 10)  # view channel
            + (1 << 11)  # send messages
            + (1 << 13)  # manage messages
            + (1 << 14)  # embed links
            + (1 << 15)  # attach files
            + (1 << 16)  # read message history
            + (1 << 20)  # connect (voice)
            + (1 << 21)  # speak
            + (1 << 22)  # mute members
            + (1 << 23)  # deafen members
            + (1 << 24)  # move members
            + (1 << 27)  # manage nicknames
            + (1 << 28)  # manage roles
            + (1 << 29)  # manage webhooks
            + (1 << 30)  # manage expressions (emojis)
            + (1 << 40)  # moderate members (timeout)
        )
        return (
            "https://discord.com/oauth2/authorize"
            f"?client_id={self.client_id}&integration_type=0"
            f"&scope=bot%20applications.commands&permissions={perms}"
        )


    @property
    def guild_admin_invite_url(self) -> str:
        """Guild install link requesting Administrator (permission 8)."""
        if not self.client_id:
            return ""
        return (
            "https://discord.com/oauth2/authorize"
            f"?client_id={self.client_id}&integration_type=0"
            "&scope=bot%20applications.commands&permissions=8"
        )


settings = Settings()
