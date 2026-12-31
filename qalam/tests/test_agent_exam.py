"""The served and examined model can write tool calls, and the exam passes only real work."""
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import agent_exam  # noqa: E402

from qalam import team, tools  # noqa: E402
from qalam.batching import QalamBatcher  # noqa: E402
from qalam.config import small_config  # noqa: E402
from qalam.model import Qalam  # noqa: E402


def test_decoding_reaches_tool_tokens_only_when_they_are_allowed():
    torch.manual_seed(0)
    cfg = small_config()
    model = Qalam(cfg)
    want = tools.tool_id(cfg, "computer_run")
    batch = QalamBatcher(model)
    x = torch.tensor([[cfg.special_id("USER"), 5, cfg.special_id("ASSISTANT")]])
    assert batch.generate(x, 1, allowed=[want]).tolist() == [[want]]
    assert set(batch.generate(x, 3).reshape(-1).tolist()) <= set(cfg.text_and_end_ids())          # without it, text only
    assert want in team.agent_tokens(cfg, frozenset({"computer_run"}))


class _Model:
    cfg = small_config()


def test_the_exam_counts_done_work_and_not_a_well_formed_call():
    cfg = _Model.cfg
    sp = cfg.special_id
    said = lambda text: list(text.encode("utf-8"))  # noqa: E731
    idle = agent_exam.run(_Model(), lambda t: list(t.encode())[:60], lambda ids: bytes(i for i in ids if i < 256).decode("utf-8", "replace"),
                          per=1, generate=lambda s, n: [sp("TOOL_BEGIN"), tools.tool_id(cfg, "file_read")] + said('{"path": "nothing"}') + [sp("TOOL_END")])
    assert idle["total"] == 10 and idle["passed"] == 0 and {"recover", "build", "recall", "delegate"} <= set(idle["by"])
