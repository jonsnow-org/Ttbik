"""Per-user notification switches. Safety messages (stops, loss limits, login, order problems) are never muted."""
from __future__ import annotations

CATEGORIES = ("trades", "signals", "digest", "reports")


def muted(store, uid: int, cat: str) -> bool:
    return store.meta_get(f"mute:{int(uid)}:{cat}") == "1"


def toggle(store, uid: int, cat: str) -> bool:
    """Flip one switch and return True when the category is now on."""
    on = muted(store, uid, cat)
    store.meta_set(f"mute:{int(uid)}:{cat}", "" if on else "1")
    return on


def gated(store, notify, cat: str):
    """A notifier that stays silent for users who switched this category off."""
    async def send(uid, text):
        if not muted(store, uid, cat):
            await notify(uid, text)
    return send
