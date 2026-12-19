"""Sham 1 is one line (owner 2026-12-09): once sham-one-checkpoint exists it continues only itself (live bug 2026-12-19: a session moved to
another copy at step 105,606 while the line stood at 106,163)."""
import time
import unittest
from unittest import mock

import sham_inputs


class SingleLine(unittest.TestCase):
    def test_the_line_never_adopts_the_head(self):
        picked = {"dataset": "sham-one-checkpoint", "step": 106163, "forked": False}
        with mock.patch.object(sham_inputs, "fetch_dataset", side_effect=AssertionError("the head must not even be read")):
            self.assertIs(sham_inputs.adopt_published_head(picked), picked)

    def test_a_failed_download_never_forks_another_lineage(self):
        with mock.patch.object(sham_inputs, "_dataset_dirs", return_value=[]), \
             mock.patch.object(sham_inputs, "fetch_dataset", return_value=None) as fetch, \
             mock.patch.object(time, "sleep", return_value=None):
            with self.assertRaises(RuntimeError):
                sham_inputs.resume_text_lineage("sham-one-checkpoint", forks=["sham-checkpoint"])
            self.assertNotIn("sham-checkpoint", [c.args[0] for c in fetch.call_args_list])   # the forks were never even looked at


if __name__ == "__main__":
    unittest.main()
