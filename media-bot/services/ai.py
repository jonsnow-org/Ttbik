"""AI help for the media bot, through the site's secret-gated route /api/media-ai (the site owns the engines, the switches and the daily allowance).

The bot never talks to an engine itself: it sends the text and gets text back, or None (switch off, no engine, limit, timeout), in which case the caller keeps its plain behaviour."""
from __future__ import annotations

import logging
import os

import httpx

from services.feed import _site_bases, _secret

logger = logging.getLogger(__name__)


async def ai_summary(title: str, transcript: str, user_id: int | str, timeout: float = 80.0) -> str | None:
    """A short Arabic summary of a video from its subtitles, or None. Never raises."""
    secret = _secret()
    if not secret or not (transcript or "").strip():
        return None
    payload = {"task": "summary", "title": (title or "")[:200], "text": transcript, "user": str(user_id)}
    for base in _site_bases():
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(f"{base}/api/media-ai", json=payload, headers={"x-feed-secret": secret, "content-type": "application/json"})
            if r.status_code == 200:
                text = str((r.json() or {}).get("text") or "").strip()
                return text or None
            if r.status_code in (403, 429):   # switched off / over the allowance: asking another address will not change that
                return None
        except Exception as e:  # noqa: BLE001 - best effort
            logger.warning("ai_summary via %s failed: %s", base, e)
    return None
