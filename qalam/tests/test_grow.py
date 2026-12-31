"""Growing keeps every answer, and the new parts learn."""
import dataclasses

import torch

from qalam.config import ModelConfig, small_config, tiny_config
from qalam.grow import can_grow, grow
from qalam.model import Qalam


def _pair():
    small = tiny_config()
    big = dataclasses.replace(small, width=128, heads=8, kv_heads=4, expert_hidden=192, shared_hidden=96)
    return small, big


def test_the_real_sizes_can_be_grown():
    assert can_grow(small_config(), ModelConfig())


def test_the_grown_model_answers_as_before_and_its_new_parts_learn():
    small, big = _pair()
    torch.manual_seed(1)
    model = Qalam(small)
    with torch.no_grad():                                       # not the fresh initialisation: weights that have moved
        for p in model.parameters():
            p.add_(torch.randn_like(p) * 0.05)
    grown = grow(model, big)
    assert grown.count_parameters() > 1.8 * model.count_parameters() and grown.lm_head.weight is grown.embed.weight
    ids = torch.randint(0, small.text_vocab, (2, 24))
    before, _ = model.eval().forward_causal(ids)
    after, _ = grown.eval().forward_causal(ids)
    a, b = model.lm_head(before), grown.lm_head(after)
    assert torch.allclose(a, b, atol=1e-3), float((a - b).abs().max())
    with torch.no_grad():                                       # the writer's path (latents, think, write) is the same model too
        for m in (model, grown):
            torch.manual_seed(5)
            m.think_loss = float(m.tldm_loss(ids, block=8, generator=torch.Generator().manual_seed(5))[0] if isinstance(m.tldm_loss(ids, block=8, generator=torch.Generator().manual_seed(5)), tuple)
                                 else m.tldm_loss(ids, block=8, generator=torch.Generator().manual_seed(5)))
    assert abs(model.think_loss - grown.think_loss) < 1e-2, (model.think_loss, grown.think_loss)

    grown.train()
    opt = torch.optim.Adam(grown.parameters(), lr=1e-2)
    for _ in range(4):
        h, _ = grown.forward_causal(ids)
        loss = torch.nn.functional.cross_entropy(grown.lm_head(h)[:, :-1].reshape(-1, small.vocab_size), ids[:, 1:].reshape(-1))
        opt.zero_grad()
        loss.backward()
        opt.step()
    assert grown.embed.weight[:, small.width:].abs().max() > 0 and grown.blocks[0].attn.o.weight[small.width:].abs().max() > 0


def test_mini_serves_the_kept_small_model_and_never_looks_for_a_newer_one(tmp_path, monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))
    import server

    monkeypatch.setattr(server, "MINI", True)
    monkeypatch.setattr(server, "CKPT", "ckpt_small.pt")
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    got = []
    monkeypatch.setattr(engine, "_download", lambda name, dest: got.append(name) or dest.write_bytes(b"x"))
    monkeypatch.setattr(engine, "_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("mini asked for a sidecar")))
    engine._fetch_latest()
    engine._fetch_latest()
    assert got == ["tokenizer.json", "ckpt_small.pt"]
    engine.model, engine.last_check = object(), 0.0
    engine.ensure()


def test_the_date_the_server_writes_is_the_date_training_shows():
    import datetime
    import random
    import sys
    from pathlib import Path
    for d in ("serve", "train"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / d))
    import server
    import think_data

    day = datetime.date(2031, 3, 4)
    assert server.dated("مرحبا", day) == think_data.date_line(day) + "\nمرحبا"
    out = think_data.dated_pairs([("س", "ج")] * 200, random.Random(1))
    assert 60 < sum(u.startswith("التاريخ اليوم:") for u, _ in out) < 140 and any(a.startswith("20") for _, a in out)


def test_its_own_web_reading_reaches_the_round(tmp_path, monkeypatch):
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
    sys.path.insert(0, str(root / "scripts" / "ops"))
    monkeypatch.setenv("QALAM_STATE", str(tmp_path / "s"))
    monkeypatch.setenv("SITE_BASE", "https://example.invalid")
    import fetch_model_reading
    from selfimprove import reading_records

    ar, en = "مكتبة المدينة تفتح من التاسعة حتى الخامسة. " * 8, "The city library opens from nine to five every day. " * 8
    assert fetch_model_reading.fetch("qalam", tmp_path, get=lambda url: {"texts": [ar, en, "tiny"]}) == 3
    out = reading_records(str(tmp_path))
    assert len(out["ar"]) == 1 and len(out["en"]) == 1 and reading_records("") == {"ar": [], "en": []}


def test_both_sizes_speak_the_same_codes_so_one_codec_serves_both():
    from qalam.config import ModelConfig, small_config
    a, b = small_config(), ModelConfig()
    for name in ("text_vocab", "image_codes", "audio_codes", "motion_codes", "tool_codes", "image_patch", "audio_sample_rate", "audio_books", "vocab_size"):
        assert getattr(a, name) == getattr(b, name), name


def test_a_batch_computed_in_parts_gives_the_gradients_of_the_whole_batch():
    import sys
    from pathlib import Path

    import torch
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
    import selfimprove as si

    from qalam.config import tiny_config
    from qalam.model import Qalam
    torch.manual_seed(0)
    model = Qalam(tiny_config())
    model.eval()                                                   # no cycle dropout noise in the comparison
    ids = torch.randint(5, 200, (4, 33), generator=torch.Generator().manual_seed(1))
    seg, lm = torch.zeros_like(ids), torch.ones_like(ids)
    grads = {}
    for part in (0, 2):
        model.zero_grad(set_to_none=True)
        torch.manual_seed(7)
        assert si.backward_in_parts(model, ids, seg, lm, part, tldm_weight=0.0, cycle_dropout=False) is not None
        grads[part] = model.lm_head.weight.grad.clone() if hasattr(model.lm_head, "weight") else next(model.parameters()).grad.clone()
    assert torch.allclose(grads[0], grads[2], atol=1e-3)
