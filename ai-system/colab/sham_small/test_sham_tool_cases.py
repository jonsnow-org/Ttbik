import random
import unittest

from sham_tools_data import any_spec
from sham_v2_train import tool_case


class ToolCases(unittest.TestCase):
    def test_a_case_answered_in_words_is_never_measured_as_a_tool_call(self):
        rng = random.Random(0)
        self.assertTrue(any(not any_spec(rng)[1] for _ in range(2000)), "teaching cases without a call exist")
        rng = random.Random(0)
        for _ in range(500):
            user, name, args = tool_case(rng)
            self.assertTrue(user and name and isinstance(args, dict))


if __name__ == "__main__":
    unittest.main()
