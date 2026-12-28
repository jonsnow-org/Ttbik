"""Links waiting for a quality choice.

Every link a person sends gets a short token; the quality buttons under that message carry it
(callback data "dl_720:<token>"), so tapping the buttons of an older message downloads that
message's link and not the newest one. Buttons from before tokens existed ("dl_720") still
work through the per-user "last link" fallback.
"""

from __future__ import annotations

import secrets
import time
from typing import Any

PENDING_TTL = 6 * 3600       # buttons older than this answer "انتهت صلاحية الطلب"
_MAX_TOKENS = 3000           # memory bound; the oldest go first
CALLBACK_MAX_BYTES = 64      # Telegram's limit for callback_data


class PendingRequests:
    def __init__(self, ttl: float = PENDING_TTL, max_tokens: int = _MAX_TOKENS) -> None:
        self.ttl = ttl
        self.max_tokens = max_tokens
        self._by_token: dict[str, dict[str, Any]] = {}
        self._last_by_user: dict[int, str] = {}

    def _prune(self, now: float) -> None:
        for tok in [t for t, v in self._by_token.items() if now - v["ts"] > self.ttl]:
            self._by_token.pop(tok, None)
        while len(self._by_token) > self.max_tokens:
            self._by_token.pop(next(iter(self._by_token)))

    def add(self, user_id: int, url: str, meta: dict[str, Any] | None = None) -> str:
        now = time.time()
        self._prune(now)
        tok = secrets.token_hex(4)
        while tok in self._by_token:
            tok = secrets.token_hex(4)
        self._by_token[tok] = {"uid": user_id, "url": url, "meta": dict(meta or {}), "ts": now}
        self._last_by_user[user_id] = tok
        return tok

    def get(self, user_id: int, token: str | None) -> tuple[str | None, dict[str, Any]]:
        """(url, meta) for this button; (None, {}) when it expired or belongs to someone else."""
        if not token:
            token = self._last_by_user.get(user_id)
            if not token:
                return None, {}
        entry = self._by_token.get(token)
        if not entry or entry["uid"] != user_id or time.time() - entry["ts"] > self.ttl:
            return None, {}
        return entry["url"], entry["meta"]

    def drop(self, user_id: int, token: str | None) -> None:
        if not token:
            token = self._last_by_user.get(user_id)
        if not token:
            return
        entry = self._by_token.get(token)
        if entry and entry["uid"] == user_id:
            self._by_token.pop(token, None)
        if self._last_by_user.get(user_id) == token:
            self._last_by_user.pop(user_id, None)


def split_callback(data: str) -> tuple[str, str | None]:
    """"dl_720:ab12cd34" -> ("dl_720", "ab12cd34"); "dl_720" -> ("dl_720", None)."""
    action, sep, token = (data or "").partition(":")
    return action, (token or None) if sep else None


def with_token(action: str, token: str | None) -> str:
    return f"{action}:{token}" if token else action
