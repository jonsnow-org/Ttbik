"""The 3-hourly lineage watch must never again end a GitHub host with nobody to restart it (live 2026-12-13: Sham Pro went dark after exactly 3 h)."""
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("host_under_test", HERE / "host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class Exited(BaseException):      # like os._exit: not swallowed by `except Exception`
    pass


class InlineThread:
    def __init__(self, target, daemon=True):
        self.target = target

    def start(self):
        try:
            self.target()
        except StopIteration:
            pass


class LineageWatch(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(host, k) for k in ("head_published", "dispatch_successor", "time", "threading", "os", "ORACLE", "BODY_STAMP", "log", "SUCCESSOR_SENT")}
        self.logs, self.dispatched, self.exits = [], [], []
        host.log = lambda m: self.logs.append(m)
        host.BODY_STAMP = "sham-pro-body-4b-q40@x"
        host.SUCCESSOR_SENT = False
        self.assets = Path(tempfile.mkdtemp())
        sleeps = {"n": 0}

        class T:
            @staticmethod
            def sleep(_s):
                sleeps["n"] += 1
                if sleeps["n"] > 2:
                    raise StopIteration          # leave the endless loop after two rounds

        host.time = T
        host.threading = type("TH", (), {"Thread": InlineThread})
        fake_os = type("O", (), {"environ": os.environ, "_exit": staticmethod(lambda c: self.exits.append(c) or (_ for _ in ()).throw(Exited()))})
        host.os = fake_os
        os.environ.pop("SHAM_PRO_TLDM", None)

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(host, k, v)
        os.environ.pop("SHAM_PRO_TLDM", None)

    def run_watch(self, oracle, at_boot, later):
        """at_boot: is the head published when the host starts; later: is it published by the first check (3 h on)."""
        host.ORACLE = oracle
        state = {"p": at_boot}
        host.head_published = lambda d: state["p"]
        plain_sleep = host.time.sleep

        def sleep(s):
            state["p"] = later          # the first sleep is the 3 hours; what is published has changed when the check runs
            plain_sleep(s)
        host.time = type("T2", (), {"sleep": staticmethod(sleep)})
        host.dispatch_successor = lambda: self.dispatched.append(1)
        os.environ["SHAM_PRO_TLDM"] = "1"
        try:
            host.lineage_watch(self.assets, interval_s=1)
        except Exited:
            pass

    def test_nothing_is_watched_when_the_head_is_not_served(self):
        host.head_published = lambda d: True
        host.lineage_watch(self.assets, interval_s=1)          # SHAM_PRO_TLDM unset
        self.assertEqual((self.exits, self.dispatched), ([], []))
        self.assertTrue(any("watch off" in m for m in self.logs))

    def test_a_head_already_published_at_boot_never_restarts_the_host(self):
        self.run_watch(False, True, True)                        # published at boot and still published later
        self.assertEqual((self.exits, self.dispatched), ([], []))

    def test_a_github_host_dispatches_its_successor_instead_of_exiting(self):
        self.run_watch(False, False, True)                      # not at boot, published later
        self.assertEqual(self.exits, [])
        self.assertEqual(len(self.dispatched), 1)

    def test_the_oracle_host_exits_for_its_cron_to_restart_it(self):
        self.run_watch(True, False, True)
        self.assertEqual(self.exits, [0])
        self.assertEqual(self.dispatched, [])

    def test_a_successor_is_never_dispatched_twice(self):
        calls = []

        def fake_sh(cmd, check=False):
            calls.append(cmd)

        host.sh = fake_sh
        self.saved["sh"] = None
        host.ORACLE = False
        real = self.saved["dispatch_successor"]
        real()
        real()
        self.assertEqual(len([c for c in calls if "workflow run" in c]), 1)


if __name__ == "__main__":
    unittest.main()
