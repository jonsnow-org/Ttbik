import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config  # noqa: E402
import manual  # noqa: E402
import patient  # noqa: E402
import prefs  # noqa: E402
from store import Store  # noqa: E402
from strategies.base import Signal  # noqa: E402
from marketdata import Candle  # noqa: E402
from tests.test_engine import FakeMD, Notes, make_user  # noqa: E402


class MD:
    px = 100.0

    async def last_price(self, inst):
        return self.px

    async def candles(self, inst, bar, n=100):
        return []


async def quiet(*_):
    return None


def make_store(uid=7, strategy="manual"):
    s = Store(Path(tempfile.mkdtemp()) / "m.db")
    s.user(uid)
    s.set(uid, strategy=strategy, amount=100.0, consent_ver=config.DISCLAIMER_VERSION, lang="ar", mode="paper")
    return s


class ManualCards(unittest.TestCase):
    def test_every_strategy_is_sent_once_and_only_to_manual_users(self):
        s = make_store()
        s.user(8)
        s.set(8, strategy="auto", amount=100.0, consent_ver=config.DISCLAIMER_VERSION)
        got = []

        async def send(uid, sig):
            got.append((uid, sig.strategy))
        sigs = {sid: [Signal(sid, "BTC-USDT-SWAP", "short" if sid == "grid" else "long", 100, 90, None, "r:0.1:5", 1)]
                for sid in manual.SIGNAL_STRATEGIES}
        for _ in range(2):
            asyncio.run(manual.push(s, MD(), send, sigs, 1, 1_800_000_000_000))
        self.assertEqual(sorted(got), sorted((7, sid) for sid in manual.SIGNAL_STRATEGIES))

    def test_tap_without_a_current_signal_is_stale(self):
        s = make_store()
        manual.LATEST.clear()
        config.DEMO_ENABLED, old = True, config.DEMO_ENABLED
        try:
            res = asyncio.run(manual.open_signal(s, MD(), quiet, 7, "trend", "BTC-USDT-SWAP", "long"))
        finally:
            config.DEMO_ENABLED = old
        self.assertEqual(res, "stale")


class Notifications(unittest.TestCase):
    def test_switch_mutes_only_that_category(self):
        s = make_store()
        got = []

        async def send(uid, text):
            got.append(text)
        self.assertFalse(prefs.toggle(s, 7, "trades"))
        asyncio.run(prefs.gated(s, send, "trades")(7, "a"))
        asyncio.run(prefs.gated(s, send, "digest")(7, "b"))
        self.assertTrue(prefs.toggle(s, 7, "trades"))
        asyncio.run(prefs.gated(s, send, "trades")(7, "c"))
        self.assertEqual(got, ["b", "c"])

    def test_muted_signals_send_no_strategy_cards(self):
        s = make_store()
        prefs.toggle(s, 7, "signals")
        got = []

        async def send(uid, sig):
            got.append(sig)
        sigs = {"trend": [Signal("trend", "BTC-USDT-SWAP", "long", 100, 90, None, "r", 1)]}
        asyncio.run(manual.push(s, MD(), send, sigs, 1, 1_800_000_000_000))
        self.assertEqual(got, [])


class ManualSelling(unittest.TestCase):
    def test_close_one_position_only_once(self):
        s = make_store()
        s.add_position(7, strategy="manual", inst="BTC-USDT-SWAP", side="long", entry=100.0, stop=90.0, tp=None,
                        notional=50.0, mode="paper", contracts=None, reason="card:trend")
        pid = s.open_positions(7)[0]["id"]
        self.assertEqual(asyncio.run(manual.close_position(s, MD(), quiet, 7, pid)), "ok")
        self.assertEqual(s.open_positions(7), [])
        self.assertEqual(asyncio.run(manual.close_position(s, MD(), quiet, 7, pid)), "gone")

    def test_another_users_position_cannot_be_closed(self):
        s = make_store()
        s.add_position(7, strategy="manual", inst="BTC-USDT-SWAP", side="long", entry=100.0, stop=90.0, tp=None,
                        notional=50.0, mode="paper", contracts=None, reason="card:trend")
        pid = s.open_positions(7)[0]["id"]
        self.assertEqual(asyncio.run(manual.close_position(s, MD(), quiet, 9, pid)), "gone")
        self.assertEqual(len(s.open_positions(7)), 1)

    def test_sell_one_patient_lot(self):
        s = make_store()
        patient.save(s, 7, "paper", {"lots": [{"id": 1, "inst": "BTC-USDT", "status": "selling", "buy_ts": 0, "cost": 10.0,
                                                "qty": 0.1, "buy_px": 100.0, "target": 102.0}],
                                      "next_id": 2, "last_buy": {}, "realized": 0.0, "closed": []})
        self.assertEqual(asyncio.run(patient.sell_lot(s, MD(), s.user(7), False, 1, 5)), "ok")
        self.assertFalse(patient.has_lots(s, 7, "paper"))


