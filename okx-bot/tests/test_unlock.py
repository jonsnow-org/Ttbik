import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import engine
import marketdata
import risk
import unlock
from marketdata import Candle
from store import Store
from test_engine import FakeMD, Notes, make_user

DAY = unlock.DAY
NOW = 20_000 * DAY + 3_600_000          # 01:00 UTC of a fixed day


def paper(n, ret):
    return [{"sym": "ARB", "ret": ret, "opened_day": 1} for _ in range(n)]


def doc(share_insiders=1.0, amount=10.0, ts=NOW // 1000 + 3 * 86_400):
    return {"documentedData": {"data": [{"data": [{"timestamp": NOW // 1000 - 30 * 86_400, "unlocked": 100.0}]}]},
            "metadata": {"unlockEvents": [{"timestamp": ts, "cliffAllocations": [
                {"amount": amount * share_insiders, "category": "insiders"},
                {"amount": amount * (1 - share_insiders), "category": "airdrop"}]}]}}


class RuleTests(unittest.TestCase):
    def test_only_large_insider_cliffs_qualify(self):
        self.assertEqual(len(unlock.parse_events(doc(), "ARB", NOW)), 1)
        self.assertEqual(unlock.parse_events(doc(amount=4.0), "ARB", NOW), [])
        self.assertEqual(unlock.parse_events(doc(share_insiders=0.4), "ARB", NOW), [])

    def test_entry_is_three_days_before_and_never_doubled(self):
        event = {"sym": "ARB", "day": NOW // DAY + 3}
        self.assertEqual(len(unlock.due({"events": [event, dict(event)]}, NOW)), 1)
        self.assertEqual(unlock.due({"events": [event], "trades": [{"sym": "ARB"}]}, NOW), [])
        self.assertEqual(unlock.due({"events": [event]}, NOW + DAY), [])

    def test_activation_needs_enough_profitable_paper_trades(self):
        self.assertFalse(unlock.ready({"trades": paper(14, 0.05)}))
        self.assertTrue(unlock.ready({"trades": paper(15, 0.05)}))
        self.assertFalse(unlock.ready({"trades": paper(15, -0.05)}))
        self.assertFalse(unlock.ready({"trades": paper(10, 0.05) + paper(10, -0.05)}))

    def test_it_switches_itself_off_when_results_turn(self):
        self.assertFalse(unlock.ready({"trades": paper(15, 0.05) + paper(20, -0.05)}))

    def test_real_entries_only_after_activation_on_the_entry_day(self):
        today = NOW // DAY
        open_trade = {"sym": "ARB", "entry": 1.0, "opened_day": today, "ret": None}
        book = {"fetched": NOW // 1000, "trades": paper(15, 0.05) + [open_trade]}
        sig = unlock.signals(book, NOW)[0]
        self.assertEqual((sig.inst, sig.side, round(sig.stop, 2)), ("ARB-USDT-SWAP", "short", 1.3))
        self.assertEqual(unlock.signals(book, NOW + DAY), [])
        self.assertEqual(unlock.signals({**book, "trades": [open_trade]}, NOW), [])
        self.assertEqual(unlock.signals({**book, "fetched": 0}, NOW), [])


class PaperAndOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_paper_book_opens_then_closes_with_fees(self):
        md = FakeMD()
        md.px["ARB-USDT-SWAP"] = 1.0
        state = {"fetched": NOW // 1000, "events": [{"sym": "ARB", "day": NOW // DAY + 3}]}
        await unlock.update_paper(state, md, NOW)
        self.assertIsNone(state["trades"][0]["ret"])
        md.px["ARB-USDT-SWAP"] = 0.9
        await unlock.update_paper(state, md, NOW + unlock.HOLD_DAYS * DAY)
        self.assertAlmostEqual(state["trades"][0]["ret"], 0.1 - unlock.ROUND_TRIP)

    async def test_paper_stop_is_a_loss(self):
        md = FakeMD()
        md.px["ARB-USDT-SWAP"] = 1.0
        md.c[("ARB-USDT-SWAP", "1H")] = [Candle(NOW + 3_600_000, 1.1, 1.4, 1.0, 1.2, 1.0)]
        state = {"trades": [{"sym": "ARB", "entry": 1.0, "opened_day": NOW // DAY, "opened_ts": NOW, "ret": None}]}
        await unlock.update_paper(state, md, NOW + DAY)
        self.assertAlmostEqual(state["trades"][0]["ret"], -0.3 - unlock.ROUND_TRIP)

    async def test_paper_account_opens_a_small_unleveraged_short(self):
        store, md, notes = Store(Path(tempfile.mkdtemp()) / "u.sqlite3"), FakeMD(), Notes()
        make_user(store, 1, 70.0, "auto")
        md.px["ARB-USDT-SWAP"] = 1.0
        now = int(time.time() * 1000)
        today = now // DAY
        unlock.save(store, {"fetched": now // 1000, "trades": paper(15, 0.05)
                            + [{"sym": "ARB", "entry": 1.0, "opened_day": today, "ret": None}]})
        await engine._open_unlock(store, md, notes, store.user(1), False, [], 0.0, now)
        pos = store.open_positions(1)
        self.assertEqual([(p["strategy"], p["side"]) for p in pos], [("unlock", "short")])
        self.assertAlmostEqual(pos[0]["stop"], 1.3)
        self.assertLessEqual(risk.trade_risk_amount(pos[0]["notional"], 1.0, 1.3), 70.0 * unlock.MIN_CONTRACT_RISK)

    def test_no_leverage_and_own_slot_limit(self):
        self.assertFalse(risk.unlock_order_allowed(2, [], 4)[0])
        self.assertFalse(risk.unlock_order_allowed(1, [{"strategy": "unlock"}] * 4, 4)[0])
        self.assertTrue(risk.unlock_order_allowed(1, [], 4)[0])
        self.assertIsNone(risk.lock_rule("unlock", "short"))
