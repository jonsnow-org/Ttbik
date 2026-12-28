import sys
import types
import unittest
from unittest import mock

from services.pending import CALLBACK_MAX_BYTES, PendingRequests, split_callback, with_token

ACTIONS = ("dl_720", "dl_480", "dl_360", "dl_audio", "dl_voice", "dl_summary", "dl_cancel")


def _keyboards_module():
    """keyboards.py with a stand-in for python-telegram-bot when it isn't installed here."""
    try:
        import telegram  # noqa: F401
    except ImportError:
        fake = types.ModuleType("telegram")

        class Button:
            def __init__(self, text, callback_data=None, **kw):
                self.text, self.callback_data = text, callback_data

        class Markup:
            def __init__(self, rows):
                self.inline_keyboard = rows

        for name in ("ReplyKeyboardMarkup", "KeyboardButton", "WebAppInfo", "MenuButtonWebApp", "MenuButtonDefault"):
            setattr(fake, name, type(name, (), {"__init__": lambda self, *a, **k: None}))
        fake.InlineKeyboardButton, fake.InlineKeyboardMarkup = Button, Markup
        sys.modules["telegram"] = fake
    import importlib
    import keyboards
    return importlib.reload(keyboards)


class PendingTokenTests(unittest.TestCase):
    def test_callback_data_fits_telegram_limit(self):
        p = PendingRequests()
        tok = p.add(1, "https://youtu.be/a")
        for action in ACTIONS:
            self.assertLessEqual(len(with_token(action, tok).encode()), CALLBACK_MAX_BYTES)

    def test_keyboard_buttons_carry_token_within_limit(self):
        kb = _keyboards_module().quality_keyboard(show_summary=True, token="ab12cd34")
        datas = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertEqual(len(datas), 7)
        for d in datas:
            self.assertTrue(d.endswith(":ab12cd34"), d)
            self.assertLessEqual(len(d.encode()), CALLBACK_MAX_BYTES)
        old = _keyboards_module().quality_keyboard()
        self.assertIn("dl_720", [b.callback_data for row in old.inline_keyboard for b in row])

    def test_old_message_buttons_keep_their_own_link(self):
        p = PendingRequests()
        first = p.add(7, "https://youtu.be/first", {"title": "A"})
        p.add(7, "https://youtu.be/second", {"title": "B"})
        self.assertEqual(p.get(7, first), ("https://youtu.be/first", {"title": "A"}))
        # buttons from before tokens existed fall back to the newest link
        self.assertEqual(p.get(7, None)[0], "https://youtu.be/second")

    def test_token_of_another_user_or_expired(self):
        p = PendingRequests(ttl=60)
        tok = p.add(1, "https://youtu.be/a")
        self.assertEqual(p.get(2, tok), (None, {}))
        with mock.patch("services.pending.time.time", return_value=10**12):
            self.assertEqual(p.get(1, tok), (None, {}))
        self.assertEqual(p.get(3, None), (None, {}))

    def test_drop_and_bound(self):
        p = PendingRequests(max_tokens=3)
        toks = [p.add(1, f"https://youtu.be/{i}") for i in range(5)]
        self.assertEqual(p.get(1, toks[0]), (None, {}))
        self.assertEqual(p.get(1, toks[4])[0], "https://youtu.be/4")
        p.drop(1, toks[4])
        self.assertEqual(p.get(1, toks[4]), (None, {}))

    def test_split_callback(self):
        self.assertEqual(split_callback("dl_720:ab12cd34"), ("dl_720", "ab12cd34"))
        self.assertEqual(split_callback("dl_720"), ("dl_720", None))
        self.assertEqual(split_callback("dl_720:"), ("dl_720", None))


if __name__ == "__main__":
    unittest.main()
