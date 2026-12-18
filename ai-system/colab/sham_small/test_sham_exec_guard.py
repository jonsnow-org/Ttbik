"""sham_exec_guard: commands the user names run for real; a claimed output without a tool call is refused. Offline."""
import unittest

import sham_exec_guard as g


class ExecGuardTest(unittest.TestCase):
    def test_selftest(self):
        g._selftest()


if __name__ == "__main__":
    unittest.main()
