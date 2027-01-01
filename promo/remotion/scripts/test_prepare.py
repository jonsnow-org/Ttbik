import json
import re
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
        cv_generator = by_id[29]
        life_counter = by_id[27]
        image_optimizer = by_id[28]
        self.assertTrue(all(is_ready(item) for item in (invoice, analytics, logo, margin, sentiment, json_workbench, life_counter, image_optimizer, cv_generator)))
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
        self.assertEqual(cv_generator["path"], "/free-tools/cv-generator")
        self.assertEqual(len(cv_generator["input"].splitlines()), 15)
        self.assertEqual(cv_generator["action"], "نسخ النص")
        self.assertIn("لا تُرسل إلى خادم", cv_generator["script"])
        self.assertEqual(cv_generator["brand"], "شام AI")
        self.assertEqual(cv_generator["ctaTitle"], "أنشئ سيرتك")
        self.assertFalse(cv_generator["home"])
        self.assertEqual(life_counter["path"], "/free-tools/life-counter")
        self.assertEqual(life_counter["input"], "1992-05-18")
        self.assertEqual(life_counter["action"], "تنزيل البطاقة")
        self.assertIn("تقديرات النبض والتنفس والنوم", life_counter["script"])
        self.assertIn("not health measurements", life_counter["caption"])
        self.assertEqual(life_counter["brand"], "شام AI")
        self.assertEqual(life_counter["ctaTitle"], "احسب عمرك")
        self.assertFalse(life_counter["home"])
        self.assertEqual(image_optimizer["path"], "/free-tools/image-optimizer")
        self.assertEqual(image_optimizer["input"], "")
        self.assertEqual(image_optimizer["upload"], "../../public/og/cover.jpg")
        self.assertEqual(image_optimizer["action"], "تحويل وضغط الآن")
        self.assertIn("لا تُرفع الصورة إلى خادم", image_optimizer["script"])
        self.assertIn("not uploaded to a server", image_optimizer["caption"])
        self.assertEqual(image_optimizer["brand"], "شام AI")
        self.assertEqual(image_optimizer["ctaTitle"], "اضغط صورتك")
        self.assertFalse(image_optimizer["home"])
        ready_paths = [item["path"] for item in episodes if int(item["id"]) in {20, 21, 22, 23, 24, 25, 27, 28, 29}]
        self.assertEqual(len(ready_paths), len(set(ready_paths)), "daily ready episodes must not repeat a tool page")

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        margin_page = (repo_root / "src/app/free-tools/profit-margin/page.tsx").read_text(encoding="utf-8")
        calculator = (repo_root / "src/app/free-tools/profit-margin/ProfitMarginCalculator.tsx").read_text(encoding="utf-8")
        sentiment_page = (repo_root / "src/app/free-tools/sentiment-analyzer/page.tsx").read_text(encoding="utf-8")
        sentiment_component = (repo_root / "src/app/free-tools/sentiment-analyzer/SentimentAnalyzer.tsx").read_text(encoding="utf-8")
        json_page = (repo_root / "src/app/free-tools/json-workbench/page.tsx").read_text(encoding="utf-8")
        json_component = (repo_root / "src/app/free-tools/json-workbench/JsonWorkbench.tsx").read_text(encoding="utf-8")
        cv_page = (repo_root / "src/app/free-tools/cv-generator/page.tsx").read_text(encoding="utf-8")
        cv_component = (repo_root / "src/app/free-tools/cv-generator/CvGenerator.tsx").read_text(encoding="utf-8")
        life_page = (repo_root / "src/app/free-tools/life-counter/page.tsx").read_text(encoding="utf-8")
        life_component = (repo_root / "src/app/free-tools/life-counter/LifeCounter.tsx").read_text(encoding="utf-8")
        image_page = (repo_root / "src/app/free-tools/image-optimizer/page.tsx").read_text(encoding="utf-8")
        image_component = (repo_root / "src/app/free-tools/image-optimizer/ImageOptimizer.tsx").read_text(encoding="utf-8")
        share_card = (repo_root / "src/components/ShareCard.tsx").read_text(encoding="utf-8")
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
        self.assertIn('href: "/free-tools/cv-generator"', free_tools)
        self.assertIn('href: "/free-tools/life-counter"', free_tools)
        self.assertIn('toolMeta("cv-generator"', cv_page)
        self.assertIn('import CvGenerator from "./CvGenerator";', cv_page)
        for field in ["name", "jobTitle", "school", "company", "skills", "languages"]:
            self.assertIn(field, cv_component)
        self.assertIn("نسخ النص", cv_component)
        self.assertIn("window.print", cv_component)
        self.assertIn('toolMeta("life-counter"', life_page)
        self.assertIn('import LifeCounter from "./LifeCounter";', life_page)
        self.assertIn('type="date"', life_component)
        self.assertIn("localStorage.setItem", life_component)
        self.assertIn("ShareCard", life_component)
        self.assertIn("تقديرية للتسلية", life_component)
        self.assertIn("تنزيل البطاقة", share_card)
        recorder = (repo_root / "promo/remotion/scripts/record.mjs").read_text(encoding="utf-8")
        self.assertIn('btn.waitFor({ state: "visible", timeout: 10000 })', recorder)
        self.assertIn("action button not visible after hydration, skipping click", recorder)
        self.assertIn('type="file"', image_component)
        self.assertIn("setFile(picked)", image_component)
        self.assertIn("canvas.toBlob", image_component)
        self.assertIn("maxWidth", image_component)
        self.assertIn('toolMeta("image-optimizer"', image_page)
        upload_fixture = (repo_root / "public/og/cover.jpg")
        self.assertTrue(upload_fixture.is_file(), "the recorder's public image fixture must exist")

        # The two commercial campaigns are intentionally ahead of the historical tool refill queue.
        done = set(range(1, 27)) | {52, 53}
        ready_after_26 = [item for item in episodes if int(item["id"]) not in done and is_ready(item)]
        self.assertEqual([int(item["id"]) for item in ready_after_26][:3], [27, 28, 29])  # later episodes (30+) may follow
        self.assertEqual(select_episode(episodes, done)["id"], 27)
        self.assertEqual(select_episode(episodes, done | {27})["id"], 28)
        self.assertEqual(select_episode(episodes, done | {27, 28})["id"], 29)
        all_ids = {int(item["id"]) for item in episodes}
        self.assertIn("QUEUE_EXHAUSTED", no_episode_reason(episodes, all_ids))


    def test_refill_after_episode_30_adds_three_distinct_ready_tools(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episodes = catalog["episodes"]
        by_id = {int(item["id"]): item for item in episodes}
        ids = [int(item["id"]) for item in episodes]
        self.assertEqual(len(ids), len(set(ids)))

        new_ids = [31, 32, 33]
        new_items = [by_id[item_id] for item_id in new_ids]
        self.assertTrue(all(is_ready(item) and not item.get("needs") for item in new_items))
        self.assertEqual([item["path"] for item in new_items], [
            "/prayer-times/damascus",
            "/free-tools/crypto-converter",
            "/free-tools/url-shortener",
        ])
        self.assertEqual(len({item["path"] for item in new_items}), 3)
        self.assertEqual(by_id[31]["input"], "")
        self.assertFalse(by_id[31]["interact"])
        self.assertEqual(by_id[32]["input"], "10")
        self.assertEqual(by_id[32]["action"], "تحديث الأسعار")
        self.assertIn("ليست نصيحة استثمارية", by_id[32]["script"])
        # the demo link typed on screen is a public project page, never the hosting address
        self.assertEqual(by_id[33]["input"], "https://literium.ai.studio/")
        self.assertEqual(by_id[33]["action"], "اختصر الرابط")
        self.assertIn("روابط خاصة", by_id[33]["note"])

        done = set(range(1, 31)) | {52, 53}
        selected = []
        for _ in range(3):
            item = select_episode(episodes, done)
            self.assertIsNotNone(item)
            selected.append(int(item["id"]))
            done.add(int(item["id"]))
        self.assertEqual(selected, new_ids)

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        prayer_cities = (repo_root / "src/lib/prayerCities.ts").read_text(encoding="utf-8")
        prayer_page = (repo_root / "src/app/prayer-times/[city]/page.tsx").read_text(encoding="utf-8")
        crypto_page = (repo_root / "src/app/free-tools/crypto-converter/page.tsx").read_text(encoding="utf-8")
        crypto_component = (repo_root / "src/app/free-tools/crypto-converter/CryptoConverter.tsx").read_text(encoding="utf-8")
        crypto_api = (repo_root / "src/app/api/tools/crypto-rates/route.ts").read_text(encoding="utf-8")
        short_page = (repo_root / "src/app/free-tools/url-shortener/page.tsx").read_text(encoding="utf-8")
        short_component = (repo_root / "src/app/free-tools/url-shortener/UrlShortener.tsx").read_text(encoding="utf-8")
        short_api = (repo_root / "src/app/api/tools/shorten/route.ts").read_text(encoding="utf-8")
        self.assertIn('slug: "damascus"', prayer_cities)
        self.assertIn("computePrayerTimes(city, now)", prayer_page)
        self.assertIn('href: "/free-tools/crypto-converter"', free_tools)
        self.assertIn('fetch("/api/tools/crypto-rates"', crypto_component)
        self.assertIn("api.coingecko.com", crypto_api)
        self.assertIn('href: "/free-tools/url-shortener"', free_tools)
        self.assertIn('fetch("/api/tools/shorten"', short_component)
        self.assertIn("prisma.shortLink.create", short_api)
        self.assertIn("isSafeUrl", short_api)


    def test_refill_after_episode_34_uses_three_unpublished_distinct_tools(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episodes = catalog["episodes"]
        by_id = {int(item["id"]): item for item in episodes}
        done = set(range(1, 35)) | {52, 53}
        ready = [item for item in episodes if int(item["id"]) not in done and int(item["id"]) <= 48 and is_ready(item)]

        self.assertEqual([int(item["id"]) for item in ready], [42, 43, 44, 45, 46, 47, 48])
        paths = [item["path"] for item in ready]
        self.assertEqual(paths, [
            "/guess-word",
            "/free-tools/digital-card",
            "/free-tools/pregnancy-calculator",
            "/free-tools/text-analyzer",
            "/free-tools/writing-assistant",
            "/prayer-times",
            "/free-tools/talking-photo",
        ])
        self.assertEqual(len(set(paths)), 7)
        published_paths = {item["path"] for item in episodes if int(item["id"]) in done}
        self.assertFalse(set(paths) & published_paths)
        selected = []
        for _ in range(3):
            item = select_episode(episodes, done)
            self.assertIsNotNone(item)
            selected.append(int(item["id"]))
            done.add(int(item["id"]))
        self.assertEqual(selected, [42, 43, 44])

        guess = by_id[42]
        self.assertEqual(guess["keys"], "مدرسة")
        self.assertEqual(len(guess["keys"]), 5)
        self.assertIn("ست محاولات", guess["script"])
        self.assertIn("تتجدد كل يوم", guess["script"])

        card = by_id[43]
        self.assertEqual(len(card["input"].splitlines()), 6)
        self.assertEqual(card["action"], "+ إضافة رابط")
        self.assertIn("لا ينشئ صفحة عامة", card["note"])
        self.assertNotEqual(card["action"], "إنشاء البطاقة")

        pregnancy = by_id[44]
        self.assertEqual(pregnancy["input"].splitlines(), ["2026-08-01", "28"])
        self.assertEqual(pregnancy["action"], "none")
        self.assertIn("تقديري", pregnancy["script"])
        self.assertIn("لا يغني عن الفحص بالسونار", pregnancy["script"])

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        word_logic = (repo_root / "src/lib/wordGame.ts").read_text(encoding="utf-8")
        word_page = (repo_root / "src/app/guess-word/page.tsx").read_text(encoding="utf-8")
        word_component = (repo_root / "src/components/WordGame.tsx").read_text(encoding="utf-8")
        card_component = (repo_root / "src/app/free-tools/digital-card/DigitalCardForm.tsx").read_text(encoding="utf-8")
        pregnancy_component = (repo_root / "src/app/free-tools/pregnancy-calculator/PregnancyCalculator.tsx").read_text(encoding="utf-8")

        for path in paths:
            self.assertIn(f'href: "{path}"', free_tools)
        self.assertIn("MAX_GUESSES = 6", word_logic)
        self.assertIn("MAX_GUESSES", word_page)
        self.assertIn("onClick={() => press(k)}", word_component)
        self.assertIn("onClick={submit}", word_component)
        self.assertIn("function addLink()", card_component)
        self.assertIn("onClick={addLink}", card_component)
        self.assertIn("280 * DAY", pregnancy_component)
        self.assertIn("لا يغني عن الفحص بالسونار", pregnancy_component)

    def test_refill_after_episode_47_keeps_three_ready_real_pages(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        episodes = json.loads(catalog_path.read_text(encoding="utf-8"))["episodes"]
        ready = [item for item in episodes if int(item["id"]) > 47 and is_ready(item)]
        self.assertEqual([int(item["id"]) for item in ready[:3]], [52, 53, 48])
        self.assertEqual([item["path"] for item in ready[2:5]], ["/free-tools/talking-photo", "/channel-audit", "/khatma"])
        self.assertIn("/bashar", [item["path"] for item in ready])
        app = Path(__file__).resolve().parents[3] / "src/app"
        for item in ready:
            self.assertTrue((app / item["path"].lstrip("/") / "page.tsx").is_file())

    def test_advertiser_and_business_services_are_first_in_the_unpublished_queue(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        episodes = json.loads(catalog_path.read_text(encoding="utf-8"))["episodes"]
        done = set(range(1, 52))
        first = select_episode(episodes, done)
        self.assertEqual(first["id"], 52)
        done.add(52)
        second = select_episode(episodes, done)
        self.assertEqual(second["id"], 53)
        self.assertEqual(first["path"], "/advertise/banner")
        self.assertEqual(second["path"], "/business-services")
        self.assertNotEqual(first["path"], second["path"])

    def test_new_arabic_episodes_have_a_vowelized_narration_without_latin_letters(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        episodes = json.loads(catalog_path.read_text(encoding="utf-8"))["episodes"]
        for item in (e for e in episodes if int(e["id"]) >= 48 and e.get("lang", "ar") == "ar"):
            say = item.get("say", "")
            self.assertFalse(re.search(r"[A-Za-z0-9]", say), item["id"])
            marks = len(re.findall("[\u064B-\u0652]", say))
            self.assertGreater(marks, len(re.findall("[\u0621-\u064A]", say)) * 0.5, item["id"])

    def test_forced_episode_preserves_explicit_rerender_behavior(self):
        self.assertEqual(select_episode(self.episodes, {1, 2, 3}, forced_id="2")["id"], 2)
        self.assertIn("FORCED_EPISODE_NOT_FOUND", no_episode_reason(self.episodes, set(), forced_id="99"))


    def test_refill_after_episode_44_adds_text_analyzer_with_real_api_flow(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        episodes = json.loads(catalog_path.read_text(encoding="utf-8"))["episodes"]
        by_id = {int(item["id"]): item for item in episodes}
        episode = by_id[45]

        self.assertTrue(is_ready(episode))
        self.assertEqual(episode["path"], "/free-tools/text-analyzer")
        self.assertIn("تقرير متجر تجريبي", episode["input"])
        self.assertEqual(episode["action"], "حلّل الآن")
        self.assertIn("توصية عملية واحدة", episode["script"])
        self.assertIn("AI output needs review", episode["caption"])
        self.assertIn("لا تلصق بيانات شخصية", episode["note"])
        self.assertFalse(episode["home"])
        self.assertEqual(len({item["path"] for item in episodes if 42 <= int(item["id"]) <= 48}), 7)

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        page = (repo_root / "src/app/free-tools/text-analyzer/page.tsx").read_text(encoding="utf-8")
        component = (repo_root / "src/app/free-tools/text-analyzer/TextAnalyzer.tsx").read_text(encoding="utf-8")
        route = (repo_root / "src/app/api/free-tools/text-analyzer/route.ts").read_text(encoding="utf-8")
        tool_ai = (repo_root / "src/lib/toolAi.ts").read_text(encoding="utf-8")

        self.assertIn('href: "/free-tools/text-analyzer"', free_tools)
        self.assertIn('import TextAnalyzer from "./TextAnalyzer";', page)
        self.assertIn('fetch("/api/free-tools/text-analyzer"', component)
        self.assertIn("async function analyze()", component)
        self.assertIn("router.push", component)
        self.assertIn("mode, input", component)
        self.assertIn("حلّل الآن", component)
        self.assertIn("disabled={loading || !input.trim()}", component)
        self.assertIn("runToolAi(ip, config.system, input.slice(0, 2500)", route)
        self.assertIn('project: "tools"', tool_ai)


    def test_refill_after_episode_45_has_three_distinct_real_tool_routes(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episodes = catalog["episodes"]
        by_id = {int(item["id"]): item for item in episodes}
        done = set(range(1, 46))
        ready = [item for item in episodes if 45 < int(item["id"]) <= 48 and int(item["id"]) not in done and is_ready(item)]

        self.assertEqual([int(item["id"]) for item in ready], [46, 47, 48])
        paths = [item["path"] for item in ready]
        self.assertEqual(paths, [
            "/free-tools/writing-assistant",
            "/prayer-times",
            "/free-tools/talking-photo",
        ])
        self.assertEqual(len(set(paths)), 3)
        self.assertTrue(all(is_ready(item) for item in ready))

        writer = by_id[46]
        self.assertIn("مقهى مختص", writer["input"])
        self.assertEqual(writer["action"], "none")
        self.assertTrue(writer["interact"])
        self.assertIn("لا يرسل طلب توليد", writer["note"])
        prayer = by_id[47]
        self.assertEqual(prayer["input"], "")
        self.assertEqual(prayer["action"], "none")
        self.assertFalse(prayer["interact"])
        photo = by_id[48]
        self.assertEqual(photo["input"], "")
        self.assertEqual(photo["action"], "none")
        self.assertFalse(photo["interact"])
        self.assertNotIn("upload", photo)

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        writer_page = (repo_root / "src/app/free-tools/writing-assistant/page.tsx").read_text(encoding="utf-8")
        writer_component = (repo_root / "src/app/free-tools/writing-assistant/WritingAssistant.tsx").read_text(encoding="utf-8")
        writer_api = (repo_root / "src/app/api/free-tools/writing-assistant/route.ts").read_text(encoding="utf-8")
        prayer_page = (repo_root / "src/app/prayer-times/page.tsx").read_text(encoding="utf-8")
        prayer_city = (repo_root / "src/app/prayer-times/[city]/page.tsx").read_text(encoding="utf-8")
        photo_page = (repo_root / "src/app/free-tools/talking-photo/page.tsx").read_text(encoding="utf-8")
        photo_component = (repo_root / "src/app/free-tools/talking-photo/TalkingPhoto.tsx").read_text(encoding="utf-8")

        for path in paths:
            self.assertIn(f'href: "{path}"', free_tools)
        self.assertIn('import WritingAssistant from "./WritingAssistant";', writer_page)
        self.assertIn('fetch("/api/free-tools/writing-assistant"', writer_component)
        self.assertIn('if (!config)', writer_api)
        self.assertIn('if (typeof input !== "string" || !input.trim())', writer_api)
        self.assertIn("PRAYER_CITIES", prayer_page)
        self.assertIn("computePrayerTimes(city, now)", prayer_city)
        self.assertIn('import TalkingPhoto from "./TalkingPhoto";', photo_page)
        self.assertIn('accept="image/*"', photo_component)
        self.assertIn('accept="audio/*"', photo_component)
        self.assertIn('const MAX_SECONDS = 60;', photo_component)
        self.assertIn('AI-generated', photo_component)
        self.assertIn("لا تُرفع صورتك ولا صوتك لأي خادم", photo_component)

    def test_queue_refill_after_episode_48_keeps_three_distinct_real_routes(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episodes = catalog["episodes"]
        done = set(range(1, 49))
        ready = [item for item in episodes if int(item["id"]) not in done and is_ready(item)]

        self.assertEqual([int(item["id"]) for item in ready[:3]], [52, 53, 49])
        self.assertEqual(len({item["path"] for item in ready[:3]}), 3)
        self.assertEqual(len({item["path"] for item in ready[:3]}), 3)

        bashar = next(item for item in ready if int(item["id"]) == 51)
        self.assertEqual(bashar["path"], "/bashar")
        self.assertEqual(bashar["input"], "")
        self.assertFalse(bashar["interact"])
        self.assertEqual(bashar["action"], "none")
        self.assertIn("75 ثانية", bashar["script"])
        self.assertIn("لا يوجد ضمان", bashar["note"])
        self.assertIn("لا تشارك بيانات شخصية", bashar["note"])

        repo_root = Path(__file__).resolve().parents[3]
        free_tools = (repo_root / "src/lib/freeTools.ts").read_text(encoding="utf-8")
        page = (repo_root / "src/app/bashar/page.tsx").read_text(encoding="utf-8")
        component = (repo_root / "src/components/bashar/BasharApp.tsx").read_text(encoding="utf-8")
        route = (repo_root / "src/app/api/bashar/route.ts").read_text(encoding="utf-8")
        logic = (repo_root / "src/lib/bashar.ts").read_text(encoding="utf-8")

        self.assertIn('href: "/bashar"', free_tools)
        self.assertIn('import BasharApp from "@/components/bashar/BasharApp";', page)
        self.assertIn('api("ask", { text })', component)
        self.assertIn('case "ask"', route)
        self.assertIn("ANSWER_SECONDS = 75", logic)


    def test_advertiser_and_business_services_episodes_are_ready_and_point_to_live_pages(self):
        catalog_path = Path(__file__).resolve().parents[1] / "episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episodes = {int(item["id"]): item for item in catalog["episodes"]}
        self.assertIn(52, episodes)
        self.assertIn(53, episodes)
        banner, services = episodes[52], episodes[53]

        self.assertTrue(is_ready(banner))
        self.assertTrue(is_ready(services))
        self.assertEqual(banner["path"], "/advertise/banner")
        self.assertIn("15$", " ".join(banner["bullets"]))
        self.assertIn("لا يوجد ضمان", banner["note"])
        self.assertEqual(services["path"], "/business-services")
        self.assertIn("مقدّم خدمة", services["script"])
        self.assertIn("توافر", services["note"])
        self.assertEqual(banner["channel"], "general")
        self.assertEqual(services["channel"], "general")
        self.assertEqual(banner["lang"], "ar")
        self.assertEqual(services["lang"], "ar")
        for episode in (banner, services):
            self.assertIsNone(re.search(r"[A-Za-z]", episode["kicker"]))
            self.assertIsNone(re.search(r"[A-Za-z]", episode["say"]))

        repo_root = Path(__file__).resolve().parents[3]
        banner_page = repo_root / "src/app/advertise/banner/page.tsx"
        services_page = repo_root / "src/app/business-services/page.tsx"
        self.assertTrue(banner_page.exists())
        self.assertTrue(services_page.exists())
        self.assertIn("BannerLanding", banner_page.read_text(encoding="utf-8"))
        page_text = services_page.read_text(encoding="utf-8")
        self.assertIn("سجّل ملفك المهني", page_text)
        self.assertIn("/advertise/banner", page_text)

if __name__ == "__main__":
    unittest.main()
