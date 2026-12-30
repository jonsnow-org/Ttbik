import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))

import server
import think_data
from qalam.config import small_config
from qalam.data import chat_example


def test_the_served_history_is_the_layout_training_shows():
    cfg = small_config()
    enc = lambda t: list(t.encode("utf-8"))
    turns = think_data.memory_dialogue(random.Random(4))
    trained, mask = chat_example(cfg, enc, "", turns)
    history = [{"q": turns[0][1], "a": turns[1][1]}, {"q": turns[2][1], "a": turns[3][1]}]
    ids = server.with_history(cfg, enc, history, enc(turns[4][1]), 2000)
    served = [cfg.special_id("USER")] + ids + [cfg.special_id("ASSISTANT")]
    assert trained[:len(served)] == served and len(served) < len(trained)
    assert server.with_history(cfg, enc, history, enc("x"), 3) == enc("x")          # no room: the new message alone
    assert turns[-1][1].split()[-1].rstrip(".") in " ".join(t for _, t in turns[:-2])
