"""A donor's weights reach Qalam only TAKEN APART, REPAIRED and MEASURED (owner 2027-01-02: «تفكيك وإصلاح ودمج بمقاييسنا», to shorten training).

Never a model, a layer or a weight as it is. For each of Qalam's blocks, and a donor layer at the same relative depth:
  take apart  both read the same text; two maps are fitted by ridge regression (Qalam's state -> the donor's state, and the donor's contribution -> Qalam's own), and through
              them the donor's attention head groups and feed-forward neurons are rewritten in Qalam's coordinates;
  place       each rewritten piece goes to the piece of Qalam's block it is most like (one to one), at the size of the piece it replaces; only the closest matches are used;
  repair      only those pieces train, on Qalam's own rows, everything else frozen;
then the copy goes through Qalam's ordinary merge gates (qalam/decompose.py): a component enters only if it measures better, no guard set may get worse, and the merge is rolled
back if the live weights lose. This module is Qalam's own; it shares no code or weights with any other model here."""
from __future__ import annotations

import copy
from typing import Callable

import torch

DONOR_ALPHAS = (0.05, 0.1, 0.25)          # a donor's pieces enter in small steps


def ridge(x: torch.Tensor, y: torch.Tensor, strength: float = 1e-2) -> torch.Tensor:
    """(dx, dy) with x @ P ~ y, fitted on centred columns of unit scale so a few huge dimensions do not own the fit."""
    x, y = x.double(), y.double()
    xc, yc = x - x.mean(0), y - y.mean(0)
    sx, sy = xc.std(0).clamp_min(1e-6), yc.std(0).clamp_min(1e-6)
    xs, ys = xc / sx, yc / sy
    lam = float(strength * (xs ** 2).sum() / xs.shape[1])
    p = torch.linalg.solve(xs.T @ xs + lam * torch.eye(xs.shape[1], dtype=xs.dtype), xs.T @ ys)
    return ((p / sx[:, None]) * sy[None, :]).float()


def align(ours: list[tuple[int, int]], theirs: list[tuple[int, int]]) -> tuple[list[int], list[int]]:
    """Positions of the two tokenizations that end at the same character of the text: there both have read exactly the same words."""
    end = {b: j for j, (_a, b) in enumerate(theirs)}
    pairs = [(i, end[b]) for i, (_a, b) in enumerate(ours) if b in end]
    return [i for i, _ in pairs], [j for _, j in pairs]


def collect(model, donor, texts: list[str], offsets: Callable, donor_layers: list[int], max_len: int = 256) -> list[dict]:
    """Per Qalam block: the states and contributions of both models at the aligned positions (a block is applied once per cycle: every cycle counts)."""
    got: list[dict] = [{k: [] for k in ("qa_in", "qa_out", "qm_in", "qm_out", "da_in", "da_out", "dm_in", "dm_out")} for _ in model.blocks]
    seen: dict = {}
    hooks = []
    for b, block in enumerate(model.blocks):
        for name, module in (("a", block.attn), ("m", block.moe)):
            def keep(_m, args, out, b=b, name=name):
                seen.setdefault((b, name), []).append((args[0].detach()[0].float(), (out[0] if isinstance(out, tuple) else out).detach()[0].float()))
            hooks.append(module.register_forward_hook(keep))
    try:
        for text in texts:
            ids, offs = offsets(text)
            d_ids, d_offs = donor.offsets(text)
            ids, offs, d_ids, d_offs = ids[:max_len], offs[:max_len], d_ids[:max_len], d_offs[:max_len]
            i, j = align(offs, d_offs)
            if len(i) < 8:
                continue
            seen.clear()
            with torch.no_grad():
                model.forward_causal(torch.tensor([ids]))
            theirs = donor.states(d_ids, donor_layers)
            for b in range(len(model.blocks)):
                a_in, a_out, m_in, m_out = theirs[b]
                for name, din, dout in (("a", a_in, a_out), ("m", m_in, m_out)):
                    for x_in, x_out in seen[(b, name)]:
                        got[b][f"q{name}_in"].append(x_in[i])
                        got[b][f"q{name}_out"].append(x_out[i])
                        got[b][f"d{name}_in"].append(din[j])
                        got[b][f"d{name}_out"].append(dout[j])
    finally:
        for h in hooks:
            h.remove()
    return [{k: torch.cat(v) if v else torch.empty(0) for k, v in one.items()} for one in got]


def _match(cand: torch.Tensor, own: torch.Tensor, share: float) -> list[tuple[int, int, float]]:
    """(donor piece, Qalam piece, size factor) one to one by direction, best matches first, only the closest `share` of Qalam's pieces."""
    sim = torch.nn.functional.normalize(cand, dim=1) @ torch.nn.functional.normalize(own, dim=1).T
    used_d, used_q, out = set(), set(), []
    for flat in torch.argsort(sim.flatten(), descending=True).tolist():
        d, q = divmod(flat, sim.shape[1])
        if d in used_d or q in used_q:
            continue
        used_d.add(d)
        used_q.add(q)
        out.append((d, q, float(own[q].norm() / cand[d].norm().clamp_min(1e-9))))
        if len(out) >= max(1, int(share * sim.shape[1])):
            break
    return out


