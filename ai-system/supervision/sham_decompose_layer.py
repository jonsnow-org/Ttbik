"""Layer decomposition experiment (read-only): take ONE donor layer apart, repair it into Sham 1's shape, and measure it with the held-out loss at several mixing ratios.

Owner 2026-11-30: a foreign model is not dropped into Sham 1. Its weights are decomposed, repaired and offered to our own measures. This is that, for one layer pair (a deep donor layer and Sham's deep layer):
  decompose  the donor layer's heads (kv groups) and MLP neurons are expressed in Sham's residual coordinates with two maps fitted on text both models read (donor state <- Sham state, and the
             donor layer's contribution -> the Sham layer's own contribution), then each component is MATCHED to the most similar component of Sham's own layer (cosine), one to one;
  repair     the matched components get Sham's own magnitude (output-weight norm of what they replace); the rest of Sham's layer is kept as it is;
  measure    the candidate is Sham-shaped, so the held-out loss is measured for the candidate alone and for the interpolation theta = (1 - lam) * Sham + lam * candidate, for
             {MLP only, attention only, both}. A variant that beats Sham 1's own loss at some lam is mergeable; one that never does is not.
Nothing is published; Sham 1's base is read from the Kaggle dataset sham-merged-checkpoint.
"""
from __future__ import annotations

import copy
import json
import os
import time
import sys
from pathlib import Path

import torch


def ridge(X: torch.Tensor, Y: torch.Tensor, lam_scale: float = 1e-2) -> torch.Tensor:
    """(d_x, d_y) minimising ||X P - Y||^2 + lam ||P||^2 on centred data, fitted with every column on a unit scale: a few huge-variance outlier dimensions (a donor's "massive activations")
    otherwise dominate both the fit and R^2 (first run 2026-11-30: Sham -> donor R^2 -0.014 pooled, while the other direction scored 0.76)."""
    X, Y = X.double(), Y.double()
    Xc, Yc = X - X.mean(0), Y - Y.mean(0)
    sx, sy = Xc.std(0).clamp_min(1e-6), Yc.std(0).clamp_min(1e-6)
    Xs, Ys = Xc / sx, Yc / sy
    lam = float(lam_scale * (Xs ** 2).sum() / Xs.shape[1])
    Ps = torch.linalg.solve(Xs.T @ Xs + lam * torch.eye(Xs.shape[1], dtype=Xs.dtype), Xs.T @ Ys)
    return ((Ps / sx[:, None]) * sy[None, :]).float()


def r2_per_dim(pred: torch.Tensor, real: torch.Tensor) -> float:
    """Mean over dimensions of 1 - SS_res / SS_tot (each dimension on its own scale)."""
    ss_res = ((real - pred) ** 2).sum(0)
    ss_tot = ((real - real.mean(0)) ** 2).sum(0).clamp_min(1e-9)
    return float((1 - ss_res / ss_tot).mean())


def perm_map(S: torch.Tensor, D: torch.Tensor):
    """WIRING instead of a dense map (engineer brief 2026-11-30): every Sham residual dimension is wired to ONE donor dimension (Hungarian assignment on the correlation of the two models' states
    over the same text) with a per-dimension scale and sign. Returns (Bm, Am): Bm (d_sham, d_donor) with Bm[i, pi(i)] = a_i (donor state ~ Sham state @ Bm) and Am (d_donor, d_sham) its inverse wiring
    (donor contribution @ Am ~ Sham contribution). Donor dimensions that are not chosen read zero. A dense map is the best LINEAR fit by construction, so this can only win on structure, not on R^2."""
    from scipy.optimize import linear_sum_assignment
    S, D = S.double(), D.double()
    Sc, Dc = S - S.mean(0), D - D.mean(0)
    ss, sd = Sc.std(0).clamp_min(1e-6), Dc.std(0).clamp_min(1e-6)
    C = ((Sc / ss).T @ (Dc / sd)) / S.shape[0]                                      # (d_sham, d_donor) correlations
    rows, cols = linear_sum_assignment(-C.abs().numpy())
    Bm = torch.zeros(S.shape[1], D.shape[1], dtype=torch.float32)
    Am = torch.zeros(D.shape[1], S.shape[1], dtype=torch.float32)
    for i, j in zip(rows, cols):
        sign = 1.0 if C[i, j] >= 0 else -1.0
        Bm[i, j] = float(sign * sd[j] / ss[i])
        Am[j, i] = float(sign * ss[i] / sd[j])
    return Bm, Am


def greedy_match(sim: torch.Tensor) -> list[tuple[int, int]]:
    """One-to-one (donor i, sham j) pairs by descending similarity; sim is (n_donor, n_sham). Every donor row gets a partner while Sham has free slots."""
    sim = sim.clone()
    pairs = []
    for _ in range(min(sim.shape)):
        flat = int(sim.argmax())
        i, j = divmod(flat, sim.shape[1])
        pairs.append((i, j))
        sim[i, :] = -float("inf")
        sim[:, j] = -float("inf")
    return pairs


def cos_matrix(A: torch.Tensor, B: torch.Tensor) -> torch.Tensor:
    return torch.nn.functional.normalize(A.float(), dim=1) @ torch.nn.functional.normalize(B.float(), dim=1).T


def rescale(cand: torch.Tensor, own: torch.Tensor) -> float:
    """The repair: the donor-derived slots get the magnitude of the Sham slots they replace (clipped)."""
    c, o = float(cand.norm()), float(own.norm())
    return float(min(3.0, max(0.1, o / c))) if c > 0 else 1.0


