"""Payments round 2026-12-25: a member the site knows as premium (front door Stars payment) is premium on every engine, and the grant is saved at once."""
import asyncio
import sys
import types
import unittest
from unittest import mock

from services import premium
from services.store import Store


class _Resp:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class _Client:
    answer = _Resp(200, {"ok": True, "premium": True})
    calls = 0

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, params=None, headers=None):
        _Client.calls += 1
        assert url.endswith("/api/media-bot/sync-premium")
        return _Client.answer


class PremiumSyncTest(unittest.TestCase):
    def setUp(self):
        premium._premium_cache.clear()
        _Client.calls = 0

    def run_(self, coro):
        return asyncio.new_event_loop().run_until_complete(coro)

    def test_site_premium_is_granted_locally_and_saved(self):
        st = Store()
        saved = []
        fake_store_mod = types.SimpleNamespace(persist=lambda bot, ch, force=False: _record(saved, force))
        _Client.answer = _Resp(200, {"ok": True, "premium": True})
        with mock.patch.object(premium.httpx, "AsyncClient", _Client), mock.patch.dict(sys.modules, {"services.store": fake_store_mod}):
            self.assertTrue(self.run_(premium.refresh_premium(st, 42, bot=object(), archive_channel_id="-100")))
        self.assertTrue(st.is_premium(42))
        self.assertEqual(saved, [True])

    def test_local_premium_needs_no_call_and_site_no_is_cached(self):
        st = Store()
        st.set_premium(7, "stars")
        with mock.patch.object(premium.httpx, "AsyncClient", _Client):
            self.assertTrue(self.run_(premium.refresh_premium(st, 7)))
            self.assertEqual(_Client.calls, 0)
            _Client.answer = _Resp(200, {"ok": True, "premium": False})
            self.assertFalse(self.run_(premium.refresh_premium(Store(), 8)))
            self.assertFalse(self.run_(premium.refresh_premium(Store(), 8)))
        self.assertEqual(_Client.calls, 1)

    def test_site_unreachable_keeps_local_answer(self):
        class Boom(_Client):
            async def get(self, *a, **k):
                raise RuntimeError("down")
        with mock.patch.object(premium.httpx, "AsyncClient", Boom):
            self.assertFalse(self.run_(premium.refresh_premium(Store(), 9)))


async def _record(saved, force):
    saved.append(force)


if __name__ == "__main__":
    unittest.main()
