import json
import time
import unittest

import training_watch as W


class _Status:
    def __init__(self, s):
        self.status = s


class _Api:
    def kernels_status(self, slug):
        return _Status({"a/ok": "RUNNING", "a/dead": "ERROR"}[slug])

    def kernels_logs(self, slug):
        return json.dumps([{"data": "api_key=abcdefabcdefabcdef\n"}, {"data": "AssertionError: training failed\n"}])


class Watch(unittest.TestCase):
    def test_a_failed_notebook_shows_the_end_of_its_log_without_secrets(self):
        out = []
        self.assertEqual(W.notebooks(_Api(), ["a/ok", "a/dead"], out.append), 1)
        text = "\n".join(out)
        self.assertIn("⚠ dead: ERROR", text)
        self.assertIn("training failed", text)
        self.assertNotIn("abcdefabcdef", text)

    def test_a_stale_round_and_a_host_that_is_not_ready_are_flagged(self):
        out = []
        old = json.dumps({"t": time.time() - 90000, "decision": "trained", "loss_after": {"ar": 1.0}}).encode()
        self.assertEqual(W.qalam_round(lambda u: old, out.append), 1)
        self.assertEqual(W.hosts(lambda u: json.dumps({"phase": "loading", "t": time.time()}).encode(), out.append), 2)

    def test_a_failed_round_run_is_flagged(self):
        out = []
        failed = json.dumps({"workflow_runs": [{"id": 1, "conclusion": "failure", "created_at": "x"}]}).encode()
        self.assertEqual(W.qalam_run(lambda u: failed, out.append), 1)
        self.assertIn("⚠ qalam round run 1", out[0])


if __name__ == "__main__":
    unittest.main()
