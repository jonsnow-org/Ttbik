"""A host gives up a published address that no longer reaches its app (live 2026-12-19: Qalam's quick tunnel died behind a READY record)."""
import importlib.util
import io
import sys
import unittest
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("host_reach_under_test", HERE / "host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def raising(exc):
    def f(*a, **k):
        raise exc
    return f


class PublicReachable(unittest.TestCase):
    def test_answer_is_alive(self):
        self.assertTrue(host.public_reachable("https://x.example", lambda *a, **k: io.BytesIO(b"{}")))

    def test_app_401_is_alive(self):
        self.assertTrue(host.public_reachable("https://x.example", raising(urllib.error.HTTPError("u", 401, "no", {}, None))))

    def test_cloudflare_530_is_dead(self):
        self.assertFalse(host.public_reachable("https://x.example", raising(urllib.error.HTTPError("u", 530, "tunnel", {}, None))))

    def test_no_answer_is_dead(self):
        self.assertFalse(host.public_reachable("https://x.example", raising(OSError("refused"))))

    def test_empty_url_is_not_judged(self):
        self.assertTrue(host.public_reachable("", raising(OSError("x"))))


if __name__ == "__main__":
    unittest.main()
