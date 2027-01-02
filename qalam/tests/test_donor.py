"""A donor reaches Qalam only rewritten into its own coordinates and repaired; the live weights are untouched until the ordinary gates accept the copy."""
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

from qalam import donor
from qalam.config import tiny_config
from qalam.model import Qalam


class Fake:
    n_layers = 6

    def __init__(self, cfg, width=40):
        self.width = width
        self.head_dim, self.kv_heads = cfg.width // cfg.heads, cfg.kv_heads
        self.heads = cfg.heads
        g = torch.Generator().manual_seed(3)
        h = self.heads * self.head_dim
        self.w = {"q": torch.randn(h, width, generator=g), "k": torch.randn(self.kv_heads * self.head_dim, width, generator=g), "v": torch.randn(self.kv_heads * self.head_dim, width, generator=g),
                  "o": torch.randn(width, h, generator=g), "gate": torch.randn(64, width, generator=g), "up": torch.randn(64, width, generator=g), "down": torch.randn(width, 64, generator=g)}

    def offsets(self, text):
        return [ord(c) % 50 for c in text], [(i, i + 1) for i in range(len(text))]

    def states(self, ids, layers):
        g = torch.Generator().manual_seed(len(ids))
        return [tuple(torch.randn(len(ids), self.width, generator=g) for _ in range(4)) for _ in layers]

    def weights(self, layer):
        return self.w


def test_only_donor_pieces_differ_and_the_live_model_is_untouched():
    torch.manual_seed(0)
    cfg = tiny_config()
    live = Qalam(cfg).train(False)
    before = {n: p.detach().clone() for n, p in live.named_parameters()}
    batches = [torch.randint(1, 200, (2, 24)) for _ in range(3)]
    texts = ["the same words are read by both " * 3, "نص عربي يقرؤه النموذجان معا " * 3]
    cand = donor.build_candidate(live, Fake(cfg), texts, lambda t: ([ord(c) % 200 + 1 for c in t], [(i, i + 1) for i in range(len(t))]), batches, steps=3)
    assert all(torch.equal(before[n], p) for n, p in live.named_parameters())
    changed = {n for n, p in cand.named_parameters() if not torch.equal(before[n], p)}
    assert changed and all(".attn." in n or ".moe.shared." in n for n in changed), changed
    assert all(torch.isfinite(p).all() for p in cand.parameters())


def test_a_donor_round_comes_one_in_six(tmp_path, monkeypatch):
    import selfimprove as si
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(si, "SIZE", "base")
    assert not si.donor_due(ledger)
    ledger.write_text("{}\n" * 5)
    assert si.donor_due(ledger)
    ledger.write_text("{}\n" * 6)
    assert not si.donor_due(ledger)


def test_a_whole_donor_round_goes_through_the_ordinary_gates(tmp_path):
    """The real runner in donor mode (tiny, no network): the donor copy is built, taken apart by the same gates and recorded; nothing falls back to a direct round."""
    import json
    import os
    import subprocess

    from qalam.tokenizer import QalamTokenizer
    root = Path(__file__).resolve().parents[1]
    cfg = tiny_config()
    texts = ["alpha beta gamma delta kappa sigma omega lambda " * 20, "القاهرة دمشق كتاب علم نهر جبل مدينة ماء " * 20, "def return import class if else for while " * 20,
             "read write edit list search create delete merge run view generate send path url repo branch " * 20]
    QalamTokenizer.train(texts, vocab_size=cfg.text_vocab).save(tmp_path / "tokenizer.json")
    wrapper = (f"import runpy, sys, types\nsys.path[:0] = [{str(root / 'train')!r}, {str(root / 'tests')!r}]\n"
               "from test_donor import Fake\nfrom qalam.config import tiny_config\n"
               "sys.modules['donor_source'] = types.SimpleNamespace(HFDonor=lambda _id: Fake(tiny_config()))\n"
               "import qalam.donor_search as ds\nds.discover = lambda *a, **k: [{'id': 'x/y', 'fit': 'full', 'downloads': 1}]\n"
               f"runpy.run_path({str(root / 'train' / 'selfimprove.py')!r}, run_name='__main__')\n")
    env = {**os.environ, "QALAM_MODE": "donor", "QALAM_STATE": str(tmp_path), "QALAM_SIZE": "tiny", "QALAM_BUDGET_MIN": "1", "QALAM_PER_TOOL": "2", "QALAM_SEQ": "96", "QALAM_BATCH": "4",
           "QALAM_SLICE_ROWS": "8", "QALAM_DONOR_REPAIR_STEPS": "3", "PYTHONPATH": str(root / "src")}
    r = subprocess.run([sys.executable, "-c", wrapper], env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    assert "donor pieces placed" in r.stdout and "donor round skipped" not in r.stdout, r.stdout[-2000:]
    out = json.loads((tmp_path / "last_slice.json").read_text(encoding="utf-8"))
    assert out["path"] == "decompose" and out["donor"] is True and out["decision"] in ("candidate", "no-change", "rolled-back"), out


def test_the_search_keeps_only_what_can_be_taken_apart_into_this_model():
    from qalam.donor_search import discover
    def row(mid, down, licence="apache-2.0", total=200_000_000, **extra):
        return {"id": mid, "downloads": down, "tags": ["license:" + licence], "safetensors": {"total": total}, **extra}
    rows = [row("a/closed", 99, licence="other"), row("b/huge", 98, total=9_000_000_000), row("c/wide-heads", 97), row("d/other-arch", 96), row("e/gguf-copy-GGUF", 95), row("f/gated", 94, gated="manual"),
            row("g/mlp-only", 93), row("h/fits", 10), row("h/second-of-h", 9), row("i/tried", 50)]
    base = {"model_type": "llama", "hidden_size": 576, "num_attention_heads": 9, "num_key_value_heads": 3, "intermediate_size": 1536, "num_hidden_layers": 30}
    cfgs = {"c/wide-heads": {**base, "head_dim": 128}, "d/other-arch": {**base, "model_type": "gpt2"}, "g/mlp-only": {**base, "num_key_value_heads": 9}}
    found = discover(64, 3, exclude=["i/tried"], limit=3, list_models=lambda q, n: rows, get_config=lambda m: cfgs.get(m, base))
    assert [(f["id"], f["fit"]) for f in found] == [("h/fits", "full"), ("g/mlp-only", "mlp")], found
