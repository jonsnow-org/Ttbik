import unittest

from model import SpecialTokens
from sham_one_line import has_media


class MediaGuardTest(unittest.TestCase):
    def test_media_rows_are_recognised(self):
        self.assertTrue(has_media(([1, SpecialTokens.VIDEO_START, 2], [-100, -100, 2])))
        self.assertTrue(has_media(([SpecialTokens.IMAGE_START, 7], [-100, 7])))
        self.assertFalse(has_media(([SpecialTokens.BOS, 5, SpecialTokens.EOS], [-100, 5, 0])))


if __name__ == "__main__":
    unittest.main()
