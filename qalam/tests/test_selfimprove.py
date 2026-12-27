"""The runner trains Qalam through its own take-apart / merge path end to end (tiny, synthetic, no network)."""
import json
import os
import subprocess
import sys
from pathlib import Path

from qalam.config import tiny_config
from qalam.tokenizer import QalamTokenizer

ROOT = Path(__file__).resolve().parents[1]


def _run(state: Path, steps: int = 20, mode: str = "take-apart") -> dict:
    env = {**os.environ, "QALAM_MODE": mode, "QALAM_STATE": str(state), "QALAM_SIZE": "tiny", "QALAM_BUDGET_MIN": "1", "QALAM_MAX_STEPS": str(steps), "QALAM_PER_TOOL": "2", "QALAM_SEQ": "96", "QALAM_BATCH": "4",
           "QALAM_SLICE_ROWS": "8", "PYTHONPATH": str(ROOT / "src")}
    r = subprocess.run([sys.executable, str(ROOT / "train" / "selfimprove.py")], env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    return json.loads((state / "last_slice.json").read_text(encoding="utf-8"))


def test_two_rounds_resume_cover_every_tool_and_leave_a_ledger(tmp_path):
    cfg = tiny_config()
    texts = ["alpha beta gamma delta kappa sigma omega lambda " * 20, "القاهرة دمشق كتاب علم نهر جبل مدينة ماء " * 20, "def return import class if else for while " * 20,
             "read write edit list search create delete merge run view generate send path url repo branch " * 20]
    QalamTokenizer.train(texts, vocab_size=cfg.text_vocab).save(tmp_path / "tokenizer.json")
    first = _run(tmp_path)
    assert first["path"] == "decompose" and first["tools"] >= 164 and first["decision"] in ("candidate", "no-change", "rolled-back")
    second = _run(tmp_path)
    ledger = [json.loads(x) for x in (tmp_path / "selfimprove_ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(ledger) == 2 and all("copy_steps" in x and "loss_before" in x and "tool_choice_after" in x for x in ledger)
    if first["decision"] == "candidate":
        assert second["start_step"] >= first["end_step"] - 0                       # the second round resumed from the first one's version
    assert (tmp_path / "progress.jsonl").exists() and (tmp_path / "ckpt.pt").exists()


def test_direct_rounds_train_the_model_itself_on_every_path(tmp_path):
    cfg = tiny_config()
    texts = ["alpha beta gamma delta kappa sigma omega lambda " * 20, "القاهرة دمشق كتاب علم نهر جبل مدينة ماء " * 20, "def return import class if else for while " * 20]
    QalamTokenizer.train(texts, vocab_size=cfg.text_vocab).save(tmp_path / "tokenizer.json")
    first = _run(tmp_path, mode="direct")
    assert first["path"] == "direct" and set(first["loss_before"]) == {"ar", "en", "code", "tools", "chat", "think", "agent", "long"}
    assert first["decision"] == "trained" and first["end_step"] == 20, first
    second = _run(tmp_path, mode="direct")
    assert second["start_step"] == 20 and (tmp_path / "opt.pt").exists()


def test_reasoning_answers_are_right_and_agent_steps_really_run():
    import random
    import re
    sys.path.insert(0, str(ROOT / "train"))
    import think_data
    rng = random.Random(1)
    for i in range(60):
        task, out = think_data.reasoning_pair(rng, i % 2 == 0)
        assert "[plan]" in out and out.count("[step]") >= 2 and re.search(r"ANSWER: -?\d+$", out), out
        if "change" in task or "يُرَدّ" in task:
            n, price, paid = [int(x) for x in re.findall(r"\d+", task)]
            assert int(out.rsplit(" ", 1)[1]) == paid - n * price
    cfg = tiny_config()
    ids, mask = think_data.agent_episode(cfg, lambda s: [1] * len(s.split()), random.Random(3))
    assert ids.count(cfg.special_id("TOOL_BEGIN")) == 3 and len(ids) == len(mask) and sum(mask) > 0
