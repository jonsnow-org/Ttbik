import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import selfimprove as si


def test_the_rate_halves_for_each_rolled_back_round_from_the_same_step(tmp_path):
    f = tmp_path / "l.jsonl"
    assert si.backoff_lr(f, 10, 8e-5) == 8e-5
    row = lambda d, s: json.dumps({"decision": d, "step_before": s})
    f.write_text("\n".join([row("trained", 5), row("rolled-back", 10), row("rolled-back", 10)]), encoding="utf-8")
    assert si.backoff_lr(f, 10, 8e-5) == 2e-5
    assert si.backoff_lr(f, 11, 8e-5) == 8e-5                                    # the model moved: the usual rate again
    f.write_text("\n".join([row("rolled-back", 10)] * 9), encoding="utf-8")
    assert si.backoff_lr(f, 10, 8e-5) == 1e-5                                    # never below an eighth
