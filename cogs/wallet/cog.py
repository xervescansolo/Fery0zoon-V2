"""Watch-only wallet tools for Fery0zoon™ (USDT on Polygon/BSC, Litecoin).

SAFETY: this cog is strictly watch-only.
- It NEVER accepts, stores or shows private keys or seed phrases; anything
  that looks like one is refused with a warning.
- It NEVER sends crypto and NEVER generates keys. "Send" commands only
  produce a payment-request QR/address plus instructions to send from your
  own wallet app.
- Balances and prices come from public RPCs / explorers / core.prices only.
"""
from __future__ import annotations

import asyncio
from urllib.parse import quote, urlencode

from discord.ext import commands

from config import settings
from core import prices, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

PK_WARNING = (
    "⚠️ That looks like a **private key or seed phrase**. Never share it with "
    "anyone — not even this bot. It was **not** stored or used. If you pasted "
    "it anywhere else, move your funds to a new wallet immediately. "
    f"{'Fery0zoon™'} only ever needs your **public address**."
)

# Public JSON-RPC endpoints + USDT contracts (public data, no keys needed).
EVM_NETWORKS = {
    "polygon": {
        "label": "Polygon", "rpc": "https://polygon-rpc.com", "chain_id": 137,
        "usdt": "0xc2132D05D31c914a87C6611C10748AEb04B58e8F", "usdt_decimals": 6,
        "native": "POL", "explorer": "https://polygonscan.com/address/",
    },
    "bsc": {
        "label": "BNB Smart Chain (BSC)", "rpc": "https://bsc-dataseed.binance.org",
        "chain_id": 56,
        "usdt": "0x55d398326f99059fF775485246999027B3197955", "usdt_decimals": 18,
        "native": "BNB", "explorer": "https://bscscan.com/address/",
    },
}

CREATE_WALLET_TEXT = (
    "For your safety, {bot} never creates wallets or generates keys — a wallet "
    "created by a bot would not be truly yours.\n\n"
    "**Create one in your own wallet app instead:**\n"
    "1. Install a trusted wallet app (e.g. Trust Wallet, MetaMask, or Exodus for Litecoin).\n"
    "2. Create a new wallet **inside that app** and write the recovery phrase on paper, offline. "
    "Never type it into Discord or any website.\n"
    "3. Copy your **public address** from the app (it is safe to share).\n"
    "4. Save it here with `{save_cmd}` so balance/QR commands can use it.\n\n"
    "⚠️ Anyone with your recovery phrase or private key owns your funds. "
    "Never share them — this bot will refuse them if you try."
)


def slot_value(slots: dict, slot: int, *prefixes: str) -> str:
    """Read a saved wallet slot tolerantly (keys like 'usdt1', 'usdt_1', '1')."""
    keys = [f"{p}{slot}" for p in prefixes] + [f"{p}_{slot}" for p in prefixes] + [str(slot)]
    if slot == 1:
        keys += list(prefixes)
    for key in keys:
        raw = slots.get(key)
        if isinstance(raw, dict):
            raw = raw.get("address") or raw.get("value") or ""
        if raw and str(raw).strip():
            return str(raw).strip()
    return ""


