import unittest
from types import SimpleNamespace

import engine
import risk


class StretchSizingTests(unittest.IsolatedAsyncioTestCase):
    FLAT = [100.0] * 120

    def test_near_the_average_keeps_full_size(self):
        self.assertEqual(risk.stretch_scale("long", self.FLAT), 1.0)

    def test_chasing_in_the_signal_direction_halves_the_size(self):
        self.assertEqual(risk.stretch_scale("long", self.FLAT + [120.0]), 0.5)
        self.assertEqual(risk.stretch_scale("short", self.FLAT + [80.0]), 0.5)

    def test_far_against_the_signal_is_not_chasing(self):
        self.assertEqual(risk.stretch_scale("short", self.FLAT + [120.0]), 1.0)
        self.assertEqual(risk.stretch_scale("long", self.FLAT + [80.0]), 1.0)

    def test_short_history_keeps_full_size(self):
        self.assertEqual(risk.stretch_scale("long", [100.0] * 10 + [200.0]), 1.0)

    async def test_missing_data_and_other_methods_keep_full_size(self):
        async def broken(*args):
            raise RuntimeError("down")

        md = SimpleNamespace(candles=broken)
        sig = SimpleNamespace(inst="BTC-USDT-SWAP", side="long")
        self.assertEqual(await engine._stretch_scale(md, SimpleNamespace(id="trend"), sig), 1.0)
        self.assertEqual(await engine._stretch_scale(md, SimpleNamespace(id="grid"), sig), 1.0)
