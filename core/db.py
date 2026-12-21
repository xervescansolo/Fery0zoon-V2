"""SQLite storage. One .db file in data/, created automatically at runtime."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY,
  premium_until REAL DEFAULT 0,
  premium_lifetime INTEGER DEFAULT 0,
  secretmode INTEGER DEFAULT 0,
  footer_text TEXT DEFAULT '',
  footer_enabled INTEGER DEFAULT 1,
  color TEXT DEFAULT '',
  timezone TEXT DEFAULT 'UTC',
  lastfm TEXT DEFAULT '',
  paynote TEXT DEFAULT '',
  ltc_address TEXT DEFAULT '',
  c2i_rate REAL DEFAULT 0,
  i2c_rate REAL DEFAULT 0,
  upi_slots TEXT DEFAULT '{}',
  wallet_slots TEXT DEFAULT '{}',
  vouch_format TEXT DEFAULT '',
  vouch_msg TEXT DEFAULT '',
  exch_format TEXT DEFAULT '',
  exch_msg TEXT DEFAULT '',
  cvouch_format TEXT DEFAULT '',
  settings TEXT DEFAULT '{}',
  created_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS economy(
  user_id INTEGER PRIMARY KEY,
  wallet INTEGER DEFAULT 0,
  bank INTEGER DEFAULT 0,
  bank_capacity INTEGER DEFAULT 5000,
  last_daily REAL DEFAULT 0,
  last_bonus REAL DEFAULT 0,
  last_interest REAL DEFAULT 0,
  joinbonus INTEGER DEFAULT 0,
  stats TEXT DEFAULT '{}',
  juul TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS blacklist(
  user_id INTEGER PRIMARY KEY, reason TEXT DEFAULT '', added_by INTEGER DEFAULT 0, added_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tags(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, content TEXT,
  UNIQUE(user_id, name)
);
CREATE TABLE IF NOT EXISTS saved_embeds(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, data TEXT,
  UNIQUE(user_id, name)
);
CREATE TABLE IF NOT EXISTS giveaways(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER DEFAULT 0, channel_id INTEGER DEFAULT 0,
  message_id INTEGER DEFAULT 0, creator_id INTEGER, prize TEXT, winners INTEGER DEFAULT 1,
  ends_at REAL DEFAULT 0, participants TEXT DEFAULT '[]', ended INTEGER DEFAULT 0, winner_ids TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS gift_keys(
  key TEXT PRIMARY KEY, created_by INTEGER, duration_days INTEGER DEFAULT 30,
  lifetime INTEGER DEFAULT 0, redeemed_by INTEGER DEFAULT 0, redeemed_at REAL DEFAULT 0,
  revoked INTEGER DEFAULT 0, note TEXT DEFAULT '', created_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS premium_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT, detail TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS cvouch_products(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, format TEXT DEFAULT '',
  UNIQUE(user_id, name)
);
CREATE TABLE IF NOT EXISTS guild_config(
  guild_id INTEGER PRIMARY KEY, prefix TEXT DEFAULT '', announce_channel INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, text TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS afk(
  user_id INTEGER PRIMARY KEY, reason TEXT DEFAULT '', since REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS warnings(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  moderator_id INTEGER, reason TEXT DEFAULT '', at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS mod_cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  moderator_id INTEGER, action TEXT, reason TEXT DEFAULT '', at REAL DEFAULT 0,
  expires_at REAL DEFAULT 0, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS mod_notes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  moderator_id INTEGER, note TEXT, at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS automod_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS antinuke_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS antinuke_whitelist(
  guild_id INTEGER, user_id INTEGER, added_by INTEGER DEFAULT 0, at REAL DEFAULT 0,
  PRIMARY KEY(guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS log_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS ticket_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER DEFAULT 0,
  user_id INTEGER, claimed_by INTEGER DEFAULT 0, status TEXT DEFAULT 'open',
  subject TEXT DEFAULT '', created_at REAL DEFAULT 0, closed_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS welcome_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS automation_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS tempvoice_config(
  guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS temp_voice_channels(
  channel_id INTEGER PRIMARY KEY, guild_id INTEGER, owner_id INTEGER,
  created_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reminders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, channel_id INTEGER DEFAULT 0,
  guild_id INTEGER DEFAULT 0, text TEXT, remind_at REAL, created_at REAL DEFAULT 0,
  done INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS todos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, text TEXT,
  done INTEGER DEFAULT 0, created_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS autoposts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER,
  message TEXT, interval_seconds INTEGER, next_at REAL, enabled INTEGER DEFAULT 1,
  created_by INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS autoreacts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER DEFAULT 0,
  keyword TEXT DEFAULT '', emoji TEXT, created_by INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reaction_roles(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER,
  message_id INTEGER DEFAULT 0, role_id INTEGER, label TEXT, emoji TEXT DEFAULT '',
  created_by INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sticky_messages(
  guild_id INTEGER, channel_id INTEGER, message TEXT, last_message_id INTEGER DEFAULT 0,
  PRIMARY KEY(guild_id, channel_id)
);

CREATE TABLE IF NOT EXISTS leveling_config(guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS leveling_xp(
  guild_id INTEGER, user_id INTEGER, xp INTEGER DEFAULT 0, level INTEGER DEFAULT 0,
  messages INTEGER DEFAULT 0, voice_minutes INTEGER DEFAULT 0, last_xp REAL DEFAULT 0,
  PRIMARY KEY(guild_id, user_id));
CREATE TABLE IF NOT EXISTS applications_config(guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS applications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  answers TEXT DEFAULT '', status TEXT DEFAULT 'pending', reviewed_by INTEGER DEFAULT 0,
  created_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS suggestions_config(guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS suggestions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  text TEXT DEFAULT '', status TEXT DEFAULT 'pending', upvotes INTEGER DEFAULT 0,
  downvotes INTEGER DEFAULT 0, message_id INTEGER DEFAULT 0, created_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS modmail_config(guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS modmail_threads(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
  channel_id INTEGER DEFAULT 0, status TEXT DEFAULT 'open', created_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS music_config(guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS invites_config(guild_id INTEGER PRIMARY KEY, config TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS invite_counts(
  guild_id INTEGER, user_id INTEGER, regular INTEGER DEFAULT 0, left_count INTEGER DEFAULT 0,
  fake INTEGER DEFAULT 0, PRIMARY KEY(guild_id, user_id));
"""

