import unittest

import sham_one_agent


def _step(replies):
    it = iter(replies)
    return sham_one_agent.step(lambda ids, t: next(it), lambda s: list(s.encode()), "write code", [], offered=[])


class CheckedAnswerTest(unittest.TestCase):
    def test_unreadable_python_is_written_again(self):
        good = "```python\nx = 1\n```"
        self.assertEqual(_step(["```python\ndef f(:\n```", good])["text"], good)

    def test_first_answer_stands_when_none_reads(self):
        first = "```python\ndef f(:\n```"
        self.assertEqual(_step([first, "```python\n(\n```", "```python\n)\n```"])["text"], first)


if __name__ == "__main__":
    unittest.main()