if __name__ == "__main__":
    unittest.main()


class ModeMenuTests(unittest.TestCase):
    def test_auto_menu_is_the_three_paths_and_every_method_stays_reachable(self):
        import bot
        labels = lambda kb: [b.text for row in kb.keyboard for b in row]
        auto, single = labels(bot.strategy_kb("ar")), labels(bot.single_kb("ar"))
        for sid in bot.STRATEGY_IDS:
            name = bot.t("ar", "strat_" + sid)
            self.assertEqual(name in auto, sid in bot.AUTO_MENU)
            self.assertEqual(name in single, sid not in bot.AUTO_MENU)
        self.assertEqual(bot.LABELS[bot.t("ar", "btn_single")], "grp:single")


class SpotGridCardTests(unittest.IsolatedAsyncioTestCase):
    async def test_tapped_card_buys_one_lot_only_on_a_dip_in_an_uptrend(self):
        now = 1_800_000_000_000

        class SpotMD(FakeMD):
            async def spot_instrument(self, inst):
                return {"lotSz": 0.0001, "minSz": 0.0001, "tickSz": 0.01}

        md = SpotMD()
        up = [Candle(now - (200 - i) * 86_400_000, 100 * 1.004 ** i, 100 * 1.004 ** i * 1.01,
                     100 * 1.004 ** i * 0.99, 100 * 1.004 ** i, 1000.0) for i in range(200)]
        md.c[("BTC-USDT-SWAP", "1D")] = up
        flat = [Candle(now - (120 - i) * 86_400_000, 100.0, 102.0, 98.0, 100.0, 1000.0) for i in range(120)]
        for inst in patient.COINS:
            md.c[(inst, "1D")] = flat
            md.px[inst] = 100.0
        md.px["SOL-USDT"] = 95.0
        self.assertEqual([o[0] for o in await patient.grid_offers(md)], ["SOL-USDT"])
        store = Store(Path(tempfile.mkdtemp()) / "t.db")
        make_user(store, amount=1000.0, strategy="manual")
        u = store.user(1)
        args = (store, md, Notes(), u, False, now)
        self.assertFalse(await patient.grid_buy_one(*args, "ETH-USDT", 150.0))     # no dip
        self.assertTrue(await patient.grid_buy_one(*args, "SOL-USDT", 150.0))
        self.assertFalse(await patient.grid_buy_one(*args, "SOL-USDT", 150.0))     # that level is taken
        lots = patient.load(store, 1, "paper")["lots"]
        self.assertEqual((len(lots), lots[0]["kind"], lots[0]["cost"]), (1, "grid", 9.38))


class PatientInRangeTests(unittest.TestCase):
    def test_patient_joins_auto_in_a_range_above_or_below_the_btc_average(self):
        import regime
        def series(level):
            return [Candle(i * 86_400_000, level(i), level(i) + 1.5, level(i) - 1.5, level(i), 1000.0) for i in range(200)]
        for level, expected_bias in ((lambda i: 100.0 + (1.0 if i % 2 else -1.0) + (i >= 199) * 1.0, True),
                                     (lambda i: 100.0 + (1.0 if i % 2 else -1.0) - (i >= 199) * 2.0, False)):
            btc = series(level)
            state = regime.classify_market(btc)
            self.assertEqual(state.name, "sideways")
            self.assertEqual(state.btc_bias == 1, expected_bias)
            self.assertIn("patient", regime.choose(btc, 0, 0).strategies)
