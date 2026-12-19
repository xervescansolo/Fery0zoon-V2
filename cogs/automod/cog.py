"""Automod category: per-server automatic rule enforcement.

Anti-spam, anti-link, anti-invite, caps, bad words, mention spam,
emoji spam and repeated messages, with channel/role exemptions and a
configurable punishment (delete / warn / timeout).
"""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands

from core import pro, utils
from core.factory import hybrid_group

DEFAULTS = {
    "enabled": False,
    "antispam": True, "spam_limit": 5, "spam_window": 5,
    "antilink": False, "antiinvite": True, "anticaps": False,
    "caps_percent": 70, "antibadwords": False, "badwords": [],
    "antimention": True, "mention_limit": 5,
    "antiemoji": False, "emoji_limit": 10,
    "antirepeat": False,
    "punishment": "delete",  # delete | warn | timeout
    "timeout_seconds": 300,
    "exempt_channels": [], "exempt_roles": [], "allowed_domains": [],
    "log_channel": 0,
}

URL_RE = re.compile(r"(https?://|www\.)[^\s]+", re.I)
INVITE_RE = re.compile(r"(discord\.gg/|discord\.com/invite/|discordapp\.com/invite/)[\w-]+", re.I)
EMOJI_RE = re.compile(r"<a?:\w+:\d+>|[\U0001F300-\U0001FAFF☀-➿]")


def check_message(config: dict, content: str, mention_count: int = 0) -> str | None:
    """Pure rule check (unit-testable). Returns the broken rule or None."""
    text = content or ""
    if config.get("antiinvite") and INVITE_RE.search(text):
        return "invite link"
    if config.get("antilink"):
        for match in URL_RE.finditer(text):
            url = match.group(0).lower()
            if not any(d.lower() in url for d in config.get("allowed_domains", [])):
                return "link"
    if config.get("antibadwords"):
        lowered = text.lower()
        for word in config.get("badwords", []):
            if word and re.search(rf"\b{re.escape(word.lower())}\b", lowered):
                return "bad word"
    if config.get("anticaps") and len(text) >= 10:
        letters = [c for c in text if c.isalpha()]
        if letters:
            caps = sum(1 for c in letters if c.isupper()) / len(letters) * 100
            if caps >= float(config.get("caps_percent", 70)):
                return "caps"
    if config.get("antimention") and mention_count > int(config.get("mention_limit", 5)):
        return "mention spam"
    if config.get("antiemoji") and len(EMOJI_RE.findall(text)) > int(config.get("emoji_limit", 10)):
        return "emoji spam"
    return None


