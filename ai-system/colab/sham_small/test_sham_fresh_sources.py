import random
import unittest

import sham_sources_gh as G


class FreshSourcesTest(unittest.TestCase):
    def test_todays_articles_and_headlines_are_collected_as_words_only(self):
        from sham_spider import Item

        import sham_spider
        page = {"query": {"pages": {"1": {"pageid": 991, "title": "مذنب", "extract": "رصد الفلكيون هذا الأسبوع مذنبًا جديدًا. " * 10}}}}
        old_json, old_rss = G.get_json, sham_spider.src_rss
        G.get_json = lambda *a, **kw: page
        sham_spider.src_rss = lambda rng: [Item("text", "عنوان\nملخص", "rss:x"), Item("image", "صورة", "rss_image:x", b"x")]
        try:
            got = G.src_recent(random.Random(1))
            self.assertEqual([i.kind for i in got], ["text"])
            self.assertIn("مذنب", got[0].text)
            self.assertEqual(G.src_recent(random.Random(1)), [])          # the same edit is not taken twice
            self.assertEqual([i.kind for i in G.src_news(random.Random(2))], ["text"])
        finally:
            G.get_json, sham_spider.src_rss = old_json, old_rss


if __name__ == "__main__":
    unittest.main()
