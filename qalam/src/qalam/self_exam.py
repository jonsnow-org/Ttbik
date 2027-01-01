"""What a newly loaded Qalam can already do, measured by its own host (owner 2027-01-01: what waits for training must be built and work the moment training delivers).
Each ability opens by itself when the weights that are loaded pass its exam, and closes again if a later copy fails it. No person flips a switch."""
from __future__ import annotations

import base64
import io

import torch

NEED = 0.7
# solid colours: a check that needs no data set and cannot be passed without looking
COLOURS = {"red": ((220, 20, 20), ("أحمر", "حمراء", "red")), "blue": ((20, 40, 220), ("أزرق", "زرقاء", "blue")), "green": ((20, 170, 40), ("أخضر", "خضراء", "green")),
           "yellow": ((240, 220, 20), ("أصفر", "صفراء", "yellow")), "black": ((5, 5, 5), ("أسود", "سوداء", "black")), "white": ((250, 250, 250), ("أبيض", "بيضاء", "white"))}


def passed(result: dict | None, need: float = NEED) -> bool:
    return bool(result) and result.get("total", 0) > 0 and result.get("passed", 0) >= need * result["total"]


def colour_picture(rgb: tuple[int, int, int]) -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (192, 192), rgb).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def sight(model, encode, decode, see) -> dict:
    """`see(cfg, picture_b64) -> ids`: the host's own eye. Names the colour of six plain pictures."""
    cfg = model.cfg
    sp = cfg.special_id
    right = 0
    for rgb, words in COLOURS.values():
        ids = [sp("USER")] + see(cfg, colour_picture(rgb)) + encode("ما لون هذه الصورة؟") + [sp("ASSISTANT")]
        out = model.generate(torch.tensor([ids[-(cfg.max_seq - 25):]], dtype=torch.long), 24, temperature=0.0, stop_id={sp("EOS")}).reshape(-1).tolist()
        said = decode([t for t in out if t < cfg.text_vocab]).lower()
        named = [w for c, (_, ws) in COLOURS.items() for w in ws if w in said]
        right += bool(named) and all(w in words for w in named)        # naming every colour is not seeing
    return {"passed": right, "total": len(COLOURS)}
