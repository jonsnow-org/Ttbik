import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import intelligence, marketdata, ws_feed
from store import Store

INST = "BTC-USDT-SWAP"


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def books(bid, bid_sz, ask, ask_sz, inst=INST):
    return json.dumps({"arg": {"channel": "books5", "instId": inst},
                       "data": [{"bids": [[str(bid), str(bid_sz), "0", "1"]], "asks": [[str(ask), str(ask_sz), "0", "1"]]}]})


def trades(*rows, inst=INST):
    return json.dumps({"arg": {"channel": "trades", "instId": inst}, "data": [{"side": s, "sz": str(z)} for s, z in rows]})


def feed(clock):
    f = ws_feed.Feed([INST], clock=clock)
    f.connected = True
    return f


class MathTests(unittest.TestCase):
    def test_book_imbalance_microprice_and_spread(self):
        x = ws_feed.book_features([["99", "3"], ["98", "3"]], [["101", "1"], ["102", "1"]])
        self.assertAlmostEqual(x["obi"], 0.5)
        self.assertAlmostEqual(x["microprice"], (99 * 1 + 101 * 3) / 4)
        self.assertAlmostEqual(x["spread_bps"], 200.0)
        self.assertIsNone(ws_feed.book_features([], []))
        self.assertIsNone(ws_feed.book_features([["101", "1"]], [["99", "1"]]))          # crossed

    def test_order_flow_imbalance_matches_the_rest_definition(self):
        clock = Clock()
        f = feed(clock)
        tops = [(100, 5, 101, 5), (100, 8, 101, 5), (100.5, 2, 101, 1), (100, 4, 100.8, 6)]
        for bid, bs, ask, as_ in tops:
            f.handle(books(bid, bs, ask, as_))
            clock.t += 1
        self.assertAlmostEqual(f.snapshot(INST)["ofi_1m"], marketdata.order_flow_imbalance(tops))

    def test_cvd_taker_ratio_and_windows(self):
        clock = Clock()
        f = feed(clock)
        f.handle(books(100, 1, 101, 1))
        f.handle(trades(("sell", 10)))
        clock.t += 120
        f.handle(trades(("buy", 3), ("sell", 1), ("bogus", 9)))
        f.handle(books(100, 1, 101, 1))
        s = f.snapshot(INST)
        self.assertEqual((s["cvd_1m"], s["cvd_5m"], s["trades_1m"]), (2.0, -8.0, 2))
        self.assertAlmostEqual(s["taker_buy_ratio_1m"], 0.75)

    def test_ring_buffer_is_bounded(self):
        clock = Clock()
        f = feed(clock)
        for _ in range(ws_feed.WINDOW_S * 2):
            f.handle(trades(("buy", 1)))
            clock.t += 1
        self.assertEqual(len(f.data[INST].buckets), ws_feed.WINDOW_S)
        self.assertEqual(len(ws_feed.Feed([f"C{i}" for i in range(100)]).instruments), ws_feed.MAX_INSTRUMENTS)

    def test_junk_is_ignored_and_stale_or_disconnected_gives_none(self):
        clock = Clock()
        f = feed(clock)
        for junk in ("pong", "not json", "{}", '{"event":"subscribe","arg":{"channel":"books5","instId":"BTC-USDT-SWAP"}}',
                     books(100, 1, 101, 1, inst="OTHER")):
            self.assertIsNone(f.handle(junk))
        f.handle(books(100, 1, 101, 1))
        self.assertIsNotNone(f.snapshot(INST))
        clock.t += ws_feed.STALE_S + 1
        self.assertIsNone(f.snapshot(INST))
        f.handle(books(100, 1, 101, 1))
        f.connected = False
        self.assertIsNone(f.snapshot(INST))


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_values_override_rest_and_missing_feed_leaves_rest_untouched(self):
        rest = {"spread_pct": 0.001, "book_imbalance_10bps": 0.1, "taker_buy_ratio": 0.5}
        self.assertIs(intelligence.apply_live(rest, None), rest)
        live = {"spread_bps": 2.0, "obi": -0.4, "microprice": 1.0, "history_s": 120, "trades_5m": 200,
                "taker_buy_ratio_5m": 0.7, "ofi_1m": 0.3, "cvd_1m": 1, "cvd_5m": 2, "cvd_15m": 3}
        out = intelligence.apply_live(rest, live)
        self.assertEqual((out["spread_pct"], out["book_imbalance_10bps"], out["taker_buy_ratio"], out["order_flow_imbalance"]),
                         (0.0002, -0.4, 0.7, 0.3))
        young = intelligence.apply_live(rest, {**live, "history_s": 5})
        self.assertEqual(young["taker_buy_ratio"], 0.5)

    async def test_rest_flow_polls_are_skipped_only_when_the_feed_has_them(self):
        paths = []

        async def get_ok(path, params, ttl=0):
            paths.append(path)
            raise RuntimeError("offline")

        with mock.patch.object(marketdata, "get_ok", get_ok):
            await marketdata.microstructure_context(INST)
            self.assertIn("/api/v5/market/trades", paths)
            paths.clear()
            await marketdata.microstructure_context(INST, {"history_s": 120, "trades_5m": 99, "taker_buy_ratio_5m": 0.5, "ofi_1m": 0.1})
            self.assertNotIn("/api/v5/market/trades", paths)
            self.assertNotIn("/api/v5/market/books", paths)

    def test_module_snapshot_is_none_without_a_running_feed(self):
        self.assertIsNone(ws_feed.snapshot(INST))


class Conn:
    def __init__(self, frames):
        self.frames, self.sent, self.closed = list(frames), [], False

    async def write_message(self, message):
        self.sent.append(message)

    async def read_message(self):
        return self.frames.pop(0) if self.frames else None

    def close(self):
        self.closed = True


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_subscribes_reads_and_reconnects_with_backoff(self):
        conns, attempts, delays = [], [], []

        async def connect(url):
            attempts.append(url)
            if len(attempts) in (1, 2, 3):
                raise OSError("down")
            conns.append(Conn([books(100, 1, 101, 1)]))
            return conns[-1]

        f = ws_feed.Feed([INST], connect=connect)

        async def sleep(seconds):
            delays.append(seconds)
            if len(delays) == 5:
                f.stop()

        with self.assertLogs("ws_feed", "INFO") as logs:
            await f.run(sleep=sleep)
        warnings = [r for r in logs.records if r.levelname == "WARNING"]
        self.assertEqual(len(warnings), 1)                            # three identical failures, one warning
        self.assertTrue(any("recovered after 3" in line for line in logs.output))
        self.assertEqual(delays, [1.0, 2.0, 4.0, 1.0, 1.0])           # backoff grows, resets after data
        ops = json.loads(conns[0].sent[0])
        self.assertEqual({a["channel"] for a in ops["args"]}, {"books5", "trades"})
        self.assertTrue(conns[0].closed)
        self.assertFalse(f.connected)

    def test_snapshots_are_recorded_at_most_every_interval(self):
        clock = Clock()
        f = feed(clock)
        f.handle(books(100, 1, 101, 1))
        store = Store(Path(tempfile.mkdtemp()) / "t.sqlite3")
        self.assertEqual(f.record(store, int(clock.t * 1000)), 1)
        self.assertEqual(f.record(store, int(clock.t * 1000) + 1000), 0)
        (row,) = store.research_snapshots("microstructure")
        self.assertEqual(row["payload"]["obi"], 0.0)


if __name__ == "__main__":
    unittest.main()
