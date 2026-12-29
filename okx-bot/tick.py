"""One-shot engine tick for hosts that sleep (run it from a scheduler every minute/hour): `python tick.py`.
Hosts that stay awake do not need this: bot.py runs the same engine in a background loop."""
import asyncio
import logging

from telegram import Bot

import config
import engine
from store import Store


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    store = Store(config.DATA_DIR / "bot.sqlite3")
    async with Bot(config.TOKEN) as bot:
        async def notify(uid, text):
            try:
                await bot.send_message(uid, text)
            except Exception:
                logging.warning("notify %s failed", uid)
        n = await engine.tick(store, notify)
        # A scheduled one-shot process exits immediately after main tick work.
        # Flush only after every existing position has already been managed.
        await engine.await_forward_paper()
        await engine.resmom.flush()
        print(f"tick done, users processed: {n}")


if __name__ == "__main__":
    asyncio.run(main())
