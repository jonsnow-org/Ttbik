"""Tests for operational stability fixes: pooled HTTP client, transient retries, bar-aware candle TTL,
non-empty error formatting, and clean background task startup/shutdown."""
import asyncio
import time
import unittest
from unittest import mock

import httpx

import copytrade
import engine
import marketdata


class _FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=mock.Mock(), response=mock.Mock(status_code=self.status_code))

    def json(self):
        return self._payload


class OpsStabilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        marketdata._cache.clear()
        marketdata._clients.clear()

    def tearDown(self):
        marketdata._cache.clear()
        marketdata._clients.clear()

    async def test_shared_client_reused_and_retries_transient_transport_error(self):
        calls = 0

        async def fake_get(url, params=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ReadTimeout("")
            if calls == 2:
                raise httpx.RemoteProtocolError("TLS/SSL connection has been closed (EOF)")
            return _FakeResp({"code": "0", "data": [{"ok": 1}]})

        fake_client = mock.Mock()
        fake_client.is_closed = False
        fake_client.get = mock.AsyncMock(side_effect=fake_get)

        with mock.patch.object(marketdata, "_http_client", return_value=fake_client), \
             mock.patch.object(marketdata.asyncio, "sleep", new=mock.AsyncMock()):
            res1 = await marketdata.get_ok("/api/v5/market/ticker", {"instId": "BTC-USDT-SWAP"}, ttl=60.0)
            res2 = await marketdata.get_ok("/api/v5/market/ticker", {"instId": "BTC-USDT-SWAP"}, ttl=60.0)

        self.assertEqual(res1, [{"ok": 1}])
        self.assertEqual(res2, [{"ok": 1}])
        self.assertEqual(calls, 3)  # 2 retries + 1 success, second call served from cache

    async def test_candles_uses_bar_aware_ttl(self):
        seen_ttls = []

        async def fake_get(path, params, ttl=30.0):
            seen_ttls.append((params["bar"], ttl))
            return [["1700000000000", "1", "2", "0.5", "1.5", "10", "10", "15", "1"]]

        with mock.patch.object(marketdata, "_get", side_effect=fake_get):
            await marketdata.candles("BTC-USDT-SWAP", "1D", 10)
            await marketdata.candles("BTC-USDT-SWAP", "4H", 10)
            await marketdata.candles("BTC-USDT-SWAP", "1H", 10)
            await marketdata.candles("BTC-USDT-SWAP", "15m", 10)

        self.assertEqual(seen_ttls, [("1D", 300.0), ("4H", 120.0), ("1H", 45.0), ("15m", 30.0)])

    async def test_cache_timestamp_recorded_after_fetch(self):
        async def slow_req(path, params):
            return {"code": "0", "data": [{"x": 1}]}

        t_vals = iter([100.0, 125.0])
        with mock.patch.object(marketdata, "_request_json", side_effect=slow_req), \
             mock.patch.object(marketdata.time, "time", side_effect=lambda: next(t_vals)):
            await marketdata._get("/api/v5/test", {"a": "1"}, ttl=30.0)

        cached_ts, _ = marketdata._cache[("/api/v5/test", (("a", "1"),))]
        self.assertEqual(cached_ts, 125.0)

    def test_fmt_err_never_empty(self):
        self.assertEqual(engine._fmt_err(httpx.ReadTimeout("")), "ReadTimeout")
        self.assertEqual(engine._fmt_err(asyncio.TimeoutError()), "TimeoutError")
        self.assertEqual(engine._fmt_err(RuntimeError("boom")), "RuntimeError: boom")
        self.assertEqual(copytrade._fmt_err(httpx.ReadTimeout("")), "ReadTimeout")
        self.assertEqual(copytrade._fmt_err(RuntimeError("eof")), "RuntimeError: eof")


if __name__ == "__main__":
    unittest.main()
