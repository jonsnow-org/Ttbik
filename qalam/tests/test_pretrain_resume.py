"""The pre-training slice resumes: a second run continues from the saved step and keeps the lineage."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(state: Path, steps: int) -> dict:
    env = {**os.environ, "QALAM_STATE": str(state), "QALAM_SIZE": "tiny", "QALAM_BUDGET_MIN": "3", "QALAM_TOTAL_STEPS": str(steps), "QALAM_SEQ": "64", "QALAM_BATCH": "2",
           "QALAM_EVAL_EVERY": "5", "QALAM_SAVE_EVERY": "5", "QALAM_THREADS": "2"}
    out = subprocess.run([sys.executable, str(ROOT / "train" / "pretrain.py")], env=env, capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stdout[-1500:] + out.stderr[-1500:]
    return json.loads((state / "last_slice.json").read_text())


def test_slice_then_resume(tmp_path):
    a = run(tmp_path, 10)
    assert a["start_step"] == 0 and a["end_step"] == 10
    b = run(tmp_path, 15)
    assert b["start_step"] == 10 and b["end_step"] == 15
    side = json.loads((tmp_path / "ckpt.pt.json").read_text())
    assert side["step"] == 15 and side["parent_sha256"]
    assert (tmp_path / "progress.jsonl").read_text().count("\n") >= 3


def test_refuses_a_checkpoint_from_another_path_or_tokenizer(tmp_path):
    import torch
    run(tmp_path, 5)
    blob = torch.load(tmp_path / "ckpt.pt", map_location="cpu", weights_only=True)
    from qalam.checkpoint import save_checkpoint  # noqa: PLC0415
    from qalam import Qalam  # noqa: PLC0415
    from qalam.config import tiny_config  # noqa: PLC0415
    m = Qalam(tiny_config())
    m.load_state_dict(blob["state"])
    save_checkpoint(tmp_path / "ckpt.pt", m, 5, meta={"notebook": "N03", "stage": "pretrain"})          # written by the notebook path
    env = {**os.environ, "QALAM_STATE": str(tmp_path), "QALAM_SIZE": "tiny", "QALAM_BUDGET_MIN": "1", "QALAM_TOTAL_STEPS": "9", "QALAM_SEQ": "64", "QALAM_BATCH": "2", "QALAM_THREADS": "2"}
    out = subprocess.run([sys.executable, str(ROOT / "train" / "pretrain.py")], env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode != 0 and "refusing to resume" in (out.stdout + out.stderr)


def test_a_slice_writes_samples_for_the_panel(tmp_path):
    run(tmp_path, 4)
    d = json.loads((tmp_path / "samples.json").read_text(encoding="utf-8"))
    assert d["step"] == 4 and len(d["samples"]) >= 6 and all("prompt" in x and "completion" in x for x in d["samples"])
