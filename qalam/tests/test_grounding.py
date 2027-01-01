"""A source is read only when it is about the question; training shows copying from it and saying when it is silent."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import grounded_data
from qalam import grounding


def test_only_a_relevant_page_is_used():
    page = {"query": {"pages": {"1": {"index": 1, "title": "دمشق", "extract": "دمشق عاصمة سوريا وأقدم مدينة مأهولة.", "fullurl": "https://ar.wikipedia.org/wiki/x"}}}}
    got = grounding.look_up("ما هي عاصمة سوريا؟", fetch=lambda url: page)
    assert got and got[1].startswith("https://ar.") and "دمشق" in got[0]
    assert grounding.look_up("مرحبا كيف حالك اليوم", fetch=lambda url: page) is None
    assert grounding.look_up("؟!", fetch=lambda url: page) is None


def test_the_rows_hold_their_answer_or_say_the_source_does_not():
    rows = grounded_data.pairs(random.Random(1), ["وقعت المعركة عام 1260 قرب عين جالوت وانتصر فيها المماليك انتصارا كبيرا."], 80)
    assert len(rows) == 80
    silent = [a for q, a in rows if a in grounded_data.NONE.values()]
    assert 0 < len(silent) < 30
    assert all(a in q for q, a in rows if a not in grounded_data.NONE.values() and "أكمل" not in q and "Fill" not in q)
