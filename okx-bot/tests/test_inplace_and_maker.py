"""Tests for:
1. All three Auto sub-modes (auto_smart, auto, auto1x) reaching EVERY method without excluding any strategy.
2. In-place strategy fixes (breakout4h, momentum4h_wide, breakout1h; AltBreakout4H preserved).
3. Safe maker-first post-only limit entry with market fallback (SL attached, idempotent clOrdId, zero double-fill).
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import engine
import okx_client
import regime
import resmom
import risk
from store import Store
from strategies import REGISTRY
from test_spotgrid import MD


class ThreeAutoSubModesCoverageTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_three_auto_submodes_reach_every_method(self):
        self.assertEqual(regime.AUTO_HELD, ())
        now_ms = int(time.time() * 1000)
        btc_up = MD(now_ms, btc_up=True).btc
        btc_down = MD(now_ms, btc_up=False).btc

        # Verify all three sub-modes are recognized as Auto
        for submode in ("auto_smart", "auto", "auto1x"):
            self.assertTrue(engine.is_auto({"strategy": submode}), submode)

        # Build full decisions across uptrend + downtrend so both long/spot sleeves and short grid are exercised
        all_methods = set(REGISTRY) | {"patient", "spotgrid"}
        for submode in ("auto_smart", "auto", "auto1x"):
            reached = set()
            for btc in (btc_up, btc_down):
                d = regime.choose(
                    btc, 1, 1, 1, 1, 1,
                    indicator_signals=1, breakout_signals=1, volume_signals=1,
                    momentum_x_signals=1, trend_x_signals=1, breakout_alt_signals=1,
                    deepdip_signals=1, wgrid_signals=1, breakout_fast_signals=1,
                )
                d = regime.with_expansion(d, [s for s in risk.EXPANSION_METHODS if s not in regime.AUTO_HELD])
                store = Store(Path(tempfile.mkdtemp()) / f"{submode}.sqlite3")
                eff_mode = engine.smart_mode(d) if submode == "auto_smart" else submode
                u = {"tg_id": 42, "amount": 1000.0, "strategy": eff_mode}
                acct_d = await engine.auto_decision_for_account(store, None, d, {}, u, [], False, now_ms)
                reached.update(acct_d.strategies)
            self.assertEqual(all_methods - reached, set(), f"submode {submode} missed methods")
            # Residual momentum sleeve is also eligible in all three Auto sub-modes on OKX
            self.assertTrue(engine._resmom_on(42), submode)

        # No-leverage sub-mode keeps every method at 1x rather than dropping it
        self.assertEqual(engine.grid_leverage({"strategy": "auto1x"}), 1)


class InPlaceStrategyFixTests(unittest.TestCase):
    def test_scarce_signal_methods_get_first_access_to_auto_capacity(self):
        ordered = engine._auto_signal_order(
            ["trend", "copy", "deepdip", "momentum4h"],
            {"trend": [1, 2, 3, 4], "copy": [1, 2], "deepdip": [1], "momentum4h": [1, 2, 3]},
        )
        self.assertEqual(ordered, ["deepdip", "copy", "momentum4h", "trend"])

    def test_consumed_signal_bars_do_not_count_as_available_opportunities(self):
        class SeenStore:
            def seen(self, uid, strategy, inst, bar_ts):
                return inst.endswith("-SEEN")

        def signal(strategy, inst, ts):
            return engine.Signal(strategy, inst, "long", 100.0, 95.0, None, "test", ts)

        ordered = engine._auto_signal_order(
            ["trend", "deepdip"],
            {"trend": [signal("trend", "TREND-FRESH", 1)],
             "deepdip": [signal("deepdip", "DEEPDIP-SEEN", 1)]},
            SeenStore(), 7,
        )
        self.assertEqual(ordered, ["trend", "deepdip"])


    def test_inplace_parameters_match_validated_research(self):
        b4h = REGISTRY["breakout4h"]
        balt = REGISTRY["breakout_alt"]
        m4w = REGISTRY["momentum4h_wide"]
        b1h = REGISTRY["breakout1h"]
        self.assertEqual((b4h.EMA_N, b4h.STOP_K, b4h.TRAIL_K), (200, 3.0, 6.0))
        self.assertEqual((balt.EMA_N, balt.STOP_K, balt.TRAIL_K), (50, 2.0, 6.0))
        self.assertEqual((m4w.ADX_MIN, m4w.EMA_N, m4w.STOP_K, m4w.TRAIL_K), (25.0, 200, 4.0, 5.0))
        self.assertEqual((b1h.STOP_K, b1h.TRAIL_K, b1h.ADX_MIN, b1h.VOL_X), (4.0, 6.0, 22.0, 1.3))


class MakerFirstExecutionTests(unittest.IsolatedAsyncioTestCase):
    def test_post_only_args_attach_exchange_stop_and_idempotent_id(self):
        args = okx_client.build_post_only_args("BTC-USDT-SWAP", "long", 1.0, 50000.12, 48000.0, None, 0.1, "net_mode", "abc123")
        self.assertIn("--ordType", args)
        self.assertEqual(args[args.index("--ordType") + 1], "post_only")
        self.assertIn("--slTriggerPx", args)
        self.assertIn("--slOrdPx=-1", args)
        self.assertIn("--clOrdId", args)
        m_id = okx_client.maker_cl_ord_id("a" * 32)
        self.assertEqual(len(m_id), 32)
        self.assertNotEqual(m_id, "a" * 32)

    async def test_maker_fill_skips_market_fallback(self):
        with mock.patch.object(okx_client, "place_post_only", new=mock.AsyncMock(return_value={"ordId": "m1"})) as p_po, \
             mock.patch.object(okx_client, "order_details", new=mock.AsyncMock(return_value={"ordId": "m1", "state": "filled", "accFillSz": "1"})), \
             mock.patch.object(okx_client, "place_market", new=mock.AsyncMock()) as p_mkt:
            res = await okx_client.place_maker_first(1, "BTC-USDT-SWAP", "long", 1.0, 50000.0, 48000.0, None, 0.1, "net_mode", cl_ord_id="a" * 32, wait_s=0)
        self.assertEqual(res["ordId"], "m1")
        p_po.assert_awaited_once()
        p_mkt.assert_not_awaited()

    async def test_maker_immediate_rejection_falls_back_to_market(self):
        with mock.patch.object(okx_client, "place_post_only", new=mock.AsyncMock(side_effect=okx_client.OkxError("51008 post_only rejected"))), \
             mock.patch.object(okx_client, "place_market", new=mock.AsyncMock(return_value={"ordId": "mkt1"})) as p_mkt:
            res = await okx_client.place_maker_first(1, "BTC-USDT-SWAP", "long", 1.0, 50000.0, 48000.0, None, 0.1, "net_mode", cl_ord_id="a" * 32, wait_s=0)
        self.assertEqual(res["ordId"], "mkt1")
        p_mkt.assert_awaited_once()

    async def test_maker_unfilled_cancels_then_falls_back_to_market(self):
        details = mock.AsyncMock(side_effect=[
            {"ordId": "m1", "state": "live", "accFillSz": "0"},
            {"ordId": "m1", "state": "canceled", "accFillSz": "0"},
        ])
        with mock.patch.object(okx_client, "place_post_only", new=mock.AsyncMock(return_value={"ordId": "m1"})), \
             mock.patch.object(okx_client, "order_details", new=details), \
             mock.patch.object(okx_client, "cancel_order", new=mock.AsyncMock()) as p_cxl, \
             mock.patch.object(okx_client, "place_market", new=mock.AsyncMock(return_value={"ordId": "mkt2"})) as p_mkt:
            res = await okx_client.place_maker_first(1, "BTC-USDT-SWAP", "short", 1.0, 50000.0, 52000.0, None, 0.1, "net_mode", cl_ord_id="b" * 32, wait_s=0)
        self.assertEqual(res["ordId"], "mkt2")
        p_cxl.assert_awaited_once()
        p_mkt.assert_awaited_once()

    async def test_maker_partial_fill_never_double_fills_with_market(self):
        details = mock.AsyncMock(side_effect=[
            {"ordId": "m1", "state": "partially_filled", "accFillSz": "0.5"},
            {"ordId": "m1", "state": "canceled", "accFillSz": "0.5"},
        ])
        with mock.patch.object(okx_client, "place_post_only", new=mock.AsyncMock(return_value={"ordId": "m1"})), \
             mock.patch.object(okx_client, "order_details", new=details), \
             mock.patch.object(okx_client, "cancel_order", new=mock.AsyncMock()) as p_cxl, \
             mock.patch.object(okx_client, "place_market", new=mock.AsyncMock()) as p_mkt:
            res = await okx_client.place_maker_first(1, "BTC-USDT-SWAP", "long", 1.0, 50000.0, 48000.0, None, 0.1, "net_mode", cl_ord_id="c" * 32, wait_s=0)
        self.assertEqual(res["accFillSz"], "0.5")
        p_cxl.assert_awaited_once()
        p_mkt.assert_not_awaited()

    async def test_maker_transient_error_raises_without_market_fallback(self):
        with mock.patch.object(okx_client, "place_post_only", new=mock.AsyncMock(side_effect=okx_client.TransientOkxError("timeout"))), \
             mock.patch.object(okx_client, "place_market", new=mock.AsyncMock()) as p_mkt:
            with self.assertRaises(okx_client.TransientOkxError):
                await okx_client.place_maker_first(1, "BTC-USDT-SWAP", "long", 1.0, 50000.0, 48000.0, None, 0.1, "net_mode", cl_ord_id="d" * 32, wait_s=0)
        p_mkt.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()


class MakerOrderRecoveryTests(unittest.IsolatedAsyncioTestCase):
    PENDING = {"inst": "BTC-USDT-SWAP", "cl_ord_id": "a" * 32, "maker_cl_ord_id": "a" * 31 + "m"}

    async def _lookup(self, orders):
        async def details(uid, inst, cl_ord_id=None, ord_id=None):
            if cl_ord_id not in orders:
                raise okx_client.OkxError("51603 order does not exist")
            return orders[cl_ord_id]
        with mock.patch.object(engine.okx, "order_details", details):
            return await engine._lookup_entry_order(1, self.PENDING)

    async def test_resting_maker_order_is_found_when_no_market_order_exists(self):
        row = await self._lookup({self.PENDING["maker_cl_ord_id"]: {"ordId": "7", "state": "live"}})
        self.assertEqual(row["ordId"], "7")

    async def test_market_fallback_wins_when_it_exists(self):
        row = await self._lookup({self.PENDING["cl_ord_id"]: {"ordId": "9", "state": "filled"},
                                  self.PENDING["maker_cl_ord_id"]: {"ordId": "7", "state": "canceled"}})
        self.assertEqual(row["ordId"], "9")

    async def test_empty_canceled_maker_keeps_the_grace_period(self):
        row = await self._lookup({self.PENDING["maker_cl_ord_id"]: {"ordId": "7", "state": "canceled", "accFillSz": "0"}})
        self.assertTrue(engine._order_missing(details=row))