def decompose_layer(sham_layer, donor: dict, Bm: torch.Tensor, Am: torch.Tensor, hd: int, nh_d: int, nkv_d: int, nh_s: int, nkv_s: int, which: str):
    """-> a COPY of Sham's layer with the matched donor-derived components placed in; also a report. donor: tensors q,k,v,o,gate,up,down (HF layout) and norm gains gin, gpost.
    Bm (d_sham, d_donor): donor state ~ Sham state @ Bm.  Am (d_donor, d_sham): donor contribution @ Am ~ Sham contribution."""
    from sham_transplant import _permute_rows
    layer = copy.deepcopy(sham_layer)
    rep = {}
    masks: dict = {}                                                                   # parameter name -> 0/1 tensor: the components that came from the donor (the only ones the repair may change)
    with torch.no_grad():
        win = lambda W, g: (W.float() * g.float()[None, :]) @ Bm.T                       # noqa: E731  (out, d_donor) -> (out, d_sham), the donor's norm gain folded in
        if which in ("attn", "both") and (nh_d // nkv_d) != (nh_s // nkv_s):
            rep["attn_skipped"] = f"query heads per kv group differ (donor {nh_d // nkv_d}, Sham {nh_s // nkv_s}): only the MLP is decomposed"
        if which in ("attn", "both") and (nh_d // nkv_d) == (nh_s // nkv_s):
            q = win(_permute_rows(donor["q"], nh_d, hd), donor["gin"])
            k = win(_permute_rows(donor["k"], nkv_d, hd), donor["gin"])
            v = win(donor["v"], donor["gin"])
            o = (Am.T @ donor["o"].float())                                                # (d_sham, nh_d * hd)
            grp = nh_d // nkv_d
            a = layer.attention
            sk = a.k_proj.weight.view(nkv_s, hd * a.k_proj.weight.shape[1])
            dk = k.view(nkv_d, -1)
            pairs = greedy_match(cos_matrix(dk, sk))
            before = torch.cat([a.o_proj.weight[:, sj * grp * hd:(sj + 1) * grp * hd] for _, sj in pairs], 1)
            cand_o = torch.cat([o[:, di * grp * hd:(di + 1) * grp * hd] for di, _ in pairs], 1)
            s = rescale(cand_o, before)
            for di, sj in pairs:
                a.q_proj.weight[sj * grp * hd:(sj + 1) * grp * hd] = q[di * grp * hd:(di + 1) * grp * hd]
                a.k_proj.weight[sj * hd:(sj + 1) * hd] = k[di * hd:(di + 1) * hd]
                a.v_proj.weight[sj * hd:(sj + 1) * hd] = v[di * hd:(di + 1) * hd]
                a.o_proj.weight[:, sj * grp * hd:(sj + 1) * grp * hd] = s * o[:, di * grp * hd:(di + 1) * grp * hd]
            for name, W in (("attention.q_proj.weight", a.q_proj.weight), ("attention.k_proj.weight", a.k_proj.weight), ("attention.v_proj.weight", a.v_proj.weight), ("attention.o_proj.weight", a.o_proj.weight)):
                masks[name] = torch.zeros_like(W)
            for di, sj in pairs:
                masks["attention.q_proj.weight"][sj * grp * hd:(sj + 1) * grp * hd] = 1
                masks["attention.k_proj.weight"][sj * hd:(sj + 1) * hd] = 1
                masks["attention.v_proj.weight"][sj * hd:(sj + 1) * hd] = 1
                masks["attention.o_proj.weight"][:, sj * grp * hd:(sj + 1) * grp * hd] = 1
            rep["attn_groups"] = [(int(i), int(j)) for i, j in pairs]
            rep["attn_scale"] = round(s, 3)
        if which in ("mlp", "both"):
            m = layer.mlp
            g = win(donor["gate"], donor["gpost"])
            u = win(donor["up"], donor["gpost"])
            dn = Am.T @ donor["down"].float()                                              # (d_sham, ffn_donor)
            sim = cos_matrix(torch.cat([g, u], 1), torch.cat([m.gate_proj.weight, m.up_proj.weight], 1))
            pairs = greedy_match(sim)
            di = torch.tensor([i for i, _ in pairs])
            sj = torch.tensor([j for _, j in pairs])
            s = rescale(dn[:, di], m.down_proj.weight[:, sj])
            m.gate_proj.weight[sj] = g[di]
            m.up_proj.weight[sj] = u[di]
            m.down_proj.weight[:, sj] = s * dn[:, di]
            for name, W in (("mlp.gate_proj.weight", m.gate_proj.weight), ("mlp.up_proj.weight", m.up_proj.weight), ("mlp.down_proj.weight", m.down_proj.weight)):
                masks[name] = torch.zeros_like(W)
            masks["mlp.gate_proj.weight"][sj] = 1
            masks["mlp.up_proj.weight"][sj] = 1
            masks["mlp.down_proj.weight"][:, sj] = 1
            rep["mlp_neurons"] = int(len(pairs))
            rep["mlp_scale"] = round(s, 3)
            rep["mlp_mean_cos"] = round(float(sim[di, sj].mean()), 3)
    return layer, rep, masks


def blend(base_layer, cand_layer, lam: float):
    out = copy.deepcopy(base_layer)
    with torch.no_grad():
        for (n, p), (_, c) in zip(out.named_parameters(), cand_layer.named_parameters()):
            p.copy_((1 - lam) * p + lam * c)
    return out


def repair(model, masks: dict, batches, eval_fn, steps: int, lr: float, every: int = 25, patience: int = 4, log=print):
    """The repair stage = a short, simple training. ONLY the masked components (the ones that came from the donor) can change; everything else in Sham 1 stays frozen. The held-out loss
    (the same measure the merge gate uses) is checked every `every` steps, the best components are kept and the run stops after `patience` checks without gain.
    -> (best loss, step of the best)."""
    for p in model.parameters():
        p.requires_grad_(False)
    params, held, handles = [], {}, []
    for j, layer_masks in masks.items():
        named = dict(model.layers[j].named_parameters())
        for name, m in layer_masks.items():
            p = named[name]
            p.requires_grad_(True)
            handles.append(p.register_hook(lambda g, m=m: g * m))
            params.append(p)
            held[(j, name)] = p
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.0, betas=(0.9, 0.95))
    best, best_step, bad = eval_fn(model), 0, 0
    best_state = {k: p.detach().clone() for k, p in held.items()}
    log(f"   repair start: held-out {best:.4f}, {sum(int(m.sum()) for lm in masks.values() for m in lm.values()):,} trainable weights")
    model.train(True)
    try:
        for step in range(1, steps + 1):
            x = batches[(step - 1) % len(batches)]
            loss = model(x, labels=x)[1]
            loss.backward()
            opt.step()
            opt.zero_grad(set_to_none=True)
            if step % every == 0:
                model.train(False)
                cur = eval_fn(model)
                model.train(True)
                log(f"   step {step}: train {float(loss):.4f} held-out {cur:.4f}{' (best)' if cur < best else ''}")
                if cur < best - 1e-4:
                    best, best_step, bad = cur, step, 0
                    best_state = {k: p.detach().clone() for k, p in held.items()}
                else:
                    bad += 1
                    if bad >= patience:
                        break
    finally:
        for h in handles:
            h.remove()          
    with torch.no_grad():
        for k, p in held.items():
            p.copy_(best_state[k])
    model.train(False)
    return best, best_step


def repair_all(model, batches, eval_fn, steps: int, lr: float, every: int = 25, patience: int = 3, log=print):
    """Stage B: nothing is frozen. After the masked repair, EVERY weight of the model trains for a few steps at a lower rate so the rest of Sham can settle around the new components; the same
    held-out check every `every` steps keeps the best state. -> (best loss, step of the best)."""
    for p in model.parameters():
        p.requires_grad_(True)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.0, betas=(0.9, 0.95))
    best, best_step, bad = eval_fn(model), 0, 0
    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    log(f"   stage B start: held-out {best:.4f}")
    model.train(True)
    for step in range(1, steps + 1):
        x = batches[(step - 1) % len(batches)]
        loss = model(x, labels=x)[1]
        loss.backward()
        opt.step()
        opt.zero_grad(set_to_none=True)
        if step % every == 0:
            model.train(False)
            cur = eval_fn(model)
            model.train(True)
            log(f"   stage B step {step}: train {float(loss):.4f} held-out {cur:.4f}{' (best)' if cur < best else ''}")
            if cur < best - 1e-4:
                best, best_step, bad = cur, step, 0
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            else:
                bad += 1
                if bad >= patience:
                    break
    model.load_state_dict(best_state)
    model.train(False)
    return best, best_step


