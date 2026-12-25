import unittest

from services.downloader import extract_first_url


class ExtractFirstUrlTests(unittest.TestCase):
    def test_plain_link(self):
        self.assertEqual(extract_first_url("https://youtu.be/abc123XYZ"), "https://youtu.be/abc123XYZ")

    def test_words_before_and_after(self):
        text = "شاهد هذا الفيديو https://www.tiktok.com/@user/video/123456 رائع جداً"
        self.assertEqual(extract_first_url(text), "https://www.tiktok.com/@user/video/123456")

    def test_trailing_punctuation_stripped(self):
        self.assertEqual(extract_first_url("انظر (https://www.instagram.com/reel/AbC_1/)."), "https://www.instagram.com/reel/AbC_1/")
        self.assertEqual(extract_first_url("رابط: https://fb.watch/xyz/،"), "https://fb.watch/xyz/")
        self.assertEqual(extract_first_url("https://x.com/a/status/1!!"), "https://x.com/a/status/1")

    def test_arabic_glued_to_link(self):
        self.assertEqual(extract_first_url("https://www.facebook.com/reel/987شاهد"), "https://www.facebook.com/reel/987")

    def test_balanced_parentheses_kept(self):
        self.assertEqual(extract_first_url("https://en.wikipedia.org/wiki/Foo_(bar)"), "https://en.wikipedia.org/wiki/Foo_(bar)")

    def test_query_kept_and_first_link_wins(self):
        text = "1) https://www.youtube.com/watch?v=abc&t=10 2) https://youtu.be/other"
        self.assertEqual(extract_first_url(text), "https://www.youtube.com/watch?v=abc&t=10")

    def test_no_link(self):
        self.assertIsNone(extract_first_url("مرحبا"))
        self.assertIsNone(extract_first_url(""))
        self.assertIsNone(extract_first_url("http://"))


if __name__ == "__main__":
    unittest.main()