USER_COLUMNS = {
    "premium_until", "premium_lifetime", "secretmode", "footer_text", "footer_enabled",
    "color", "timezone", "lastfm", "paynote", "ltc_address", "c2i_rate", "i2c_rate",
    "upi_slots", "wallet_slots", "vouch_format", "vouch_msg", "exch_format", "exch_msg",
    "cvouch_format", "settings",
}


class Database:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "fery0zoon.db"
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ---- users / config ----
    def user(self, user_id: int) -> dict[str, Any]:
        row = self.one("SELECT * FROM users WHERE user_id=?", (user_id,))
        if not row:
            self.execute(
                "INSERT OR IGNORE INTO users(user_id, created_at) VALUES(?,?)",
                (user_id, time.time()),
            )
            row = self.one("SELECT * FROM users WHERE user_id=?", (user_id,))
        return row or {"user_id": user_id}

    def set_user(self, user_id: int, **fields: Any) -> None:
        self.user(user_id)
        clean = {k: v for k, v in fields.items() if k in USER_COLUMNS}
        if not clean:
            return
        sets = ", ".join(f"{k}=?" for k in clean)
        self.execute(f"UPDATE users SET {sets} WHERE user_id=?", (*clean.values(), user_id))

    def user_json(self, user_id: int, column: str) -> dict:
        try:
            return json.loads(self.user(user_id).get(column) or "{}")
        except Exception:
            return {}

    def set_user_json(self, user_id: int, column: str, value: dict) -> None:
        self.set_user(user_id, **{column: json.dumps(value)})

    def is_premium(self, user_id: int) -> bool:
        u = self.user(user_id)
        return bool(u.get("premium_lifetime")) or float(u.get("premium_until") or 0) > time.time()

    def grant_premium(self, user_id: int, days: int = 30, lifetime: bool = False, detail: str = "") -> float:
        u = self.user(user_id)
        if lifetime:
            self.set_user(user_id, premium_lifetime=1)
            until = 0.0
        else:
            base = max(time.time(), float(u.get("premium_until") or 0))
            until = base + days * 86400
            self.set_user(user_id, premium_until=until)
        self.execute(
            "INSERT INTO premium_history(user_id,action,detail,at) VALUES(?,?,?,?)",
            (user_id, "grant", detail or (f"{days}d" if not lifetime else "lifetime"), time.time()),
        )
        return until

    def revoke_premium(self, user_id: int, detail: str = "") -> None:
        self.set_user(user_id, premium_until=0, premium_lifetime=0)
        self.execute(
            "INSERT INTO premium_history(user_id,action,detail,at) VALUES(?,?,?,?)",
            (user_id, "revoke", detail, time.time()),
        )

    def is_blacklisted(self, user_id: int) -> bool:
        return self.one("SELECT user_id FROM blacklist WHERE user_id=?", (user_id,)) is not None

    # ---- economy ----
    def eco(self, user_id: int) -> dict[str, Any]:
        row = self.one("SELECT * FROM economy WHERE user_id=?", (user_id,))
        if not row:
            self.execute("INSERT OR IGNORE INTO economy(user_id) VALUES(?)", (user_id,))
            row = self.one("SELECT * FROM economy WHERE user_id=?", (user_id,))
        return row or {"user_id": user_id, "wallet": 0, "bank": 0, "bank_capacity": 5000}

    def set_eco(self, user_id: int, **fields: Any) -> None:
        self.eco(user_id)
        allowed = {"wallet", "bank", "bank_capacity", "last_daily", "last_bonus",
                   "last_interest", "joinbonus", "stats", "juul"}
        clean = {k: v for k, v in fields.items() if k in allowed}
        if clean:
            sets = ", ".join(f"{k}=?" for k in clean)
            self.execute(f"UPDATE economy SET {sets} WHERE user_id=?", (*clean.values(), user_id))

    def add_coins(self, user_id: int, amount: int) -> int:
        e = self.eco(user_id)
        new = int(e["wallet"]) + int(amount)
        self.set_eco(user_id, wallet=new)
        return new

    def eco_stats(self, user_id: int) -> dict:
        try:
            return json.loads(self.eco(user_id).get("stats") or "{}")
        except Exception:
            return {}

    def bump_stat(self, user_id: int, key: str, amount: int = 1) -> dict:
        stats = self.eco_stats(user_id)
        stats[key] = int(stats.get(key, 0)) + amount
        self.set_eco(user_id, stats=json.dumps(stats))
        return stats

    # ---- guild config ----
    def guild_prefix(self, guild_id: int, default: str) -> str:
        row = self.one("SELECT prefix FROM guild_config WHERE guild_id=?", (guild_id,))
        return (row or {}).get("prefix") or default

    def set_guild_prefix(self, guild_id: int, prefix: str) -> None:
        self.execute(
            "INSERT INTO guild_config(guild_id,prefix) VALUES(?,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET prefix=excluded.prefix",
            (guild_id, prefix),
        )

    # ---- professional expansion: per-guild JSON config tables ----
    CONFIG_TABLES = {
        "automod_config", "antinuke_config", "log_config", "ticket_config",
        "welcome_config", "automation_config", "tempvoice_config",
        "leveling_config", "applications_config", "suggestions_config",
        "modmail_config", "invites_config", "music_config",
    }

    def get_config(self, table: str, guild_id: int, defaults: dict | None = None) -> dict:
        if table not in self.CONFIG_TABLES:
            raise ValueError(f"unknown config table {table}")
        row = self.one(f"SELECT config FROM {table} WHERE guild_id=?", (guild_id,))
        data = {}
        if row:
            try:
                data = json.loads(row.get("config") or "{}")
            except Exception:
                data = {}
        merged = dict(defaults or {})
        merged.update(data if isinstance(data, dict) else {})
        return merged

    def set_config(self, table: str, guild_id: int, config: dict) -> dict:
        if table not in self.CONFIG_TABLES:
            raise ValueError(f"unknown config table {table}")
        self.execute(
            f"INSERT INTO {table}(guild_id,config) VALUES(?,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET config=excluded.config",
            (guild_id, json.dumps(config)),
        )
        return config

    def update_config(self, table: str, guild_id: int, defaults: dict | None = None,
                      **fields: Any) -> dict:
        config = self.get_config(table, guild_id, defaults)
        config.update(fields)
        return self.set_config(table, guild_id, config)