def _self_test() -> None:
    sim = torch.tensor([[0.9, 0.1, 0.2], [0.8, 0.95, 0.1]])
    assert greedy_match(sim) == [(1, 1), (0, 0)], greedy_match(sim)
    assert abs(rescale(torch.ones(4), 2 * torch.ones(4)) - 2.0) < 1e-6
    torch.manual_seed(0)
    X = torch.randn(400, 12)
    W = torch.randn(12, 8)
    P = ridge(X, X @ W)
    assert torch.allclose(P, W, atol=0.05), (P - W).abs().max()
    Xo = X.clone()
    Xo[:, 0] *= 1000.0                                                                # an outlier dimension must not break the fit
    Po = ridge(Xo, X @ W)
    assert r2_per_dim((Xo - Xo.mean(0)) @ Po + (X @ W).mean(0), X @ W) > 0.9
    # the repair changes ONLY the masked weights, and it lowers the loss
    class Tiny(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.layers = torch.nn.ModuleList([torch.nn.Linear(4, 4, bias=False)])

        def forward(self, x, labels=None):
            y = self.layers[0](x.float())
            return y, ((y - labels.float()) ** 2).mean()
    torch.manual_seed(2)
    tiny = Tiny()
    before = tiny.layers[0].weight.detach().clone()
    mask = torch.zeros(4, 4)
    mask[:, :2] = 1
    xs = [torch.randn(8, 4) for _ in range(4)]
    best, at = repair(tiny, {0: {"weight": mask}}, xs, lambda m: float(sum(m(x, labels=x)[1] for x in xs)), steps=200, lr=0.05, every=10, log=lambda *_: None)
    after = tiny.layers[0].weight.detach()
    start = float(sum(((before @ x.T).T - x) .pow(2).mean() for x in xs))
    assert torch.equal(after[:, 2:], before[:, 2:]) and not torch.equal(after[:, :2], before[:, :2]) and best < start
    torch.manual_seed(1)
    Dd = torch.randn(300, 10) * torch.tensor([1.0, 5, 0.2, 2, 1, 1, 3, 0.5, 1, 1])
    perm = torch.tensor([3, 0, 7, 1, 9, 2])
    Ss = Dd[:, perm] * torch.tensor([2.0, -1, 1, 0.5, 3, 1])                           # Sham dims = scaled / signed donor dims in another order
    Bm, Am = perm_map(Ss, Dd)
    assert int((Bm != 0).sum()) == 6
    assert all(int(Bm[i].argmax() if Bm[i].max() > 0 else Bm[i].argmin()) == int(perm[i]) for i in range(6))
    assert torch.allclose((Ss @ Bm)[:, perm], Dd[:, perm], atol=1e-4), (Ss @ Bm)[:, perm] - Dd[:, perm]
    import sham_graft
    sham_graft._self_test()
    print("sham_decompose_layer self-test OK")


_CTX: dict = {}                                                                    # the base checkpoint's step / tokenizer / path, set by main for compose_main


def blend_family(model_layer, cand_layer, family: str, alpha: float) -> None:
    """In place: theta_family = (1 - alpha) * theta_family + alpha * candidate, for ONE family only ('attn' = the attention block, 'mlp' = the MLP); the norms and the other family are untouched, so the
    blends of several layers and families compose without shrinking each other."""
    prefix = "attention." if family == "attn" else "mlp."
    cp = dict(cand_layer.named_parameters())
    with torch.no_grad():
        for n, p in model_layer.named_parameters():
            if n.startswith(prefix):
                p.copy_((1 - alpha) * p + alpha * cp[n])


_RESULT: list = []


def say(line: str, **_kw) -> None:
    """Print a key result line and remember it: at exit all of them are also written as ONE workflow annotation (title sham-result), which the self-update coordinator reads through the REST API.
    (Reading job logs failed with 503 'Egress is over the account limit' on 2026-12-01; annotations do not go through that storage.)"""
    print(line, flush=True)
    _RESULT.append(line)


def _emit_result() -> None:
    if _RESULT:
        text = "\n".join(_RESULT).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::notice title=sham-result::{text}", flush=True)


import atexit  # noqa: E402
atexit.register(_emit_result)


def head_stamp() -> str:
    """When the live line (sham-merged-checkpoint) was last updated, as Kaggle reports it ('' if it cannot be read). Compared before and after a cycle: a different stamp means the line moved (training or the merge job
    published meanwhile), so the measurement no longer describes the head and nothing is applied."""
    import subprocess
    try:
        r = subprocess.run(["kaggle", "datasets", "list", "--mine", "--search", "sham-merged-checkpoint", "--csv"], capture_output=True, text=True, timeout=120)
        for line in r.stdout.splitlines():
            if line.startswith("jonsnowjonsnow/sham-merged-checkpoint,"):
                return ",".join(line.split(",")[:4])          # ref, title, size, lastUpdated only: the download / view counters change on their own (8118 -> 8130 in 15 minutes) and made the guard refuse a line that had not moved
    except Exception:                                                       # noqa: BLE001
        pass
    return ""


def verify_or_rollback(expected_model, wins, base, slug: str, base_dir, why: str) -> bool:
    """After publishing: download the line again as the Studio will, load it and measure it on the same windows. If it cannot be loaded, or its loss differs from the model that was tested by more than
    ROLLBACK_TOL, the previous contents are published as the NEXT version (the automatic rollback). -> True when the published version is good."""
    import shutil
    import sham_frozen_eval as FE
    from checkpoint import load_checkpoint
    from sham_inputs import fetch_dataset, publish_dataset
    tol = float(os.environ.get("ROLLBACK_TOL", "0.0005"))
    good, note, seen = False, "", False
    for attempt in range(7):                                                        # Kaggle needs a few minutes to serve a new version: a stale download is NOT judged (it would look like a failure)
        try:
            d = Path(fetch_dataset("sham-merged-checkpoint", fresh=True))
            again, _, extra = load_checkpoint(sorted(d.rglob("final_merged.pt"))[0], map_location="cpu")
            nonce = _CTX.get("nonce")                                                # each apply carries its own nonce: the PREVIOUS applied version also has "self_update", and a stale download of it was judged as a failure (multimodal donor, 2026-12-03)
            if not (extra or {}).get("self_update") or (nonce and (extra["self_update"] or {}).get("nonce") != nonce):
                note = "the new version is not served yet"
                time.sleep(100)
                continue
            seen = True
            want, got = float(FE.window_losses(expected_model, wins).mean()), float(FE.window_losses(again, wins).mean())
            good = abs(want - got) <= tol and got == got
            note = f"tested {want:.5f}, published {got:.5f}, tolerance {tol}"
            break
        except Exception as e:                                                       # noqa: BLE001
            note = f"the published version could not be loaded: {str(e)[:200]}"
            seen = True
            break
    if not seen:
        say(f"POST-APPLY CHECK: UNVERIFIED ({note}); no rollback on an unserved version, the next tick re-checks", flush=True)
        return True
    say(f"POST-APPLY CHECK: {'OK' if good else 'FAILED'} ({note})", flush=True)
    if not good:
        out = Path("/tmp/rollback_dataset")
        shutil.rmtree(out, ignore_errors=True)
        shutil.copytree(base_dir, out)
        slug2 = publish_dataset(out, "sham-merged-checkpoint", why)
        say(f"ROLLED BACK automatically: {slug2}", flush=True)
    return good


def guard_report(base_losses, cand_losses, offset: int) -> dict:
    """Paired comparison per guard set. Arabic / English come from the frozen windows themselves (document by document: 4 windows of English, 4 of Arabic, ...); the extra sets (code, math, Arabic web) from
    frozen_guard.json.gz when it exists. verdict WORSE = the candidate's loss is higher beyond the set's own 95% band."""
    import sham_frozen_eval as FE
    out = {}
    lang = torch.tensor([((offset + i) // 4) % 2 for i in range(len(base_losses))])
    for k, nm in ((0, "english"), (1, "arabic")):
        m = lang == k
        if int(m.sum()) >= 16:
            out[nm] = _guard_row(FE.paired(base_losses[m], cand_losses[m]))
    return out


def extra_guards(base, model) -> dict:
    """Code / math / Arabic-web windows (frozen_guard.json.gz, built once by sham-frozen-guard.yml). Missing file -> no extra guard (printed, never silent)."""
    import gzip
    import sham_frozen_eval as FE
    f = Path(__file__).resolve().parent / "frozen_guard.json.gz"
    if not f.exists():
        print("  GUARD: frozen_guard.json.gz is not built yet: only Arabic / English guards are active", flush=True)
        return {}
    data = json.loads(gzip.open(f, "rt", encoding="utf-8").read())
    out = {}
    for name, rows in data.get("sets", {}).items():
        if len(rows) < 16:
            continue
        w = torch.tensor(rows)
        out[name] = _guard_row(FE.paired(FE.window_losses(base, w), FE.window_losses(model, w)))
    return out


def _guard_row(r: dict) -> dict:
    r = dict(r)
    r["verdict"] = "WORSE" if r["mean_diff"] > 1.96 * r["se"] else ("BETTER" if r["mean_diff"] < -1.96 * r["se"] else "no detectable change")
    return r


def repair_candidates(base, s_idx, cands, slot_masks, steps: int, lr: float, batches, eval_fn) -> dict:
    """The repair stage BEFORE anything is measured for merging (owner 2027-01-02: «تفكيك وإصلاح وقياس قبل الدمج»): the pieces that came from the donor, and only
    they, train for a short while inside Sham's own layers (Sham's weights stay frozen); the repaired layers are the candidates the gates then judge."""
    model = copy.deepcopy(base)
    for k, j in enumerate(s_idx):
        model.layers[j] = copy.deepcopy(cands["both"][k])
    best, at = repair(model, {j: slot_masks[j] for j in s_idx}, batches, eval_fn, steps, lr, every=max(1, min(25, steps)), log=lambda m: print(m, flush=True))
    print(f"REPAIR before measuring: best held-out {best:.4f} at step {at} of {steps}", flush=True)
    mended = [model.layers[j] for j in s_idx]
    return {"mlp": mended, "attn": mended, "both": mended}          # blend_family takes only the asked family out of a repaired layer


def compose_main(base, s_idx, cands, donor_id) -> int:
    """The winners together. COMPOSE = "j:family:alpha,..." (j 0-based Sham layer, family attn|mlp). Applies every blend to ONE copy of Sham 1 and compares it PAIRED with Sham 1 on a slice of the frozen windows
    that no earlier selection used (FROZEN_OFFSET / FROZEN_WINDOWS), one test, no selection left. Saves only the changed layers (a small delta file) as /tmp/sham1_donor_candidate.pt: the live checkpoint is never touched."""
    import sham_frozen_eval as FE
    spec = [(int(a.split(":")[0]), a.split(":")[1], float(a.split(":")[2])) for a in os.environ["COMPOSE"].split(",")]
    off, W = int(os.environ.get("FROZEN_OFFSET", "1536")), int(os.environ.get("FROZEN_WINDOWS", "512"))
    wins = FE.load(W, off)
    bl = FE.window_losses(base, wins)
    print(f"COMPOSE {spec} on {len(wins)} windows from offset {off}: Sham 1 mean {float(bl.mean()):.4f}", flush=True)
    res = {"donor": donor_id, "compose": spec, "offset": off, "windows": len(wins), "steps": []}
    model = copy.deepcopy(base)
    for j, fam, a in spec:
        blend_family(model.layers[j], cands["mlp" if fam == "mlp" else "attn"][s_idx.index(j)], fam, a)
        r = FE.paired(bl, FE.window_losses(model, wins))
        res["steps"].append({"added": f"layer {j + 1} {fam} {a}", **r})
        print(f"  + layer {j + 1} {fam} alpha {a}: cumulative diff {r['mean_diff']:+.5f} (SE {r['se']:.5f}, 95% detectable {r['detectable_95']:.5f})", flush=True)
    final = res["steps"][-1]
    final["verdict"] = "BETTER" if final["mean_diff"] < -1.96 * final["se"] else ("WORSE" if final["mean_diff"] > 1.96 * final["se"] else "no detectable change")
    say(f"COMPOSE verdict on windows never used for selection: {final['verdict']} (diff {final['mean_diff']:+.5f}, SE {final['se']:.5f})", flush=True)
    # GUARDS (no gain elsewhere may be bought by a loss here): the composed copy may not be WORSE than the head, beyond that set's own 95% band, on Arabic alone, English alone, and every extra guard set that exists
    # (frozen_guard.json.gz: code, math, Arabic web). A guard that is WORSE turns the verdict into GUARD-FAILED and nothing is applied.
    nl = FE.window_losses(model, wins)
    guards = guard_report(bl, nl, off)
    guards.update(extra_guards(base, model))
    for name, g in guards.items():
        say(f"  GUARD {name}: diff {g['mean_diff']:+.5f} (SE {g['se']:.5f}, windows {g['windows']}) -> {g['verdict']}", flush=True)
    res["guards"] = guards
    if final["verdict"] == "BETTER" and any(g["verdict"] == "WORSE" for g in guards.values()):
        final["verdict"] = "GUARD-FAILED"
        say("COMPOSE verdict on windows never used for selection: GUARD-FAILED (a guard set got worse; nothing will be applied)", flush=True)
    delta = {f"layers.{j}": {n: p.detach().clone() for n, p in model.layers[j].named_parameters()} for j in sorted({j for j, _, _ in spec})}
    torch.save({"delta": delta, "spec": spec, "donor": donor_id, "result": res}, "/tmp/sham1_donor_candidate.pt")
    Path("/tmp/decompose_compose.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    name = os.environ.get("PUBLISH_CANDIDATE", "").strip()
    if name:
        # a SEPARATE dataset for comparison only (owner 2026-12-01: "save the candidate as a separate model"): the full Sham 1 checkpoint with the composed layers, under its own name.
        # It never touches sham-merged-checkpoint and no notebook or merge reads it.
        assert name != "sham-merged-checkpoint" and name.startswith("sham1-donor-candidate"), "the candidate must have its own dataset name"
        import shutil
        from checkpoint import save_checkpoint
        from sham_inputs import publish_dataset
        out = Path("/tmp/candidate_dataset")
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        save_checkpoint(out / "final_donor_candidate.pt", model, _CTX.get("step", 0), extra={"candidate_of": "sham-merged-checkpoint", "donor": donor_id, "compose": spec, "frozen_result": res["steps"][-1], "note": "comparison only, not the live checkpoint"})
        shutil.copy(_CTX["tok_json"], out / "sham_small_tokenizer.json")
        (out / "README.json").write_text(json.dumps({"what": "Sham 1 + SmolLM2-360M blends (decompose -> repair -> measure -> merge), comparison candidate", "compose": spec, "result": res["steps"], "base": _CTX.get("ckpt")}, ensure_ascii=False, indent=1))
        print(f"publishing the candidate as dataset {name}", flush=True)
        slug = publish_dataset(out, name, f"candidate {spec}")
        print(f"candidate dataset: {slug}", flush=True)
    if os.environ.get("APPLY_LIVE") == "1":
        # OWNER'S ORDER (2026-12-01: "merge it"): the composed blends become the NEXT VERSION of the live line sham-merged-checkpoint (the same Sham, not a fork). Conditions: the composed copy is BETTER than the
        # head on windows no selection used, and the line did not move since this cycle loaded it. Kaggle keeps the previous version: that is the rollback.
        import shutil
        from checkpoint import save_checkpoint
        from sham_inputs import publish_dataset
        final = res["steps"][-1]
        if final.get("verdict") != "BETTER":
            say(f"nothing applied: the composed copy's verdict is {final.get('verdict')}, not BETTER", flush=True)
            return 0
        before, now = _CTX.get("head_before", ""), head_stamp()
        if not (before and before == now):
            say(f"nothing applied: the live line moved or cannot be read (before {before!r}, now {now!r}); the next cycle re-measures on the new head", flush=True)
            return 0
        out = Path("/tmp/live_dataset")
        shutil.rmtree(out, ignore_errors=True)
        shutil.copytree(_CTX["base_dir"], out)
        target = sorted(out.rglob("final_merged.pt"))[0]
        extra = dict(_CTX.get("extra") or {})
        import uuid
        _CTX["nonce"] = uuid.uuid4().hex
        extra["self_update"] = {"donor": donor_id, "compose": spec, "frozen_result": final, "head_before": before, "order": "owner 2026-12-01", "nonce": _CTX["nonce"]}
        save_checkpoint(target, model, _CTX.get("step", 0), extra=extra)
        print(f"applying to the live line: {len(spec)} blends, diff {final['mean_diff']:+.5f} (SE {final['se']:.5f}); previous version stays on Kaggle as the rollback", flush=True)
        slug = publish_dataset(out, "sham-merged-checkpoint", f"self-update: {donor_id} {spec} diff {final['mean_diff']:+.5f}")
        say(f"live line updated: {slug}", flush=True)
        verify_or_rollback(model, wins, base, slug, _CTX["base_dir"], f"rollback of {donor_id} {spec}")
        Path("/tmp/live_update.json").write_text(json.dumps({"slug": slug, "head_before": before, "spec": spec, "result": final}, ensure_ascii=False, indent=1))
    return 0


def frozen_main(base, s_idx, cands, donor_id) -> int:
    """The brief's gates on the FROZEN metric: for every chosen layer and each tensor family (MLP, attention) blend the donor's repaired layer in at small alpha and compare PAIRED, window by window, with Sham 1.
    A difference counts only when it is beyond the Bonferroni-corrected 95% interval of the paired differences (z for 0.05 / number of tests, two-sided); anything else is `no detectable change`."""
    import sham_frozen_eval as FE
    from statistics import NormalDist
    W = int(os.environ.get("FROZEN_WINDOWS", "512"))
    alphas = [float(a) for a in os.environ.get("ALPHAS", "0.02,0.05").split(",")]
    off = int(os.environ.get("FROZEN_OFFSET", "0"))
    wins = FE.load(W, off)
    bl = FE.window_losses(base, wins)
    n_tests = len(s_idx) * 2 * len(alphas)
    z = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tests))
    print(f"FROZEN: Sham 1 on {len(wins)} windows from offset {off} ({len(wins) * 256:,} tokens): mean {float(bl.mean()):.4f}, per-window std {float(bl.std()):.4f}; {n_tests} tests, Bonferroni z = {z:.2f}", flush=True)
    res = {"donor": donor_id, "base": round(float(bl.mean()), 4), "tests": []}
    for k, j in enumerate(s_idx):
        for which in ("mlp", "attn"):
            for a in alphas:
                m = copy.deepcopy(base)
                m.layers[j] = blend(base.layers[j], cands[which][k], a)
                r = FE.paired(bl, FE.window_losses(m, wins))
                band = z * r["se"]
                verdict = "BETTER" if r["mean_diff"] < -band else ("WORSE" if r["mean_diff"] > band else "no detectable change")
                r.update({"layer": j + 1, "family": which, "alpha": a, "bonferroni_band": round(band, 5), "verdict": verdict})
                res["tests"].append(r)
                say(f"  layer {j + 1:2d} {which:4s} alpha {a:<5}: diff {r['mean_diff']:+.5f} (SE {r['se']:.5f}, sigma {r['sigma_diff']:.4f}, band {band:.5f}) -> {verdict}", flush=True)
                del m
    better = [t for t in res["tests"] if t["verdict"] == "BETTER"]
    print(f"FROZEN verdict: {len(better)} of {n_tests} tests BETTER than Sham 1 beyond the corrected band; {sum(1 for t in res['tests'] if t['verdict'] == 'WORSE')} WORSE", flush=True)
    Path("/tmp/decompose_frozen.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def line_candidates(base, name: str, s_idx: list):
    """A donor from Sham's own family (owner 2026-12-01: treat the other training lines as donors). Same structure -> the source's layer parameters ARE in the head's coordinates, no alignment: the
    candidate for (layer, family) is the head's layer with that family's parameters replaced by the source's. A layer whose names or shapes differ is reported and skipped (that line then needs the
    decomposition route). -> ({"mlp": [layers], "attn": [layers]}, usable layer indices, the source's step)."""
    from sham_inputs import fetch_dataset
    from checkpoint import load_checkpoint
    files = {"sham-chat-checkpoint": "final_chat.pt", "sham-multimodal-checkpoint": "final_multimodal.pt", "sham-merged-checkpoint": "final_merged.pt"}
    d = Path(fetch_dataset(name))
    f = (sorted(d.rglob(files[name])) if name in files else []) or sorted(d.rglob("final*.pt")) or sorted(d.rglob("*.pt"))
    src, step, _ = load_checkpoint(f[0], map_location="cpu")
    print(f"line {name}: {f[0].name}, step {step}, layers {len(src.layers)} (head {len(base.layers)}), d_model {src.cfg.d_model} (head {base.cfg.d_model})", flush=True)
    cands = {"mlp": [], "attn": []}
    usable = []
    for j in s_idx:
        if j >= len(src.layers):
            print(f"  layer {j + 1}: the line has no such layer", flush=True)
            continue
        sp, bp = dict(src.layers[j].named_parameters()), dict(base.layers[j].named_parameters())
        bad = [n for n in bp if n not in sp or tuple(sp[n].shape) != tuple(bp[n].shape)]
        if bad:
            print(f"  layer {j + 1}: different structure ({bad[:3]}...): needs the decomposition route", flush=True)
            continue
        usable.append(j)
        for fam, pre in (("attn", "attention."), ("mlp", "mlp.")):
            c = copy.deepcopy(base.layers[j])
            with torch.no_grad():
                for n, p_ in c.named_parameters():
                    if n.startswith(pre):
                        p_.copy_(sp[n])
            cands[fam].append(c)
    return cands, usable, step


def graft_main(base, tok, text, base_loss, s_idx, graft_in, donor_id) -> int:
    """The function-preserving graft (see sham_graft.py): donor neurons as a feature dictionary, closed-form output weights fitted to the functional gradient, boosting rounds accepted only when the
    validation loss falls; the control is the same procedure with random features. Reports the held-out loss of Sham 1 before and after, for the donor and for the control."""
    import os
    import sham_graft as Gf
    from sham_transplant_trial import training_windows
    from sham_base_select import text_loss
    wins = training_windows(tok, per_lang_docs=int(os.environ.get("REPAIR_DOCS", "300")))
    pool = [w for k in ("ar", "en") for w in wins.get(k, [])]
    order = torch.randperm(len(pool), generator=torch.Generator().manual_seed(0)).tolist()
    nb = int(os.environ.get("GRAFT_BATCHES", "8"))
    allb = [torch.tensor([pool[order[(b * 4 + i) % len(pool)]] for i in range(4)]) for b in range(2 * nb)]
    fit_b, val_b = allb[:nb], allb[nb:]
    val_fn = lambda m: float(sum(float(m(x, labels=x)[1]) for x in val_b) / len(val_b))     # noqa: E731
    rounds, k = int(os.environ.get("GRAFT_ROUNDS", "4")), int(os.environ.get("GRAFT_K", "64"))
    grid = tuple(float(v) for v in os.environ.get("GRAFT_GRID", "0,0.0005,0.001,0.002,0.004,0.008,0.016,0.03,0.06").split(","))   # first run 2026-11-30: c = 0.1 already cost +0.1, the useful step is far smaller
    res = {"donor": donor_id, "sham_loss": round(base_loss, 4), "graft": {}}
    for label in ("donor", "control (random features, same row norms)"):
        model = copy.deepcopy(base)
        cap = Gf.mlp_capture(model, s_idx, fit_b[:2], grads=False)
        cands = {}
        for j in s_idx:
            donor, Bm = graft_in[j]
            Gd = (donor["gate"].float() * donor["gpost"].float()[None, :]) @ Bm.T
            Ud = (donor["up"].float() * donor["gpost"].float()[None, :]) @ Bm.T
            own = model.layers[j].mlp.gate_proj.weight.detach()
            sc = Gf.match_input_scale(cap[j][0], Gd, own)
            Gd, Ud = Gd * sc, Ud * sc
            if label != "donor":
                g = torch.Generator().manual_seed(j)
                Gd = torch.randn(Gd.shape, generator=g) * (Gd.norm(dim=1, keepdim=True) / Gd.shape[1] ** 0.5)
                Ud = torch.randn(Ud.shape, generator=g) * (Ud.norm(dim=1, keepdim=True) / Ud.shape[1] ** 0.5)
            cands[j] = (Gd, Ud)
        print(f"GRAFT {label}: {len(cands[s_idx[0]][0])} candidates per layer, {rounds} rounds of k={k}", flush=True)
        used: dict = {}
        v0 = val_fn(model)
        if os.environ.get("GRAFT") == "2":
            # the information test and the trained graft: (1) how much of the held-out functional gradient do the chosen features explain (donor vs random)? (2) the chosen features are
            # installed at a tiny step and ONLY those neurons train for a while (everything else frozen); the best state on the validation slice is kept.
            kk = int(os.environ.get("GRAFT_TRAIN_K", "256"))
            masks, diag = Gf.install_plan(model, s_idx, cands, fit_b, val_b, kk, 0.002)
            print(f"  held-out explained fraction of the functional gradient (per layer): {diag}", flush=True)
            steps = int(os.environ.get("REPAIR_STEPS", "300"))
            lr = float(os.environ.get("REPAIR_LR", "2e-4"))
            print(f"  installed k={kk} per layer: validation {val_fn(model):.4f} (start {v0:.4f}); training only these neurons for {steps} steps", flush=True)
            if steps > 0:
                tb = [torch.tensor([pool[order[(b * 4 + i) % len(pool)]] for i in range(4)]) for b in range(2 * nb, 2 * nb + max(steps, 1))]
                repair(model, masks, tb, val_fn, steps, lr, every=25, patience=4, log=lambda m: print(m, flush=True))
            after = text_loss(model, tok, text, "cpu", windows=16)
            res["graft"][label] = {"validation_before": round(v0, 4), "validation_after": round(val_fn(model), 4), "heldout_after": round(after, 4), "explained": diag}
            print(f"  {label}: validation {v0:.4f} -> {val_fn(model):.4f}; held-out {base_loss:.4f} -> {after:.4f}", flush=True)
            del model
            continue
        for r in range(rounds):
            ok, b, a = Gf.boost_round(model, s_idx, cands, fit_b, val_b, val_fn, used, k, grid, log=lambda m: print(m, flush=True))
            print(f"  round {r + 1}: {'accepted' if ok else 'rejected'}, validation {b:.4f} -> {a:.4f}", flush=True)
            if not ok:
                break
        after = text_loss(model, tok, text, "cpu", windows=16)
        res["graft"][label] = {"validation_before": round(v0, 4), "validation_after": round(val_fn(model), 4), "heldout_after": round(after, 4)}
        print(f"  {label}: validation {v0:.4f} -> {val_fn(model):.4f}; held-out {base_loss:.4f} -> {after:.4f}", flush=True)
        del model
    d, c = res["graft"]["donor"], res["graft"]["control (random features, same row norms)"]
    print(f"GRAFT donor held-out vs Sham 1: {d['heldout_after'] - base_loss:+.4f} (negative = better); donor beats the random-feature control by {c['heldout_after'] - d['heldout_after']:+.4f}", flush=True)
    Path("/tmp/decompose_graft.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        _self_test()
        return 0
    donor_id = args[0]
    SPAN = 5                                                                        # this many deep layers are decomposed together (one layer alone moved the loss by ~0.001)
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from checkpoint import load_checkpoint
    from sham_base_select import text_loss
    from sham_inputs import fetch_dataset
    from text_tokenizer import ShamTextTokenizer
    import sham_v2_train as V
    import sham_decompose_probe as P
    from datasets import load_dataset
    from tokenizers import Tokenizer
    from transformers import AutoModelForCausalLM, AutoTokenizer

    base_dir = fetch_dataset("sham-merged-checkpoint")
    ckpt = sorted(Path(base_dir).rglob("final_merged.pt"))[0]
    tok_json = sorted(ckpt.parent.rglob("sham_small_tokenizer.json"))[0]
    head_before = head_stamp()
    base, base_step, base_extra = load_checkpoint(ckpt, map_location="cpu")
    base.train(False)
    _CTX.update({"step": base_step, "tok_json": tok_json, "ckpt": str(ckpt), "base_dir": str(base_dir), "extra": base_extra, "head_before": head_before})
    tok = ShamTextTokenizer.load(str(tok_json))
    cfg = base.cfg
    ls_end = max(SPAN, round(0.76 * cfg.n_layers) - 1)
    s_idx = list(range(ls_end - SPAN + 1, ls_end + 1))                             # Sham layers (0-based)
    if os.environ.get("DONOR_DATASET"):                                              # a donor from Sham's own family: no Hugging Face model, no alignment
        s_idx = [int(x) for x in os.environ["LAYERS"].split(",")] if os.environ.get("LAYERS") else list(range(cfg.n_layers))
        cands, usable, _ = line_candidates(base, os.environ["DONOR_DATASET"], s_idx)
        if not usable:
            print("no layer of this line has the head's structure: use the decomposition route", flush=True)
            return 0
        s_idx = usable
        if os.environ.get("COMPOSE"):
            return compose_main(base, s_idx, cands, os.environ["DONOR_DATASET"])
        return frozen_main(base, s_idx, cands, os.environ["DONOR_DATASET"])
    dm = AutoModelForCausalLM.from_pretrained(donor_id, dtype=torch.float32).train(False)
    dcfg = dm.config
    nl_d = dcfg.num_hidden_layers
    d_idx = []
    if os.environ.get("LAYERS"):                                                   # explicit layers (0-based) and, optionally, their donor layers: the brief's one-layer-at-a-time test
        s_idx = [int(x) for x in os.environ["LAYERS"].split(",")]
    for j in s_idx:                                                                # donor layer at the same relative depth, strictly increasing
        d = min(nl_d - 1, max(0, round((j + 1) / cfg.n_layers * nl_d)))
        d_idx.append(d if not d_idx or d > d_idx[-1] else d_idx[-1] + 1)
    for i in range(len(d_idx)):                                                    # the "strictly increasing" push can run past the donor's last layer (SmolLM2-135M, Qwen3-0.6B crashed on hs[d + 1] 2026-12-04): clamp from the end
        d_idx[i] = min(d_idx[i], nl_d - 1 - (len(d_idx) - 1 - i))
    if os.environ.get("DLAYERS"):
        d_idx = [int(x) for x in os.environ["DLAYERS"].split(",")]
    nh_d, nkv_d = dcfg.num_attention_heads, dcfg.num_key_value_heads
    hd = cfg.d_model // cfg.n_heads
    d_hd = getattr(dcfg, "head_dim", None) or dcfg.hidden_size // nh_d
    assert d_hd == hd, f"head size differs (donor {d_hd}, Sham {hd}): this experiment needs equal head sizes"
    print(f"Sham layers {[j + 1 for j in s_idx]} of {cfg.n_layers} <- donor layers {[d + 1 for d in d_idx]} of {nl_d} | Sham d {cfg.d_model} heads {cfg.n_heads}/{cfg.n_kv_heads} mlp {cfg.mlp_hidden} | donor d {dcfg.hidden_size} heads {nh_d}/{nkv_d} mlp {dcfg.intermediate_size}", flush=True)

    dtok = AutoTokenizer.from_pretrained(donor_id)
    sham_tok = Tokenizer.from_file(str(tok_json))
    texts = []
    for lang, n in (("en", 60), ("ar", 60)):
        got = 0
        for r in load_dataset("wikimedia/wikipedia", f"20231101.{lang}", split="train", streaming=True).skip(60000):
            t = " ".join((r.get("text") or "").split())
            if len(t) < 700:
                continue
            texts.append(t[:600].rsplit(" ", 1)[0])
            got += 1
            if got >= n:
                break

    def sham_encode(t):
        e = sham_tok.encode(t)
        return list(e.ids), [b for _, b in e.offsets]

    hook_layers = list(range(s_idx[0] - 1, s_idx[-1] + 1))                         # outputs of these layers: each Sham layer's input and output

    def sham_layers(ids):
        got = {}
        hs = [base.layers[i].register_forward_hook(lambda m, i_, o, i=i: got.__setitem__(i, (o[0] if isinstance(o, tuple) else o).detach()[0].float())) for i in hook_layers]
        try:
            with torch.no_grad():
                base(torch.tensor([ids]))
        finally:
            for h in hs:
                h.remove()
        out = []
        for k, j in enumerate(s_idx):
            out += [got[j - 1], got[j]]
        return out

    def donor_encode(t):
        e = dtok(t, return_offsets_mapping=True, add_special_tokens=False)
        return list(e["input_ids"]), [b for _, b in e["offset_mapping"]]

    def donor_layers(ids):
        with torch.no_grad():
            hs = dm(torch.tensor([ids]), output_hidden_states=True).hidden_states
        out = []
        for d in d_idx:
            out += [hs[d].detach()[0].float(), hs[d + 1].detach()[0].float()]
        return out

    pairs = P.contextual_pairs(texts, sham_encode, donor_encode, sham_layers, donor_layers)
    sd = dm.state_dict()
    cands: dict = {"mlp": [], "attn": [], "both": []}
    slot_masks: dict = {}
    maps = []
    graft_in: dict = {}
    for k, (j, d) in enumerate(zip(s_idx, d_idx)):
        (D0, S0, doc), (D1, S1, _) = pairs[2 * k], pairs[2 * k + 1]
        tr, te = P.split_by_doc(doc)
        if __import__("os").environ.get("WIRING") == "perm":
            Bm, _ = perm_map(S0[tr], D0[tr])
            _, Am = perm_map(S1[tr] - S0[tr], D1[tr] - D0[tr])                       # the contribution map wired on the layers' own contributions
        else:
            Bm = ridge(S0[tr], D0[tr])                                              # donor state ~ Sham state @ Bm
            Am = ridge(D1[tr] - D0[tr], S1[tr] - S0[tr])                            # donor contribution @ Am ~ Sham's own layer contribution
        r2_in = r2_per_dim((S0[te] - S0[tr].mean(0)) @ Bm + D0[tr].mean(0), D0[te])
        r2_fn = r2_per_dim(((D1[te] - D0[te]) - (D1[tr] - D0[tr]).mean(0)) @ Am + (S1[tr] - S0[tr]).mean(0), S1[te] - S0[te])
        maps.append((round(r2_in, 3), round(r2_fn, 3)))
        p = f"model.layers.{d}."
        donor = {"q": sd[p + "self_attn.q_proj.weight"], "k": sd[p + "self_attn.k_proj.weight"], "v": sd[p + "self_attn.v_proj.weight"], "o": sd[p + "self_attn.o_proj.weight"],
                 "gate": sd[p + "mlp.gate_proj.weight"], "up": sd[p + "mlp.up_proj.weight"], "down": sd[p + "mlp.down_proj.weight"],
                 "gin": sd[p + "input_layernorm.weight"], "gpost": sd[p + "post_attention_layernorm.weight"]}
        graft_in[j] = (donor, Bm)
        for which in cands:
            cand, rep, mk = decompose_layer(base.layers[j], donor, Bm, Am, hd, nh_d, nkv_d, cfg.n_heads, cfg.n_kv_heads, which)
            cands[which].append(cand)
            if which == "both":
                slot_masks[j] = mk
    print("per layer pair (Sham state -> donor state R2, donor contribution -> Sham contribution R2):", maps, flush=True)

    steps = int(os.environ.get("REPAIR_STEPS", "0") or 0)
    if steps > 0 and (os.environ.get("COMPOSE") or os.environ.get("FROZEN") == "1"):
        from sham_transplant_trial import training_windows
        wins = training_windows(tok, per_lang_docs=int(os.environ.get("REPAIR_DOCS", "300")))
        pool = [w for k in ("ar", "en") for w in wins.get(k, [])]
        order = torch.randperm(len(pool), generator=torch.Generator().manual_seed(0)).tolist()
        batches = [torch.tensor([pool[order[(b * 4 + i) % len(pool)]] for i in range(4)]) for b in range(steps)]
        held = V.heldout_text()
        cands = repair_candidates(base, s_idx, cands, slot_masks, steps, float(os.environ.get("REPAIR_LR", "2e-4")), batches,
                                  lambda m: text_loss(m, tok, held, "cpu", windows=8))
    if os.environ.get("COMPOSE"):
        return compose_main(base, s_idx, cands, donor_id)
    if os.environ.get("FROZEN") == "1":
        return frozen_main(base, s_idx, cands, donor_id)
    text = V.heldout_text()
    base_loss = text_loss(base, tok, text, "cpu", windows=16)
    print(f"Sham 1 held-out loss {base_loss:.4f}", flush=True)
    if __import__("os").environ.get("GRAFT") in ("1", "2"):
        return graft_main(base, tok, text, base_loss, s_idx, graft_in, donor_id)
    res = {"donor": donor_id, "sham_layers": [j + 1 for j in s_idx], "donor_layers": [d + 1 for d in d_idx], "maps": maps, "sham_loss": round(base_loss, 4), "variants": {}}
    # the sensitivity control: how much does the loss rise when these layers' own MLP / attention outputs are removed? Without it a flat result cannot be read.
    for name, which in (("ablate one layer (middle), MLP + attention", s_idx[len(s_idx) // 2:len(s_idx) // 2 + 1]), (f"ablate all {SPAN} layers, MLP + attention", s_idx)):
        model = copy.deepcopy(base)
        with torch.no_grad():
            for j in which:
                model.layers[j].mlp.down_proj.weight.zero_()
                model.layers[j].attention.o_proj.weight.zero_()
        loss = text_loss(model, tok, text, "cpu", windows=16)
        res["variants"][name] = {"loss": round(loss, 4)}
        print(f"  CONTROL {name}: loss {loss:.4f} (+{loss - base_loss:.4f})", flush=True)
        del model
    for which in ("mlp", "attn", "both"):
        row = {}
        for lam in (0.1, 0.25, 0.5, 1.0):
            model = copy.deepcopy(base)
            for k, j in enumerate(s_idx):
                model.layers[j] = blend(base.layers[j], cands[which][k], lam)
            loss = text_loss(model, tok, text, "cpu", windows=16)
            row[f"lam {lam}"] = round(loss, 4)
            print(f"  {which:5s} lam {lam:<4}: loss {loss:.4f} ({'BETTER' if loss < base_loss else 'worse'} by {abs(loss - base_loss):.4f})", flush=True)
            del model
        res["variants"][which] = row
    steps = int(__import__("os").environ.get("REPAIR_STEPS", "150"))
    if steps > 0:
        from sham_transplant_trial import training_windows
        wins = training_windows(tok, per_lang_docs=int(__import__("os").environ.get("REPAIR_DOCS", "300")))
        pool = [w for k in ("ar", "en") for w in wins.get(k, [])]
        g = torch.Generator().manual_seed(0)
        order = torch.randperm(len(pool), generator=g).tolist()
        batches = [torch.tensor([pool[order[(b * 4 + i) % len(pool)]] for i in range(4)]) for b in range(max(1, steps))]
        ev = lambda m: text_loss(m, tok, text, "cpu", windows=8)                      # noqa: E731  (a lighter pass for the checks)
        lr = float(__import__("os").environ.get("REPAIR_LR", "2e-4"))
        res["repair"] = {"steps": steps, "lr": lr}
        for label, source in (("donor", cands["both"]), ("control (Sham's own components, same slots, same training)", [base.layers[j] for j in s_idx])):
            model = copy.deepcopy(base)
            for k, j in enumerate(s_idx):
                model.layers[j] = copy.deepcopy(source[k])
            print(f"REPAIR {label}", flush=True)
            before = text_loss(model, tok, text, "cpu", windows=16)
            bestl, bests = repair(model, slot_masks, batches, ev, steps, lr)
            alone = text_loss(model, tok, text, "cpu", windows=16)
            row = {"before_repair": round(before, 4), "after_repair": round(alone, 4), "best_step": bests}
            stepsB = int(__import__("os").environ.get("REPAIR_STEPS_B", "60"))
            if stepsB > 0:
                full = copy.deepcopy(model)
                bB, atB = repair_all(full, batches[::-1], ev, stepsB, lr / 5)
                row["after_stage_B"] = round(text_loss(full, tok, text, "cpu", windows=16), 4)
                row["stage_B_best_step"] = atB
                model_for_mix = full
                del full
            else:
                model_for_mix = model
            for lam in (0.25, 0.5, 1.0):
                mix = copy.deepcopy(base)
                for k, j in enumerate(s_idx):
                    mix.layers[j] = blend(base.layers[j], model_for_mix.layers[j], lam)
                row[f"lam {lam}"] = round(text_loss(mix, tok, text, "cpu", windows=16), 4)
                del mix
            res["repair"][label] = row
            print(f"  {label}: before {before:.4f} -> masked repair {alone:.4f} -> + stage B {row.get('after_stage_B', '-')} (Sham 1 {base_loss:.4f}); mixes (of the final) {[row[k] for k in row if k.startswith('lam')]}", flush=True)
            del model
        d, c = res["repair"]["donor"], res["repair"]["control (Sham's own components, same slots, same training)"]
        res["repair"]["donor_beats_control"] = bool(d["after_repair"] < c["after_repair"] - 0.003)
        fd, fc = d.get("after_stage_B", d["after_repair"]), c.get("after_stage_B", c["after_repair"])
        print(f"DONOR beats the control by {c['after_repair'] - d['after_repair']:+.4f} after the masked repair, {fc - fd:+.4f} after stage B (positive = the donor's knowledge helped); donor final vs Sham 1: {fd - base_loss:+.4f}", flush=True)
    best = min((v[k], w, k) for w, v in res["variants"].items() if w in cands for k in v if k.startswith("lam"))
    res["verdict"] = ("MERGEABLE: " if best[0] < base_loss - 0.005 else "not mergeable at these ratios: ") + f"best {best[1]} {best[2]} loss {best[0]} vs Sham 1 {round(base_loss, 4)}"
    print(res["verdict"], flush=True)
    Path("/tmp/decompose_layer.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
