import json
import unittest
from pathlib import Path

from prepare import is_ready, no_episode_reason, select_episode


class EpisodeQueueTests(unittest.TestCase):
    def setUp(self):
        self.episodes = [
            {"id": 1, "title": "public tool"},
            {"id": 2, "needs": "znbt"},
            {"id": 3, "needs": "platform"},
        ]

    def test_selects_next_unrendered_unrestricted_episode(self):
        self.assertEqual(select_episode(self.episodes, set())["id"], 1)

    def test_waits_for_znbt_launch_and_platform_open_state(self):
        self.assertFalse(is_ready(self.episodes[1], launched=False, opened=False))
        self.assertTrue(is_ready(self.episodes[1], launched=True, opened=False))
        self.assertFalse(is_ready(self.episodes[2], launched=True, opened=False))
        self.assertTrue(is_ready(self.episodes[2], launched=True, opened=True))
        self.assertIsNone(select_episode(self.episodes[1:], set(), launched=False, opened=False))
        self.assertEqual(select_episode(self.episodes[1:], set(), launched=True)["id"], 2)
        self.assertEqual(select_episode(self.episodes[1:], {2}, launched=True, opened=True)["id"], 3)

    def test_queue_exhaustion_is_explicit(self):
        self.assertIsNone(select_episode(self.episodes, {1, 2, 3}))
        reason = no_episode_reason(self.episodes, {1, 2, 3})
        self.assertIn("QUEUE_EXHAUSTED", reason)

    def test_blocked_queue_is_not_mistaken_for_exhaustion(self):
        reason = no_episode_reason(self.episodes[1:], set(), launched=False, opened=False)
        self.assertIn("NO_READY_EPISODE", reason)
        self.assertIn("2, 3", reason)


    def test_daily_queue_refill_keeps_three_ready_existing_tools(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episodes = catalog["episodes"]
        ids = [int(item["id"]) for item in episodes]
        self.assertEqual(len(ids), len(set(ids)))

        by_id = {int(item["id"]): item for item in episodes}
        invoice = by_id[20]
        analytics = by_id[21]
        logo = by_id[22]
        margin = by_id[23]
        self.assertTrue(all(is_ready(item) for item in (invoice, analytics, logo, margin)))
        self.assertEqual(invoice["path"], "/free-tools/invoice-generator")
        self.assertEqual(len(invoice["input"].splitlines()), 11)
        self.assertEqual(analytics["path"], "/free-tools/behavior-analytics")
        self.assertEqual(analytics["input"], "")
        self.assertEqual(logo["path"], "/free-tools/logo-generator")
        self.assertEqual(len(logo["input"].splitlines()), 2)
        self.assertEqual(margin["path"], "/free-tools/profit-margin")
        self.assertEqual(margin["input"].splitlines(), ["40", "100", "1200", "50"])
        self.assertTrue(margin["hook"].strip())
        self.assertTrue(margin["script"].strip())
        self.assertTrue(margin["caption"].strip())
        self.assertEqual(margin["brand"], "شام AI")
        self.assertEqual(margin["ctaTitle"], "احسب هامشك")
        self.assertFalse(margin["home"])

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        page = (repo_root / "src/app/free-tools/profit-margin/page.tsx").read_text(encoding="utf-8")
        calculator = (repo_root / "src/app/free-tools/profit-margin/ProfitMarginCalculator.tsx").read_text(encoding="utf-8")
        self.assertIn('href: "/free-tools/profit-margin"', free_tools)
        self.assertIn('toolMeta("profit-margin"', page)
        self.assertIn('import ProfitMarginCalculator from "./ProfitMarginCalculator";', page)
        self.assertIn("marginPct", calculator)
        self.assertIn("markupPct", calculator)
        self.assertIn("breakEvenUnits", calculator)
        self.assertIn("النتائج تقريبية ولا تغني عن محاسبة مهنية", calculator)

        done = set(range(1, 21))
        self.assertEqual(select_episode(episodes, done)["id"], 21)
        self.assertEqual(select_episode(episodes, done | {21})["id"], 22)
        self.assertEqual(select_episode(episodes, done | {21, 22})["id"], 23)

    def test_forced_episode_preserves_explicit_rerender_behavior(self):
        self.assertEqual(select_episode(self.episodes, {1, 2, 3}, forced_id="2")["id"], 2)
        self.assertIn("FORCED_EPISODE_NOT_FOUND", no_episode_reason(self.episodes, set(), forced_id="99"))


if __name__ == "__main__":
    unittest.main()
