"""Telegram live draft streaming for responses assembled asynchronously.

Drafts are temporary previews. Update them while gathering data, then send the final
response through the normal sendMessage API so it remains persisted in the chat.
"""
from __future__ import annotations

import logging
import secrets

log = logging.getLogger("telegram-stream")


class DraftStream:
    def __init__(self, bot, chat):
        self.bot = bot
        self.chat_id = getattr(chat, "id", None)
        self.enabled = bool(bot is not None and chat and getattr(chat, "type", None) == "private" and self.chat_id is not None)
        self.draft_id = secrets.randbelow(2_147_483_646) + 1
        self.last_text: str | None = None

    async def update(self, text: str) -> None:
        if not self.enabled or not text or text == self.last_text:
            return
        draft = text[:4096]
        try:
            await self.bot.send_message_draft(chat_id=self.chat_id, draft_id=self.draft_id, text=draft)
            self.last_text = draft
        except Exception as exc:  # a draft failure must not block the persistent reply
            self.enabled = False
            log.debug("Telegram draft unavailable; falling back to final message: %s", exc)


def make_draft_stream(bot, chat) -> DraftStream:
    """Create one draft stream per response; groups/channels safely use ordinary replies."""
    return DraftStream(bot, chat)
