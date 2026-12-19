# Fery0zoon™ V2

A complete Discord app by **nyxora_xd** — slash + prefix (`&` by default),
User Install + Guild Install, Components V2 container style, and
**1000+ commands** across 100 top-level slash commands.

## Highlights

- **Leveling** — XP from messages and voice, rank cards, leaderboards,
  level role rewards, multipliers, announce channel
- **Music** — Lavalink player: play, queue, loop, shuffle, filters,
  autoplay, 24/7 mode (default Lavalink node included, see below)
- **ModMail** — users DM the bot, staff reply from private threads
- **Applications** — apply panel with form, questions, accept/deny review
- **Suggestions** — vote buttons, discussion threads, approve/deny
- **Temp voice** — join-to-create channels with owner controls
  (lock, limit, rename, kick, ban, claim, transfer)
- **Invite tracking** — who invited whom, leaderboards, fake/left counts
- **Owner panel** — stats, premium grants, blacklist, announce broadcast
- Plus everything from V1: moderation, automod, antinuke, tickets,
  economy, giveaways, welcome cards, AI, media tools, crypto, seller
  tools, and 360+ calculator/unit/text/dev/random/info/color tools
- **1000 custom emojis** — 600 static + 400 animated, neon badge style,
  uploaded automatically on startup (missing ones only)

## Setup

1. Use Python 3.11 (3.12 also works).
2. `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and fill `DISCORD_TOKEN`, `CLIENT_ID`,
   `OWNER_IDS` (your Discord user ID). Default prefix is `&`.
4. In the Discord Developer Portal → Installation, enable
   **User Install + Guild Install**. On the Bot page enable
   **Message Content Intent + Server Members Intent**.
5. Run `python main.py`. Missing application emojis upload on startup;
   already-uploaded ones are skipped, so restarts are fast and safe.
6. Updating? Keep your `.env`, `emojis.json`, root `emoji.py` and
   `data/` — replace code files only.

The bot streams as **Fery0zoon V2 | /help** (set `STREAM_URL` in `.env`
to change the stream link).

## Music setup (Lavalink)

Music works out of the box: `.env.example` (and the code default, if
your `.env` has no `LAVALINK_HOST` line at all) points at a shared
public Lavalink v4 node over HTTPS (port 443, `LAVALINK_SECURE=1`).
Just start the bot and try `/music play`.

Want your own node instead? Set all four lines in `.env` and they
win over the default:

```
LAVALINK_HOST=your-node-host
LAVALINK_PORT=2333
LAVALINK_PASSWORD=your-node-password
LAVALINK_SECURE=0
```

Use `LAVALINK_SECURE=1` only when the node is behind HTTPS/WSS
(usually port 443); plain nodes use `0`.

## Safety

- Wallets are watch-only: never enter a private key or seed phrase.
- Broadcasts go to the configured announce channel only — no mass DMs.
- Emoji upload and the owner panel are owner-only (`OWNER_IDS`).

## License

MIT — Copyright (c) 2026 Nyxora (nyxora_xd). See `LICENSE` and
`NOTICE.md`. Footer everywhere: **Fery0zoon™ - nyxora_xd**.
