"""The owner's own sites wake sham-restarter.yml (owner 2026-12-25: with GitHub hosting off, the Sham 1 runner that woke it every 15 minutes is gone)."""
import importlib.util
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("host_wake_under_test", HERE / "host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class Api:
    def __init__(self, codes):
        self.codes, self.seen = list(codes), []

    def __call__(self, req, timeout=0):
        self.seen.append((req.full_url, json.loads(req.data)))
        code = self.codes.pop(0)
        if code != 204:
            raise urllib.error.HTTPError(req.full_url, code, "no", {}, None)
        return io.BytesIO(b"")


class WakeRestarter(unittest.TestCase):
    def setUp(self):
        os.environ["GITHUB_TOKEN"] = "t"

    def tearDown(self):
        os.environ.pop("GITHUB_TOKEN", None)

    def test_workflow_dispatch_first(self):
        api = Api([204])
        self.assertEqual(host.wake_restarter(api), "workflow_dispatch")
        self.assertTrue(api.seen[0][0].endswith("/actions/workflows/sham-restarter.yml/dispatches"))
        self.assertEqual(len(api.seen), 1)

    def test_contents_only_token_uses_repository_dispatch(self):
        api = Api([403, 204])
        self.assertEqual(host.wake_restarter(api), "repository_dispatch")
        self.assertEqual(api.seen[1][1], {"event_type": "sham-tick"})

    def test_both_refused_is_reported_not_raised(self):
        self.assertEqual(host.wake_restarter(Api([403, 404])), "failed (repository_dispatch HTTP 404)")

    def test_no_token(self):
        os.environ.pop("GITHUB_TOKEN", None)
        self.assertEqual(host.wake_restarter(Api([])), "no GITHUB_TOKEN")

    def test_restarter_listens_for_the_tick(self):
        wf = (HERE.parent.parent / ".github/workflows/sham-restarter.yml").read_text()
        self.assertIn("repository_dispatch:", wf)
        self.assertIn("types: [sham-tick]", wf)


if __name__ == "__main__":
    unittest.main()
