"""Sham Pro's Kaggle training notebooks must fit the 30 GB RAM / 20 GB disk (owner 2026-12-09: the tools notebook peaked at 18.7 GB RAM with 1.3 GB of disk left)."""
import json
import os
import unittest
from pathlib import Path

try:
    import torch
    from torch import nn
except Exception:  # noqa: BLE001
    torch = None

HERE = Path(__file__).resolve().parent


@unittest.skipIf(torch is None, "torch is not installed on this runner")
class TrainableSetTests(unittest.TestCase):
    def tiny(self):
        class M(nn.Module):
            def __init__(self):
                super().__init__()
                self.token_embedding = nn.Embedding(20, 4)
                self.proj = nn.Linear(4, 4)
                self.proj.adapter_down = nn.Parameter(torch.zeros(4, 2))
                self.proj.adapter_up = nn.Parameter(torch.zeros(2, 4))
        return M()

    def test_tools_stage_trains_the_adapters_only_not_the_whole_token_table(self):
        import sham_v2_train as V
        old = os.environ.get("SHAM_V2_STAGE")
        os.environ["SHAM_V2_STAGE"] = "tools"
        try:
            m = self.tiny()
            self.assertEqual(V.freeze_for_media(m, text_vocab=10), 0)
            self.assertFalse(m.token_embedding.weight.requires_grad)
            self.assertTrue(m.proj.adapter_down.requires_grad and m.proj.adapter_up.requires_grad)
            self.assertFalse(m.proj.weight.requires_grad)
        finally:
            os.environ.pop("SHAM_V2_STAGE", None) if old is None else os.environ.update(SHAM_V2_STAGE=old)

    def test_media_stage_still_trains_the_media_rows(self):
        import sham_v2_train as V
        os.environ.pop("SHAM_V2_STAGE", None)
        m = self.tiny()
        self.assertEqual(V.freeze_for_media(m, text_vocab=10), 10)
        self.assertTrue(m.token_embedding.weight.requires_grad)


class NotebookTests(unittest.TestCase):
    def test_the_final_save_frees_the_disk_and_does_not_reload_the_weights(self):
        for rel in ("kaggle_notebooks/sham_v2_tools/sham_v2_tools_train.ipynb", "kaggle_notebooks/sham_v2_media/sham_v2_media_train.ipynb"):
            src = "\n".join("".join(c["source"]) for c in json.load(open(HERE / rel, encoding="utf-8"))["cells"])
            self.assertIn("if True:   # owner 2026-12-09", src, rel)               # step checkpoints always removed before the final save
            self.assertIn("mmap=True)   # mmap: read the small `extra`", src, rel)  # the verification does not load 7 GB into RAM
            self.assertIn("model.zero_grad(set_to_none=True)", src, rel)

    def test_one_step_checkpoint_only(self):
        self.assertIn("keep_last_n_checkpoints=1", (HERE / "sham_v2_train.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
