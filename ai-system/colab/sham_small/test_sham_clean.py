import unittest

import sham_clean
import sham_text_mix as mix


class Clean(unittest.TestCase):
    def test_ordinary_text_of_any_script_is_kept(self):
        for text in ("يتعلّم النموذج من النصّ النظيف أسرع من النصّ المكرّر، وتبقى معرفته أوسع حين تتنوّع المصادر وتُختار بعناية. " * 2,
                     "机器学习模型从干净多样的文本中学得更快，也更不容易学到重复和错误的内容。" * 3,
                     "A model trained on clean, varied writing learns grammar and facts instead of menus and advertisements, and it keeps them longer."):
            self.assertIsNotNone(sham_clean.clean(text), text[:30])

    def test_junk_is_dropped(self):
        self.assertIsNone(sham_clean.clean("buy cheap now " * 100))
        self.assertIsNone(sham_clean.clean("!" * 300))
        self.assertIsNone(sham_clean.clean("|| >> ## || :: ++ ~~ %% " * 20))
        self.assertIsNone(sham_clean.clean("see https://example.com/a/very/long/path/to/some/page?id=123456789 " * 5))

    def test_menu_lines_are_removed_and_code_is_left_alone(self):
        self.assertNotIn("\n-\n", sham_clean.clean("News\n-\n-\nThe flag rose over the embassy this morning."))
        code = "def f(x):\n    # ----------------\n    return {x: [x]}\n"
        self.assertEqual(sham_clean.clean(code, sham_clean.kind_of("code", code)), code)

    def test_crawled_paragraphs_are_trained_on_once(self):
        abstract = "This study examines the effect of regular walking on blood pressure in adults over sixty years of age."
        docs, dropped = sham_clean.clean_documents([abstract, abstract, "}", "}"])
        self.assertEqual(docs, [abstract, "}", "}"])
        self.assertEqual(dropped, {"duplicate": 1})

    def test_captions(self):
        self.assertTrue(sham_clean.good_caption("A dog runs on the beach"))
        self.assertFalse(sham_clean.good_caption("IMG_1234"))

    def test_the_fixed_measuring_lists_did_not_move(self):
        added = {s[0] for s in mix.CLEAN_EXTRA}
        self.assertFalse(added & {s[0] for s in mix.MEASURE_SOURCES})
        self.assertFalse(added & {s[0] for s in mix.GATE_SOURCES})
        self.assertTrue(added <= {s[0] for s in mix.SOURCES})


if __name__ == "__main__":
    unittest.main()
