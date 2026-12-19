"""Seller tools for Fery0zoon™: tx lookup, UPI QR, vouches and exchange math.

Watch-only / public data only. This cog never accepts private keys or seed
phrases, never sends crypto, and never invents balances, prices or rates:
exchange math uses the seller's own saved rates, FX uses core.prices.
"""
from __future__ import annotations

import datetime
import re
from urllib.parse import quote, urlencode

import discord
from discord.ext import commands

from core import prices, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

PK_WARNING = (
    "⚠️ That looks like a **private key or seed phrase**. Never share it with "
    "anyone — not even this bot. It was **not** stored or used. If you pasted "
    "it anywhere else, move your funds to a new wallet immediately."
)

DEFAULT_VOUCH = "✅ **+rep** {buyer} bought **{product}** for **{amount}** on {date}. Thanks for dealing with {seller}!"
DEFAULT_EXCH = "🔁 **Exchange done!** {buyer} exchanged **{amount} {from_currency}** → **{received} {to_currency}** on {date}. Thanks for dealing with {seller}!"
DEFAULT_CVOUCH = "✅ **+rep** {buyer} bought **{product}** for **{amount}** on {date}."

PLACEHOLDERS = "{product} {buyer} {amount} {date} {seller} {from_currency} {to_currency} {received} {rate}"


