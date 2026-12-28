"""Public IPv4 of the bot server, shown to every user so they can add it to OKX "Trusted IPs".

Lookup order: OKX_BOT_PUBLIC_IP / PUBLIC_IP env override (if a valid IPv4), then a short list of
lightweight IPv4 echo services. The result is cached in memory (valid IP for 20 minutes, failure for
60 seconds) so repeated menu taps never wait on the network. Any failure returns None.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import time

import httpx

log = logging.getLogger("public_ip")

ENDPOINTS = ("https://api.ipify.org", "https://ifconfig.me/ip", "https://icanhazip.com")
TIMEOUT = 2.5
TTL_OK = 20 * 60
TTL_FAIL = 60

_cache: tuple[str | None, float] | None = None   # (ip or None, expires_at monotonic)
_lock: asyncio.Lock | None = None


def valid_ipv4(value: str | None) -> str | None:
    """Return the normalized IPv4 string, or None for anything else (HTML, IPv6, garbage)."""
    if not value:
        return None
    s = value.strip()
    if len(s) > 15 or not s.isascii():
        return None
    try:
        return str(ipaddress.IPv4Address(s))
    except (ipaddress.AddressValueError, ValueError):
        return None


def env_override() -> str | None:
    for name in ("OKX_BOT_PUBLIC_IP", "PUBLIC_IP"):
        ip = valid_ipv4(os.getenv(name))
        if ip:
            return ip
    return None


async def _fetch(url: str) -> str | None:
    try:
        # local_address="0.0.0.0" binds the IPv4 stack, so dual-stack hosts report their IPv4 address.
        transport = httpx.AsyncHTTPTransport(local_address="0.0.0.0")
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=True,
                                     headers={"User-Agent": "curl/8", "Accept": "text/plain"}) as client:
            r = await client.get(url)
        if r.status_code != 200:
            return None
        return valid_ipv4(r.text)
    except Exception as e:  # network errors, timeouts, TLS problems
        log.debug("public IP lookup failed on %s: %s", url, type(e).__name__)
        return None


async def _lookup() -> str | None:
    for url in ENDPOINTS:
        ip = await _fetch(url)
        if ip:
            return ip
    return None


def reset_cache() -> None:
    global _cache
    _cache = None


async def public_ipv4() -> str | None:
    """Cached public IPv4 of this server, or None when it cannot be determined."""
    global _cache, _lock
    override = env_override()
    if override:
        return override
    now = time.monotonic()
    if _cache and now < _cache[1]:
        return _cache[0]
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        now = time.monotonic()
        if _cache and now < _cache[1]:
            return _cache[0]
        try:
            ip = await _lookup()
        except Exception:
            ip = None
        _cache = (ip, time.monotonic() + (TTL_OK if ip else TTL_FAIL))
        return ip
