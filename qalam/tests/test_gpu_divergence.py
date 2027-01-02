import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import tpu_train  # noqa: E402


def test_a_blown_up_copy_is_seen_and_ordinary_noise_is_not():
    assert not tpu_train.diverged([4.2] * 19, 4.2)                       # too few steps to judge
    assert not tpu_train.diverged([0.1, 5.0] * 10, 2.0)                  # kinds of batches differ
    assert tpu_train.diverged([4.2] * 5 + [120.0] * 15, 4.2)
