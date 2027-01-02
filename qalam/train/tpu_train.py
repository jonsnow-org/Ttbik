"""Qalam on Kaggle's free TPU (owner 2026-12-30: use the 20 weekly TPU hours for Qalam first).

What it does, in one session of the notebook qalam/notebooks/kaggle_tpu:
  1. downloads the LIVE weights from the public GitHub release `qalam-state` (ckpt.pt + its sidecar, tokenizer.json, the ledger) and checks them: the architecture hash must be the frozen
     one (FROZEN_HASH["base"]; a small state is widened first), the tokenizer's SHA-256 must be the one the checkpoint was trained with, and the tokenizer must satisfy the model's contract;
  2. builds the SAME training data as a GitHub round (selfimprove.build_domains: language, code, every tool, chat, reasoning, agents, long context), but from a window of the sources
     that the GitHub rounds will not reach for a long time, so the TPU copy and the rounds do not train on the same rows;
  3. trains a copy on every TPU core (data parallel, one process per core) with the direct round's recipe: AdamW at QALAM_DIRECT_LR (5e-5) with warm-up and cosine decay, betas 0.9/0.95,
     weight decay 0.1, gradient clip 1.0, the late T-LDM weight, next-part prediction, one long document every LONG_EVERY steps;
  4. measures the held-out loss of every path before and after ON THE CPU with Qalam's own code (selfimprove.mean_loss), then writes the copy to the private Kaggle dataset `qalam-tpu-copy`.

It NEVER writes to `qalam-state`: adopting the copy (measure on the held-out rows, accept or refuse) is the GitHub round's job (selfimprove.py).

Why the training step is not qalam.training.joint_loss itself: XLA compiles one program per tensor shape, and three places of the eager code give a new shape on every step (the MoE picks its
rows with nonzero(), the T-LDM loss splits the row at a random position and indexes with a boolean mask, the next-part predictor slices each row to its first document). On a TPU that is a
compile per step. The twins below compute the SAME values with fixed shapes (all experts gated by a dense weight that is zero where the router did not pick them; the split drawn from a
few fixed positions; masked means). tests/test_tpu_train.py checks on the CPU that each twin equals the original.

Environment:
  QALAM_TPU_DIR        working directory                                  default /kaggle/working/qalam_tpu
  QALAM_TPU_HOURS      wall-clock hours this session may train            default 6.0
  QALAM_TPU_AHEAD      how many rounds ahead of the GitHub rounds the data window starts   default 200
  QALAM_RELEASE_BASE   where the live state is read                       default this repository's release qalam-state
  QALAM_TPU_PUBLISH    1 = write the copy to the Kaggle dataset           default 1
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT / "train", ROOT / "notebooks"):
    sys.path.insert(0, str(p))

BACKEND = os.environ.get("QALAM_BACKEND", "tpu")      # "gpu": one CUDA device (the notebook qalam/notebooks/kaggle_gpu)
WORK = Path(os.environ.get("QALAM_TPU_DIR", "/kaggle/working/qalam_tpu"))
STATE = WORK / "state"
os.environ.setdefault("QALAM_STATE", str(STATE))            # selfimprove reads its data cache and its round counter from here (never the real qalam-state)
os.environ.setdefault("QALAM_ARTICLES", "4000")             # eight cores take far more rows per hour than one runner: a wider window of every source

from qalam import Qalam  # noqa: E402
from qalam.checkpoint import load_checkpoint, save_checkpoint  # noqa: E402
from qalam.config import FROZEN_HASH, ModelConfig, config_hash  # noqa: E402
from qalam.grow import grow  # noqa: E402
from qalam.layers import MoE  # noqa: E402
from qalam.predict import MIN_SPAN, NextLatent  # noqa: E402
from qalam.tokenizer import QalamTokenizer  # noqa: E402

RELEASE = os.environ.get("QALAM_RELEASE_BASE", "https://github.com/jonsnow-org/Ttbik/releases/download/qalam-state").rstrip("/")
HOURS = float(os.environ.get("QALAM_TPU_HOURS", "6.0"))
AHEAD = int(os.environ.get("QALAM_TPU_AHEAD", "200"))
DATASET = "qalam-gpu-copy" if BACKEND == "gpu" else "qalam-tpu-copy"
SPLITS_SHORT = (64, 160, 288, 416)                          # fixed T-LDM split positions (prefix lengths) for the 512-token rows: four programs instead of ~500
SPLITS_LONG = (256, 768, 1280, 1792)                        # and for the long-document rows
_T0 = time.time()


def say(msg: str) -> None:
    print(f"[tpu {time.time() - _T0:7.0f}s] {msg}", flush=True)


# ------------------------------------------------------------------------------------------------ fixed-shape twins of Qalam's own training code
def dense_moe_forward(self: MoE, x: torch.Tensor) -> torch.Tensor:
    """MoE.forward (training branch) with every expert run on every row and weighted by the router's renormalised top-k probability (0 where it did not pick the expert).
    Same output and the same balance term; four times the expert work, but no data-dependent shapes."""
    b, t, d = x.shape
    flat = x.reshape(-1, d)
    logits = self.router(flat)
    probs = torch.softmax(logits, dim=-1)
    z = torch.logsumexp(logits, dim=-1).pow(2).mean()
    top_p, top_i = probs.topk(self.k, dim=-1)
    top_p = top_p / top_p.sum(dim=-1, keepdim=True)
    onehot = F.one_hot(top_i, self.e).to(probs.dtype)                     # [N, k, E]
    gate = (onehot * top_p.unsqueeze(-1)).sum(dim=1)                       # [N, E]
    out = torch.zeros_like(flat)
    for e, expert in enumerate(self.experts):
        out = out + expert(flat) * gate[:, e:e + 1]
    load = onehot.sum(dim=1).mean(dim=0) / self.k
    self._record(self.e * (load * probs.mean(dim=0)).sum() + 1e-3 * z)
    if self.shared is not None:
        out = out + self.shared(flat)
    return out.view(b, t, d)


def static_next_latent(module: NextLatent, hidden: torch.Tensor, segments: torch.Tensor | None = None, floor: float = 0.1) -> torch.Tensor:
    """NextLatent.forward with masked means in place of per-row slices."""
    b, t, w = hidden.shape
    pos = torch.arange(t, device=hidden.device)
    if segments is None:
        n = torch.full((b,), t, device=hidden.device, dtype=torch.long)
    else:
        n = (segments[:, :t] == segments[:, :1]).sum(dim=1)
    half = n // 2
    first = (pos[None, :] < half[:, None]).float()                         # [b, t]
    second = ((pos[None, :] >= half[:, None]) & (pos[None, :] < n[:, None])).float()
    h = hidden.float()
    context = (h * first[..., None]).sum(1) / first.sum(1, keepdim=True).clamp(min=1.0)
    target = (h.detach() * second[..., None]).sum(1) / second.sum(1, keepdim=True).clamp(min=1.0)
    keep = (n >= MIN_SPAN).float()                                         # rows with two halves worth predicting
    count = keep.sum()
    per = 1 - F.cosine_similarity(module.predict(context), target, dim=-1)
    loss = (per * keep).sum() / count.clamp(min=1.0)
    mean = (context * keep[:, None]).sum(0) / count.clamp(min=1.0)
    var = (((context - mean) ** 2) * keep[:, None]).sum(0) / (count - 1).clamp(min=1.0)   # unbiased, as torch.std
    spread = F.relu(floor - var.clamp(min=0.0).sqrt()).mean()
    loss = loss + spread * (count > 1).float()
    return loss + hidden.sum() * 0.0 * (count == 0).float()


def static_tldm_loss(model: Qalam, ids: torch.Tensor, split: int, generator: torch.Generator, block: int = 16, cycles: int | None = None,
                     loss_mask: torch.Tensor | None = None, segments: torch.Tensor | None = None) -> torch.Tensor:
    """Qalam.tldm_loss at a GIVEN split, with the boolean indexing replaced by masks. `generator` is a CPU generator: it draws the mask ratio and the mask exactly as the original
    does after drawing its split."""
    b, t = ids.shape
    cyc = model._cycles(cycles)
    dev = ids.device
    pad, mask_id = model.cfg.special_id("PAD"), model.cfg.special_id("MASK")
    target = ids[:, split:split + block]
    trainable = target != pad
    if loss_mask is not None:
        trainable = trainable & loss_mask[:, split:split + block].bool()
    key_mask = prefix_allow = None
    if segments is not None:
        bseg, first = segments[:, split:split + block], segments[:, split:split + 1]
        same = bseg == first
        trainable = trainable & same
        key_mask = segments[:, :split] == first
        key_mask = key_mask | ~key_mask.any(dim=1, keepdim=True)
        prefix_allow = key_mask[:, None, None, :]
        target = torch.where(same, target, torch.full_like(target, pad))
    model.reset_aux()
    h, cache = model.forward_causal(ids[:, :split], None, cyc, segments=None if segments is None else segments[:, :split])
    latents = model.think(model.compress(h, key_mask=key_mask), cyc)
    ratio = (0.15 + 0.85 * torch.rand((b, 1), generator=generator)).to(dev)
    mask = (torch.rand((b, block), generator=generator).to(dev) < ratio) & trainable
    need = ~mask.any(dim=1) & trainable.any(dim=1)
    first_idx = trainable.float().argmax(dim=1)
    mask = mask | (need[:, None] & F.one_hot(first_idx, block).bool())
    inp = torch.where(mask, torch.full_like(target, mask_id), target)
    logits = model.write(inp, cache, latents, cyc, prefix_allow=prefix_allow)
    per = F.cross_entropy(logits.reshape(-1, logits.shape[-1]).float(), target.reshape(-1), reduction="none")
    m = mask.reshape(-1).float()
    return (per * m).sum() / m.sum().clamp(min=1.0) + logits.float().sum() * 0.0


def static_joint_loss(model: Qalam, ids: torch.Tensor, cyc: int, split: int, generator: torch.Generator, tldm_weight: float = 0.15, aux_weight: float = 0.01,
                      block: int = 16, z_weight: float = 1e-4, loss_mask: torch.Tensor | None = None, segments: torch.Tensor | None = None,
                      next_latent: NextLatent | None = None, next_weight: float = 0.05) -> tuple[torch.Tensor, dict]:
    """qalam.training.joint_loss with the cycles and the split chosen by the caller and every term kept as a tensor (no host read inside a step)."""
    held: list = []
    hook = model.final_norm.register_forward_hook(lambda _m, _i, out: held.append(out)) if next_latent is not None else None
    try:
        logits, _aux = model(ids[:, :-1], cycles=cyc, segments=None if segments is None else segments[:, :-1])
    finally:
        if hook is not None:
            hook.remove()
    lf = logits.reshape(-1, logits.shape[-1]).float()
    per = F.cross_entropy(lf, ids[:, 1:].reshape(-1), reduction="none")
    valid = ids[:, 1:] != model.cfg.special_id("PAD")
    if segments is not None:
        valid = valid & (segments[:, 1:] == segments[:, :-1])
    if loss_mask is not None:
        valid = valid & loss_mask[:, 1:].bool()
    w = valid.reshape(-1).float()
    causal = (per * w).sum() / w.sum().clamp(min=1.0)
    zloss = torch.logsumexp(lf, dim=-1).pow(2).mean()
    diffusion = (static_tldm_loss(model, ids, split, generator, block=block, cycles=cyc, loss_mask=loss_mask, segments=segments)
                 if tldm_weight > 0 else causal.new_zeros(()))
    aux = model.aux_loss()
    total = causal + tldm_weight * diffusion + aux_weight * aux + z_weight * zloss
    terms = {"causal": causal.detach(), "tldm": diffusion.detach(), "aux": aux.detach()}
    if next_latent is not None:
        ahead = static_next_latent(next_latent, held[0], None if segments is None else segments[:, :-1])
        total = total + next_weight * ahead
        terms["next"] = ahead.detach()
    return total, terms


def patch_for_xla(model: Qalam) -> None:
    """The model's own modules, with the fixed-shape MoE and without the host-side id check (the rows are checked on the CPU when they are built)."""
    for blk in model.blocks:
        blk.moe.forward = dense_moe_forward.__get__(blk.moe, MoE)
    model._check_ids = lambda ids: None