class AutomodCog(commands.Cog):
    category = "Automod"

    def __init__(self, bot):
        self.bot = bot
        self._history: dict[tuple[int, int], deque] = defaultdict(deque)
        self._last_content: dict[tuple[int, int], str] = {}

    def config(self, guild_id: int) -> dict:
        return self.bot.db.get_config("automod_config", guild_id, DEFAULTS)

    def save(self, guild_id: int, config: dict) -> dict:
        return self.bot.db.set_config("automod_config", guild_id, config)

    # ------------------------------------------------------------ listener
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        member = message.author
        if not isinstance(member, discord.Member):
            return
        if member.guild_permissions.manage_messages or member.id == message.guild.owner_id:
            return
        config = self.config(message.guild.id)
        if not config.get("enabled"):
            return
        if message.channel.id in config.get("exempt_channels", []):
            return
        if any(r.id in config.get("exempt_roles", []) for r in member.roles):
            return

        rule = check_message(config, message.content, len(message.mentions))
        now = time.time()
        key = (message.guild.id, member.id)
        if rule is None and config.get("antispam"):
            history = self._history[key]
            history.append(now)
            window = float(config.get("spam_window", 5))
            while history and now - history[0] > window:
                history.popleft()
            if len(history) > int(config.get("spam_limit", 5)):
                rule = "spam"
                history.clear()
        if rule is None and config.get("antirepeat"):
            if message.content and self._last_content.get(key) == message.content:
                rule = "repeated message"
            self._last_content[key] = message.content
        if rule is None:
            return
        await self._punish(message, config, rule)

    async def _punish(self, message: discord.Message, config: dict, rule: str):
        member = message.author
        try:
            await message.delete()
        except Exception:
            pass
        punishment = config.get("punishment", "delete")
        extra = ""
        if punishment == "warn":
            self.bot.db.execute(
                "INSERT INTO warnings(guild_id,user_id,moderator_id,reason,at) "
                "VALUES(?,?,?,?,?)",
                (message.guild.id, member.id, self.bot.user.id,
                 f"Automod: {rule}", time.time()))
            extra = " You received a warning."
        elif punishment == "timeout":
            try:
                import datetime
                await member.timeout(
                    discord.utils.utcnow() + datetime.timedelta(
                        seconds=int(config.get("timeout_seconds", 300))),
                    reason=f"Automod: {rule}")
                extra = (f" You are timed out for "
                         f"{utils.human_duration(int(config.get('timeout_seconds', 300)))}.")
            except Exception:
                pass
        try:
            await message.channel.send(
                f"🤖 {member.mention}, your message was removed (**{rule}**).{extra}",
                delete_after=8)
        except Exception:
            pass
        log_id = int(config.get("log_channel") or 0)
        if log_id:
            channel = message.guild.get_channel(log_id)
            if channel is not None:
                try:
                    await channel.send(view=utils.embed_to_layout([utils.make_embed(
                        self.bot, member.id, "🤖 Automod action",
                        f"{member.mention} in {message.channel.mention}\n"
                        f"**Rule:** {rule} • **Punishment:** {punishment}\n"
                        f"**Message:** {utils.truncate(message.content or '(no text)', 300)}",
                        color=discord.Color.orange())]))
                except Exception:
                    pass

    # ------------------------------------------------------------ commands
    @hybrid_group(name="automod", description="Automod configuration")
    async def automod_group(self, ctx):
        from core.help_ui import send_category
        await send_category(ctx, "Automod")

    async def _admin(self, ctx) -> bool:
        return await pro.require_perm(ctx, "manage_guild")

    def _status_lines(self, ctx, config: dict) -> list[tuple[str, str]]:
        return [
            ("Enabled", pro.on_off(bool(config["enabled"]))),
            ("Anti-spam", f"{pro.on_off(config['antispam'])} "
                          f"({config['spam_limit']} msgs / {config['spam_window']}s)"),
            ("Anti-link", pro.on_off(config["antilink"])),
            ("Anti-invite", pro.on_off(config["antiinvite"])),
            ("Anti-caps", f"{pro.on_off(config['anticaps'])} ({config['caps_percent']}%)"),
            ("Bad words", f"{pro.on_off(config['antibadwords'])} "
                          f"({len(config['badwords'])} words)"),
            ("Mention spam", f"{pro.on_off(config['antimention'])} "
                             f"(max {config['mention_limit']})"),
            ("Emoji spam", f"{pro.on_off(config['antiemoji'])} "
                           f"(max {config['emoji_limit']})"),
            ("Anti-repeat", pro.on_off(config["antirepeat"])),
            ("Punishment", f"`{config['punishment']}`"),
            ("Log channel", pro.channel_ref(ctx.guild, config.get("log_channel"))),
            ("Exempt channels", str(len(config["exempt_channels"]))),
            ("Exempt roles", str(len(config["exempt_roles"]))),
        ]

    @automod_group.command(name="config", description="Show automod configuration")
    async def automod_config(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🤖 Automod config",
            pro.config_lines(self._status_lines(ctx, config))))

    @automod_group.command(name="enable", description="Enable automod in this server")
    async def automod_enable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["enabled"] = True
        for rule in ("antispam", "antilink", "antiinvite", "anticaps",
                     "antibadwords", "antimention", "antiemoji", "antirepeat"):
            config[rule] = True
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Automod on",
                       "Automod is now **enabled** with all rules on: "
                       "anti-spam, anti-link, anti-invite, anti-caps, "
                       "anti-bad-words, anti-mention, anti-emoji, anti-repeat.\n"
                       "Turn any single rule off with its own command, "
                       "e.g. `/automod antilink state:False`.")

    @automod_group.command(name="disable", description="Disable automod in this server")
    async def automod_disable(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["enabled"] = False
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Automod off", "Automod is now **disabled**.")

    async def _toggle(self, ctx, key: str, label: str, state: bool):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config[key] = state
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Automod", f"**{label}** is now {pro.on_off(state)}.")

    @automod_group.command(name="antispam", description="Toggle anti-spam (on/off)")
    async def automod_antispam(self, ctx, state: bool):
        await self._toggle(ctx, "antispam", "Anti-spam", state)

    @automod_group.command(name="antilink", description="Toggle anti-link (on/off)")
    async def automod_antilink(self, ctx, state: bool):
        await self._toggle(ctx, "antilink", "Anti-link", state)

    @automod_group.command(name="antiinvite", description="Toggle anti-invite links (on/off)")
    async def automod_antiinvite(self, ctx, state: bool):
        await self._toggle(ctx, "antiinvite", "Anti-invite", state)

    @automod_group.command(name="anticaps", description="Toggle anti-caps (on/off)")
    async def automod_anticaps(self, ctx, state: bool):
        await self._toggle(ctx, "anticaps", "Anti-caps", state)

    @automod_group.command(name="antibadwords", description="Toggle bad-word filter (on/off)")
    async def automod_antibadwords(self, ctx, state: bool):
        await self._toggle(ctx, "antibadwords", "Bad-word filter", state)

    @automod_group.command(name="antimention", description="Toggle mention-spam filter (on/off)")
    async def automod_antimention(self, ctx, state: bool):
        await self._toggle(ctx, "antimention", "Mention-spam filter", state)

    @automod_group.command(name="antiemoji", description="Toggle emoji-spam filter (on/off)")
    async def automod_antiemoji(self, ctx, state: bool):
        await self._toggle(ctx, "antiemoji", "Emoji-spam filter", state)

    @automod_group.command(name="antirepeat", description="Toggle repeated-message filter (on/off)")
    async def automod_antirepeat(self, ctx, state: bool):
        await self._toggle(ctx, "antirepeat", "Anti-repeat", state)

    @automod_group.command(name="spamlimit", description="Set anti-spam limit (messages per window)")
    async def automod_spamlimit(self, ctx, limit: int, window: int = 5):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["spam_limit"] = max(2, min(limit, 30))
        config["spam_window"] = max(1, min(window, 60))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Anti-spam",
                       f"Limit: **{config['spam_limit']}** messages per "
                       f"**{config['spam_window']}s**.")

    @automod_group.command(name="mentionlimit", description="Set max mentions per message")
    async def automod_mentionlimit(self, ctx, limit: int):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["mention_limit"] = max(1, min(limit, 50))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Mention limit", f"Max **{config['mention_limit']}** mentions.")

    @automod_group.command(name="capspercent", description="Set caps percentage that triggers anti-caps")
    async def automod_capspercent(self, ctx, percent: int):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["caps_percent"] = max(10, min(percent, 100))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Anti-caps", f"Triggers at **{config['caps_percent']}%** caps.")

    @automod_group.command(name="punishment", description="Set punishment: delete, warn or timeout")
    async def automod_punishment(self, ctx, punishment: str, timeout: str = "5m"):
        if not await self._admin(ctx):
            return
        punishment = punishment.lower()
        if punishment not in ("delete", "warn", "timeout"):
            return await utils.error(ctx, "Pick `delete`, `warn` or `timeout`.")
        config = self.config(ctx.guild.id)
        config["punishment"] = punishment
        seconds = utils.parse_duration(timeout)
        if seconds:
            config["timeout_seconds"] = max(10, min(seconds, 28 * 86400))
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Punishment",
                       f"Punishment set to **{punishment}**"
                       + (f" ({utils.human_duration(config['timeout_seconds'])})"
                          if punishment == "timeout" else "") + ".")

    @automod_group.command(name="badwordadd", description="Add a word to the bad-word filter")
    async def automod_badwordadd(self, ctx, *, word: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        word = word.strip().lower()[:50]
        if word and word not in config["badwords"]:
            config["badwords"].append(word)
            config["antibadwords"] = True
            self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Bad words",
                       f"Filter now has **{len(config['badwords'])}** word(s).")

    @automod_group.command(name="badwordremove", description="Remove a word from the filter")
    async def automod_badwordremove(self, ctx, *, word: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        word = word.strip().lower()
        if word in config["badwords"]:
            config["badwords"].remove(word)
            self.save(ctx.guild.id, config)
            await utils.ok(ctx, "🤖 Bad words", f"Removed. **{len(config['badwords'])}** left.")
        else:
            await utils.error(ctx, "That word is not in the filter.")

    @automod_group.command(name="badwords", description="List filtered bad words")
    async def automod_badwords(self, ctx):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        lines = [f"• ||{w}||" for w in config["badwords"]]
        await pro.send_list(ctx, "🤖 Bad words", lines,
                            "No bad words yet. Add with `/automod badwordadd`.")

    @automod_group.command(name="exemptchannel", description="Toggle a channel's automod exemption")
    async def automod_exemptchannel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        if channel.id in config["exempt_channels"]:
            config["exempt_channels"].remove(channel.id)
            state = "no longer exempt"
        else:
            config["exempt_channels"].append(channel.id)
            state = "now exempt"
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Exemptions", f"{channel.mention} is {state}.")

    @automod_group.command(name="exemptrole", description="Toggle a role's automod exemption")
    async def automod_exemptrole(self, ctx, role: discord.Role):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        if role.id in config["exempt_roles"]:
            config["exempt_roles"].remove(role.id)
            state = "no longer exempt"
        else:
            config["exempt_roles"].append(role.id)
            state = "now exempt"
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Exemptions", f"{role.mention} is {state}.")

    @automod_group.command(name="allowdomain", description="Allow a domain through anti-link")
    async def automod_allowdomain(self, ctx, domain: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        domain = domain.strip().lower().replace("https://", "").replace("http://", "")[:100]
        if domain and domain not in config["allowed_domains"]:
            config["allowed_domains"].append(domain)
            self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Allowed domains",
                       f"`{domain}` allowed. Total **{len(config['allowed_domains'])}**.")

    @automod_group.command(name="logchannel", description="Set the automod log channel")
    async def automod_logchannel(self, ctx, channel: discord.TextChannel):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        config["log_channel"] = channel.id
        self.save(ctx.guild.id, config)
        await utils.ok(ctx, "🤖 Automod log", f"Logging to {channel.mention}.")

    @automod_group.command(name="test", description="Test a message against automod rules")
    async def automod_test(self, ctx, *, text: str):
        if not await self._admin(ctx):
            return
        config = self.config(ctx.guild.id)
        rule = check_message(config, text, text.count("<@"))
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "🤖 Automod test",
            f"**Text:** {utils.truncate(text, 300)}\n"
            f"**Result:** {'❌ Blocked — ' + rule if rule else '✅ Allowed'}"))

    @automod_group.command(name="reset", description="Reset automod config to defaults")
    async def automod_reset(self, ctx):
        if not await self._admin(ctx):
            return
        self.save(ctx.guild.id, dict(DEFAULTS))
        await utils.ok(ctx, "🤖 Automod reset", "Configuration reset to defaults (disabled).")


async def setup(bot):
    await bot.add_cog(AutomodCog(bot))
