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


    def test_daily_queue_refill_keeps_at_least_three_ready_existing_tools(self):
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
        sentiment = by_id[24]
        json_workbench = by_id[25]
        percentage = by_id[26]
        self.assertTrue(all(is_ready(item) for item in (invoice, analytics, logo, margin, sentiment, json_workbench, percentage)))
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

        self.assertEqual(sentiment["path"], "/free-tools/sentiment-analyzer")
        self.assertEqual(sentiment["input"], "الخدمة ممتاز وسريع، لكن الدعم بطيء وصعب.")
        self.assertIn("قائمة كلمات", sentiment["script"])
        self.assertIn("راجع التعليقات", sentiment["script"])
        self.assertEqual(json_workbench["path"], "/free-tools/json-workbench")
        self.assertEqual(json.loads(json_workbench["input"])["name"], "متجر الندى")
        self.assertEqual(json_workbench["action"], "تحقق ونسّق JSON")
        self.assertIn("داخل المتصفح", json_workbench["script"])
        self.assertFalse(json_workbench["home"])
        self.assertEqual(percentage["path"], "/free-tools/percentage-calculator")
        self.assertEqual(percentage["input"].splitlines(), ["15", "200", "30", "120", "100", "130", "250", "20"])
        self.assertTrue(percentage["hook"].strip())
        self.assertTrue(percentage["script"].strip())
        self.assertIn("ليست نصيحة مالية", percentage["script"])
        self.assertIn("not financial advice", percentage["caption"])
        self.assertEqual(percentage["brand"], "شام AI")
        self.assertEqual(percentage["ctaTitle"], "احسب النسبة")
        self.assertFalse(percentage["home"])

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        margin_page = (repo_root / "src/app/free-tools/profit-margin/page.tsx").read_text(encoding="utf-8")
        calculator = (repo_root / "src/app/free-tools/profit-margin/ProfitMarginCalculator.tsx").read_text(encoding="utf-8")
        sentiment_page = (repo_root / "src/app/free-tools/sentiment-analyzer/page.tsx").read_text(encoding="utf-8")
        sentiment_component = (repo_root / "src/app/free-tools/sentiment-analyzer/SentimentAnalyzer.tsx").read_text(encoding="utf-8")
        json_page = (repo_root / "src/app/free-tools/json-workbench/page.tsx").read_text(encoding="utf-8")
        json_component = (repo_root / "src/app/free-tools/json-workbench/JsonWorkbench.tsx").read_text(encoding="utf-8")
        percentage_page = (repo_root / "src/app/free-tools/percentage-calculator/page.tsx").read_text(encoding="utf-8")
        percentage_component = (repo_root / "src/app/free-tools/percentage-calculator/PercentageCalculator.tsx").read_text(encoding="utf-8")
        self.assertIn('href: "/free-tools/profit-margin"', free_tools)
        self.assertIn('href: "/free-tools/sentiment-analyzer"', free_tools)
        self.assertIn('href: "/free-tools/json-workbench"', free_tools)
        self.assertIn('toolMeta("profit-margin"', margin_page)
        self.assertIn('import ProfitMarginCalculator from "./ProfitMarginCalculator";', margin_page)
        self.assertIn("marginPct", calculator)
        self.assertIn("markupPct", calculator)
        self.assertIn("breakEvenUnits", calculator)
        self.assertIn("النتائج تقريبية ولا تغني عن محاسبة مهنية", calculator)
        self.assertIn('toolMeta("sentiment-analyzer"', sentiment_page)
        self.assertIn('import SentimentAnalyzer from "./SentimentAnalyzer";', sentiment_page)
        self.assertIn("POS_AR", sentiment_component)
        self.assertIn("NEG_AR", sentiment_component)
        self.assertIn("scoreText", sentiment_component)
        self.assertIn("useMemo", sentiment_component)
        self.assertIn('toolMeta("json-workbench"', json_page)
        self.assertIn('import JsonWorkbench from "./JsonWorkbench";', json_page)
        self.assertIn("JSON.parse(input)", json_component)
        self.assertIn("csvToJson", json_component)
        self.assertIn("تحقق ونسّق JSON", json_component)
        self.assertIn("لا نرفع النص إلى خادم", json_component)
        self.assertIn('href: "/free-tools/percentage-calculator"', free_tools)
        self.assertIn('toolMeta("percentage-calculator"', percentage_page)
        self.assertIn('import PercentageCalculator from "./PercentageCalculator";', percentage_page)
        self.assertIn("parseLocalizedNumber", percentage_component)
        self.assertIn("calculatePercentageChange", percentage_component)
        self.assertIn("whole === 0", percentage_component)
        self.assertIn("oldValue === 0", percentage_component)
        self.assertIn("calculateDiscountedPrice", percentage_component)
        self.assertIn("discountLabel", percentage_component)
        self.assertIn("أدخل خصماً بين 0 و100٪", percentage_component)
        self.assertIn("السعر لا يمكن أن يكون سالباً", percentage_component)

        done = set(range(1, 23))
        ready_after_22 = [item for item in episodes if int(item["id"]) not in done and is_ready(item)]
        self.assertEqual([int(item["id"]) for item in ready_after_22], [23, 24, 25, 26])
        self.assertEqual(select_episode(episodes, done)["id"], 23)
        self.assertEqual(select_episode(episodes, done | {23})["id"], 24)
        self.assertEqual(select_episode(episodes, done | {23, 24})["id"], 25)
        self.assertEqual(select_episode(episodes, done | {23, 24, 25})["id"], 26)

    def test_forced_episode_preserves_explicit_rerender_behavior(self):
        self.assertEqual(select_episode(self.episodes, {1, 2, 3}, forced_id="2")["id"], 2)
        self.assertIn("FORCED_EPISODE_NOT_FOUND", no_episode_reason(self.episodes, set(), forced_id="99"))


if __name__ == "__main__":
    unittest.main()
