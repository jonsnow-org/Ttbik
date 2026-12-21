import unittest
from unittest.mock import AsyncMock

from streaming import DraftStream


class DraftStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_chat_updates_same_draft_and_suppresses_duplicates(self):
        bot = type("Bot", (), {})()
        bot.send_message_draft = AsyncMock(return_value=True)
        chat = type("Chat", (), {"id": 123, "type": "private"})()
        stream = DraftStream(bot, chat)
        await stream.update("Loading")
        await stream.update("Loading prices")
        await stream.update("Loading prices")
        self.assertEqual(bot.send_message_draft.await_count, 2)
        first, second = bot.send_message_draft.await_args_list
        self.assertEqual(first.kwargs["chat_id"], 123)
        self.assertEqual(first.kwargs["draft_id"], second.kwargs["draft_id"])
        self.assertEqual(second.kwargs["text"], "Loading prices")


    async def test_missing_bot_context_disables_draft_but_is_safe(self):
        chat = type("Chat", (), {"id": 123, "type": "private"})()
        stream = DraftStream(None, chat)
        await stream.update("Progress")
        self.assertFalse(stream.enabled)

    async def test_non_private_chat_skips_draft_api(self):
        bot = type("Bot", (), {})()
        bot.send_message_draft = AsyncMock(return_value=True)
        chat = type("Chat", (), {"id": -100, "type": "supergroup"})()
        await DraftStream(bot, chat).update("Progress")
        bot.send_message_draft.assert_not_awaited()

    async def test_draft_error_disables_stream_without_raising(self):
        bot = type("Bot", (), {})()
        bot.send_message_draft = AsyncMock(side_effect=RuntimeError("unsupported"))
        chat = type("Chat", (), {"id": 123, "type": "private"})()
        stream = DraftStream(bot, chat)
        await stream.update("Progress")
        self.assertFalse(stream.enabled)

    async def test_draft_text_is_capped_at_telegram_limit(self):
        bot = type("Bot", (), {})()
        bot.send_message_draft = AsyncMock(return_value=True)
        chat = type("Chat", (), {"id": 123, "type": "private"})()
        stream = DraftStream(bot, chat)
        await stream.update("x" * 5000)
        self.assertEqual(len(bot.send_message_draft.await_args.kwargs["text"]), 4096)


if __name__ == "__main__":
    unittest.main()
