"""Regression guards for Sham v1 tool-call training data (owner's order 2026-11-06).

The v1 chat stage must train on every tool visible to v1. Four self-review and skill
management tools are deliberately Sham Pro-only and filtered by shamTools() for v1;
they must not be mistaken for missing v1 training examples or leaked into its dataset.
"""
from __future__ import annotations

import json
import random
import re
import unittest
from pathlib import Path

from sham_tools_data import TOOL_SPECS, mix_share, tool_batches, tool_examples

REPO = Path(__file__).resolve().parents[3]
SHAM_EXEC = REPO / "src" / "lib" / "shamExec.ts"
NOTEBOOKS = [
    REPO / "ai-system" / "colab" / "sham_small" / "kaggle_notebooks" / "sham_chat_stage.ipynb",
    REPO / "ai-system" / "colab" / "sham_small" / "kaggle_notebooks" / "sham_chat_image_in_one.ipynb",
]


def _fake(text: str) -> list[int]:
    return [ord(ch) % 4000 + 10 for ch in text]


def _contains(ids: list[int], part: list[int]) -> bool:
    return any(ids[k:k + len(part)] == part for k in range(len(ids) - len(part) + 1))


class ToolCoverageTests(unittest.TestCase):
    def test_v1_training_covers_every_tool_the_engine_offers(self):
        source = SHAM_EXEC.read_text(encoding="utf-8")
        live = set(re.findall(r'tool\("([a-z_]+)"', source))
        self.assertTrue(live, "no tools parsed from shamExec.ts")
        missing = sorted(live - set(TOOL_SPECS))
        self.assertEqual(missing, [], f"v1 tools offered by the engine but absent from v1 training: {missing}")

    def test_training_shows_the_tool_list_the_engine_sends(self):
        ex = tool_examples(_fake, random.Random(3), 40, max_len=4000)
        shown = [i for i, _ in ex if _contains(i, _fake("الأدوات المتاحة لك:"))]
        self.assertGreater(len(shown), len(ex) // 2, "the examples must carry the loaded-tools block the model will see at run time")

    def test_the_compact_block_is_the_one_the_site_sends(self):
        from sham_tools_data import compact_tool_block
        pinned = (Path(__file__).parent / "fixtures" / "compact_tool_block.txt").read_text(encoding="utf-8")
        self.assertEqual(compact_tool_block(["web_search", "computer_run"]), pinned)

    def test_tool_examples_fit_sham_1s_window(self):
        ex = tool_examples(_fake, random.Random(5), 200, max_len=100000)
        chars = sorted(len(i) for i, _ in ex)          # _fake: one id per character
        self.assertLess(chars[len(chars) // 2], 1500, "half the examples must fit 512 tokens (about 3 characters each)")

    def test_tool_batches_are_on_by_default_and_real(self):
        self.assertGreater(mix_share(), 0.0, "tool training must be ON by default")
        batches = tool_batches(_fake, random.Random(7), 12, 4)
        self.assertTrue(batches, "default share produced no batches")
        for ids, labels in batches:
            self.assertEqual(ids.shape, labels.shape)
            self.assertTrue((labels != -100).any(), "a batch with nothing learned is useless")

    def test_tool_examples_are_single_unpadded_examples_the_live_trainer_can_batch(self):
        """The live trainer once added each padded batch (a 2-D tensor) as ONE example and crashed in pad_batch
        ("expand(LongTensor[4, 172], size=[4])"): its tool examples must be flat lists that make_batches can pad."""
        from sham_live import make_batches
        ex = tool_examples(_fake, random.Random(7), 10)
        self.assertTrue(ex)
        for ids, labels in ex:
            self.assertIsInstance(ids[0], int)
            self.assertIsInstance(labels[0], int)
            self.assertEqual(len(ids), len(labels))
        batches = make_batches(ex, 4096)                  # must not raise
        self.assertTrue(batches)
        self.assertEqual(sum(b[0].shape[0] for b in batches), len(ex))

    def test_zero_share_turns_tool_training_off(self):
        import os
        os.environ["SHAM_TOOLS_MIX"] = "0"
        try:
            self.assertEqual(tool_batches(_fake, random.Random(7), 12, 4), [])
        finally:
            os.environ.pop("SHAM_TOOLS_MIX", None)

    def test_both_chat_stage_notebooks_train_on_tools(self):
        for path in NOTEBOOKS:
            src = "\n".join("".join(c["source"]) for c in json.loads(path.read_text(encoding="utf-8"))["cells"])
            self.assertIn("tool_batches", src, f"{path.name} never trains on tool calls")
            self.assertIn("_tools", src, f"{path.name} builds tool batches but does not interleave them")


class AgentTraceTests(unittest.TestCase):
    """Real executed agent traces (UltraData, mapped to Sham's own computer tools) are part of the v1 tool mix: calls learned, results masked, a cut trace ends after its last result."""

    def test_the_real_traces_file_is_there_and_uses_only_sham_tool_names(self):
        import gzip
        from sham_tools_data import AGENT_TRACES
        self.assertTrue(AGENT_TRACES.is_file(), "agent_traces_v1.jsonl.gz must ship with the code (the Studios receive only this folder)")
        names = set()
        with gzip.open(AGENT_TRACES, "rt", encoding="utf-8") as f:
            for i, line in enumerate(f):
                r = json.loads(line)
                names |= {st[0] for st in r["steps"]}
                if i > 400:
                    break
        self.assertTrue(names <= {"computer_run", "computer_read", "computer_search"}, names)

    def test_a_trace_without_an_answer_masks_results_and_has_no_eos(self):
        from sham_tools_data import IGNORE, build_tool_example, examples_from_agent_traces, AGENT_TRACES
        ids, labels = build_tool_example(_fake, "fix the bug", [("computer_run", {"command": "ls"}, "a.py\nb.py")], "")
        self.assertEqual(len(ids), len(labels))
        self.assertTrue(any(x != IGNORE for x in labels) and labels[-1] == IGNORE and ids[-1] != labels[-1] or labels[-1] == IGNORE)
        ex = examples_from_agent_traces(AGENT_TRACES, _fake, limit=5)
        self.assertEqual(len(ex), 5)
        for i, l in ex:
            self.assertEqual(len(i), len(l))
            self.assertTrue(any(x != IGNORE for x in l))

    def test_the_tool_mix_takes_a_share_from_the_traces_and_can_be_switched_off(self):
        import os
        os.environ["SHAM_TOOLS_MIX"] = "0.3"
        try:
            on = tool_examples(_fake, random.Random(1), 60, max_len=0)
            os.environ["SHAM_AGENT_TRACES"] = "0"
            off = tool_examples(_fake, random.Random(1), 60, max_len=0)
        finally:
            os.environ.pop("SHAM_TOOLS_MIX", None)
            os.environ.pop("SHAM_AGENT_TRACES", None)
        self.assertEqual(len(on), 60)
        self.assertEqual(len(off), 60)
        self.assertNotEqual(on, off)



class AbilityQuestionTests(unittest.TestCase):
    def test_a_computer_question_is_answered_by_using_the_computer_and_others_by_facts(self):
        import random, sham_tools_data as d
        rng = random.Random(1)
        specs = [d.ability_spec(rng) for _ in range(60)]
        with_tool = [x for x in specs if x[1]]
        without = [x for x in specs if not x[1]]
        self.assertTrue(with_tool and without)
        for q, steps, ans in with_tool:
            self.assertEqual(steps[0][0], "computer_run")
            self.assertIn("Linux", steps[0][2])
            self.assertTrue(any(f in ans for f in ("/work", "/home/user", "/workspace")))      # the answer is built from the real result
        for q, steps, ans in without:
            self.assertTrue(ans.strip())

    def test_ability_cases_are_in_the_mix(self):
        import random, sham_tools_data as d
        rng = random.Random(7)
        n = sum(1 for _ in range(3000) if d.any_spec(rng)[0] in d.COMPUTER_ASKS + [q for q, _ in d.ABILITY_ASKS])
        self.assertGreater(n, 40)

if __name__ == "__main__":
    unittest.main()


def test_the_tool_lessons_show_a_failure_and_another_way():
    import random

    import sham_tools_data as d

    specs = [d.any_spec(random.Random(i)) for i in range(600)]
    recovered = [s for s in specs if len(s[1]) > 1 and str(s[1][0][2]).startswith("error")]
    assert len(recovered) > 30
    for _, steps, answer in recovered:
        assert answer and (steps[1][0], steps[1][1]) != (steps[0][0], steps[0][1])          # never the same call again
    assert any(s[1][0][0] == "computer_handoff" for s in specs)


class JudgementAndExperienceTests(unittest.TestCase):
    def test_the_experience_line_is_the_sites_own(self):
        import sham_tools_data as D
        site = (Path(__file__).resolve().parents[3] / "src" / "lib" / "taskLessons.ts").read_text(encoding="utf-8")
        for words in ("خبرة سابقة في طلب مشابه: نجحت الأدوات", " وفشلت ", "خبرة سابقة في طلب مشابه: لم تنجح", "، فجرّب طريقة أخرى."):
            self.assertIn(words, site)
        self.assertEqual(D.lesson_line(True, ["web_search", "fetch_page"], ["fetch_page"]), "خبرة سابقة في طلب مشابه: نجحت الأدوات web_search. وفشلت fetch_page.")

    def test_injection_unknown_and_experience_cases_are_in_the_mix(self):
        import sham_tools_data as D
        rng = random.Random(1)
        texts = [(req, ans) for req, _steps, ans in (D.any_spec(rng) for _ in range(3000))]
        self.assertTrue(any("فتجاهلته" in a for _r, a in texts))
        self.assertTrue(any(a.startswith("لا أعرف") for _r, a in texts))
        self.assertTrue(any(r.startswith("خبرة سابقة") for r, _a in texts))
