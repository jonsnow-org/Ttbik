"""Path A (owner 2026-12-09): Sham 1 trains in ONE line. These tests keep the line from quietly splitting again."""
import ast
import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
NB_DIR = HERE / "kaggle_notebooks" / "sham_one"


def _cells():
    nb = json.loads((NB_DIR / "sham_one.ipynb").read_text(encoding="utf-8"))
    return ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]


class OneLine(unittest.TestCase):
    def test_every_code_cell_parses(self):
        for i, src in enumerate(_cells()):
            ast.parse("\n".join(l for l in src.splitlines() if not l.lstrip().startswith(("!", "%"))), filename=f"cell {i}")

    def test_notebook_has_one_lineage_one_mixture_and_the_take_apart_merge(self):
        code = "\n".join(_cells())
        self.assertIn('"sham-one-checkpoint"', code)                       # resumes its own line
        self.assertIn("DATASET_SLUG = f\"{KAGGLE_USERNAME}/sham-one-checkpoint\"", code)
        self.assertNotIn("cpu-track-checkpoint-v2\"", code.split("DATASET_SLUG")[1][:200])   # never publishes over another line
        self.assertIn("media=MEDIA", code)                                 # picture / sound / video inside the dialogue, with the tokenizers saved with the head
        self.assertIn("image_tokenizer.pt", code)                          # and published with the line, so the line and what serves it agree
        self.assertIn("build_mix(", code)                                  # ONE mixture: text + every dialogue source + search + correction
        self.assertIn("decompose_merge(", code)                            # the take-apart / measure / repair / merge path runs on the line
        self.assertIn('PUBLISH_OK = ROUND["decision"] == "candidate"', code)   # the line only moves forward
        self.assertIn("if not PUBLISH_OK", code)
        self.assertNotIn('glob("*.pt")', code)                             # only final.pt is published: step_*.pt are the unmerged copy and a later session resumes from the highest step
        self.assertIn('"checkpoints" / "final.pt"', code)
        self.assertIn("final_merged.pt", code)                             # the file the served Sham 1 loads
        self.assertIn("sham_small_tokenizer.json", code)
        self.assertIn("FROZEN_FROM = 79_000", code)                        # training never reaches the frozen exam documents (article #80,000 on)
        self.assertIn("line_progress.json", code)                          # the dialogue sources' positions travel with the line

    def test_kernel_metadata_matches(self):
        meta = json.loads((NB_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["id"], "jonsnowjonsnow/sham-one")
        self.assertTrue((NB_DIR / meta["code_file"]).exists())
        self.assertFalse(meta["enable_gpu"])                               # the restarter asks for the GPU when one is free and falls back to CPU

    def test_restarter_runs_only_the_one_line_for_sham_1(self):
        spec = importlib.util.spec_from_file_location("sham_restarter_for_test", ROOT / "ai-system/supervision/sham_restarter.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("jonsnowjonsnow/sham-one", mod.EXTRA_KERNELS)
        self.assertTrue(mod.EXTRA_KERNELS["jonsnowjonsnow/sham-one"].joinpath("kernel-metadata.json").exists())
        for retired in ("notebook3-8", "notebook", "notebooka-bshamel", "sham-arabic-sft", "sham-repair-remerge"):
            self.assertIn(f"jonsnowjonsnow/{retired}", mod.RETIRED_BRANCHES)
            self.assertNotIn(f"jonsnowjonsnow/{retired}", mod.EXTRA_KERNELS)
        self.assertEqual(mod.SHAM_ONE, "jonsnowjonsnow/sham-one")

    def test_restarter_main_runs_with_both_env_empty(self):
        src = (ROOT / "ai-system/supervision/sham_restarter.py").read_text(encoding="utf-8")
        guard = src.split('if __name__ == "__main__":')[1]
        self.assertIn("EXTRA_KERNELS", guard.split("sys.exit(main())")[0])      # empty secret + empty tracks must still watch the named notebooks, not fall into the self-test

    def test_contract_has_a_single_writer(self):
        c = json.loads((ROOT / "ai-system/supervision/CONTRACT.json").read_text(encoding="utf-8"))
        self.assertEqual(c["datasets"]["sham-one-checkpoint"]["writer"], "sham_one")
        writers = [k for k, v in c["components"].items() if "sham-one-checkpoint" in v.get("writes", [])]
        self.assertEqual(writers, ["sham_one"])

    def test_host_serves_the_line_first(self):
        host = (ROOT / "hosting/gh-runner/host.py").read_text(encoding="utf-8")
        self.assertLess(host.index("sham-one-checkpoint"), host.index("sham-merged-checkpoint"))

    def test_restarter_workflow_ignores_the_old_tracks(self):
        wf = (ROOT / ".github/workflows/sham-restarter.yml").read_text(encoding="utf-8")
        self.assertNotIn("all_in_one,ab_in_one,chat_image_in_one'", wf)
        self.assertNotIn("vars.SHAM_RESTART_TRACKS", wf.split("SHAM_RESTART_TRACKS: ${{")[1].split("\n")[0])


if __name__ == "__main__":
    unittest.main()

class CarriedCandidate(unittest.TestCase):
    """2026-12-13: the line had no new version since 2026-12-10 because a session whose merge passed nothing threw its training away. The notebook now carries the copy to the next session."""

    @staticmethod
    def _code():
        import json as _j
        nb = _j.loads((Path(__file__).parent / "kaggle_notebooks" / "sham_one" / "sham_one.ipynb").read_text(encoding="utf-8"))
        return ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]

    def test_the_candidate_is_fetched_after_the_lineage_and_only_resumed_on_the_same_line(self):
        cells = self._code()
        self.assertIn("sham-one-candidate", cells[2])
        self.assertIn('int(CANDIDATE["meta"].get("base_step", -1)) == int(LINE_STEP)', cells[7])
        self.assertIn("LINE_BEFORE = copy.deepcopy(model).cpu()", cells[7])
        self.assertLess(cells[7].index("LINE_BEFORE = copy.deepcopy(model).cpu()"), cells[7].index("CAND_RESUMED = False"))   # the merge baseline is the published line, set before the copy swaps to the candidate
        self.assertIn("progress = CANDIDATE", cells[7])

    def test_a_session_that_publishes_nothing_carries_its_copy(self):
        cell = self._code()[11]
        head, rest = cell.split("else:\n    import json as _json", 1)
        self.assertIn("sham-one-candidate", head)
        self.assertIn("candidate.pt", head)
        self.assertIn("candidate_meta.json", head)
        self.assertIn('"base_step": int(LINE_STEP)', head)
        self.assertNotIn("sham-one-candidate", rest)       # the served line is never the candidate
        self.assertIn("result = None", head)               # the session still reports "not published"

    def test_every_cell_still_parses(self):
        import ast
        for i, c in enumerate(self._code()):
            ast.parse("\n".join(l for l in c.split("\n") if not l.lstrip().startswith(("!", "%"))))

    def test_the_session_log_is_written_into_the_output_from_the_first_line(self):
        first = self._code()[0]
        self.assertIn("/kaggle/working/sham_one_session.log", first)
        self.assertLess(first.index("_SessionTee"), first.index("from kaggle_secrets"))     # before anything that can crash
        self.assertIn("buffering=1", first)                                                  # every line is flushed: a crash still leaves the log

    def test_the_loss_of_every_session_travels_with_the_line_and_the_candidate(self):
        cells = self._code()
        self.assertIn("LOSS_HISTORY = []", cells[7])
        self.assertIn("loss_history.json", cells[7])
        self.assertIn("LOSS_HISTORY.append", cells[9])
        head = cells[11].split("else:\n    import json as _json", 1)[0]
        self.assertIn('"loss_history": LOSS_HISTORY', head)            # the candidate carries it
        self.assertIn('upload_dir / "loss_history.json"', cells[11])   # the published line carries it



def test_recall_batches_reach_far_back_and_are_in_both_mixes():
    import random

    import torch

    import sham_one_line as L

    text = [torch.randint(10, 5000, (4, 512)) for _ in range(12)]
    batches = L.recall_batches(text, random.Random(1), 3, budget=2048)
    assert len(batches) == 3
    for ids, labels in batches:
        assert ids.shape == labels.shape and ids.shape[0] == 1 and ids.shape[1] == 2048
        asked = [i for i, v in enumerate(labels[0].tolist()) if v != -100]
        assert asked and all(int(ids[0, i]) == int(labels[0, i]) for i in asked)
        half = len(asked)
        needle = ids[0, asked[0] - half:].tolist()                       # first half again + second half
        first = next(i for i in range(len(ids[0])) if ids[0, i:i + len(needle)].tolist() == needle)
        assert first < asked[0] - half                                   # the same passage sits earlier: it has to be looked back for
    assert L.MIX_SHARES["recall"] > 0 and L.MIX_SHARES_CHAT["recall"] > 0
    assert L.recall_batches([], random.Random(1), 3) == []


def test_a_memorised_target_does_not_block_a_copy_that_answers_better(monkeypatch):
    import torch

    import sham_one_line as L

    values = {"final": (4.0, 4.08), "guard:dialogue": (2.22, 1.86), "target:identity": (0.00025, 0.0058)}

    class Blend:
        def __init__(self, live, cand):
            self.groups, self.on = {"k": ["w"]}, False

        def blend(self, spec):
            state["on"] = True

        def restore(self):
            state["on"] = False

    state = {"on": False}
    monkeypatch.setattr(L, "Blender", Blend)
    sets = {n: {"kind": "ragged", "rows": [n], "name": n} for n in values}
    monkeypatch.setattr(L, "set_losses", lambda live, sub: torch.tensor([values[sub["rows"][0]][state["on"]]]))
    res = L.whole_copy_check(None, {"w": 1}, sets, log=lambda *a: None)
    assert res["decision"] == "candidate" and res["checks"]["target:identity"]["relative"] == 0.0
    values["target:identity"] = (0.00025, 0.9)                                       # a real loss of the identity answers still blocks
    res = L.whole_copy_check(None, {"w": 1}, sets, log=lambda *a: None)
    assert res["decision"] == "no-change"


def test_the_line_runs_its_own_self_improvement_and_one_failure_does_not_stop_the_rest(monkeypatch):
    import sys
    import types

    import sham_one_line as L

    calls = []
    fake = lambda name, **kw: monkeypatch.setitem(sys.modules, name, types.SimpleNamespace(**kw))
    fake("sham_chat", load_arabic_dialogues=lambda progress, n: ([("س", "ج")] * n, progress))
    fake("sham_reward", guarded_self_reward=lambda m, t, qa, d, gate_fn: calls.append(("reward", len(qa))) or "reward ok")

    def broken(*a, **k):
        raise RuntimeError("x")

    fake("sham_grpo", guarded_grpo=broken)
    fake("sham_correct", revision_gain=lambda *a, **k: calls.append(("correct",)) or {}, format_gain=lambda g: "correct ok")
    tok = types.SimpleNamespace(encode=lambda t: [1])
    progress = {"cidar": 1}
    out = L.self_improve(None, tok, [([1], [1])], progress, 0, "cpu", 7200, log=lambda *_: None)
    assert out[0] == "reward ok" and "RuntimeError" in out[1] and out[2] == "correct ok" and calls == [("reward", 16), ("correct",)] and progress == {"cidar": 1}
    assert L.self_improve(None, tok, [([1], [1])], {}, 0, "cpu", 100, log=lambda *_: None)[0].startswith("self-improvement skipped")


def test_memory_lessons_are_in_the_served_layout():
    import sham_one_line as L

    enc = lambda t: [1000 + ord(c) % 500 for c in t]
    rows = L.memory_examples(enc, n=20, seed=3)
    assert len(rows) == 20
    block, ack = enc("معلومات عن المستخدم — "), enc("حسناً، سأتذكّر ذلك.")
    for ids, labels in rows:
        assert len(ids) == len(labels) and ids[2:2 + len(block)] == block          # the facts are the first turn, as served
        assert any(ids[i:i + len(ack)] == ack for i in range(len(ids)))
        assert any(v != -100 for v in labels)
