import os, sys, unittest
os.environ.setdefault("HF_TOKEN", "x")
sys.path.insert(0, os.path.dirname(__file__))
import sham_text_mix as m


class SharesTests(unittest.TestCase):
    def test_other_languages_get_a_smaller_share_and_arabic_a_bigger_one(self):
        tot = sum(s[4] for s in m.SOURCES)
        other = sum(s[4] for s in m.SOURCES if s[0] in m._OTHER_LANGS) / tot
        arabic = sum(s[4] for s in m.SOURCES if s[0].startswith("ar")) / tot
        self.assertLess(other, 0.25)
        self.assertGreater(arabic, 0.22)

    def test_every_language_is_still_in_the_mixture(self):
        labels = {s[0] for s in m.SOURCES}
        self.assertTrue(m._OTHER_LANGS <= labels)

    def test_the_gate_yardstick_is_not_scaled(self):
        self.assertTrue(all(s[4] == dict((x[0], x[4]) for x in m.GATE_SOURCES)[s[0]] for s in m.GATE_SOURCES))
        self.assertEqual(sum(s[4] for s in m.GATE_SOURCES), 101)


if __name__ == "__main__":
    unittest.main()
