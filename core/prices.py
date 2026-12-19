"""Public price / exchange-rate lookups with graceful errors."""
from __future__ import annotations

from core.http import HttpError, fetch_json

COINGECKO_IDS = {
    "btc": "bitcoin", "bitcoin": "bitcoin", "eth": "ethereum", "ethereum": "ethereum",
    "ltc": "litecoin", "litecoin": "litecoin", "usdt": "tether", "tether": "tether",
    "sol": "solana", "solana": "solana", "doge": "dogecoin", "xrp": "ripple",
    "ada": "cardano", "bnb": "binancecoin", "avax": "avalanche-2", "ton": "the-open-network",
}


async def coin_price(symbol: str) -> dict:
    coin_id = COINGECKO_IDS.get(symbol.lower())
    if not coin_id:
        raise HttpError(f"Unknown coin `{symbol}`.")
    data = await fetch_json(
        "https://api.coingecko.com/api/v3/simple/price",
        params={"ids": coin_id, "vs_currencies": "usd,inr,eur",
                "include_24hr_change": "true", "include_market_cap": "true"},
        cache_ttl=60,
    )
    row = (data or {}).get(coin_id)
    if not row:
        raise HttpError("Price not available right now.")
    return row


async def coin_chart_summary(symbol: str) -> str:
    coin_id = COINGECKO_IDS.get(symbol.lower())
    if not coin_id:
        raise HttpError(f"Unknown coin `{symbol}`.")
    data = await fetch_json(
        f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart",
        params={"vs_currency": "usd", "days": "7"}, cache_ttl=300,
    )
    prices = [p[1] for p in (data or {}).get("prices", []) if len(p) > 1]
    if not prices:
        raise HttpError("Chart data not available right now.")
    first, last = prices[0], prices[-1]
    change = ((last - first) / first * 100) if first else 0
    bars = "▁▂▃▄▅▆▇█"
    lo, hi = min(prices), max(prices)
    step = max(1, len(prices) // 28)
    spark = "".join(bars[min(7, int((p - lo) / (hi - lo or 1) * 7))] for p in prices[::step])
    return (f"7d: ${first:,.2f} → ${last:,.2f} ({change:+.2f}%)\n"
            f"Low ${lo:,.2f} • High ${hi:,.2f}\n`{spark}`")


async def fx_rate(base: str, target: str) -> float:
    data = await fetch_json(f"https://open.er-api.com/v6/latest/{base.upper()}", cache_ttl=3600)
    rate = ((data or {}).get("rates") or {}).get(target.upper())
    if not rate:
        raise HttpError(f"Exchange rate {base.upper()}→{target.upper()} not available.")
    return float(rate)
