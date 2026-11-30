"""Function-preserving graft with a closed-form repair (research, read-only): a better repair than "replace Sham's neurons by the donor's and train a little".

Why the old repair failed (measured 2026-11-30, Qwen2.5-0.5B and SmolLM2-135M): replacing a layer's neurons by donor neurons first DESTROYS what Sham's own neurons do (loss +0.64 at full
replacement), the donor's state is only partly predictable from Sham's (R^2 0.2-0.3), and 150 steps of training cannot climb back. A start that is worse than Sham 1 is the wrong start.

The method, with the maths:
  Sham's MLP is y(h) = sum_j a_j(h) w_j (a_j = silu(g_j.h) * (u_j.h), w_j = column j of down_proj). L is the held-out next-token loss.
  1. FUNCTIONAL GRADIENT. One backward pass gives, at every token, r(h) = -dL/dy (what the layer's output should move towards to lower L). Normalised so rms(r) = rms(y).
  2. DICTIONARY. The donor's neurons seen from Sham's coordinates: phi_j(h) = silu(g'_j.h) * (u'_j.h), with g'_j = (g_j * gain) Bm^T (Bm = the ridge map Sham state -> donor state), the input
     scale matched to Sham's gate scale. They only have to be USEFUL FEATURES, not faithful copies, so the poor R^2 of the alignment stops being the bottleneck.
  3. SELECTION. Score every candidate by the part of the gradient it can explain: s_j = (phi_j . r)^2 / (phi_j . phi_j)  (one orthogonal-matching-pursuit step); keep the top k.
  4. CLOSED-FORM OUTPUT WEIGHTS. V = argmin ||r - Phi_S V||^2 + lam ||V||^2 = (Phi_S^T Phi_S + lam I)^-1 Phi_S^T r. No training: a ridge regression of the functional gradient on the chosen donor features.
  5. SLOTS WITHOUT SHAPE CHANGE. The k least important Sham neurons (I_j = E[a_j^2] ||w_j||^2: their exact share of the output energy) give up their rows; the new ones go in there, so the layer has
     exactly Sham's shape and every old checkpoint and the merge gate still work.
  6. LINE SEARCH. The step c in {0, small ... large} (c = 0 is "prune only") is chosen on a validation slice of the training text; a round is accepted only if the validation loss FALLS, so the
     result can never be worse than the start on that slice. Rounds repeat (boosting) with fresh gradients.
  CONTROL: the same procedure with random features of the same row-norm statistics. "Donor beats control" means the donor's features carry information beyond extra capacity.
"""
from __future__ import annotations

import copy
import torch
import torch.nn.functional as F


def mlp_capture(model, layers, batches, grads: bool):
    """-> {layer: (H, Y, G)} flattened over tokens: the MLP input, its output and (grads=True) dL/dy, collected over `batches`."""
    store = {j: {"h": [], "y": [], "g": []} for j in layers}
    handles = []
    for j in layers:
        def hook(m, inp, out, j=j):
            store[j]["h"].append(inp[0].detach().reshape(-1, inp[0].shape[-1]))
            store[j]["y"].append(out.detach().reshape(-1, out.shape[-1]))
            if grads:
                out.retain_grad()
                store[j].setdefault("t", []).append(out)
        handles.append(model.layers[j].mlp.register_forward_hook(hook))
    try:
        for x in batches:
            if grads:
                model.zero_grad(set_to_none=True)
                loss = model(x, labels=x)[1]
                loss.backward()
                for j in layers:
                    store[j]["g"].append(store[j]["t"].pop().grad.detach().reshape(-1, store[j]["y"][-1].shape[-1]))
            else:
                with torch.no_grad():
                    model(x, labels=x)
    finally:
        for h in handles:
            h.remove()
    return {j: (torch.cat(s["h"]), torch.cat(s["y"]), torch.cat(s["g"]) if grads else None) for j, s in store.items()}


