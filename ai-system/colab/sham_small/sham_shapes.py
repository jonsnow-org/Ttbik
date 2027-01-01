"""Sham 1's picture and video sizes (owner 2027-01-01: not one fixed square). A shape is a grid of its own image codes: the decoder is convolutional and the motion is a
flow field stretched over whatever frame it moves, so one tokenizer serves every shape. The request's own words name the shape; training rows carry the same words."""
from __future__ import annotations

import re

# label (put in front of the caption in training), words that ask for it, grid relative to the tokenizer's square g
SHAPES = (("صورة عمودية", r"عمود|طولي|portrait|vertical|\btall\b", lambda g: (g * 3 // 2, g)),
          ("صورة أفقية", r"أفقي|افقي|عريض|landscape|horizontal|\bwide\b", lambda g: (g, g * 3 // 2)),
          ("صورة صغيرة", r"صغير|مصغر|thumbnail|\bsmall\b|\bicon\b", lambda g: (g // 2, g // 2)))


def shape_of(text: str, g: int) -> tuple[int, int]:
    """(rows, columns) of codes for this request; the tokenizer's own square when it names no shape."""
    for _label, words, grid in SHAPES:
        if re.search(words, text or "", re.I):
            return grid(g)
    return g, g
