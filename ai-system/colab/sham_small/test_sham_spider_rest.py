import queue
import threading
import time
import unittest

import sham_spider


class Rest(unittest.TestCase):
    def test_a_dry_source_is_not_asked_by_every_worker_at_once(self):
        inside, most, lock = [0], [0], threading.Lock()

        def dry(rng):
            with lock:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.05)
            with lock:
                inside[0] -= 1
            return []

        src = sham_spider.SourceState("dry", "text", dry)
        spider = sham_spider.Spider([src], sham_spider.Seen(), queue.Queue(), {"text": 1.0}, workers=14).start()
        time.sleep(1.0)
        spider.stop()
        self.assertLessEqual(most[0], sham_spider.MAX_BUSY)
        self.assertLess(src.rest_until - time.time(), 200)      # it sleeps for a minute or two, not an hour


if __name__ == "__main__":
    unittest.main()
