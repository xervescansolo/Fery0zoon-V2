"""Safe HTTP helpers: timeouts, small cache, SSRF guards for user-supplied URLs."""
from __future__ import annotations

import asyncio
import ipaddress
import time
from typing import Any
from urllib.parse import urlparse

import aiohttp

_cache: dict[str, tuple[float, Any]] = {}
HEADERS = {"User-Agent": "Fery0zoonBot/2.0 (+https://discord.com)"}


class HttpError(Exception):
    pass


def _is_private_host(host: str) -> bool:
    host = (host or "").strip().lower()
    if host in ("localhost", "") or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
    except ValueError:
        return False


async def guard_public_url(url: str) -> str:
    """Validate a user-supplied URL is public http(s). Raises HttpError otherwise."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HttpError("Only public http(s) links are allowed.")
    if _is_private_host(parsed.hostname):
        raise HttpError("That host is not allowed (private/local address).")
    # Resolve and check every address (best-effort; DNS failure -> let request fail cleanly).
    try:
        loop = asyncio.get_running_loop()
        infos = await asyncio.wait_for(
            loop.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)),
            timeout=5,
        )
        for info in infos:
            ip = info[4][0]
            addr = ipaddress.ip_address(ip)
            if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
                raise HttpError("That host resolves to a private address and is blocked.")
    except HttpError:
        raise
    except Exception:
        pass
    return url.strip()


async def fetch_json(url: str, params: dict | None = None, headers: dict | None = None,
                     cache_ttl: int = 60, timeout: int = 15, method: str = "GET",
                     json_body: Any = None, data: Any = None) -> Any:
    key = f"{method}:{url}:{params}:{json_body if method == 'GET' else ''}"
    if method == "GET" and cache_ttl > 0 and key in _cache:
        at, value = _cache[key]
        if time.time() - at < cache_ttl:
            return value
    hdrs = {**HEADERS, **(headers or {})}
    try:
        async with aiohttp.ClientSession(headers=hdrs, timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            async with s.request(method, url, params=params, json=json_body, data=data) as r:
                if r.status == 429:
                    raise HttpError("Rate limited by the API, try again in a bit.")
                if r.status >= 400:
                    raise HttpError(f"API returned HTTP {r.status}.")
                value = await r.json(content_type=None)
    except HttpError:
        raise
    except Exception as exc:
        raise HttpError(f"Request failed: {type(exc).__name__}") from exc
    if method == "GET" and cache_ttl > 0:
        _cache[key] = (time.time(), value)
    return value


async def fetch_bytes(url: str, max_bytes: int = 8 * 1024 * 1024, timeout: int = 20,
                      headers: dict | None = None) -> bytes:
    hdrs = {**HEADERS, **(headers or {})}
    try:
        async with aiohttp.ClientSession(headers=hdrs, timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            async with s.get(url) as r:
                if r.status >= 400:
                    raise HttpError(f"Download failed: HTTP {r.status}.")
                body = await r.content.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise HttpError("File is too large.")
                return body
    except HttpError:
        raise
    except Exception as exc:
        raise HttpError(f"Download failed: {type(exc).__name__}") from exc


async def fetch_text(url: str, max_bytes: int = 512 * 1024, timeout: int = 15) -> str:
    raw = await fetch_bytes(url, max_bytes=max_bytes, timeout=timeout)
    return raw.decode("utf-8", "replace")
