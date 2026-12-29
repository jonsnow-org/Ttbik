import asyncio
import unittest
from types import SimpleNamespace as NS

import bot


class PerUserProcessorTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_slow_user_does_not_delay_others_but_keeps_own_order(self):
        processor, seen, gate = bot.PerUserProcessor(), [], asyncio.Event()

        async def handle(name, wait=None):
            if wait:
                await wait.wait()
            seen.append(name)

        def update(uid):
            return NS(effective_user=NS(id=uid))

        tasks = [asyncio.create_task(processor.process_update(update(1), handle("slow", gate))),
                 asyncio.create_task(processor.process_update(update(1), handle("same user next"))),
                 asyncio.create_task(processor.process_update(update(2), handle("other user")))]
        await asyncio.sleep(0.05)
        self.assertEqual(seen, ["other user"])
        gate.set()
        await asyncio.gather(*tasks)
        self.assertEqual(seen, ["other user", "slow", "same user next"])


class SlowExchangeStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_answers_while_the_exchange_hangs(self):
        from test_bot_handlers import CTX, HandlerTests, t, upd
        case = HandlerTests("test_strategy_screen_lists_all_with_honest_text")
        case.setUp()
        await case.consent()
        bot.S().set(case.uid, connected=1)
        hang = asyncio.Event()

        async def stuck(uid):
            await hang.wait()
        saved = (bot.okx.usdt_balance, bot.okx.open_positions, bot.STATUS_WAIT_S)
        bot.okx.usdt_balance, bot.okx.open_positions, bot.STATUS_WAIT_S = stuck, stuck, 0.05
        try:
            await asyncio.wait_for(bot.cmd_status(upd(case.uid, case.out), CTX), 5)
            self.assertIn(t("ar", "status_slow"), case.out[-1][0])
        finally:
            hang.set()
            await asyncio.sleep(0)
            bot.okx.usdt_balance, bot.okx.open_positions, bot.STATUS_WAIT_S = saved