def donor_features(H: torch.Tensor, G: torch.Tensor, U: torch.Tensor) -> torch.Tensor:
    """phi_j(h) for every candidate neuron: (tokens, n_candidates)."""
    return F.silu(H @ G.T) * (H @ U.T)


def match_input_scale(H: torch.Tensor, G: torch.Tensor, own_gate: torch.Tensor) -> float:
    """One number so that the donor candidates' gate pre-activations have the same spread as Sham's own: (std of own) / (std of candidate)."""
    a = float((H @ own_gate.T).std())
    b = float((H @ G.T).std())
    return a / b if b > 0 else 1.0


def neuron_importance(H: torch.Tensor, gate: torch.Tensor, up: torch.Tensor, down: torch.Tensor) -> torch.Tensor:
    """I_j = E[a_j^2] * ||w_j||^2: neuron j's share of the layer output's energy."""
    a = F.silu(H @ gate.T) * (H @ up.T)
    return (a ** 2).mean(0) * (down ** 2).sum(0)


def explain_scores(Phi: torch.Tensor, R: torch.Tensor) -> torch.Tensor:
    """s_j = (phi_j . R)^2 / (phi_j . phi_j), the part of the target direction candidate j can explain (R summed over the output dimension)."""
    num = ((Phi.T @ R) ** 2).sum(1)
    den = (Phi ** 2).sum(0).clamp_min(1e-9)
    return num / den


def ridge_outputs(Phi: torch.Tensor, R: torch.Tensor, lam_scale: float = 1e-2) -> torch.Tensor:
    """V (k, d): argmin ||R - Phi V||^2 + lam ||V||^2."""
    Phi, R = Phi.double(), R.double()
    lam = lam_scale * float((Phi ** 2).sum()) / Phi.shape[1]
    return torch.linalg.solve(Phi.T @ Phi + lam * torch.eye(Phi.shape[1], dtype=Phi.dtype), Phi.T @ R).float()


def graft_layer(layer, slots: torch.Tensor, G: torch.Tensor, U: torch.Tensor, V: torch.Tensor, step: float):
    """Install k candidates into the given Sham neuron slots: rows of gate/up from the candidate, the down column = step * V^T."""
    with torch.no_grad():
        layer.mlp.gate_proj.weight[slots] = G
        layer.mlp.up_proj.weight[slots] = U
        layer.mlp.down_proj.weight[:, slots] = step * V.T


def boost_round(model, layers, cands: dict, fit_batches, val_batches, val_fn, used: dict, k: int, steps_grid, log=print):
    """One boosting round over all `layers` at once. cands[j] = (G, U) candidate rows already in Sham's coordinates (n_cand, d_model).
    -> (accepted, validation loss before, validation loss after). The model is changed only when the validation loss falls."""
    cap = mlp_capture(model, layers, fit_batches, grads=True)
    plan = {}
    for j in layers:
        H, Y, Gd = cap[j]
        R = -Gd
        R = R * (float(Y.std()) / float(R.std()).__add__(1e-12))
        Gc, Uc = cands[j]
        Phi = donor_features(H, Gc, Uc)
        sc = explain_scores(Phi, R)
        if used.get(j):
            sc[list(used[j])] = -1.0
        top = torch.topk(sc, k).indices
        V = ridge_outputs(Phi[:, top], R)
        imp = neuron_importance(H, model.layers[j].mlp.gate_proj.weight.detach(), model.layers[j].mlp.up_proj.weight.detach(), model.layers[j].mlp.down_proj.weight.detach())
        taken = used.get(("slots", j), set())
        if taken:
            imp[list(taken)] = float("inf")
        slots = torch.topk(-imp, k).indices
        scale = float(Y.std()) / max(float((Phi[:, top] @ V).std()), 1e-9)                    # a unit step puts the graft's output at Sham's own output scale
        plan[j] = (top, slots, V, scale)
    before = val_fn(model)
    best, best_c, best_model = before, None, None
    for c in steps_grid:
        trial = copy.deepcopy(model)
        for j in layers:
            top, slots, V, scale = plan[j]
            graft_layer(trial.layers[j], slots, cands[j][0][top], cands[j][1][top], V, c * scale)
        cur = val_fn(trial)
        log(f"      round step c={c}: validation {cur:.4f} (start {before:.4f})")
        if cur < best - 1e-4:
            best, best_c, best_model = cur, c, trial
    if best_model is None:
        return False, before, before
    model.load_state_dict(best_model.state_dict())
    for j in layers:
        top, slots, _, _ = plan[j]
        used.setdefault(j, set()).update(int(i) for i in top)
        used.setdefault(("slots", j), set()).update(int(i) for i in slots)
    return True, before, best