def render(template: str, **values: object) -> str:
    """Replace known {placeholders} only; unknown ones are left as-is."""
    out = template or ""
    values.setdefault("date", datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"))
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    return out[:4000]


def slot_value(slots: dict, slot: int, *prefixes: str) -> str:
    """Read a saved slot tolerantly (keys like '1', 'upi1', 'upi_1'; str or dict)."""
    keys = [str(slot)] + [f"{p}{slot}" for p in prefixes] + [f"{p}_{slot}" for p in prefixes]
    if slot == 1:
        keys += list(prefixes)
    for key in keys:
        raw = slots.get(key)
        if isinstance(raw, dict):
            raw = raw.get("upi") or raw.get("id") or raw.get("address") or raw.get("value") or ""
        if raw and str(raw).strip():
            return str(raw).strip()
    return ""


def upi_uri(upi_id: str, amount: float = 0.0, note: str = "", name: str = "") -> str:
    params = {"pa": upi_id, "cu": "INR"}
    if name:
        params["pn"] = name[:50]
    if amount and amount > 0:
        params["am"] = f"{amount:.2f}"
    if note:
        params["tn"] = note[:80]
    return "upi://pay?" + urlencode(params)


class UpiQrView(discord.ui.View):
    """Buttons under /seller upi: one QR button per saved slot."""

    def __init__(self, cog: "Seller", slots: dict[int, str]):
        super().__init__(timeout=180)
        for slot, upi_id in sorted(slots.items()):
            button = discord.ui.Button(
                label=f"QR · Slot {slot}", style=discord.ButtonStyle.primary,
                custom_id=f"fery_upi_qr_{slot}",
            )
            button.callback = self._make_callback(cog, slot, upi_id)
            self.add_item(button)

    @staticmethod
    def _make_callback(cog: "Seller", slot: int, upi_id: str):
        async def callback(interaction: discord.Interaction):
            embed = utils.make_embed(
                cog.bot, interaction.user.id, f"📱 UPI QR — Slot {slot}",
                f"Scan with any UPI app to pay:\n`{upi_id}`\n\n"
                "Always verify the payee name in your UPI app before paying.",
            )
            embed.set_image(url="attachment://upi-qr.png")
            qr = utils.qr_file(upi_uri(upi_id), "upi-qr.png")
            await interaction.response.send_message(
                view=utils.embed_to_layout([embed], files=[qr]), file=qr,
                ephemeral=True,
            )
        return callback


class Seller(commands.Cog):
    category = "Seller"

    def __init__(self, bot):
        self.bot = bot

    # ---------- helpers ----------
    def _user(self, ctx) -> dict:
        return self.bot.db.user(ctx.author.id)

    async def _group_help(self, ctx, title: str, lines: list[str]):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, title, "\n".join(lines)))

    # ================= /seller =================
    @hybrid_group(name="seller", description="Seller tools: crypto tx lookup and UPI QR codes")
    async def seller(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🏷️ Seller", [
                "`/seller cryptotx` — look up a BTC / ETH / LTC / TON transaction",
                "`/seller upi` — show your saved UPI slots with QR buttons",
                "`/seller upiqr` — QR code for a saved UPI slot or a UPI id",
            ])

    @seller.command(name="cryptotx", description="Look up a BTC/ETH/LTC/TON transaction by its public txid/hash")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def seller_cryptotx(self, ctx, txid: str):
        txid = (txid or "").strip()
        await utils.defer(ctx)
        # A txid is public data (a 64-hex BTC/LTC/TON hash is not a key here).
        chains: list[tuple[str, str]] = []  # (blockchair chain, label)
        if re.fullmatch(r"0x[0-9a-fA-F]{64}", txid):
            chains = [("ethereum", "Ethereum (EVM)")]
        elif re.fullmatch(r"[0-9a-fA-F]{64}", txid):
            chains = [("bitcoin", "Bitcoin"), ("litecoin", "Litecoin"), ("ton", "TON")]
        elif re.fullmatch(r"[A-Za-z0-9+/=_-]{43,44}", txid):
            chains = [("ton", "TON")]
        else:
            await utils.error(ctx, "That doesn't look like a BTC, ETH, LTC or TON transaction hash. "
                                   "Paste the full public txid (64 hex characters, `0x…` for Ethereum).")
            return

        found = None
        for chain, label in chains:
            try:
                data = await fetch_json(
                    f"https://api.blockchair.com/{chain}/dashboards/transaction/{quote(txid, safe='')}",
                    cache_ttl=120, timeout=15,
                )
            except HttpError:
                continue
            entry = ((data or {}).get("data") or {}).get(txid) or {}
            tx = entry.get("transaction") or {}
            if tx:
                found = (chain, label, tx, entry)
                break

        links = {
            "ethereum": f"[Etherscan](https://etherscan.io/tx/{txid}) • "
                        f"[BscScan](https://bscscan.com/tx/{txid}) • "
                        f"[PolygonScan](https://polygonscan.com/tx/{txid})",
            "bitcoin": f"[mempool.space](https://mempool.space/tx/{txid}) • "
                       f"[Blockchair](https://blockchair.com/bitcoin/transaction/{txid})",
            "litecoin": f"[litecoinspace](https://litecoinspace.org/tx/{txid}) • "
                        f"[Blockchair](https://blockchair.com/litecoin/transaction/{txid})",
            "ton": f"[TON Viewer](https://tonviewer.com/transaction/{txid}) • "
                   f"[Blockchair](https://blockchair.com/ton/transaction/{txid})",
        }
        if not found:
            tried = ", ".join(label for _, label in chains)
            embed = utils.make_embed(
                self.bot, ctx.author.id, "🔎 Transaction lookup",
                f"Couldn't fetch live details for this hash from the public explorer "
                f"(tried: {tried}). It may be unconfirmed, on another network, or the "
                f"explorer is rate-limiting. Check it directly:\n\n"
                + "\n".join(f"**{label}:** {links[chain]}" for chain, label in chains)
                + f"\n\n`{txid}`",
            )
            await utils.reply(ctx, embed=embed)
            return

        chain, label, tx, entry = found
        embed = utils.make_embed(self.bot, ctx.author.id, f"🔎 {label} transaction", f"`{txid}`")
        block = tx.get("block_id")
        embed.add_field(name="Status", value="✅ Confirmed" if block and int(block) > 0 else "⏳ Pending / unconfirmed", inline=True)
        if block:
            embed.add_field(name="Block", value=f"{int(block):,}", inline=True)
        if tx.get("time"):
            embed.add_field(name="Time (UTC)", value=str(tx["time"]), inline=True)
        # Amounts: satoshi-style chains use input_total/output_total; EVM uses value (wei).
        if chain == "ethereum":
            if tx.get("value") not in (None, ""):
                try:
                    embed.add_field(name="Value", value=f"{int(tx['value']) / 1e18:.8f} ETH", inline=True)
                except (TypeError, ValueError):
                    pass
            if tx.get("sender"):
                embed.add_field(name="From", value=f"`{tx['sender']}`", inline=False)
            if tx.get("recipient"):
                embed.add_field(name="To", value=f"`{tx['recipient']}`", inline=False)
            if tx.get("fee") not in (None, ""):
                try:
                    embed.add_field(name="Fee", value=f"{int(tx['fee']) / 1e18:.8f} ETH", inline=True)
                except (TypeError, ValueError):
                    pass
        else:
            unit = {"bitcoin": "BTC", "litecoin": "LTC", "ton": "TON"}.get(chain, "")
            divisor = 1e9 if chain == "ton" else 1e8
            for key, name in (("input_total", "Input total"), ("output_total", "Output total"), ("fee", "Fee")):
                if tx.get(key) not in (None, ""):
                    try:
                        embed.add_field(name=name, value=f"{int(tx[key]) / divisor:.8f} {unit}", inline=True)
                    except (TypeError, ValueError):
                        pass
            outputs = entry.get("outputs") or []
            recipients = [str(o.get("recipient")) for o in outputs if o.get("recipient")][:5]
            if recipients:
                embed.add_field(name="Recipient(s)", value="\n".join(f"`{r}`" for r in recipients), inline=False)
        embed.add_field(name="Explorer", value=links.get(chain, ""), inline=False)
        await utils.reply(ctx, embed=embed)

    @seller.command(name="upi", description="Show your saved UPI slots (1-5) with buttons to get each QR code")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def seller_upi(self, ctx):
        slots_raw = self.bot.db.user_json(ctx.author.id, "upi_slots")
        slots = {n: slot_value(slots_raw, n, "upi") for n in range(1, 6)}
        saved = {n: v for n, v in slots.items() if v}
        if not saved:
            await utils.error(ctx, "No UPI ids saved yet. Save one in your seller config "
                                   "(slots 1–5), or use `/seller upiqr` with a UPI id directly.")
            return
        lines = [f"**Slot {n}:** `{saved.get(n) or '— empty —'}`" for n in range(1, 6)]
        embed = utils.make_embed(
            self.bot, ctx.author.id, "📱 Your UPI slots",
            "\n".join(lines) + "\n\nTap a button below to get that slot's payment QR.")
        await utils.reply(ctx, embed=embed, view=UpiQrView(self, saved))

    @seller.command(name="upiqr", description="UPI payment QR for a saved slot or a UPI id, with optional amount/note")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def seller_upiqr(self, ctx, slot: int = 1, upi_id: str = "",
                           amount: float = 0.0, note: str = "", name: str = ""):
        upi_id = (upi_id or "").strip()
        if utils.looks_like_private_key(upi_id):
            await utils.error(ctx, PK_WARNING)
            return
        if not upi_id:
            if not 1 <= slot <= 5:
                await utils.error(ctx, "Slot must be between 1 and 5.")
                return
            upi_id = slot_value(self.bot.db.user_json(ctx.author.id, "upi_slots"), slot, "upi")
            if not upi_id:
                await utils.error(ctx, f"UPI slot {slot} is empty. Save a UPI id in your seller "
                                       "config, or pass `upi_id` directly.")
                return
        if not utils.valid_upi(upi_id):
            await utils.error(ctx, "That doesn't look like a valid UPI id (example: `name@okhdfcbank`).")
            return
        if amount < 0:
            await utils.error(ctx, "Amount can't be negative.")
            return
        uri = upi_uri(upi_id, amount, note, name)
        desc = f"Scan with any UPI app to pay:\n`{upi_id}`"
        if amount > 0:
            desc += f"\n**Amount:** ₹{utils.fmt_num(amount)}"
        if note:
            desc += f"\n**Note:** {note[:80]}"
        desc += "\n\nAlways verify the payee name in your UPI app before paying."
        embed = utils.make_embed(self.bot, ctx.author.id, "📱 UPI payment QR", desc)
        embed.set_image(url="attachment://upi-qr.png")
        await utils.reply(ctx, embed=embed, file=utils.qr_file(uri, "upi-qr.png"))

    # ================= /cvouch =================
    @hybrid_group(name="cvouch", description="Custom vouches per product, with your own format template")
    async def cvouch(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🧾 Custom vouches", [
                "`/cvouch create` — add a product (optional format template)",
                "`/cvouch format` — set/show a product's format template",
                "`/cvouch list` — list your products",
                "`/cvouch remove` — delete a product",
                "`/cvouch send` — post a vouch for a product",
                f"Placeholders: `{PLACEHOLDERS}`",
            ])

    def _product(self, user_id: int, name: str) -> dict | None:
        return self.bot.db.one(
            "SELECT * FROM cvouch_products WHERE user_id=? AND name=? COLLATE NOCASE",
            (user_id, name.strip()))

    @cvouch.command(name="create", description="Create a cvouch product, optionally with a format template")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def cvouch_create(self, ctx, product: str, *, format: str = ""):
        product = product.strip()[:80]
        if not product:
            await utils.error(ctx, "Give the product a name.")
            return
        if self._product(ctx.author.id, product):
            await utils.error(ctx, f"Product **{product}** already exists. Use `/cvouch format` to change its template.")
            return
        self.bot.db.execute(
            "INSERT INTO cvouch_products(user_id, name, format) VALUES(?,?,?)",
            (ctx.author.id, product, (format or "").strip()[:1000]))
        await utils.ok(ctx, "🧾 Product created",
                       f"**{product}** added." + (f"\nFormat: {format.strip()[:300]}" if format.strip()
                       else f"\nSet a template with `/cvouch format`. Placeholders: `{PLACEHOLDERS}`"))

    @cvouch.command(name="format", description="Set or show a product's vouch format template")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def cvouch_format(self, ctx, product: str, *, format: str = ""):
        row = self._product(ctx.author.id, product)
        if not row:
            await utils.error(ctx, f"No product named **{product.strip()[:80]}**. Create it with `/cvouch create` first.")
            return
        if format.strip():
            self.bot.db.execute(
                "UPDATE cvouch_products SET format=? WHERE id=?",
                (format.strip()[:1000], row["id"]))
            await utils.ok(ctx, "🧾 Format saved", f"**{row['name']}**\n{format.strip()[:500]}")
        else:
            current = (row.get("format") or "").strip() or \
                (self._user(ctx).get("cvouch_format") or "").strip() or DEFAULT_CVOUCH
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, f"🧾 Format — {row['name']}",
                f"{current}\n\nPlaceholders: `{PLACEHOLDERS}`"))

    @cvouch.command(name="list", description="List your cvouch products")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def cvouch_list(self, ctx):
        rows = self.bot.db.query(
            "SELECT name, format FROM cvouch_products WHERE user_id=? ORDER BY name COLLATE NOCASE",
            (ctx.author.id,))
        if not rows:
            await utils.error(ctx, "No cvouch products yet. Add one with `/cvouch create`.")
            return
        lines = [f"• **{r['name']}**" + ("" if (r.get("format") or "").strip() else " *(default format)*")
                 for r in rows[:50]]
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"🧾 Your products ({len(rows)})", "\n".join(lines)))

    @cvouch.command(name="remove", description="Remove a cvouch product")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def cvouch_remove(self, ctx, product: str):
        row = self._product(ctx.author.id, product)
        if not row:
            await utils.error(ctx, f"No product named **{product.strip()[:80]}**.")
            return
        self.bot.db.execute("DELETE FROM cvouch_products WHERE id=?", (row["id"],))
        await utils.ok(ctx, "🧾 Product removed", f"**{row['name']}** deleted.")

    @cvouch.command(name="send", description="Post a vouch embed for a product (buyer + amount)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def cvouch_send(self, ctx, product: str, buyer: str, amount: str = ""):
        row = self._product(ctx.author.id, product)
        if not row:
            await utils.error(ctx, f"No product named **{product.strip()[:80]}**. Create it with `/cvouch create` first.")
            return
        template = (row.get("format") or "").strip() or \
            (self._user(ctx).get("cvouch_format") or "").strip() or DEFAULT_CVOUCH
        text = render(template, product=row["name"], buyer=buyer.strip()[:80],
                      amount=(amount or "—").strip()[:40], seller=ctx.author.mention)
        embed = utils.make_embed(self.bot, ctx.author.id, "✅ Vouch", text)
        embed.set_thumbnail(url=ctx.author.display_avatar.url)
        await utils.reply(ctx, embed=embed)

    # ================= /vouch and /exch =================
    async def _set_or_show(self, ctx, column: str, title: str, text: str, default: str = ""):
        if text.strip():
            self.bot.db.set_user(ctx.author.id, **{column: text.strip()[:1000]})
            await utils.ok(ctx, title + " saved", text.strip()[:500])
        else:
            current = (self._user(ctx).get(column) or "").strip() or default or "*(not set yet)*"
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, title,
                f"{current}\n\nPlaceholders: `{PLACEHOLDERS}`"))

    @hybrid_group(name="vouch", description="Your personal vouch format/message and posting vouches")
    async def vouch(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "✅ Vouch", [
                "`/vouch format` — set/show your vouch template",
                "`/vouch msg` — set/show an extra message shown with vouches",
                "`/vouch send` — post a vouch (buyer, product, amount)",
                f"Placeholders: `{PLACEHOLDERS}`",
            ])

    @vouch.command(name="format", description="Set or show your vouch format template")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def vouch_format(self, ctx, *, format: str = ""):
        await self._set_or_show(ctx, "vouch_format", "✅ Vouch format", format, DEFAULT_VOUCH)

    @vouch.command(name="msg", description="Set or show the extra message shown with your vouches")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def vouch_msg(self, ctx, *, message: str = ""):
        await self._set_or_show(ctx, "vouch_msg", "✅ Vouch message", message)

    @vouch.command(name="send", description="Post a vouch embed (buyer, product, amount)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def vouch_send(self, ctx, buyer: str, product: str, amount: str = ""):
        u = self._user(ctx)
        values = dict(buyer=buyer.strip()[:80], product=product.strip()[:80],
                      amount=(amount or "—").strip()[:40], seller=ctx.author.mention)
        template = (u.get("vouch_format") or "").strip() or DEFAULT_VOUCH
        embed = utils.make_embed(self.bot, ctx.author.id, "✅ Vouch", render(template, **values))
        msg = (u.get("vouch_msg") or "").strip()
        if msg:
            embed.add_field(name="Message", value=render(msg, **values)[:1024], inline=False)
        embed.set_thumbnail(url=ctx.author.display_avatar.url)
        await utils.reply(ctx, embed=embed)

    @hybrid_group(name="exch", description="Your exchange vouch format/message and posting exchange vouches")
    async def exch(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🔁 Exchange vouch", [
                "`/exch format` — set/show your exchange vouch template",
                "`/exch msg` — set/show an extra message shown with exchange vouches",
                "`/exch send` — post an exchange vouch",
                f"Placeholders: `{PLACEHOLDERS}`",
            ])

    @exch.command(name="format", description="Set or show your exchange vouch format template")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exch_format(self, ctx, *, format: str = ""):
        await self._set_or_show(ctx, "exch_format", "🔁 Exchange format", format, DEFAULT_EXCH)

    @exch.command(name="msg", description="Set or show the extra message shown with exchange vouches")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exch_msg(self, ctx, *, message: str = ""):
        await self._set_or_show(ctx, "exch_msg", "🔁 Exchange message", message)

    def _exch_embed(self, ctx, buyer: str, amount: str, from_currency: str,
                    to_currency: str, received: str, rate: str = "") -> discord.Embed:
        u = self._user(ctx)
        values = dict(buyer=buyer.strip()[:80] or "—", product="Exchange",
                      amount=amount, from_currency=from_currency, to_currency=to_currency,
                      received=received, rate=rate, seller=ctx.author.mention)
        template = (u.get("exch_format") or "").strip() or DEFAULT_EXCH
        embed = utils.make_embed(self.bot, ctx.author.id, "🔁 Exchange vouch",
                                 render(template, **values))
        msg = (u.get("exch_msg") or "").strip()
        if msg:
            embed.add_field(name="Message", value=render(msg, **values)[:1024], inline=False)
        embed.set_thumbnail(url=ctx.author.display_avatar.url)
        return embed

    @exch.command(name="send", description="Post an exchange vouch embed")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exch_send(self, ctx, buyer: str, amount: float,
                        from_currency: str = "USD", to_currency: str = "INR",
                        received: float = 0.0):
        received_text = utils.fmt_num(received) if received > 0 else "—"
        await utils.reply(ctx, embed=self._exch_embed(
            ctx, buyer, utils.fmt_num(amount), from_currency.strip().upper()[:10],
            to_currency.strip().upper()[:10], received_text))

    # ================= /exchange =================
    @hybrid_group(name="exchange", description="Crypto/USD/INR/EUR exchange calculators and exchange vouches")
    async def exchange(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "💱 Exchange", [
                "`/exchange c2i` — crypto USD → INR at your saved c2i rate",
                "`/exchange i2c` — INR → crypto USD at your saved i2c rate",
                "`/exchange e2u` / `u2e` — EUR ⇄ USD at the live FX rate",
                "`/exchange vc2i` / `vi2c` — post an exchange vouch using your rates",
            ])

    def _rate(self, ctx, column: str, override: float) -> float:
        if override and override > 0:
            return float(override)
        try:
            return float(self._user(ctx).get(column) or 0)
        except (TypeError, ValueError):
            return 0.0

    @exchange.command(name="c2i", description="Convert crypto USD to INR using your saved c2i rate (₹ per $1)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exchange_c2i(self, ctx, amount: float, rate: float = 0.0):
        if amount <= 0:
            await utils.error(ctx, "Amount must be more than 0.")
            return
        r = self._rate(ctx, "c2i_rate", rate)
        if r <= 0:
            await utils.error(ctx, "No c2i rate saved yet. Set your c2i rate (₹ per $1) in your "
                                   "seller config, or pass `rate` here for a one-off calculation.")
            return
        total = amount * r
        embed = utils.make_embed(self.bot, ctx.author.id, "💱 Crypto → INR",
                                 f"**${utils.fmt_num(amount)}** × ₹{utils.fmt_num(r)}/$ = **₹{utils.fmt_num(total)}**")
        embed.add_field(name="You give", value=f"${utils.fmt_num(amount)} crypto", inline=True)
        embed.add_field(name="You get", value=f"₹{utils.fmt_num(total)}", inline=True)
        embed.add_field(name="Rate", value=f"₹{utils.fmt_num(r)} per $1 (your saved c2i rate)", inline=False)
        await utils.reply(ctx, embed=embed)

    @exchange.command(name="i2c", description="Convert INR to crypto USD using your saved i2c rate (₹ per $1)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exchange_i2c(self, ctx, amount: float, rate: float = 0.0):
        if amount <= 0:
            await utils.error(ctx, "Amount must be more than 0.")
            return
        r = self._rate(ctx, "i2c_rate", rate)
        if r <= 0:
            await utils.error(ctx, "No i2c rate saved yet. Set your i2c rate (₹ per $1) in your "
                                   "seller config, or pass `rate` here for a one-off calculation.")
            return
        total = amount / r
        embed = utils.make_embed(self.bot, ctx.author.id, "💱 INR → Crypto",
                                 f"**₹{utils.fmt_num(amount)}** ÷ ₹{utils.fmt_num(r)}/$ = **${utils.fmt_num(total)}**")
        embed.add_field(name="You give", value=f"₹{utils.fmt_num(amount)}", inline=True)
        embed.add_field(name="You get", value=f"${utils.fmt_num(total)} crypto", inline=True)
        embed.add_field(name="Rate", value=f"₹{utils.fmt_num(r)} per $1 (your saved i2c rate)", inline=False)
        await utils.reply(ctx, embed=embed)

    async def _fx(self, ctx, amount: float, base: str, target: str, symbols: tuple[str, str]):
        if amount <= 0:
            await utils.error(ctx, "Amount must be more than 0.")
            return
        await utils.defer(ctx)
        try:
            rate = await prices.fx_rate(base, target)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch the live {base}→{target} rate: {exc}")
            return
        total = amount * rate
        embed = utils.make_embed(
            self.bot, ctx.author.id, f"💱 {base} → {target}",
            f"**{symbols[0]}{utils.fmt_num(amount)}** × {utils.fmt_num(rate)} = "
            f"**{symbols[1]}{utils.fmt_num(total)}**\nLive rate: 1 {base} = {utils.fmt_num(rate)} {target}")
        await utils.reply(ctx, embed=embed)

    @exchange.command(name="e2u", description="Convert EUR to USD at the live FX rate")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def exchange_e2u(self, ctx, amount: float):
        await self._fx(ctx, amount, "EUR", "USD", ("€", "$"))

    @exchange.command(name="u2e", description="Convert USD to EUR at the live FX rate")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def exchange_u2e(self, ctx, amount: float):
        await self._fx(ctx, amount, "USD", "EUR", ("$", "€"))

    @exchange.command(name="vc2i", description="Post a crypto→INR exchange vouch using your saved c2i rate")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exchange_vc2i(self, ctx, buyer: str, amount: float, rate: float = 0.0):
        if amount <= 0:
            await utils.error(ctx, "Amount must be more than 0.")
            return
        r = self._rate(ctx, "c2i_rate", rate)
        if r <= 0:
            await utils.error(ctx, "No c2i rate saved yet. Set it in your seller config, or pass `rate` here.")
            return
        await utils.reply(ctx, embed=self._exch_embed(
            ctx, buyer, utils.fmt_num(amount), "USD (crypto)", "INR",
            utils.fmt_num(amount * r), rate=utils.fmt_num(r)))

    @exchange.command(name="vi2c", description="Post an INR→crypto exchange vouch using your saved i2c rate")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def exchange_vi2c(self, ctx, buyer: str, amount: float, rate: float = 0.0):
        if amount <= 0:
            await utils.error(ctx, "Amount must be more than 0.")
            return
        r = self._rate(ctx, "i2c_rate", rate)
        if r <= 0:
            await utils.error(ctx, "No i2c rate saved yet. Set it in your seller config, or pass `rate` here.")
            return
        await utils.reply(ctx, embed=self._exch_embed(
            ctx, buyer, utils.fmt_num(amount), "INR", "USD (crypto)",
            utils.fmt_num(amount / r), rate=utils.fmt_num(r)))


async def setup(bot):
    await bot.add_cog(Seller(bot))
