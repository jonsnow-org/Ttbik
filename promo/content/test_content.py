"""Offline checks of the content engine (no network, no model): safety filters, script validation, captions, publish texts."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from policy import channel_safe  # noqa: E402
from topics import AVOID, CATEGORIES, is_duplicate  # noqa: E402
import script  # noqa: E402
import voice  # noqa: E402
import engine  # noqa: E402

V = "هَلْ تَعْلَمُ أَنَّ الضَّوْءَ يَقْطَعُ المَسَافَةَ بَيْنَ الشَّمْسِ وَالأَرْضِ فِي ثَمَانِي دَقَائِقَ تَقْرِيبًا وَهَذَا مُدْهِشٌ حَقًّا"
C = "هل تعلم أن الضوء يقطع المسافة بين الشمس والأرض في ثماني دقائق تقريبا وهذا مدهش حقا"


def good_script():
    sc = {"say": V, "headline": "سرعة الضوء", "footage": "sunlight earth space", "visual": "sunlight reaching earth from space", "query": "Sun Earth"}
    return {"title": "كم يستغرق ضوء الشمس ليصل إلينا؟ ☀️", "thumb": "رحلة ضوء الشمس", "description": "شرح بسيط لرحلة الضوء.",
            "tags": ["الشمس", "الضوء", "science"], "hashtags": ["#علوم"], "scenes": [dict(sc) for _ in range(6)]}


class Policy(unittest.TestCase):
    def test_channel_rules(self):
        self.assertTrue(channel_safe("تابع شام AI ليصلك جديد كل يوم"))
        self.assertFalse(channel_safe("أفضل طريقة لاختيار كلمة المرور"))
        self.assertFalse(channel_safe("تابع شام ليصلك"))
        self.assertFalse(channel_safe("اكسب المال من هاتفك"))

    def test_avoid(self):
        for bad in ("كيف تستثمر في الأسهم", "علاج الصداع", "تاريخ الحرب", "عملات رقمية"):
            self.assertTrue(AVOID.search(bad), bad)
        for ok in ("أكبر مدينة في العالم", "إخفاء التطبيقات من الشاشة الرئيسية", "لماذا السماء زرقاء"):
            self.assertFalse(AVOID.search(ok), ok)

    def test_pillars(self):
        self.assertGreaterEqual(len(CATEGORIES), 8)
        self.assertTrue(all(c["yt"] in ("27", "28") and c["seeds"] for c in CATEGORIES))

    def test_duplicates(self):
        hist = [{"topic": "لماذا السماء زرقاء في النهار"}]
        self.assertTrue(is_duplicate("لماذا السماء زرقاء في النهار؟", hist))
        self.assertFalse(is_duplicate("كيف تتكون الغيوم", hist))


class Script(unittest.TestCase):
    def test_valid(self):
        script._validate(good_script())

    def test_captions_and_latin(self):
        s = good_script()
        s["scenes"][0]["say"] = V + " عبر WhatsApp"
        script._validate(s)  # known brand names are spelled in Arabic letters
        self.assertIn("واتساب", s["scenes"][0]["say"])
        self.assertEqual(s["scenes"][1]["caption"], C)
        s = good_script()
        s["scenes"][0]["say"] = V + " Xyzzy"
        self.assertRaises(ValueError, script._validate, s)

    def test_rejects(self):
        s = good_script()
        s["title"] = "كيف تغيّر كلمة المرور"
        self.assertRaises(ValueError, script._validate, s)
        s = good_script()
        s["scenes"] = s["scenes"][:2]
        self.assertRaises(ValueError, script._validate, s)


class Vowels(unittest.TestCase):
    def test_skeleton_and_ratio(self):
        import vowelize
        self.assertEqual(vowelize.skeleton(V), vowelize.skeleton(C))
        self.assertGreater(vowelize.ratio(V), 0.5)
        self.assertEqual(vowelize.ratio(C), 0)
        self.assertEqual(vowelize.arabize("تابع شام AI على YouTube"), "تابع شام إيه آي على يوتيوب")


class Voice(unittest.TestCase):
    def test_display(self):
        self.assertEqual(voice.display_words("تَابِعْ شَامْ إِيهْ آيْ الآنَ"), ["تابع", "شام AI", "الآن"])

    def test_align_brand(self):
        marks = [{"text": t, "startMs": i * 300, "endMs": i * 300 + 250} for i, t in enumerate(["تَابِعْ", "شَامْ", "إِيهْ", "آيْ", "الآنَ"])]
        out = voice._align(marks, "تَابِعْ شَامْ إِيهْ آيْ الآنَ")
        self.assertEqual([w["text"] for w in out], ["تابع", "شام AI", "الآن"])
        self.assertEqual(out[1]["startMs"], 300)
        self.assertEqual(out[1]["endMs"], 1150)


class Publish(unittest.TestCase):
    def test_texts(self):
        s = good_script()
        s["reference"] = {"lang": "ar", "title": "ضوء", "url": "https://ar.wikipedia.org/wiki/x"}
        offer = {"id": "tool:/x", "kind": "tool", "title": "حاسبة", "about": "", "url": "https://example.org/x"}
        yt, tg = engine.descriptions(s, {"category": "science"}, [], offer)
        self.assertFalse(any(ch.isascii() and ch.isalpha() for ch in tg.splitlines()[0]))  # no English opening line
        self.assertIn("https://example.org/x", yt)
        self.assertIn("https://example.org/x", tg)
        _yt, tg2 = engine.descriptions(s, {"category": "science"}, [], offer, tg_url=False)
        self.assertNotIn("https://", tg2)
        self.assertIn("ويكيبيديا", yt)
        self.assertIn("الذكاء الاصطناعي", yt)
        self.assertLessEqual(len(tg), 1000)
        self.assertTrue(channel_safe(tg) and channel_safe(yt))

    def test_state_feed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            st = engine.load_state(p)
            st["feed"] = [{"tag": f"content-2026122{i}-0600"} for i in range(50)]
            engine.save_state(p, st)
            feed = json.loads((Path(d) / "feed.json").read_text(encoding="utf-8"))
            self.assertEqual(len(feed["videos"]), engine.FEED_KEEP)
            self.assertIn("إلزامي", feed["rule"])



class Offers(unittest.TestCase):
    def test_catalog(self):
        import offers
        c = offers.catalog()
        ids = {o["id"] for o in c}
        self.assertGreater(len([o for o in c if o["kind"] == "tool"]), 20)
        self.assertIn("bot:media-downloader", ids)
        self.assertNotIn("bot:ads-and-earn", ids)
        self.assertNotIn("tool:/bashar", ids)
        self.assertTrue(all(o["url"].startswith("https://") for o in c))
        self.assertTrue(all(o["title"] and not offers.EMOJI.search(o["title"]) for o in c))

if __name__ == "__main__":
    unittest.main()