def pick_split(rng: random.Random, t: int, block: int = 16) -> int:
    choices = [s for s in (SPLITS_LONG if t > 600 else SPLITS_SHORT) if 1 <= s <= t - block]
    return rng.choice(choices) if choices else max(1, (t - block) // 2)


# ------------------------------------------------------------------------------------------------ the live state (read only)
def fetch_state(dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("ckpt.pt", "ckpt.pt.json", "tokenizer.json", "selfimprove_ledger.jsonl"):
        req = urllib.request.Request(f"{RELEASE}/{name}", headers={"User-Agent": "qalam-tpu"})
        with urllib.request.urlopen(req, timeout=600) as r, open(dst / (name + ".part"), "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        os.replace(dst / (name + ".part"), dst / name)
    for name in ("image_codec_pinned.pt", "audio_codec_pinned.pt", "motion_codec_pinned.pt"):        # only once a round has pinned them
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{RELEASE}/{name}", headers={"User-Agent": "qalam-tpu"}), timeout=600) as r, open(dst / name, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        except OSError:
            (dst / name).unlink(missing_ok=True)
    say("live state downloaded: " + ", ".join(f"{p.name} {p.stat().st_size:,} B" for p in sorted(dst.iterdir())))


def load_live(src: Path):
    """-> (model, sidecar, tokenizer, tokenizer sha). The TPU trains the FULL size (owner 2026-12-31): a state that is still the small one is widened first, by the same
    function the GitHub round uses (the answers do not change). Refuses a changed architecture, a tokenizer other than the checkpoint's, or one that breaks the contract."""
    cfg = ModelConfig()
    if config_hash(cfg) != FROZEN_HASH["base"]:
        raise SystemExit("the frozen architecture changed in the code: refusing to train")
    tok_path = src / "tokenizer.json"
    tok = QalamTokenizer.load(tok_path)
    tok.check_contract(cfg)
    tok_sha = hashlib.sha256(tok_path.read_bytes()).hexdigest()
    live, side = load_checkpoint(src / "ckpt.pt")
    want = (side.get("meta") or {}).get("tokenizer_sha256")
    if want and want != tok_sha:
        raise SystemExit("the tokenizer differs from the one the live checkpoint was trained with: refusing to train")
    if side["config_hash"] == FROZEN_HASH["small"]:
        live = grow(live, cfg)
        say("the live state is still the small size: widened to the full size before training")
        save_checkpoint(src / "ckpt.pt", live, int(side["step"]), parent_sha=side["sha256"], meta={**(side.get("meta") or {}), "config_hash": config_hash(cfg)})
        live, side = load_checkpoint(src / "ckpt.pt")
    if side["config_hash"] != FROZEN_HASH["base"]:
        raise SystemExit("the live checkpoint is neither size of the frozen design: refusing to train")
    return live, side, tok, tok_sha


def prepare_round_counter(src: Path, dst: Path) -> int:
    """selfimprove picks its data window from the number of rounds in the ledger. This private copy of the counter is the real number plus AHEAD, so the TPU copy reads windows the
    GitHub rounds reach only AHEAD rounds later. Only this working directory sees it; nothing here is published or written back."""
    led = src / "selfimprove_ledger.jsonl"
    rounds = sum(1 for ln in led.read_text(encoding="utf-8").splitlines() if ln.strip()) if led.exists() else 0
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "selfimprove_ledger.jsonl").write_text("".join(json.dumps({"tpu_window": i}) + "\n" for i in range(rounds + AHEAD)), encoding="utf-8")
    os.environ["QALAM_OFFSET"] = str(int(os.environ["QALAM_ARTICLES"]) * (1 + (rounds + AHEAD) % 400))
    return rounds


# ------------------------------------------------------------------------------------------------ training on every core
def _train_worker(index: int, plan: dict) -> None:
    import torch_xla
    import torch_xla.core.xla_model as xm
    import torch_xla.runtime as xr

    import selfimprove as si
    dev = torch_xla.device() if hasattr(torch_xla, "device") else xm.xla_device()
    rank, world = xr.global_ordinal(), xr.world_size()
    domains = torch.load(plan["domains"], map_location="cpu", weights_only=False)
    model, _side = load_checkpoint(plan["ckpt"], expect_hash=FROZEN_HASH["base"])
    patch_for_xla(model)
    model.to(dev).train()
    opt = torch.optim.AdamW(model.parameters(), lr=plan["lr"], betas=(0.9, 0.95), weight_decay=0.1, foreach=False)
    ahead = NextLatent(model.cfg.width).to(dev) if plan["next_latent"] else None
    ahead_opt = torch.optim.AdamW(ahead.parameters(), lr=plan["lr"], foreach=False) if ahead is not None else None
    rng, g = random.Random(plan["start_step"] * 31 + rank), torch.Generator().manual_seed(1000 + plan["start_step"] + 7919 * rank)
    tgen = torch.Generator().manual_seed(17 + rank)
    params = [p for p in model.parameters() if p.requires_grad]
    deadline = plan["t_end"]
    planned = plan["max_steps"]
    n, t_meas, log = 0, None, []
    while n < planned:
        if plan["long_every"] and (n + 1) % plan["long_every"] == 0:
            row = si._take(domains["long"]["train"], [rng.randrange(domains["long"]["train"]["ids"].shape[0])])
            ids, seg, lm = row["ids"], row["segments"], row["loss_mask"]
        else:
            ids, seg, lm = si.sample_batch(domains, rng, g)
        ids, seg, lm = ids.to(dev), seg.to(dev), lm.to(dev)
        frac = min(1.0, n / max(1, planned))
        lr_now = plan["lr"] * min(1.0, (n + 1) / 50) * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * frac)))
        for gp in opt.param_groups:
            gp["lr"] = lr_now
        tl = 3.0 + (0.15 - 3.0) * min(1.0, (plan["start_step"] + n) / 18000)
        cyc = rng.randint(1, model.cfg.cycles)
        opt.zero_grad(set_to_none=True)
        if ahead_opt is not None:
            ahead_opt.zero_grad(set_to_none=True)
        loss, terms = static_joint_loss(model, ids, cyc, pick_split(rng, ids.shape[1]), tgen, tldm_weight=tl, segments=seg, loss_mask=lm * (seg >= 0), next_latent=ahead)
        loss.backward()
        xm.reduce_gradients(opt)                                            # data parallel: every core applies the mean gradient of all cores
        if ahead_opt is not None:
            xm.reduce_gradients(ahead_opt)
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        if ahead_opt is not None:
            ahead_opt.step()
        xm.mark_step()
        n += 1
        if n == 60:
            t_meas = time.time()                                            # the compiles are mostly behind: time the next steps
        if n % 50 == 0:
            causal = float(terms["causal"].cpu())
            # stop together: a non-finite loss on any core, or the session's deadline on any core, stops every core at this same step (a core that stopped alone would hang the others)
            flag = torch.tensor(float((not math.isfinite(causal)) or time.time() > deadline), device=dev)
            if float(xm.all_reduce(xm.REDUCE_MAX, flag).cpu()) > 0:
                planned = n
            log.append({"step": n, "causal": round(causal, 4), "tldm": round(float(terms["tldm"].cpu()), 4), "lr": lr_now, "t": round(time.time() - _T0)})
            if rank == 0:
                say(f"core 0 step {n}/{planned} causal {causal:.3f} tldm {log[-1]['tldm']:.3f} lr {lr_now:.2e}")
            if n == 200 and t_meas:
                per_step = torch.tensor((time.time() - t_meas) / (n - 60), device=dev)
                per_step = float(xm.all_reduce(xm.REDUCE_MAX, per_step).cpu())
                left = max(0.0, deadline - time.time())
                planned = min(planned, n + int(left / max(per_step, 1e-3)))     # every core computes the same number from the same reduced value
                if rank == 0:
                    say(f"measured {per_step:.2f} s per step on {world} cores: this session trains {planned} steps")
    xm.rendezvous("trained")
    if rank == 0:
        cpu_state = {k: v.detach().cpu() for k, v in model.state_dict().items()}
        torch.save({"state": cpu_state, "steps": n, "log": log, "world": world, "device": str(xm.xla_device_hw(dev)) if hasattr(xm, "xla_device_hw") else "TPU"}, plan["out"])
    xm.rendezvous("saved")


