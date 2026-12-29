"""Does next-latent prediction help Sham 1? A controlled test beside the line; nothing is served or published into it.

Two copies of the served line train the same steps on the same windows, one with the extra next-latent loss. Both are then measured on the project's frozen windows, and the
difference is reported window by window (paired). The line adopts the loss only if this shows it better."""
from __future__ import annotations

import copy
import random
import time
from pathlib import Path

import torch
import torch.nn.functional as F

from sham_jepa import NextLatent, capture


def windows_of(docs: list, encode, size: int, limit: int, seed: int) -> torch.Tensor:
    rows = []
    for doc in docs:
        ids = encode(doc)
        rows += [ids[i : i + size] for i in range(0, len(ids) - size + 1, size)]
        if len(rows) >= limit:
            break
    random.Random(seed).shuffle(rows)
    return torch.tensor(rows[:limit], dtype=torch.long)


def train_copy(model, windows: torch.Tensor, steps: int, weight: float, batch: int = 4, lr: float = 3e-5, seed: int = 0, seconds: float = 3600) -> int:
    opt_params = [p for p in model.parameters() if p.requires_grad]
    head = held = handle = None
    if weight:
        torch.manual_seed(seed)
        head = NextLatent(model.cfg.d_model)
        held, handle = capture(model.final_norm)
        opt_params = opt_params + list(head.parameters())
    opt = torch.optim.AdamW(opt_params, lr=lr, weight_decay=0.01)
    pick = torch.Generator().manual_seed(seed)          # the same windows in the same order for both copies
    model.train()
    t0, done = time.time(), 0
    for _ in range(steps):
        if time.time() - t0 > seconds:
            break
        x = windows[torch.randint(0, len(windows), (batch,), generator=pick)]
        logits = model(x)[0]
        loss = F.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1))
        if head is not None:
            loss = loss + weight * head(held[0])
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(opt_params, 1.0)
        opt.step()
        done += 1
    if handle is not None:
        handle.remove()
    model.train(False)
    return done


def compare(line, windows: torch.Tensor, sets: dict, steps: int = 600, weight: float = 0.05, seconds: float = 3600, log=print, **kw) -> dict:
    from sham_one_line import paired, set_losses
    control, trial = copy.deepcopy(line), copy.deepcopy(line)
    n_control = train_copy(control, windows, steps, 0.0, seconds=seconds, **kw)
    n_trial = train_copy(trial, windows, n_control, weight, seconds=seconds * 2, **kw)
    result = {"steps": [n_control, n_trial], "weight": weight, "sets": {}}
    for name, spec in sets.items():
        a, b = set_losses(control, spec), set_losses(trial, spec)
        result["sets"][name] = {"control": round(float(a.mean()), 5), "trial": round(float(b.mean()), 5), **{k: round(v, 5) for k, v in paired(b, a).items()}}
        log(f"{name}: control {float(a.mean()):.4f} trial {float(b.mean()):.4f}")
    return result


def run(line_path: str, tokenizer_path: str, out: str, seed: int = 0, steps: int = 600, log=print) -> dict:
    import json

    from checkpoint import load_checkpoint
    from sham_one_line import crawl_texts, load_frozen_sets
    from text_tokenizer import ShamTextTokenizer
    tok = ShamTextTokenizer.load(tokenizer_path)
    line, step, _ = load_checkpoint(Path(line_path), map_location="cpu")
    docs = crawl_texts(seed + step, log=log)
    windows = windows_of(docs, tok.encode, 256, 2000, seed)
    if len(windows) < 64:
        raise RuntimeError(f"only {len(windows)} training windows from the crawl corpus")
    sets = load_frozen_sets(Path(__file__).resolve().parents[2] / "supervision", final=128)
    sets = {k: v for k, v in sets.items() if k not in ("scan", "confirm")}
    result = {"line_step": step, **compare(line, windows, sets, steps=steps, log=log, seed=seed)}
    target = Path(out) / "jepa_ab.json"
    history = json.loads(target.read_text()) if target.exists() else []
    target.write_text(json.dumps(history + [result], indent=1))
    return result