async def rpc_call(rpc_url: str, method: str, params: list) -> str:
    """One JSON-RPC call to a public endpoint; returns the hex result."""
    data = await fetch_json(
        rpc_url, method="POST", cache_ttl=0, timeout=15,
        json_body={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    )
    if isinstance(data, dict) and data.get("error"):
        raise HttpError(f"RPC error: {(data['error'] or {}).get('message', 'unknown')}")
    result = (data or {}).get("result") if isinstance(data, dict) else None
    if not isinstance(result, str):
        raise HttpError("Unexpected response from the public RPC.")
    return result


def balance_of_data(address: str) -> str:
    """ERC-20 balanceOf(address) calldata, encoded by hand."""
    return "0x70a08231" + address[2:].lower().rjust(64, "0")


async def usdt_balance(network: dict, address: str) -> float:
    result = await rpc_call(network["rpc"], "eth_call",
                            [{"to": network["usdt"], "data": balance_of_data(address)}, "latest"])
    return int(result, 16) / (10 ** network["usdt_decimals"])


async def native_balance(network: dict, address: str) -> float:
    result = await rpc_call(network["rpc"], "eth_getBalance", [address, "latest"])
    return int(result, 16) / 1e18


async def ltc_address_info(address: str) -> dict:
    return await fetch_json(f"https://litecoinspace.org/api/address/{quote(address, safe='')}",
                            cache_ttl=60, timeout=15)


def ltc_balances(info: dict) -> tuple[float, float, int]:
    """(confirmed LTC, mempool LTC delta, tx count) from litecoinspace data."""
    chain = (info or {}).get("chain_stats") or {}
    mempool = (info or {}).get("mempool_stats") or {}
    confirmed = (int(chain.get("funded_txo_sum") or 0) - int(chain.get("spent_txo_sum") or 0)) / 1e8
    pending = (int(mempool.get("funded_txo_sum") or 0) - int(mempool.get("spent_txo_sum") or 0)) / 1e8
    return confirmed, pending, int(chain.get("tx_count") or 0)


class Wallet(commands.Cog):
    category = "Wallet"

    def __init__(self, bot):
        self.bot = bot

    async def _group_help(self, ctx, title: str, lines: list[str]):
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, title, "\n".join(lines)))

    async def _refuse_key(self, ctx, *values: str) -> bool:
        if any(utils.looks_like_private_key(v or "") for v in values):
            await utils.error(ctx, PK_WARNING)
            return True
        return False

    def _saved_usdt(self, user_id: int, slot: int) -> str:
        return slot_value(self.bot.db.user_json(user_id, "wallet_slots"), slot, "usdt", "evm")

    def _saved_ltc(self, user_id: int, slot: int = 1) -> str:
        if slot == 1:
            direct = (self.bot.db.user(user_id).get("ltc_address") or "").strip()
            if direct:
                return direct
        return slot_value(self.bot.db.user_json(user_id, "wallet_slots"), slot, "ltc")

    # ================= /usdt =================
    @hybrid_group(name="usdt", description="Watch-only USDT wallet tools (Polygon + BSC): balances, QR, payment requests")
    async def usdt(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "👛 USDT (watch-only)", [
                "`/usdt addy` — show your saved address slot",
                "`/usdt setaddy` — save your public address (never a private key)",
                "`/usdt bal` — USDT balance of any EVM address (Polygon + BSC)",
                "`/usdt mybal` — your saved slot: USDT + native gas balance",
                "`/usdt price` — live USDT price",
                "`/usdt send` — payment-request QR to send from your own wallet",
                "`/usdt wallet create` — how to create a wallet safely in your own app",
            ])

    @usdt.command(name="addy", description="Show your saved USDT/EVM public address slot")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def usdt_addy(self, ctx, slot: int = 1):
        if not 1 <= slot <= 5:
            await utils.error(ctx, "Slot must be between 1 and 5.")
            return
        address = self._saved_usdt(ctx.author.id, slot)
        if not address:
            await utils.error(ctx, f"No address saved in slot {slot} yet. Save your **public** "
                                   "address with `/usdt setaddy`.")
            return
        embed = utils.make_embed(self.bot, ctx.author.id, f"👛 USDT address — slot {slot}",
                                 f"`{address}`\n\n[PolygonScan]({EVM_NETWORKS['polygon']['explorer']}{address}) • "
                                 f"[BscScan]({EVM_NETWORKS['bsc']['explorer']}{address})")
        embed.set_image(url="attachment://usdt-qr.png")
        await utils.reply(ctx, embed=embed, file=utils.qr_file(address, "usdt-qr.png"))

    @usdt.command(name="setaddy", description="Save your public EVM address to a slot (public address only, never a key)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def usdt_setaddy(self, ctx, address: str, slot: int = 1):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not 1 <= slot <= 5:
            await utils.error(ctx, "Slot must be between 1 and 5.")
            return
        if not utils.valid_eth_address(address):
            await utils.error(ctx, "That isn't a valid EVM public address (it should look like "
                                   "`0x` followed by 40 hex characters). Never paste a private key or seed phrase.")
            return
        slots = self.bot.db.user_json(ctx.author.id, "wallet_slots")
        slots[f"usdt{slot}"] = address
        self.bot.db.set_user_json(ctx.author.id, "wallet_slots", slots)
        await utils.ok(ctx, "👛 Address saved",
                       f"Slot {slot}: `{address}`\nWatch-only: balances and QR codes only — "
                       "this bot can never move your funds.")

    async def _usdt_balances(self, ctx, address: str, title: str, with_native: bool):
        await utils.defer(ctx)
        networks = list(EVM_NETWORKS.values())
        jobs = [usdt_balance(n, address) for n in networks]
        if with_native:
            jobs += [native_balance(n, address) for n in networks]
        results = await asyncio.gather(*jobs, return_exceptions=True)
        embed = utils.make_embed(self.bot, ctx.author.id, title, f"`{address}`")
        ok_any = False
        for i, network in enumerate(networks):
            bal = results[i]
            if isinstance(bal, Exception):
                value = "⚠️ couldn't fetch (public RPC busy — try again)"
            else:
                ok_any = True
                value = f"**{utils.fmt_num(bal)} USDT**"
                if with_native:
                    native = results[len(networks) + i]
                    value += ("\nGas: ⚠️ couldn't fetch" if isinstance(native, Exception)
                              else f"\nGas: {utils.fmt_num(native)} {network['native']}")
            embed.add_field(name=network["label"], value=value, inline=True)
        embed.add_field(name="Explorer",
                        value=f"[PolygonScan]({EVM_NETWORKS['polygon']['explorer']}{address}) • "
                              f"[BscScan]({EVM_NETWORKS['bsc']['explorer']}{address})",
                        inline=False)
        if not ok_any:
            await utils.error(ctx, "Couldn't reach the public Polygon/BSC RPCs right now. "
                                   "No balance was guessed — please try again in a bit.")
            return
        await utils.reply(ctx, embed=embed)

    @usdt.command(name="bal", description="USDT balance of any EVM address on Polygon + BSC (public RPC, watch-only)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def usdt_bal(self, ctx, address: str):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not utils.valid_eth_address(address):
            await utils.error(ctx, "That isn't a valid EVM public address (`0x` + 40 hex characters).")
            return
        await self._usdt_balances(ctx, address, "👛 USDT balance", with_native=False)

    @usdt.command(name="mybal", description="Your saved slot's USDT balance plus native gas (POL/BNB) on Polygon + BSC")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def usdt_mybal(self, ctx, slot: int = 1):
        if not 1 <= slot <= 5:
            await utils.error(ctx, "Slot must be between 1 and 5.")
            return
        address = self._saved_usdt(ctx.author.id, slot)
        if not address:
            await utils.error(ctx, f"No address saved in slot {slot} yet. Save your **public** "
                                   "address with `/usdt setaddy`.")
            return
        if not utils.valid_eth_address(address):
            await utils.error(ctx, "Your saved address doesn't look like a valid EVM address. "
                                   "Re-save it with `/usdt setaddy`.")
            return
        await self._usdt_balances(ctx, address, f"👛 My USDT balance — slot {slot}", with_native=True)

    @usdt.command(name="price", description="Live USDT (Tether) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def usdt_price(self, ctx):
        await utils.defer(ctx)
        try:
            row = await prices.coin_price("usdt")
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch the live USDT price: {exc}")
            return
        change = row.get("usd_24h_change")
        embed = utils.make_embed(self.bot, ctx.author.id, "🪙 USDT price",
                                 f"**${utils.fmt_num(row.get('usd') or 0)}**"
                                 + (f"  ({change:+.2f}% 24h)" if isinstance(change, (int, float)) else ""))
        if row.get("inr"):
            embed.add_field(name="INR", value=f"₹{utils.fmt_num(row['inr'])}", inline=True)
        if row.get("eur"):
            embed.add_field(name="EUR", value=f"€{utils.fmt_num(row['eur'])}", inline=True)
        await utils.reply(ctx, embed=embed)

    @usdt.command(name="send", description="Payment-request QR/address to send USDT from your own wallet (bot never sends)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def usdt_send(self, ctx, recipient: str, amount: float = 0.0, network: str = "polygon"):
        recipient = (recipient or "").strip()
        if await self._refuse_key(ctx, recipient):
            return
        net = EVM_NETWORKS.get((network or "").strip().lower())
        if not net:
            await utils.error(ctx, "Network must be `polygon` or `bsc`.")
            return
        if not utils.valid_eth_address(recipient):
            await utils.error(ctx, "Recipient must be a valid EVM public address (`0x` + 40 hex characters).")
            return
        if amount < 0:
            await utils.error(ctx, "Amount can't be negative.")
            return
        if amount > 0:
            units = int(round(amount * (10 ** net["usdt_decimals"])))
            payload = (f"ethereum:{net['usdt']}@{net['chain_id']}/transfer"
                       f"?address={recipient}&uint256={units}")
        else:
            payload = recipient
        desc = (
            f"**Network:** {net['label']} — USDT only, wrong network = lost funds.\n"
            f"**Recipient:** `{recipient}`\n"
            + (f"**Amount:** {utils.fmt_num(amount)} USDT\n" if amount > 0 else "")
            + "\nScan the QR with your own wallet app, or paste the address there, "
              "double-check the network and address, then confirm **in your wallet**. "
              "This bot never sends crypto and never asks for your keys."
        )
        embed = utils.make_embed(self.bot, ctx.author.id, "💸 USDT payment request", desc)
        embed.set_image(url="attachment://usdt-pay-qr.png")
        await utils.reply(ctx, embed=embed, file=utils.qr_file(payload, "usdt-pay-qr.png"))

    @usdt.group(name="wallet", description="Create a wallet safely in your own app (bot generates no keys)")
    async def usdt_wallet(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "👛 USDT wallet", [
                "`/usdt wallet create` — how to create a wallet safely in your own app",
            ])

    @usdt_wallet.command(name="create", description="How to create a wallet safely in your own app, then save the public address")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def usdt_wallet_create(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👛 Create your USDT wallet safely",
            CREATE_WALLET_TEXT.format(bot=settings.bot_name, save_cmd="/usdt setaddy")))

    # ================= /ltc =================
    @hybrid_group(name="ltc", description="Watch-only Litecoin tools: balance, QR, conversions, payment requests")
    async def ltc(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "👛 Litecoin (watch-only)", [
                "`/ltc addy` — show your saved Litecoin address",
                "`/ltc bal` — balance of any Litecoin address",
                "`/ltc mybal` — balance of your saved address",
                "`/ltc ltcqr` — Litecoin payment QR",
                "`/ltc send` — payment-request QR to send from your own wallet",
                "`/ltc l2u` / `u2l` — LTC ⇄ USD at the live price",
                "`/ltc createwallet` — how to create a wallet safely in your own app",
            ])

    @ltc.command(name="addy", description="Show your saved Litecoin public address")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def ltc_addy(self, ctx, slot: int = 1):
        if not 1 <= slot <= 5:
            await utils.error(ctx, "Slot must be between 1 and 5.")
            return
        address = self._saved_ltc(ctx.author.id, slot)
        if not address:
            await utils.error(ctx, "No Litecoin address saved yet. Save your **public** address "
                                   "in your wallet config, then try again.")
            return
        embed = utils.make_embed(self.bot, ctx.author.id, "👛 Litecoin address",
                                 f"`{address}`\n\n[litecoinspace](https://litecoinspace.org/address/{address})")
        embed.set_image(url="attachment://ltc-qr.png")
        await utils.reply(ctx, embed=embed, file=utils.qr_file(f"litecoin:{address}", "ltc-qr.png"))

    async def _ltc_balance(self, ctx, address: str, title: str):
        await utils.defer(ctx)
        try:
            info = await ltc_address_info(address)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch that address from litecoinspace: {exc}")
            return
        confirmed, pending, tx_count = ltc_balances(info)
        embed = utils.make_embed(self.bot, ctx.author.id, title, f"`{address}`")
        embed.add_field(name="Balance", value=f"**{utils.fmt_num(confirmed)} LTC**", inline=True)
        if pending:
            embed.add_field(name="Pending (mempool)", value=f"{pending:+.8f} LTC", inline=True)
        embed.add_field(name="Transactions", value=f"{tx_count:,}", inline=True)
        try:
            row = await prices.coin_price("ltc")
            if row.get("usd"):
                embed.add_field(name="Value", value=f"≈ ${utils.fmt_num(confirmed * float(row['usd']))} "
                                                    f"(@ ${utils.fmt_num(row['usd'])}/LTC)", inline=False)
        except HttpError:
            pass
        embed.add_field(name="Explorer",
                        value=f"[litecoinspace](https://litecoinspace.org/address/{address})", inline=False)
        await utils.reply(ctx, embed=embed)

    @ltc.command(name="bal", description="Litecoin balance of any public address (litecoinspace, watch-only)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ltc_bal(self, ctx, address: str):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not utils.valid_ltc_address(address):
            await utils.error(ctx, "That isn't a valid Litecoin public address (starts with `ltc1`, `L`, `M` or `3`).")
            return
        await self._ltc_balance(ctx, address, "👛 Litecoin balance")

    @ltc.command(name="mybal", description="Balance of your saved Litecoin address")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ltc_mybal(self, ctx, slot: int = 1):
        if not 1 <= slot <= 5:
            await utils.error(ctx, "Slot must be between 1 and 5.")
            return
        address = self._saved_ltc(ctx.author.id, slot)
        if not address:
            await utils.error(ctx, "No Litecoin address saved yet. Save your **public** address "
                                   "in your wallet config, then try again.")
            return
        if not utils.valid_ltc_address(address):
            await utils.error(ctx, "Your saved address doesn't look like a valid Litecoin address.")
            return
        await self._ltc_balance(ctx, address, "👛 My Litecoin balance")

    @ltc.command(name="createwallet", description="How to create a Litecoin wallet safely in your own app (bot generates no keys)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def ltc_createwallet(self, ctx):
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, "👛 Create your Litecoin wallet safely",
            CREATE_WALLET_TEXT.format(bot=settings.bot_name, save_cmd="your wallet config")))

    async def _ltc_convert(self, ctx, amount: float, to_usd: bool):
        if amount <= 0:
            await utils.error(ctx, "Amount must be more than 0.")
            return
        await utils.defer(ctx)
        try:
            row = await prices.coin_price("ltc")
            price = float(row.get("usd") or 0)
            if price <= 0:
                raise HttpError("Price not available right now.")
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch the live LTC price: {exc}")
            return
        if to_usd:
            text = f"**{utils.fmt_num(amount)} LTC** × ${utils.fmt_num(price)} = **${utils.fmt_num(amount * price)}**"
            title = "💱 LTC → USD"
        else:
            text = f"**${utils.fmt_num(amount)}** ÷ ${utils.fmt_num(price)} = **{utils.fmt_num(amount / price)} LTC**"
            title = "💱 USD → LTC"
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, title, text + f"\nLive price: 1 LTC = ${utils.fmt_num(price)}"))

    @ltc.command(name="l2u", description="Convert LTC to USD at the live price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ltc_l2u(self, ctx, amount: float):
        await self._ltc_convert(ctx, amount, to_usd=True)

    @ltc.command(name="u2l", description="Convert USD to LTC at the live price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ltc_u2l(self, ctx, amount: float):
        await self._ltc_convert(ctx, amount, to_usd=False)

    def _ltc_uri(self, address: str, amount: float = 0.0, label: str = "", message: str = "") -> str:
        params = {}
        if amount and amount > 0:
            params["amount"] = f"{amount:.8f}".rstrip("0").rstrip(".")
        if label:
            params["label"] = label[:50]
        if message:
            params["message"] = message[:80]
        return f"litecoin:{address}" + ("?" + urlencode(params) if params else "")

    @ltc.command(name="ltcqr", description="Litecoin payment QR (address optional: defaults to your saved address)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def ltc_ltcqr(self, ctx, address: str = "", amount: float = 0.0, label: str = ""):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not address:
            address = self._saved_ltc(ctx.author.id, 1)
            if not address:
                await utils.error(ctx, "No Litecoin address saved yet — pass `address`, or save "
                                       "your **public** address in your wallet config.")
                return
        if not utils.valid_ltc_address(address):
            await utils.error(ctx, "That isn't a valid Litecoin public address (starts with `ltc1`, `L`, `M` or `3`).")
            return
        if amount < 0:
            await utils.error(ctx, "Amount can't be negative.")
            return
        desc = f"Scan with a Litecoin wallet to pay:\n`{address}`"
        if amount > 0:
            desc += f"\n**Amount:** {utils.fmt_num(amount)} LTC"
        desc += "\n\nAlways verify the address in your wallet app before paying."
        embed = utils.make_embed(self.bot, ctx.author.id, "👛 Litecoin payment QR", desc)
        embed.set_image(url="attachment://ltc-qr.png")
        await utils.reply(ctx, embed=embed,
                          file=utils.qr_file(self._ltc_uri(address, amount, label), "ltc-qr.png"))

    @ltc.command(name="send", description="Payment-request QR/address to send LTC from your own wallet (bot never sends)")
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def ltc_send(self, ctx, recipient: str, amount: float = 0.0):
        recipient = (recipient or "").strip()
        if await self._refuse_key(ctx, recipient):
            return
        if not utils.valid_ltc_address(recipient):
            await utils.error(ctx, "Recipient must be a valid Litecoin public address "
                                   "(starts with `ltc1`, `L`, `M` or `3`).")
            return
        if amount < 0:
            await utils.error(ctx, "Amount can't be negative.")
            return
        desc = (
            f"**Recipient:** `{recipient}`\n"
            + (f"**Amount:** {utils.fmt_num(amount)} LTC\n" if amount > 0 else "")
            + "\nScan the QR with your own Litecoin wallet app, or paste the address there, "
              "double-check it, then confirm **in your wallet**. "
              "This bot never sends crypto and never asks for your keys."
        )
        embed = utils.make_embed(self.bot, ctx.author.id, "💸 Litecoin payment request", desc)
        embed.set_image(url="attachment://ltc-pay-qr.png")
        await utils.reply(ctx, embed=embed,
                          file=utils.qr_file(self._ltc_uri(recipient, amount), "ltc-pay-qr.png"))


async def setup(bot):
    await bot.add_cog(Wallet(bot))
