"""An agent step nobody waits for any more stops at its next token and frees its slot (live 2026-12-30)."""
import threading
import time
import unittest

import sham_gguf


def check_deadline_stops_only_the_thread_and_block_that_set_it():
    sham_gguf.check_deadline()                       # no limit: nothing happens
    with sham_gguf.deadline(0.01):
        time.sleep(0.02)
        try:
            sham_gguf.check_deadline()
            raise AssertionError("not stopped")
        except TimeoutError:
            pass
        seen = []
        t = threading.Thread(target=lambda: (sham_gguf.check_deadline(), seen.append(1)))
        t.start(); t.join()
        assert seen == [1]                           # another request's thread is not limited
    sham_gguf.check_deadline()                       # lifted with the block


class DeadlineTest(unittest.TestCase):
    def test_deadline_stops_only_the_thread_and_block_that_set_it(self):
        check_deadline_stops_only_the_thread_and_block_that_set_it()


if __name__ == "__main__":
    unittest.main()
