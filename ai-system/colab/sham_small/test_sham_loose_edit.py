import tempfile
import unittest

import sham_computer


class LooseEditTest(unittest.TestCase):
    def test_a_quote_without_the_indentation_edits_the_one_place(self):
        with tempfile.TemporaryDirectory() as td:
            pc = sham_computer.Computer("t", root=td)
            pc.write("a.py", "def f():\n    x = 1\n    return x\n")
            self.assertTrue(pc.edit("a.py", "x = 1\nreturn x", "x = 2\nreturn x").startswith("edited"))
            self.assertIn("    x = 2", pc.read("a.py"))
            self.assertTrue(pc.edit("a.py", "nothing like it", "y").startswith("error"))


if __name__ == "__main__":
    unittest.main()