def diverged(recent: list, best: float) -> bool:
    """The copy has blown up: the mean of the last steps is far above the best it reached (batches of different kinds differ a lot, so only a large jump counts)."""
    return len(recent) >= 20 and sum(recent[-20:]) / 20 > max(3.0 * best, 15.0)


def train_gpu(plan: dict) -> None:
    """The same recipe on one CUDA device (mixed precision), for the free Kaggle GPU; also runs on the CPU (tests). Same output file as the TPU cores write."""
    dev = torch.device(plan.get("device") or "cuda")
    # float32 by default: with float16 autocast the session of 2027-01-02 went from loss 4 to 130 between steps 150 and 300 and ended non-finite (hours of GPU lost)
    amp = dev.type == "cuda" and os.environ.get("QALAM_GPU_AMP") == "1"
    import selfimprove as si
    domains = torch.load(plan["domains"], map_location="cpu", weights_only=False)
    model, _side = load_checkpoint(plan["ckpt"])
    model.to(dev).train()
    opt = torch.optim.AdamW(model.parameters(), lr=plan["lr"], betas=(0.9, 0.95), weight_decay=0.1)
    ahead = NextLatent(model.cfg.width).to(dev) if plan["next_latent"] else None
    ahead_opt = torch.optim.AdamW(ahead.parameters(), lr=plan["lr"]) if ahead is not None else None
    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    rng, g = random.Random(plan["start_step"] * 31), torch.Generator().manual_seed(1000 + plan["start_step"])
    tgen = torch.Generator().manual_seed(17)
    params = [p for p in model.parameters() if p.requires_grad]
    n, log, t0 = 0, [], time.time()
    recent, best, good = [], float("inf"), None
    while n < plan["max_steps"] and time.time() < plan["t_end"]:
        if plan["long_every"] and (n + 1) % plan["long_every"] == 0:
            row = si._take(domains["long"]["train"], [rng.randrange(domains["long"]["train"]["ids"].shape[0])])
            ids, seg, lm = row["ids"], row["segments"], row["loss_mask"]
        else:
            ids, seg, lm = si.sample_batch(domains, rng, g)
        ids, seg, lm = ids.to(dev), seg.to(dev), lm.to(dev)
        frac = min(1.0, (time.time() - t0) / max(1.0, plan["t_end"] - t0))
        lr_now = plan["lr"] * min(1.0, (n + 1) / 50) * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * frac)))
        for gp in opt.param_groups:
            gp["lr"] = lr_now
        tl = 3.0 + (0.15 - 3.0) * min(1.0, (plan["start_step"] + n) / 18000)
        cyc = rng.randint(1, model.cfg.cycles)
        opt.zero_grad(set_to_none=True)
        if ahead_opt is not None:
            ahead_opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.float16, enabled=amp):
            loss, terms = static_joint_loss(model, ids, cyc, pick_split(rng, ids.shape[1]), tgen, tldm_weight=tl, segments=seg, loss_mask=lm * (seg >= 0), next_latent=ahead)
        if torch.isfinite(loss):
            recent = (recent + [float(terms["causal"])])[-20:]
        if not torch.isfinite(loss) or diverged(recent, best):
            say(f"the copy diverged at step {n}: it stops here" + (" and the last good weights are kept" if good else ""))
            if good:
                model.load_state_dict(good)
            break
        if len(recent) == 20:
            best = min(best, sum(recent) / 20)
            if n % 100 == 0 and sum(recent) / 20 <= 1.2 * best:
                good = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        scaler.scale(loss).backward()
        scaler.unscale_(opt)
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        scaler.step(opt)
        if ahead_opt is not None:
            scaler.step(ahead_opt)
        scaler.update()
        n += 1
        if n % 50 == 0:
            log.append({"step": n, "causal": round(float(terms["causal"]), 4), "tldm": round(float(terms["tldm"]), 4), "lr": lr_now, "t": round(time.time() - t0)})
            say(f"gpu step {n} causal {log[-1]['causal']:.3f} tldm {log[-1]['tldm']:.3f} lr {lr_now:.2e} ({(time.time() - t0) / n:.2f} s/step)")
    torch.save({"state": {k: v.detach().cpu() for k, v in model.state_dict().items()}, "steps": n, "log": log, "world": 1,
                "device": torch.cuda.get_device_name(0) if dev.type == "cuda" else "cpu"}, plan["out"])


