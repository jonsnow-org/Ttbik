"""A couple of films still leave clips to measure motion with."""
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import media_rows  # noqa: E402


class _Codec:
    def encode(self, x):
        return torch.zeros((1, 4), dtype=torch.long)


def _rows(monkeypatch, films):
    monkeypatch.setattr(media_rows, "held", lambda key: False)          # the usual case: neither film falls to the measuring side
    monkeypatch.setattr(media_rows, "image_layout", lambda cfg, codes: type("L", (), {"ids": codes})())
    monkeypatch.setattr(media_rows, "motion_layout", lambda cfg, codes: type("L", (), {"ids": codes.reshape(-1)})())
    monkeypatch.setattr(media_rows, "_example", lambda cfg, encode, a, b: (a + b, a + b))
    clips = [(f, torch.zeros((4, 3, 96, 96), dtype=torch.uint8)) for f in films]
    return media_rows.motion_rows(None, lambda t: [1], _Codec(), _Codec(), clips, 100)


def test_two_films_keep_one_for_measuring(monkeypatch):
    out = _rows(monkeypatch, ["a"] * 5 + ["b"] * 5)
    assert len(out["train"]) == 5 and len(out["held"]) == 5


def test_one_film_keeps_its_last_clips(monkeypatch):
    out = _rows(monkeypatch, ["a"] * 20)
    assert len(out["train"]) == 18 and len(out["held"]) == 2