def transplant(live, donor, maps: list[dict], donor_layers: list[int], share: float = 0.5) -> tuple[torch.nn.Module, dict[str, torch.Tensor]]:
    """A COPY of Qalam with donor pieces rewritten into it -> (copy, {parameter name: mask of the entries that came from the donor}). `live` is untouched."""
    cand = copy.deepcopy(live)
    masks: dict[str, torch.Tensor] = {}
    named = dict(cand.named_parameters())

    def mask(name):
        return masks.setdefault(name, torch.zeros_like(named[name]))

    with torch.no_grad():
        for b, block in enumerate(cand.blocks):
            m, w = maps[b], donor.weights(donor_layers[b])
            hd, group = block.attn.hd, block.attn.h // block.attn.kv
            if donor.head_dim == hd and donor.heads // donor.kv_heads == group:
                ba, aa = m["a_in"], m["a_out"]                                  # Qalam state -> donor state; donor contribution -> Qalam's
                q, k, v, o = w["q"] @ ba.T, w["k"] @ ba.T, w["v"] @ ba.T, aa.T @ w["o"]
                signature = lambda q_, o_, n: torch.stack([torch.cat([q_[g * group * hd:(g + 1) * group * hd].flatten(),      # noqa: E731
                                                                      o_[:, g * group * hd:(g + 1) * group * hd].flatten()]) for g in range(n)])
                for d, g, size in _match(signature(q, o, donor.kv_heads), signature(block.attn.q.weight, block.attn.o.weight, block.attn.kv), share):
                    rows, d_rows = slice(g * group * hd, (g + 1) * group * hd), slice(d * group * hd, (d + 1) * group * hd)
                    one, d_one = slice(g * hd, (g + 1) * hd), slice(d * hd, (d + 1) * hd)
                    for param, made, to, frm in ((block.attn.q.weight, q, rows, d_rows), (block.attn.k.weight, k, one, d_one), (block.attn.v.weight, v, one, d_one)):
                        param[to] = made[frm] * (param[to].norm() / made[frm].norm().clamp_min(1e-9))
                    block.attn.o.weight[:, rows] = o[:, d_rows] * size
                    for suffix, where in (("q", rows), ("k", one), ("v", one)):
                        mask(f"blocks.{b}.attn.{suffix}.weight")[where] = 1
                    mask(f"blocks.{b}.attn.o.weight")[:, rows] = 1
            shared = block.moe.shared
            if shared is not None:
                bm, am = m["m_in"], m["m_out"]
                gate, up, down = w["gate"] @ bm.T, w["up"] @ bm.T, am.T @ w["down"]
                for d, n, _size in _match(torch.cat([gate, up, down.T], dim=1), torch.cat([shared.gate.weight, shared.up.weight, shared.down.weight.T], dim=1), share):
                    for param, made in ((shared.gate.weight, gate), (shared.up.weight, up)):
                        param[n] = made[d] * (param[n].norm() / made[d].norm().clamp_min(1e-9))
                    shared.down.weight[:, n] = down[:, d] * (shared.down.weight[:, n].norm() / down[:, d].norm().clamp_min(1e-9))
                    for suffix in ("gate", "up"):
                        mask(f"blocks.{b}.moe.shared.{suffix}.weight")[n] = 1
                    mask(f"blocks.{b}.moe.shared.down.weight")[:, n] = 1
    return cand, masks


def repair(cand, masks: dict[str, torch.Tensor], batches: list[torch.Tensor], steps: int, lr: float = 2e-4, log=lambda s: None) -> int:
    """Only the entries that came from the donor train (next-token loss on Qalam's own rows); everything else stays as Qalam learned it. -> steps done."""
    named = dict(cand.named_parameters())
    was = {n: p.requires_grad for n, p in named.items()}
    for n, p in named.items():
        p.requires_grad_(n in masks)
    keep = {n: named[n].detach().clone() for n in masks}
    opt = torch.optim.AdamW([named[n] for n in masks], lr=lr, weight_decay=0.0)
    done = 0
    cand.train(True)
    try:
        for x in batches[:steps]:
            logits, _aux = cand(x)
            loss = torch.nn.functional.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1), ignore_index=0)
            if not torch.isfinite(loss):
                break
            opt.zero_grad(set_to_none=True)
            loss.backward()
            for n in masks:
                if named[n].grad is not None:
                    named[n].grad *= masks[n]
            opt.step()
            done += 1
            if done % 20 == 0:
                log(f"donor repair step {done}: loss {float(loss):.4f}")
        with torch.no_grad():
            for n, m in masks.items():
                named[n].copy_(torch.where(m.bool(), named[n], keep[n]))
    finally:
        cand.train(False)
        for n, p in named.items():
            p.requires_grad_(was[n])
    return done


def build_candidate(live, donor, texts: list[str], offsets: Callable, batches: list[torch.Tensor], steps: int = 60, share: float = 0.5, log=lambda s: None) -> torch.nn.Module:
    n = len(live.blocks)
    layers = [min(donor.n_layers - 1, max(0, round((b + 1) / (n + 1) * donor.n_layers))) for b in range(n)]
    live.train(False)
    seen = collect(live, donor, texts, offsets, layers)
    if any(s["qa_in"].numel() == 0 for s in seen):
        raise ValueError("the two models share no aligned text")
    maps = [{"a_in": ridge(s["qa_in"], s["da_in"]), "a_out": ridge(s["da_out"], s["qa_out"]), "m_in": ridge(s["qm_in"], s["dm_in"]), "m_out": ridge(s["dm_out"], s["qm_out"])} for s in seen]
    cand, masks = transplant(live, donor, maps, layers, share)
    log(f"donor pieces placed in {len(masks)} tensors (donor layers {[x + 1 for x in layers]}); repairing only them")
    repair(cand, masks, batches, steps, log=log)
    return cand