def _launch(plan: dict) -> None:
    if BACKEND == "gpu":
        return train_gpu(plan)
    import torch_xla
    if hasattr(torch_xla, "launch"):
        torch_xla.launch(_train_worker, args=(plan,))
    else:
        import torch_xla.distributed.xla_multiprocessing as xmp
        xmp.spawn(_train_worker, args=(plan,))


# ------------------------------------------------------------------------------------------------ the session
def publish(out_dir: Path) -> str:
    """Writes the copy to the private Kaggle dataset (a new version, or the first one). The account key comes from the environment, else from the private sham-runtime-creds dataset
    attached to the notebook (an auto-pushed notebook gets no Kaggle secrets), the same way qalam-image-codec keeps its codec. Nothing of it is printed."""
    if os.environ.get("QALAM_TPU_PUBLISH", "1") == "0":
        return "not published (QALAM_TPU_PUBLISH=0)"
    if not (os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY")):
        import glob
        for f in glob.glob("/kaggle/input/**/kaggle.json", recursive=True):
            c = json.load(open(f, encoding="utf-8"))
            os.environ["KAGGLE_USERNAME"], os.environ["KAGGLE_KEY"] = c["username"], c["key"]
            break
    if not (os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY")):
        return "not published: no Kaggle account key in this session"
    user = os.environ["KAGGLE_USERNAME"]
    (out_dir / "dataset-metadata.json").write_text(json.dumps({"title": DATASET, "id": f"{user}/{DATASET}", "licenses": [{"name": "unknown"}]}), encoding="utf-8")
    r = subprocess.run(["kaggle", "datasets", "version", "-p", str(out_dir), "-m", "Qalam TPU copy", "-r", "zip"], capture_output=True, text=True)
    text = r.stdout + r.stderr
    if r.returncode != 0 or "error" in text.lower():
        if "403" in text or "404" in text or "not found" in text.lower() or "does not exist" in text.lower():          # the first copy: the dataset does not exist yet (created private)
            r = subprocess.run(["kaggle", "datasets", "create", "-p", str(out_dir), "-r", "zip"], capture_output=True, text=True)
            text = r.stdout + r.stderr
    ok = r.returncode == 0 and "error" not in text.lower()
    return "published" if ok else "publish failed: " + text[-300:]


def check_ids(domains: dict, vocab: int) -> None:
    """Every token id is checked here, once, on the CPU (the TPU twin skips the per-step check). The media paths have only rows to measure with (their
    training rows join the chat rows): the first GPU session of the week died on the missing «train» before it trained a step (2027-01-02)."""
    for d, v in domains.items():
        for k in ("train", "held"):
            if k in v:
                ids = v[k]["ids"]
                assert int(ids.min()) >= 0 and int(ids.max()) < vocab, f"{d}/{k}: token id outside the vocabulary"


def main() -> int:
    import selfimprove as si
    src, out = WORK / "live", WORK / "copy"
    for d in (src, out):
        shutil.rmtree(d, ignore_errors=True)
    fetch_state(src)
    live, side, tok, tok_sha = load_live(src)
    start_step, parent = int(side["step"]), side["sha256"]
    rounds = prepare_round_counter(src, STATE)
    say(f"live weights step {start_step:,} ({parent[:12]}), architecture {config_hash(live.cfg)}, tokenizer {tok_sha[:12]}; GitHub rounds so far {rounds}, data window +{AHEAD}")
    shutil.copy2(src / "tokenizer.json", STATE / "tokenizer.json")
    for pin in src.glob("*_codec_pinned.pt"):
        shutil.copy2(pin, STATE / pin.name)
    torch.set_num_threads(max(1, (os.cpu_count() or 4) - 2))
    domains = si.build_domains(tok, live.cfg)
    si.add_vision(tok, live.cfg, domains, rounds)          # the media paths too (they were trained on the CPU round only): the pinned codecs come with the live state
    si.add_media(tok, live.cfg, domains, rounds)
    check_ids(domains, live.cfg.vocab_size)
    paths = [d for d in si.DOMAINS] + ["long"]
    before = {d: si.mean_loss(live, domains[d]["held"]) for d in paths}
    say("held-out loss before: " + " ".join(f"{d}={v:.3f}" for d, v in before.items()))
    dom_file = WORK / "domains.pt"
    torch.save({k: v for k, v in domains.items()}, dom_file)
    t_end = _T0 + HOURS * 3600
    plan = {"domains": str(dom_file), "ckpt": str(src / "ckpt.pt"), "out": str(WORK / "trained.pt"), "start_step": start_step, "lr": si.DIRECT_LR,
            "long_every": si.LONG_EVERY, "next_latent": os.environ.get("QALAM_NEXT_LATENT", "1").strip() != "0", "t_end": t_end,
            "max_steps": int(os.environ.get("QALAM_TPU_MAX_STEPS", "200000"))}
    _launch(plan)
    blob = torch.load(WORK / "trained.pt", map_location="cpu", weights_only=False)
    trained = Qalam(live.cfg)
    trained.load_state_dict(blob["state"])
    n = int(blob["steps"])
    after = {d: si.mean_loss(trained, domains[d]["held"]) for d in paths}
    say("held-out loss after:  " + " ".join(f"{d}={after[d]:.3f}" for d in paths) + f" | {n} steps on {blob['world']} cores")
    out.mkdir(parents=True, exist_ok=True)
    end_step = start_step + n
    sha = save_checkpoint(out / "ckpt.pt", trained, end_step, parent_sha=parent,
                          meta={"config_hash": config_hash(live.cfg), "notebook": f"kaggle_{BACKEND}", "stage": f"{BACKEND}-copy", "tokenizer_sha256": tok_sha, "start_step": start_step})
    try:
        commit = subprocess.run(["git", "-C", str(ROOT.parent), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    except Exception:  # noqa: BLE001
        commit = ""
    report = {"start_step": start_step, "start_sha256": parent, "end_step": end_step, "steps": n, "sha256": sha, "cores": blob["world"], "device": blob.get("device", "TPU"),
              "seconds": round(time.time() - _T0), "loss_before": before, "loss_after": after,
              "worse_on": [d for d in paths if not after[d] <= before[d] * si.MAX_WORSE], "tokenizer_sha256": tok_sha, "config_hash": config_hash(live.cfg),
              "commit": commit, "data_window_rounds": rounds + AHEAD, "articles": int(os.environ["QALAM_ARTICLES"]), "lr": si.DIRECT_LR, "log": blob.get("log", [])}
    (out / "tpu_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("TPU_REPORT " + json.dumps({k: v for k, v in report.items() if k != "log"}), flush=True)
    status = publish(out) if n > 0 else "not published: no step was trained"
    say(status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
