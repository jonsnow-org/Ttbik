"""Media-bot paid upgrade: verifies an order code against the site's own
services/orders tables (owner decision -- reuse the site's existing
paid-service + manual-approval flow instead of inventing a second one)."""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)



def _secret() -> str:
    return (os.getenv("FEED_SECRET") or os.getenv("ADMIN_PASSWORD") or "").strip()


def _api_url() -> str:
    # Swaps FEED_API_URL's trailing /api/media-feed for /api/media-bot/
    # verify-premium, so this reuses the one env var already configured
    # for services/feed.py instead of needing a second one set on Render.
    base = (os.getenv("FEED_API_URL") or "https://ttbik-gate.jonsnowx1r.workers.dev/api/media-feed").rstrip("/")
    base = base.rsplit("/api/", 1)[0]
    return f"{base}/api/media-bot/verify-premium"


async def verify_premium_code(order_code: str, tg_user_id: int) -> tuple[bool, str]:
    order_code = (order_code or "").strip()
    if not order_code:
        return False, "الرجاء إرسال رمز الطلب بعد الأمر، مثال:\n/premium ABC123"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                _api_url(),
                json={"orderCode": order_code, "tgUserId": str(tg_user_id)},
                headers={"x-feed-secret": _secret(), "content-type": "application/json"},
            )
            data = r.json() if r.content else {}
            if r.status_code == 200 and data.get("unlocked"):
                return True, "✅ تم تفعيل الترقية المدفوعة بنجاح! حدك اليومي أعلى الآن."
            return False, data.get("error") or "رمز الطلب غير صالح أو لم تتم الموافقة عليه بعد."
    except Exception as e:
        logger.warning("premium verify failed: %s", e)
        return False, "تعذّر التحقق من الرمز حالياً، حاول لاحقاً."


def _sync_api_url() -> str:
    return _api_url().rsplit("/verify-premium", 1)[0] + "/sync-premium"


async def sync_premium_grant(tg_user_id: int, source: str) -> None:
    """Mirrors a premium grant made outside the order-code flow (e.g. a
    Telegram Stars payment, handled entirely locally via
    store.set_premium()) into the site's media_premium_users table, so it's
    visible outside this bot process -- the admin panel, and any future
    mini-app feature that checks premium status (owner concern, 2026-09-26).
    Best-effort only: the local grant already happened and must not depend
    on this call succeeding."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(
                _sync_api_url(),
                json={"tgUserId": str(tg_user_id), "source": source},
                headers={"x-feed-secret": _secret(), "content-type": "application/json"},
            )
    except Exception as e:
        logger.warning("premium sync failed: %s", e)


# Each engine keeps its own store, and the front door handles a Stars payment itself (it writes media_premium_users on the site).
# Before a limit is decided, the engine asks the site once every few minutes whether this member is premium there.
_premium_cache: dict[int, tuple[float, bool]] = {}
PREMIUM_CACHE_SECONDS = 300


async def refresh_premium(store, user_id: int, bot=None, archive_channel_id: str | None = None) -> bool:
    """True when this member is premium, locally or on the site. Never raises; a site that can't be reached keeps the local answer."""
    if store.is_premium(user_id):
        return True
    import time
    now = time.time()
    hit = _premium_cache.get(user_id)
    if hit and now - hit[0] < PREMIUM_CACHE_SECONDS:
        return hit[1]
    premium = False
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(_sync_api_url(), params={"user_id": str(user_id)}, headers={"x-feed-secret": _secret()})
            if r.status_code == 200:
                premium = bool((r.json() or {}).get("premium"))
            else:
                return False
    except Exception as e:
        logger.info("premium check on the site failed: %s", e)
        return False
    _premium_cache[user_id] = (now, premium)
    if premium:
        store.set_premium(user_id, "site")
        if bot is not None and archive_channel_id:
            from services.store import persist
            await persist(bot, archive_channel_id, force=True)
    return premium
