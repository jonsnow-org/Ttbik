import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import config, engine, signals_feed
from marketdata import Candle
from store import Store

H = 3_600_000


def trend_candles(start=100.0, step=0.004, n=100, vol=1.0, accel=0.04):
    cs, p = [], start
    for i in range(n):
        o, p = p, p * (1 + step * (1 + accel * i))
        cs.append(Candle(i * H, o, max(o, p) * (1 + vol / 1000), min(o, p) * (1 - vol / 1000), p, 1e6))
    return cs


class FakeMD:
    def __init__(self, cs, price=None): self.cs, self.price = cs, price
    async def candles(self, inst, bar, n=100): return self.cs
    async def last_price(self, inst): return self.price or self.cs[-1].c
    async def instrument(self, inst): return {"ctVal": 1.0, "minSz": 0.01, "lotSz": 0.01, "tickSz": 0.01}


class CardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.st = Store(Path(tempfile.mkdtemp()) / "s.sqlite3")
        self.st.set(1, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION, lang="ar", amount=100.0, paused=1)
        self.sent = []
        signals_feed._cache.update(ts=0.0, cards=[])

    async def notify(self, uid, text): self.sent.append(text)

    def test_uptrend_scores_strong_buy_and_downtrend_strong_sell(self):
        up = signals_feed.card_from("BTC-USDT-SWAP", trend_candles(step=0.004))
        base = trend_candles(step=0.004)
        top = 2 * max(c.h for c in base)
        mirror = [Candle(c.ts, top - c.o, top - c.l, top - c.h, top - c.c, c.vq) for c in base]   # absolute mirror image
        dn = signals_feed.card_from("BTC-USDT-SWAP", mirror)
        self.assertGreaterEqual(up.score, 4); self.assertEqual(up.label, "strong_buy"); self.assertEqual(up.side, "long")
        self.assertLessEqual(dn.score, -4); self.assertEqual(dn.label, "strong_sell")

    def test_flat_market_gives_no_card(self):
        flat = [Candle(i * H, 100, 100.01, 99.99, 100, 1e6) for i in range(100)]
        self.assertIsNone(signals_feed.card_from("XAU-USDT-SWAP", flat))
        self.assertIsNone(signals_feed.card_from("XAU-USDT-SWAP", flat[:30]))

    def test_levels_are_on_the_right_side_with_2r_target(self):
        s, tp = signals_feed.trade_levels(100.0, 0.5, "long")
        self.assertLess(s, 100); self.assertAlmostEqual((tp - 100) / (100 - s), 2.0)
        s, tp = signals_feed.trade_levels(100.0, 10.0, "short")           # huge ATR is clamped to 4%
        self.assertAlmostEqual(s, 104.0); self.assertAlmostEqual(tp, 92.0)

    async def test_open_from_card_paper_trade_has_stop_and_limits(self):
        md = FakeMD(trend_candles())
        px = md.cs[-1].c
        res = await engine.open_from_card(self.st, md, self.notify, 1, "BTC-USDT-SWAP", "long", px, 0.5)
        self.assertEqual(res, "ok")
        p = self.st.open_positions(1)[0]
        self.assertEqual((p["strategy"], p["mode"], p["side"]), ("manual", "paper", "long"))
        self.assertLess(p["stop"], px); self.assertTrue(p["tp"] > px)
        self.assertLessEqual(p["notional"] * abs(px - p["stop"]) / px, 100 * 0.015 + 1e-6)      # loss at stop within risk rules
        self.assertEqual(await engine.open_from_card(self.st, md, self.notify, 1, "BTC-USDT-SWAP", "long", px, 0.5), "already_open")

    async def test_stale_card_and_missing_amount_are_refused(self):
        md = FakeMD(trend_candles())
        px = md.cs[-1].c
        self.assertEqual(await engine.open_from_card(self.st, md, self.notify, 1, "ETH-USDT-SWAP", "long", px * 0.98, 0.5), "stale")
        self.st.set(2, consent_ts=1, consent_ver=config.DISCLAIMER_VERSION)
        self.assertEqual(await engine.open_from_card(self.st, md, self.notify, 2, "ETH-USDT-SWAP", "long", px, 0.5), "need_amount")
        self.assertEqual(self.st.open_positions(2), [])

    async def test_non_listed_instrument_is_blocked(self):
        md = FakeMD(trend_candles())
        res = await engine.open_from_card(self.st, md, self.notify, 1, "SCAM-USDT-SWAP", "long", md.cs[-1].c, 0.5)
        self.assertEqual(res, "blocked"); self.assertEqual(self.st.open_positions(1), [])

    async def test_card_trade_is_managed_even_when_user_is_paused(self):
        md = FakeMD(trend_candles())
        px = md.cs[-1].c
        await engine.open_from_card(self.st, md, self.notify, 1, "BTC-USDT-SWAP", "long", px, 0.5)
        p = self.st.open_positions(1)[0]
        crash = FakeMD([Candle(int(time.time() * 1000) + H, px, px, p["stop"] * 0.9, p["stop"] * 0.9, 1e6)] * 3, price=p["stop"] * 0.9)
        await engine.manage_card_trades(self.st, crash, self.notify, set())
        self.assertEqual(self.st.open_positions(1), [])
        self.assertLess(self.st.closed_positions(1)[0]["pnl"], 0)

    async def test_feed_tick_spacing_daily_cap_quiet_hours_and_toggle(self):
        md = FakeMD(trend_candles())
        sent = []
        self.st.set(1, feed_on=1)                                                              # alerts are opt-in
        async def send(uid, card, idx): sent.append((uid, card.inst))
        noon = 1_800_000_000 - (1_800_000_000 % 86400) + 12 * 3600
        self.assertEqual(await engine.feed_tick(self.st, send, md, noon), 1)
        self.assertEqual(await engine.feed_tick(self.st, send, md, noon + 600), 0)             # within 3 hours
        self.assertEqual(await engine.feed_tick(self.st, send, md, noon + 4 * 3600), 1)       # spaced; another instrument (not the same twice in a row)
        self.assertNotEqual(sent[0][1], sent[1][1])
        night = noon + 11 * 3600                                                               # 23:00 UTC
        signals_feed._cache.update(ts=0.0)
        self.assertEqual(await engine.feed_tick(self.st, send, md, night), 0)
        self.st.set(1, feed_on=0)
        self.assertEqual(await engine.feed_tick(self.st, send, md, noon + 9 * 3600), 0)


if __name__ == "__main__":
    unittest.main()
