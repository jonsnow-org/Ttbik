"""The GPU / TPU session's id check accepts paths that only have rows to measure with."""
import sys
from pathlib import Path

import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import tpu_train  # noqa: E402


def test_a_path_with_only_measuring_rows_is_checked_and_not_a_crash():
    rows = {"ids": torch.tensor([[1, 2, 3]])}
    tpu_train.check_ids({"ar": {"train": rows, "held": rows}, "vision": {"held": rows}}, 10)
    with pytest.raises(AssertionError):
        tpu_train.check_ids({"vision": {"held": {"ids": torch.tensor([[11]])}}}, 10)