def install_plan(model, layers, cands: dict, fit_batches, val_batches, k: int, c: float):
    """Pick k donor features and k slots per layer (as boost_round does), install them at step c, and return (masks for the trainable parts, a diagnostic).
    The diagnostic is the held-out EXPLAINED FRACTION of the functional gradient by the chosen features: 1 - ||r - Phi V||^2 / ||r||^2 on batches the fit never saw. A dictionary that carries real
    information explains more of it than random features do, whatever the step size."""
    cap = mlp_capture(model, layers, fit_batches, grads=True)
    capv = mlp_capture(model, layers, val_batches, grads=True)
    masks, diag = {}, {}
    for j in layers:
        H, Y, Gd = cap[j]
        R = -Gd
        R = R * (float(Y.std()) / (float(R.std()) + 1e-12))
        Gc, Uc = cands[j]
        Phi = donor_features(H, Gc, Uc)
        top = torch.topk(explain_scores(Phi, R), k).indices
        V = ridge_outputs(Phi[:, top], R)
        Hv, Yv, Gv = capv[j]
        Rv = -Gv
        Rv = Rv * (float(Yv.std()) / (float(Rv.std()) + 1e-12))
        Pv = donor_features(Hv, Gc[top], Uc[top]) @ V
        diag[j] = round(1.0 - float(((Rv - Pv) ** 2).sum() / (Rv ** 2).sum()), 5)
        mlp = model.layers[j].mlp
        imp = neuron_importance(H, mlp.gate_proj.weight.detach(), mlp.up_proj.weight.detach(), mlp.down_proj.weight.detach())
        slots = torch.topk(-imp, k).indices
        scale = float(Y.std()) / max(float((Phi[:, top] @ V).std()), 1e-9)
        graft_layer(model.layers[j], slots, Gc[top], Uc[top], V, c * scale)
        mk = {n: torch.zeros_like(getattr(mlp, n.split(".")[1]).weight) for n in ("mlp.gate_proj.weight", "mlp.up_proj.weight", "mlp.down_proj.weight")}
        mk["mlp.gate_proj.weight"][slots] = 1
        mk["mlp.up_proj.weight"][slots] = 1
        mk["mlp.down_proj.weight"][:, slots] = 1
        masks[j] = mk
    return masks, diag


def _self_test() -> None:
    torch.manual_seed(0)
    n, d, m = 600, 16, 24
    H = torch.randn(n, d)
    G, U = torch.randn(40, d), torch.randn(40, d)
    Phi = donor_features(H, G, U)
    true = torch.randn(40, d)
    R = Phi[:, [3, 7]] @ true[[3, 7]]
    sc = explain_scores(Phi, R)
    assert set(int(i) for i in torch.topk(sc, 2).indices) == {3, 7}, torch.topk(sc, 4)
    V = ridge_outputs(Phi[:, [3, 7]], R, lam_scale=1e-6)
    assert torch.allclose(V, true[[3, 7]], atol=1e-2), (V - true[[3, 7]]).abs().max()
    gate, up, down = torch.randn(m, d), torch.randn(m, d), torch.randn(d, m)
    down[:, 5] = 0.0
    imp = neuron_importance(H, gate, up, down)
    assert int(imp.argmin()) == 5
    assert abs(match_input_scale(H, 3 * gate[:10], gate) - 1 / 3) < 0.15
    print("sham_graft self-test OK")


if __name__ == "__main__":
    _self_test()
