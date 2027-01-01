"""What a newly loaded Qalam can already do, measured by its own host (owner 2027-01-01: what waits for training must be built and work the moment training delivers).
Each ability opens by itself when the weights that are loaded pass its exam, and closes again if a later copy fails it. No person flips a switch."""
from __future__ import annotations

import base64
import io

import torch

from .media import parse_image

NEED = 0.7
# solid colours: a check that needs no data set and cannot be passed without looking
COLOURS = {"red": ((220, 20, 20), ("أحمر", "حمراء", "red")), "blue": ((20, 40, 220), ("أزرق", "زرقاء", "blue")), "green": ((20, 170, 40), ("أخضر", "خضراء", "green")),
           "yellow": ((240, 220, 20), ("أصفر", "صفراء", "yellow")), "black": ((5, 5, 5), ("أسود", "سوداء", "black")), "white": ((250, 250, 250), ("أبيض", "بيضاء", "white"))}


def passed(result: dict | None, need: float = NEED) -> bool:
    if not result or result.get("total", 0) <= 0 or result.get("passed", 0) < need * result["total"]:
        return False
    return result.get("outside", 0) * 2 >= result.get("outside_total", 0)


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


def _write(model, ids: list[int], n: int, allowed=None) -> list[int]:
    sp = model.cfg.special_id
    x = torch.tensor([ids[-(model.cfg.max_seq - n - 1):]], dtype=torch.long)
    # the model takes a list of ids: a set indexed the logits and crashed the drawing exam (live 2027-01-01: «IndexError … got frozenset»)
    return model.generate(x, n, temperature=0.0, allowed=None if allowed is None else sorted(allowed), stop_id={sp("EOS")}).reshape(-1).tolist()


def _same_words(a: str, b: str) -> bool:
    """At least half the words of `a` are in `b`."""
    want, got = a.lower().split(), set(b.lower().split())
    return bool(want) and sum(w in got for w in want) * 2 >= len(want)


def draw(model, encode, codec) -> dict:
    """Draws a plain colour asked in words; the picture made must be that colour."""
    from . import make_media
    cfg = model.cfg
    sp = cfg.special_id
    right = 0
    for rgb, words in COLOURS.values():
        ids = [sp("USER")] + encode(f"ارسم: صورة {words[0]}") + [sp("ASSISTANT")]
        found = make_media.segment(cfg, _write(model, ids, 80, make_media.tokens(cfg, {"image"}) | {sp("EOS")}))
        made = make_media.render(cfg, found[0], found[1], codec) if found and found[0] == "image" else None
        if made:
            from PIL import Image
            mean = Image.open(io.BytesIO(made[1])).convert("RGB").resize((1, 1)).getpixel((0, 0))
            right += min(COLOURS, key=lambda c: sum((x - y) ** 2 for x, y in zip(COLOURS[c][0], mean))) == next(c for c in COLOURS if COLOURS[c][1] == words)
    return {"passed": right, "total": len(COLOURS)}


def hearing(model, encode, decode, items: list, hear) -> dict:
    """`items` = [(id, recording bytes, transcript)] it never trained on (held out); passes one when half the words are right."""
    cfg = model.cfg
    sp = cfg.special_id
    right = 0
    for _key, data, said in items:
        ids = [sp("USER")] + hear(cfg, base64.b64encode(data).decode()) + encode("ماذا قيل؟") + [sp("ASSISTANT")]
        right += _same_words(said, decode([t for t in _write(model, ids, 80) if t < cfg.text_vocab]))
    return {"passed": right, "total": len(items)}


def speech(model, encode, decode, codec, hear) -> dict:
    """Says a sentence and listens to itself with an ear that already passed on real recordings."""
    from . import make_media
    cfg = model.cfg
    sp = cfg.special_id
    right = 0
    sentences = ("good morning", "the door is open", "one two three", "i like this book")
    for text in sentences:
        found = make_media.segment(cfg, _write(model, [sp("USER")] + encode(f"Say: {text}") + [sp("ASSISTANT")], 420, make_media.tokens(cfg, {"audio"}) | {sp("EOS")}))
        made = make_media.render(cfg, found[0], found[1], codec) if found and found[0] == "audio" else None
        if made:
            ids = [sp("USER")] + hear(cfg, base64.b64encode(made[1]).decode()) + encode("What is said?") + [sp("ASSISTANT")]
            right += _same_words(text, decode([t for t in _write(model, ids, 60) if t < cfg.text_vocab]))
    return {"passed": right, "total": len(sentences)}


def video(model, encode, codec, see) -> dict:
    """Moves plain pictures: the stream must be whole and decode (a weak check - there is no reference for "the right movement" of a new picture)."""
    from . import make_media
    cfg = model.cfg
    sp = cfg.special_id
    right = 0
    for rgb, _words in list(COLOURS.values())[:3]:
        picture = see(cfg, colour_picture(rgb))
        found = make_media.segment(cfg, _write(model, [sp("USER")] + picture + encode("حرّك هذه الصورة.") + [sp("ASSISTANT")], 90,
                                               make_media.tokens(cfg, {"video"}) | {sp("EOS")}))
        right += bool(found and found[0] == "video" and make_media.render(cfg, "video", found[1], codec, parse_image(cfg, torch.tensor(picture))))
    return {"passed": right, "total": 3}


def grounded(model, encode, decode) -> dict:
    """Answers from a source it has never seen, in wording training does not use."""
    from .grounding import frame
    cfg = model.cfg
    sp = cfg.special_id
    cases = (("مكتبة النخيل تفتح يوم 17 من كل شهر وتقع قرب الميناء القديم.", "متى تفتح مكتبة النخيل؟", "17"),
             ("The lighthouse keeper Marta keeps 43 lamps in the north tower.", "How many lamps does Marta keep?", "43"),
             ("فاز فريق الصقور بالكأس بنتيجة 5 مقابل 2 في ملعب الزيتون.", "من فاز بالكأس؟", "الصقور"),
             ("The museum's oldest map was drawn in Cadiz by a sailor.", "Where was the oldest map drawn?", "Cadiz"),
             ("رقم رحلة القطار إلى الشمال هو 861 وتنطلق فجرًا.", "ما رقم رحلة القطار؟", "861"),
             ("Her blue bicycle was sold to a baker named Tomas.", "Who bought the bicycle?", "Tomas"))
    right = 0
    for source, question, answer in cases:
        ids = [sp("USER")] + encode(frame(source, question)) + [sp("ASSISTANT")]
        right += answer.lower() in decode([t for t in _write(model, ids, 40) if t < cfg.text_vocab]).lower()
    return {"passed": right, "total": len(cases)}
