"""Fair CPU bench: the real ShamSmall class (tiny size), the same data and seed, AdamW against ShamMuon, each at several learning rates; prints the best held-out loss of each.
Run: python sham_muon_bench.py [steps]. Data = this repository's own text as bytes (vocab 256), so it needs no download."""
import sys, glob, time, torch
from pathlib import Path
from model import ShamSmall, ShamSmallConfig
from train import build_optimizer
from sham_muon import build_muon

STEPS = int(sys.argv[1]) if len(sys.argv) > 1 else 300
SEQ, BATCH = 128, 16
root = Path(__file__).resolve().parents[3]
text = b"".join(Path(p).read_bytes() for p in sorted(glob.glob(str(root / "docs" / "*.md")))[:60])
ids = torch.tensor(list(text[: 2_000_000]), dtype=torch.long)
cut = int(len(ids) * 0.95)
train_ids, val_ids = ids[:cut], ids[cut:]


def batch(src, g):
    ix = torch.randint(0, len(src) - SEQ - 1, (BATCH,), generator=g)
    return torch.stack([src[i : i + SEQ] for i in ix])


def run(kind, lr, seed=0):
    torch.manual_seed(seed)
    import os; D = int(os.environ.get("BENCH_D", "128")); L = int(os.environ.get("BENCH_L", "4"))
    cfg = ShamSmallConfig(vocab_size=256, d_model=D, n_layers=L, n_heads=D // 32, n_kv_heads=max(1, D // 64), mlp_hidden=int(D * 2.7), max_seq_len=SEQ, tie_embeddings=True)
    m = ShamSmall(cfg)
    opt = build_muon(m, lr, 0.1) if kind == "muon" else build_optimizer(m, lr, 0.1)
    g = torch.Generator().manual_seed(1)
    gv = torch.Generator().manual_seed(2)
    t0 = time.time()
    m.train()
    for s in range(STEPS):
        for grp in opt.param_groups:
            grp["lr"] = lr * min(1.0, (s + 1) / 20) * (0.1 + 0.9 * 0.5 * (1 + __import__("math").cos(3.14159 * s / STEPS)))
        x = batch(train_ids, g)
        _, loss = m(x, labels=x)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0)
        opt.step()
    m.eval()
    with torch.no_grad():
        v = sum(float(m(batch(val_ids, gv), labels=None)[1] if False else m((x := batch(val_ids, gv)), labels=x)[1]) for _ in range(10)) / 10
    return v, time.time() - t0


if __name__ == "__main__":
    best = {}
    for kind in ("adamw", "muon"):
        for lr in (1e-3, 3e-3, 1e-2, 3e-2):
            v, dt = run(kind, lr)
            print(f"{kind:6s} lr={lr:<7g} held-out loss={v:.4f}  ({dt:.0f}s)", flush=True)
            if kind not in best or v < best[kind][0]:
                best[kind] = (v, lr)
    print("BEST", {k: (round(v, 4), lr) for k, (v, lr) in best.items()})
