import asyncio
import unittest

import copytrade
import okx_client


def row(entry, mark, side="long"):
    return {"instId": "BTC-USDT-SWAP", "openAvgPx": str(entry), "markPx": str(mark), "posSide": side, "subPos": "1"}


class OpenLossTests(unittest.TestCase):
    def test_a_trader_holding_deep_losers_is_rejected(self):
        self.assertTrue(copytrade.holds_losers(0.064, 300, [row(100, 44)] * 66))

    def test_small_open_losses_and_no_positions_are_accepted(self):
        self.assertFalse(copytrade.holds_losers(0.032, 135, [row(100, 98)] * 10))
        self.assertFalse(copytrade.holds_losers(0.02, 50, []))

    def test_open_losses_that_erase_the_average_are_rejected(self):
        self.assertTrue(copytrade.holds_losers(0.006, 15, [row(100, 93)] * 20))

    def test_a_short_in_loss_counts_as_a_loss(self):
        self.assertTrue(copytrade.holds_losers(0.03, 20, [row(100, 120, "short")]))


class CliLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_more_than_the_limit_run_at_once(self):
        running, peak = 0, 0

        async def fake(*_):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.02)
            running -= 1
            return 0, "[]", ""
        saved, okx_client._exec_now = okx_client._exec_now, fake
        try:
            await asyncio.gather(*(okx_client._exec(["okx"], n) for n in range(8)))
        finally:
            okx_client._exec_now = saved
        self.assertEqual(peak, okx_client.MAX_CLI_PROCESSES)
