import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import ai as ai_mod  # noqa: E402
from services.subtitles import sample_for_ai, summarize_points  # noqa: E402


class SampleTests(unittest.TestCase):
    def test_short_text_is_kept(self):
        self.assertEqual(sample_for_ai("  hello   world "), "hello world")

    def test_long_text_is_sampled_from_start_middle_and_end(self):
        text = ("ابتداء " * 400) + ("وسط " * 400) + ("ختام " * 400)
        out = sample_for_ai(text, limit=1000)
        self.assertLessEqual(len(out), 1100)
        self.assertIn("ابتداء", out)
        self.assertIn("وسط", out)
        self.assertIn("ختام", out)

    def test_fallback_summary_still_works(self):
        pts = summarize_points("هذه جملة طويلة بما يكفي للاختيار منها. وهذه جملة ثانية طويلة بما يكفي أيضا. وهذه جملة ثالثة طويلة بما يكفي كذلك.", 3)
        self.assertTrue(pts)


class _Resp:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data or {}

    def json(self):
        return self._data


class AiSummaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_secret_or_no_text_means_none_without_a_call(self):
        with mock.patch.object(ai_mod, "_secret", return_value=""):
            self.assertEqual(await ai_mod.ai_summary("t", "نص", 1), (None, None))
        with mock.patch.object(ai_mod, "_secret", return_value="s"):
            self.assertEqual(await ai_mod.ai_summary("t", "   ", 1), (None, None))

    async def _run(self, responses):
        calls = []

        class _Client:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, json=None, headers=None):
                calls.append((url, headers.get("x-feed-secret")))
                r = responses.pop(0)
                if isinstance(r, Exception):
                    raise r
                return r

        with mock.patch.object(ai_mod, "_secret", return_value="s"), \
             mock.patch.object(ai_mod, "_site_bases", return_value=["https://a", "https://b"]), \
             mock.patch.object(ai_mod.httpx, "AsyncClient", _Client):
            out = await ai_mod.ai_summary("t", "نص كافٍ للتلخيص", 7)
        return out, calls

    async def test_returns_the_text_from_the_first_address(self):
        out, calls = await self._run([_Resp(200, {"text": " • نقطة "})])
        self.assertEqual(out, ("• نقطة", None))
        self.assertEqual(calls, [("https://a/api/media-ai", "s")])

    async def test_next_address_is_tried_after_a_failure(self):
        out, calls = await self._run([RuntimeError("down"), _Resp(200, {"text": "ok"})])
        self.assertEqual(out, ("ok", None))
        self.assertEqual(len(calls), 2)

    async def test_switched_off_or_over_the_allowance_stops_at_once(self):
        for code in (403, 429):
            out, calls = await self._run([_Resp(code)])
            self.assertEqual(out, (None, "limit" if code == 429 else "off"))
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
