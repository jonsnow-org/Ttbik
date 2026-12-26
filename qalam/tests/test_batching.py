import threading

import torch

from qalam.batching import QalamBatcher
from qalam.config import tiny_config
from qalam.model import Qalam


def _model():
    torch.manual_seed(0)
    return Qalam(tiny_config()).eval()


def _together(batcher, prompts, lengths, **kw):
    out = [None] * len(prompts)

    def run(i):
        out[i] = batcher.generate(prompts[i], lengths[i], **kw)[0].tolist()
    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(prompts))]
    [t.start() for t in threads]
    [t.join(120) for t in threads]
    return out


def test_agents_writing_together_get_the_tokens_they_would_get_alone():
    m = _model()
    text = m.cfg.text_and_end_ids()
    prompts = [torch.tensor([[text[(7 * i + j * 3) % len(text)] for j in range(5 + 9 * i)]]) for i in range(4)]
    lengths = [12, 20, 6, 16]
    alone = [m.generate(p, max_new=n)[0].tolist() for p, n in zip(prompts, lengths)]
    batcher = QalamBatcher(m)
    assert _together(batcher, prompts, lengths) == alone
    assert batcher.stats["max_together"] > 1
    assert _together(batcher, prompts, lengths) == alone          # and again, on the same scheduler


def test_a_seeded_sample_is_the_same_alone_and_in_company():
    m = _model()
    text = m.cfg.text_and_end_ids()
    prompts = [torch.tensor([text[:8]]), torch.tensor([text[3:20]])]
    alone = [m.generate(p, max_new=10, temperature=0.9, top_p=0.9, seed=5)[0].tolist() for p in prompts]
    assert _together(QalamBatcher(m), prompts, [10, 10], temperature=0.9, top_p=0.9, seed=5) == alone
