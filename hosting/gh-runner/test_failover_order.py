"""Failover order of Sham Pro (owner 2026-12-17): the Lightning Studio (run "oracle") is the primary host, a GitHub runner the warm fallback."""
import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("host_failover_under_test", HERE / "host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class FailoverOrder(unittest.TestCase):
    def test_runner_is_the_fallback_of_sham_pro_by_default(self):
        self.assertEqual(host.RUNNER_FIRST, set())
        self.assertTrue(host.runner_standby("shampro", False, False, set(), {"shampro"}))

    def test_qalam_also_gets_a_warm_runner_fallback_by_default(self):
        src = (HERE / "host.py").read_text(encoding="utf-8")
        self.assertIn('"HOST_RUNNER_STANDBY", "shampro,qalam"', src)
        self.assertTrue(host.runner_standby("qalam", False, False, set(), {"shampro", "qalam"}))

    def test_lightning_host_and_spaces_are_never_the_fallback(self):
        self.assertFalse(host.runner_standby("shampro", True, False, set(), {"shampro"}))
        self.assertFalse(host.runner_standby("shampro", False, True, set(), {"shampro"}))

    def test_old_runner_first_order_can_be_restored(self):
        self.assertFalse(host.runner_standby("shampro", False, False, {"shampro"}, {"shampro"}))

    def test_other_models_keep_their_order(self):
        self.assertFalse(host.runner_standby("sham1", False, False, set(), {"shampro"}))

    def test_fresh_ready_lightning_record_is_kept(self):
        self.assertTrue(host.primary_holds({"run": "oracle", "phase": "ready", "t": 1000}, 1000 + 60))

    def test_runner_takes_over_when_lightning_is_silent_or_not_ready(self):
        self.assertFalse(host.primary_holds({"run": "oracle", "phase": "ready", "t": 1000}, 1000 + host.PRIMARY_FRESH_S + 1))
        self.assertFalse(host.primary_holds({"run": "oracle", "phase": "booting", "t": 1000}, 1010))
        self.assertFalse(host.primary_holds({"run": "oracle", "phase": "unreachable:URLError::", "t": 1000}, 1010))

    def test_a_runner_record_is_not_a_primary_record(self):
        self.assertFalse(host.primary_holds({"run": "49942040336", "phase": "ready", "t": 1000}, 1010))
        self.assertFalse(host.primary_holds({"run": "oracle", "phase": "ready", "t": "x"}, 1010))

    def test_fallback_takes_the_record_from_a_restarting_studio(self):
        # live 2026-12-18 01:31-01:37: the Studio restarted (newer "started"), loaded for 6 minutes, and the runner never stepped in
        cur = {"run": "oracle", "phase": "loading", "t": 2000, "started": 1900}
        self.assertFalse(host.newer_host_owns(cur, 2030, "50191324550", 1000, True))

    def test_a_newer_host_still_keeps_its_record_otherwise(self):
        self.assertTrue(host.newer_host_owns({"run": "oracle", "phase": "loading", "t": 2000, "started": 1900}, 2030, "1", 1000, False))
        self.assertTrue(host.newer_host_owns({"run": "oracle", "phase": "ready", "t": 2000, "started": 1900}, 2030, "1", 1000, True))
        self.assertTrue(host.newer_host_owns({"run": "777", "phase": "booting", "t": 2000, "started": 1900}, 2030, "1", 1000, True))
        self.assertFalse(host.newer_host_owns({"run": "777", "phase": "ready", "t": 2000, "started": 900}, 2030, "1", 1000, True))
        self.assertFalse(host.newer_host_owns({"run": "777", "phase": "ready", "t": 1000, "started": 1900}, 2030, "1", 1000, True))


if __name__ == "__main__":
    unittest.main()
