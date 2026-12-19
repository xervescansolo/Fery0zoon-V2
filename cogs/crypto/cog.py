"""Crypto lookups for Fery0zoon™: prices, charts and public address info.

Public APIs only (CoinGecko via core.prices, blockstream.info, litecoinspace,
Blockscout, tonapi.io). Watch-only: addresses are validated before any call,
private keys / seed phrases are refused, and nothing here sends crypto.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from discord.ext import commands

from core import prices, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_json

PK_WARNING = (
    "⚠️ That looks like a **private key or seed phrase**. Never share it with "
    "anyone — not even this bot. It was **not** stored or used. "
    "Only ever paste **public addresses** here."
)

TONAPI = "https://tonapi.io/v2"


def valid_ton_address(a: str) -> bool:
    a = (a or "").strip()
    # Raw form "0:<64 hex>" or user-friendly base64url form (48 chars).
    return bool(re.fullmatch(r"-?\d+:[0-9a-fA-F]{64}", a)
                or re.fullmatch(r"[A-Za-z0-9_-]{48}", a))


class Crypto(commands.Cog):
    category = "Crypto"

    def __init__(self, bot):
        self.bot = bot

    async def _group_help(self, ctx, title: str, lines: list[str]):
        await utils.reply(ctx, embed=utils.make_embed(self.bot, ctx.author.id, title, "\n".join(lines)))

    async def _refuse_key(self, ctx, value: str) -> bool:
        if utils.looks_like_private_key(value or ""):
            await utils.error(ctx, PK_WARNING)
            return True
        return False

    # ---------- shared price / chart ----------
    async def _price(self, ctx, symbol: str, name: str):
        await utils.defer(ctx)
        try:
            row = await prices.coin_price(symbol)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch the live {name} price: {exc}")
            return
        change = row.get("usd_24h_change")
        embed = utils.make_embed(
            self.bot, ctx.author.id, f"🪙 {name} ({symbol.upper()}) price",
            f"**${utils.fmt_num(row.get('usd') or 0)}**"
            + (f"  ({change:+.2f}% 24h)" if isinstance(change, (int, float)) else ""))
        if row.get("inr"):
            embed.add_field(name="INR", value=f"₹{utils.fmt_num(row['inr'])}", inline=True)
        if row.get("eur"):
            embed.add_field(name="EUR", value=f"€{utils.fmt_num(row['eur'])}", inline=True)
        if row.get("usd_market_cap"):
            embed.add_field(name="Market cap", value=f"${utils.fmt_num(row['usd_market_cap'])}", inline=True)
        await utils.reply(ctx, embed=embed)

    async def _chart(self, ctx, symbol: str, name: str):
        await utils.defer(ctx)
        try:
            summary = await prices.coin_chart_summary(symbol)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch {name} chart data: {exc}")
            return
        await utils.reply(ctx, embed=utils.make_embed(
            self.bot, ctx.author.id, f"📈 {name} ({symbol.upper()}) — 7 day chart", summary))

    async def _utxo_address(self, ctx, address: str, *, name: str, unit: str,
                            api_base: str, explorer: str, symbol: str):
        """BTC/LTC address lookup (blockstream-style chain_stats/mempool_stats)."""
        await utils.defer(ctx)
        try:
            info = await fetch_json(f"{api_base}/address/{quote(address, safe='')}",
                                    cache_ttl=60, timeout=15)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch that {name} address: {exc}")
            return
        chain = (info or {}).get("chain_stats") or {}
        mempool = (info or {}).get("mempool_stats") or {}
        confirmed = (int(chain.get("funded_txo_sum") or 0) - int(chain.get("spent_txo_sum") or 0)) / 1e8
        pending = (int(mempool.get("funded_txo_sum") or 0) - int(mempool.get("spent_txo_sum") or 0)) / 1e8
        embed = utils.make_embed(self.bot, ctx.author.id, f"🪙 {name} address", f"`{address}`")
        embed.add_field(name="Balance", value=f"**{utils.fmt_num(confirmed)} {unit}**", inline=True)
        if pending:
            embed.add_field(name="Pending (mempool)", value=f"{pending:+.8f} {unit}", inline=True)
        embed.add_field(name="Transactions", value=f"{int(chain.get('tx_count') or 0):,}", inline=True)
        embed.add_field(name="Total received",
                        value=f"{int(chain.get('funded_txo_sum') or 0) / 1e8:.8f} {unit}", inline=True)
        embed.add_field(name="Total sent",
                        value=f"{int(chain.get('spent_txo_sum') or 0) / 1e8:.8f} {unit}", inline=True)
        try:
            row = await prices.coin_price(symbol)
            if row.get("usd"):
                embed.add_field(name="Value",
                                value=f"≈ ${utils.fmt_num(confirmed * float(row['usd']))} "
                                      f"(@ ${utils.fmt_num(row['usd'])}/{unit})", inline=False)
        except HttpError:
            pass
        embed.add_field(name="Explorer", value=f"[{explorer.split('/')[2]}]({explorer}{address})", inline=False)
        await utils.reply(ctx, embed=embed)

    # ================= /bitcoin =================
    @hybrid_group(name="bitcoin", description="Bitcoin price, 7-day chart and public address lookup")
    async def bitcoin(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🪙 Bitcoin", [
                "`/bitcoin price` — live BTC price",
                "`/bitcoin chart` — 7-day price chart",
                "`/bitcoin address` — balance/txs of a public BTC address",
            ])

    @bitcoin.command(name="address", description="Balance and transactions of a public Bitcoin address (blockstream.info)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def bitcoin_address(self, ctx, address: str):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not utils.valid_btc_address(address):
            await utils.error(ctx, "That isn't a valid Bitcoin public address (starts with `bc1`, `1` or `3`).")
            return
        await self._utxo_address(ctx, address, name="Bitcoin", unit="BTC",
                                 api_base="https://blockstream.info/api",
                                 explorer="https://blockstream.info/address/", symbol="btc")

    @bitcoin.command(name="chart", description="Bitcoin 7-day price chart")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def bitcoin_chart(self, ctx):
        await self._chart(ctx, "btc", "Bitcoin")

    @bitcoin.command(name="price", description="Live Bitcoin price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def bitcoin_price(self, ctx):
        await self._price(ctx, "btc", "Bitcoin")

    # ================= /crypto <coin> =================
    @hybrid_group(name="crypto", description="Live prices for popular coins")
    async def crypto(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🪙 Crypto prices", [
                "`/crypto ada` `/crypto avax` `/crypto bnb` `/crypto btc` `/crypto doge`",
                "`/crypto eth` `/crypto ltc` `/crypto sol` `/crypto xrp`",
            ])

    @crypto.command(name="ada", description="Live Cardano (ADA) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_ada(self, ctx):
        await self._price(ctx, "ada", "Cardano")

    @crypto.command(name="avax", description="Live Avalanche (AVAX) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_avax(self, ctx):
        await self._price(ctx, "avax", "Avalanche")

    @crypto.command(name="bnb", description="Live BNB price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_bnb(self, ctx):
        await self._price(ctx, "bnb", "BNB")

    @crypto.command(name="btc", description="Live Bitcoin (BTC) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_btc(self, ctx):
        await self._price(ctx, "btc", "Bitcoin")

    @crypto.command(name="doge", description="Live Dogecoin (DOGE) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_doge(self, ctx):
        await self._price(ctx, "doge", "Dogecoin")

    @crypto.command(name="eth", description="Live Ethereum (ETH) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_eth(self, ctx):
        await self._price(ctx, "eth", "Ethereum")

    @crypto.command(name="ltc", description="Live Litecoin (LTC) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_ltc(self, ctx):
        await self._price(ctx, "ltc", "Litecoin")

    @crypto.command(name="sol", description="Live Solana (SOL) price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_sol(self, ctx):
        await self._price(ctx, "sol", "Solana")

    @crypto.command(name="xrp", description="Live XRP price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def crypto_xrp(self, ctx):
        await self._price(ctx, "xrp", "XRP")

    # ================= /ethereum =================
    @hybrid_group(name="ethereum", description="Ethereum price, 7-day chart and public address lookup")
    async def ethereum(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🪙 Ethereum", [
                "`/ethereum price` — live ETH price",
                "`/ethereum chart` — 7-day price chart",
                "`/ethereum address` — balance/txs of a public ETH address",
            ])

    @ethereum.command(name="address", description="Balance and transactions of a public Ethereum address (Blockscout)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ethereum_address(self, ctx, address: str):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not utils.valid_eth_address(address):
            await utils.error(ctx, "That isn't a valid Ethereum public address (`0x` + 40 hex characters).")
            return
        await utils.defer(ctx)
        try:
            info = await fetch_json(f"https://eth.blockscout.com/api/v2/addresses/{address}",
                                    cache_ttl=60, timeout=15)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch that Ethereum address from Blockscout: {exc}")
            return
        embed = utils.make_embed(self.bot, ctx.author.id, "🪙 Ethereum address", f"`{address}`")
        try:
            balance_eth = int((info or {}).get("coin_balance") or 0) / 1e18
            embed.add_field(name="Balance", value=f"**{utils.fmt_num(balance_eth)} ETH**", inline=True)
            rate = (info or {}).get("exchange_rate")
            if rate:
                embed.add_field(name="Value", value=f"≈ ${utils.fmt_num(balance_eth * float(rate))}", inline=True)
        except (TypeError, ValueError):
            pass
        if (info or {}).get("is_contract"):
            embed.add_field(name="Type", value="Smart contract", inline=True)
        if (info or {}).get("ens_domain_name"):
            embed.add_field(name="ENS", value=str(info["ens_domain_name"]), inline=True)
        try:
            counters = await fetch_json(
                f"https://eth.blockscout.com/api/v2/addresses/{address}/counters",
                cache_ttl=60, timeout=15)
            tx_count = (counters or {}).get("transactions_count")
            if tx_count is not None:
                embed.add_field(name="Transactions", value=f"{int(tx_count):,}", inline=True)
            token_txs = (counters or {}).get("token_transfers_count")
            if token_txs is not None:
                embed.add_field(name="Token transfers", value=f"{int(token_txs):,}", inline=True)
        except (HttpError, TypeError, ValueError):
            pass
        embed.add_field(name="Explorer",
                        value=f"[Blockscout](https://eth.blockscout.com/address/{address}) • "
                              f"[Etherscan](https://etherscan.io/address/{address})", inline=False)
        await utils.reply(ctx, embed=embed)

    @ethereum.command(name="chart", description="Ethereum 7-day price chart")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ethereum_chart(self, ctx):
        await self._chart(ctx, "eth", "Ethereum")

    @ethereum.command(name="price", description="Live Ethereum price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ethereum_price(self, ctx):
        await self._price(ctx, "eth", "Ethereum")

    # ================= /litecoin =================
    @hybrid_group(name="litecoin", description="Litecoin price, 7-day chart and public address lookup")
    async def litecoin(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🪙 Litecoin", [
                "`/litecoin price` — live LTC price",
                "`/litecoin chart` — 7-day price chart",
                "`/litecoin address` — balance/txs of a public LTC address",
            ])

    @litecoin.command(name="address", description="Balance and transactions of a public Litecoin address (litecoinspace)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def litecoin_address(self, ctx, address: str):
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return
        if not utils.valid_ltc_address(address):
            await utils.error(ctx, "That isn't a valid Litecoin public address (starts with `ltc1`, `L`, `M` or `3`).")
            return
        await self._utxo_address(ctx, address, name="Litecoin", unit="LTC",
                                 api_base="https://litecoinspace.org/api",
                                 explorer="https://litecoinspace.org/address/", symbol="ltc")

    @litecoin.command(name="chart", description="Litecoin 7-day price chart")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def litecoin_chart(self, ctx):
        await self._chart(ctx, "ltc", "Litecoin")

    @litecoin.command(name="price", description="Live Litecoin price")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def litecoin_price(self, ctx):
        await self._price(ctx, "ltc", "Litecoin")

    # ================= /ton =================
    @hybrid_group(name="ton", description="TON address, DNS, events, jettons and NFTs (tonapi.io)")
    async def ton(self, ctx):
        if ctx.invoked_subcommand is None:
            await self._group_help(ctx, "🪙 TON", [
                "`/ton address` — balance/status of a public TON address",
                "`/ton dns` — resolve a .ton domain",
                "`/ton events` — recent account events",
                "`/ton jettons` — jetton (token) balances",
                "`/ton nfts` — NFTs owned by an address",
            ])

    async def _ton_get(self, ctx, path: str, params: dict | None = None):
        """GET tonapi.io without a key; graceful error embed on failure."""
        await utils.defer(ctx)
        try:
            return await fetch_json(f"{TONAPI}{path}", params=params, cache_ttl=60, timeout=15)
        except HttpError as exc:
            await utils.error(ctx, f"Couldn't fetch TON data right now ({exc}). "
                                   "tonapi.io may be rate-limiting keyless requests — try again in a bit.")
            return None

    async def _check_ton(self, ctx, address: str) -> str | None:
        address = (address or "").strip()
        if await self._refuse_key(ctx, address):
            return None
        if not valid_ton_address(address):
            await utils.error(ctx, "That isn't a valid TON public address "
                                   "(user-friendly form like `EQ…`/`UQ…`, 48 characters, or raw `0:…`).")
            return None
        return address

    @ton.command(name="address", description="Balance and status of a public TON address (tonapi.io)")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ton_address(self, ctx, address: str):
        address = await self._check_ton(ctx, address)
        if not address:
            return
        info = await self._ton_get(ctx, f"/accounts/{quote(address, safe='')}")
        if info is None:
            return
        embed = utils.make_embed(self.bot, ctx.author.id, "🪙 TON address", f"`{address}`")
        try:
            balance_ton = int((info or {}).get("balance") or 0) / 1e9
            embed.add_field(name="Balance", value=f"**{utils.fmt_num(balance_ton)} TON**", inline=True)
            try:
                row = await prices.coin_price("ton")
                if row.get("usd"):
                    embed.add_field(name="Value",
                                    value=f"≈ ${utils.fmt_num(balance_ton * float(row['usd']))}", inline=True)
            except HttpError:
                pass
        except (TypeError, ValueError):
            pass
        if (info or {}).get("status"):
            embed.add_field(name="Status", value=str(info["status"]), inline=True)
        if (info or {}).get("is_wallet") is not None:
            embed.add_field(name="Wallet", value="Yes" if info["is_wallet"] else "No", inline=True)
        last = (info or {}).get("last_activity")
        if last:
            embed.add_field(name="Last activity", value=f"<t:{int(last)}:R>", inline=True)
        if (info or {}).get("name"):
            embed.add_field(name="Name", value=str(info["name"])[:100], inline=True)
        embed.add_field(name="Explorer",
                        value=f"[TON Viewer](https://tonviewer.com/{address})", inline=False)
        await utils.reply(ctx, embed=embed)

    @ton.command(name="dns", description="Resolve a TON DNS domain (e.g. name.ton) to its wallet address")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ton_dns(self, ctx, domain: str):
        domain = (domain or "").strip().lower().lstrip("@")
        if await self._refuse_key(ctx, domain):
            return
        if "." not in domain:
            domain += ".ton"
        if not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,60}(\.[a-z0-9\-]+)+", domain):
            await utils.error(ctx, "That doesn't look like a TON domain (example: `name.ton`).")
            return
        info = await self._ton_get(ctx, f"/dns/{quote(domain, safe='')}/resolve")
        if info is None:
            return
        wallet = ((info or {}).get("wallet") or {}).get("address") or ""
        if not wallet:
            await utils.error(ctx, f"`{domain}` doesn't resolve to a wallet address "
                                   "(it may be unregistered or have no wallet record).")
            return
        embed = utils.make_embed(self.bot, ctx.author.id, "🌐 TON DNS",
                                 f"**{domain}**\n`{wallet}`\n\n"
                                 f"[TON Viewer](https://tonviewer.com/{wallet})")
        await utils.reply(ctx, embed=embed)

    @ton.command(name="events", description="Recent events/activity for a public TON address")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ton_events(self, ctx, address: str, limit: int = 5):
        address = await self._check_ton(ctx, address)
        if not address:
            return
        limit = max(1, min(10, limit))
        info = await self._ton_get(ctx, f"/accounts/{quote(address, safe='')}/events",
                                   params={"limit": limit})
        if info is None:
            return
        events = (info or {}).get("events") or []
        if not events:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🪙 TON events", f"No recent events for `{address}`."))
            return
        lines = []
        for event in events[:limit]:
            actions = event.get("actions") or []
            kinds = ", ".join(str(a.get("type") or "action") for a in actions[:3]) or "event"
            previews = [str((a.get("simple_preview") or {}).get("description") or "")
                        for a in actions[:2]]
            detail = " · ".join(p for p in previews if p)
            when = event.get("timestamp")
            stamp = f"<t:{int(when)}:R> " if when else ""
            lines.append(f"• {stamp}**{kinds}**" + (f" — {detail[:120]}" if detail else ""))
        embed = utils.make_embed(self.bot, ctx.author.id, "🪙 TON events",
                                 f"`{address}`\n\n" + "\n".join(lines)
                                 + f"\n\n[TON Viewer](https://tonviewer.com/{address})")
        await utils.reply(ctx, embed=embed)

    @ton.command(name="jettons", description="Jetton (token) balances of a public TON address")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ton_jettons(self, ctx, address: str):
        address = await self._check_ton(ctx, address)
        if not address:
            return
        info = await self._ton_get(ctx, f"/accounts/{quote(address, safe='')}/jettons")
        if info is None:
            return
        balances = (info or {}).get("balances") or []
        if not balances:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🪙 TON jettons", f"No jetton balances for `{address}`."))
            return
        lines = []
        for entry in balances[:15]:
            jetton = entry.get("jetton") or {}
            symbol = str(jetton.get("symbol") or "?")[:12]
            name = str(jetton.get("name") or "")[:40]
            try:
                decimals = int(jetton.get("decimals") or 9)
                amount = int(entry.get("balance") or 0) / (10 ** decimals)
                amount_text = utils.fmt_num(amount)
            except (TypeError, ValueError):
                amount_text = str(entry.get("balance") or "0")
            lines.append(f"• **{amount_text} {symbol}**" + (f" ({name})" if name else ""))
        if len(balances) > 15:
            lines.append(f"…and {len(balances) - 15} more")
        embed = utils.make_embed(self.bot, ctx.author.id, "🪙 TON jettons",
                                 f"`{address}`\n\n" + "\n".join(lines))
        await utils.reply(ctx, embed=embed)

    @ton.command(name="nfts", description="NFTs owned by a public TON address")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ton_nfts(self, ctx, address: str, limit: int = 10):
        address = await self._check_ton(ctx, address)
        if not address:
            return
        limit = max(1, min(20, limit))
        info = await self._ton_get(ctx, f"/accounts/{quote(address, safe='')}/nfts",
                                   params={"limit": limit})
        if info is None:
            return
        items = (info or {}).get("nft_items") or []
        if not items:
            await utils.reply(ctx, embed=utils.make_embed(
                self.bot, ctx.author.id, "🖼️ TON NFTs", f"No NFTs found for `{address}`."))
            return
        lines = []
        for item in items[:limit]:
            metadata = item.get("metadata") or {}
            collection = (item.get("collection") or {}).get("name") or ""
            name = str(metadata.get("name") or "Unnamed NFT")[:60]
            addr = str(item.get("address") or "")
            lines.append(f"• **{name}**" + (f" — {str(collection)[:40]}" if collection else "")
                         + (f"\n  `{addr}`" if addr else ""))
        embed = utils.make_embed(self.bot, ctx.author.id, "🖼️ TON NFTs",
                                 f"`{address}`\n\n" + "\n".join(lines))
        await utils.reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(Crypto(bot))
