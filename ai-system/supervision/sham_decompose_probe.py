"""Decomposition probe (read-only): can a donor's embedding space be expressed in SHAM 1's own coordinates?

Owner 2026-11-30: a foreign model is not brought in as a model. It is taken apart, its pieces are repaired into Sham 1's shape and coordinates, and only then offered to the guarded merge.
The first question of that road is cheap and decisive: Sham 1 has ~31k text tokens whose donor-side rows exist (the piece of text each token stands for, encoded by the donor's tokenizer,
rows averaged: sham_transplant.fill_embeddings). For those tokens we know BOTH the donor's vector (width d_donor) and Sham 1's own vector (width 768). If a linear map from the first to the
second predicts Sham 1's rows for tokens it never saw, the two residual streams are alignable and the donor's weights can be rotated into Sham's coordinates layer by layer. If not, they cannot.

Reported (all on held-out TOKENS, 10 %, never used to fit the map): R^2 of the ridge map, mean cosine between the predicted and the real Sham 1 row, the same numbers for a SHUFFLED control
(the map fitted on mismatched pairs: what "no relation" scores), the share of the donor's variance kept by the top-768 components, and the orthogonal-Procrustes variant (a rotation, no scaling).
Reads Sham 1's base from the Kaggle dataset sham-merged-checkpoint; publishes nothing; prints no secret.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import torch


def split_ids(n: int, frac: float = 0.1, seed: int = 0) -> tuple[torch.Tensor, torch.Tensor]:
    g = torch.Generator().manual_seed(seed)
    perm = torch.randperm(n, generator=g)
    k = max(1, int(n * frac))
    return perm[k:], perm[:k]


def ridge_map(D: torch.Tensor, S: torch.Tensor, lam: float) -> torch.Tensor:
    """(d_donor, d_sham) minimising ||D P - S||^2 + lam ||P||^2 on centred data."""
    d = D.shape[1]
    A = D.T @ D + lam * torch.eye(d, dtype=D.dtype)
    return torch.linalg.solve(A, D.T @ S)


def r2(pred: torch.Tensor, real: torch.Tensor) -> float:
    ss_res = ((real - pred) ** 2).sum()
    ss_tot = ((real - real.mean(0)) ** 2).sum()
    return float(1 - ss_res / ss_tot)


def mean_cos(pred: torch.Tensor, real: torch.Tensor) -> float:
    return float(torch.nn.functional.cosine_similarity(pred, real, dim=1).mean())


def procrustes(Dr: torch.Tensor, S: torch.Tensor) -> torch.Tensor:
    """Rotation (d_donor, d_sham) with orthonormal columns: the best orthogonal map from the donor's top components onto Sham's coordinates."""
    U, _, Vh = torch.linalg.svd(Dr.T @ S, full_matrices=False)
    return U @ Vh


def probe(D: torch.Tensor, S: torch.Tensor, lam_scale: float = 1e-2) -> dict:
    """D: (n, d_donor) donor rows for n tokens; S: (n, d_sham) Sham 1's own rows for the same tokens."""
    D, S = D.double(), S.double()
    tr, te = split_ids(D.shape[0])
    muD, muS = D[tr].mean(0), S[tr].mean(0)
    Dc, Sc = D - muD, S - muS
    lam = float(lam_scale * (Dc[tr] ** 2).sum() / Dc.shape[1])
    P = ridge_map(Dc[tr], Sc[tr], lam)
    out = {"n_tokens": int(D.shape[0]), "d_donor": int(D.shape[1]), "d_sham": int(S.shape[1]),
           "ridge": {"r2_heldout": round(r2(Dc[te] @ P, Sc[te]), 4), "cos_heldout": round(mean_cos(Dc[te] @ P, Sc[te]), 4), "r2_train": round(r2(Dc[tr] @ P, Sc[tr]), 4)}}
    g = torch.Generator().manual_seed(1)
    shuf = tr[torch.randperm(len(tr), generator=g)]
    Pc = ridge_map(Dc[tr], Sc[shuf], lam)                                       # the map fitted on mismatched pairs: what "no relation" looks like
    out["shuffled_control"] = {"r2_heldout": round(r2(Dc[te] @ Pc, Sc[te]), 4), "cos_heldout": round(mean_cos(Dc[te] @ Pc, Sc[te]), 4)}
    sv = torch.linalg.svdvals(Dc[tr])
    var = sv ** 2
    k = min(S.shape[1], len(var))
    out["donor_variance_kept_by_top_components"] = round(float(var[:k].sum() / var.sum()), 4)
    U, _, Vh = torch.linalg.svd(Dc[tr], full_matrices=False)
    Q = Vh[:k].T                                                                  # (d_donor, k) donor's principal directions
    R = procrustes(Dc[tr] @ Q, Sc[tr][:, :k] if S.shape[1] >= k else Sc[tr])      # rotation of those components onto Sham's coordinates
    pred = (Dc[te] @ Q) @ R
    out["procrustes"] = {"r2_heldout": round(r2(pred, Sc[te]), 4), "cos_heldout": round(mean_cos(pred, Sc[te]), 4)}
    best = max(out["ridge"]["r2_heldout"], out["procrustes"]["r2_heldout"])
    out["verdict"] = ("alignable: the donor's space predicts Sham 1's rows for unseen tokens well above the shuffled control" if best > 0.5 and best > out["shuffled_control"]["r2_heldout"] + 0.3
                      else "weakly alignable: some structure, but a linear rotation alone will not carry the donor's weights" if best > out["shuffled_control"]["r2_heldout"] + 0.1
                      else "not alignable linearly: the donor's weights cannot be rotated into Sham 1's coordinates; use its knowledge through data, not weights")
    return out


def _self_test() -> None:
    torch.manual_seed(0)
    n, dd, ds = 600, 40, 24
    D = torch.randn(n, dd)
    W = torch.randn(dd, ds) / 6
    S = D @ W + 0.05 * torch.randn(n, ds)
    r = probe(D, S)
    assert r["ridge"]["r2_heldout"] > 0.9 and r["shuffled_control"]["r2_heldout"] < 0.2, r
    assert r["verdict"].startswith("alignable"), r
    noise = probe(D, torch.randn(n, ds))
    assert noise["ridge"]["r2_heldout"] < 0.2 and noise["verdict"].startswith("not alignable"), noise
    print("sham_decompose_probe self-test OK")


def main(argv: list[str]) -> int:
    donors = [a for a in argv if not a.startswith("--")]
    if not donors:
        _self_test()
        return 0
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    from checkpoint import load_checkpoint
    from sham_inputs import fetch_dataset
    from sham_transplant import token_text
    from model import TEXT_VOCAB_SIZE
    from tokenizers import Tokenizer
    from transformers import AutoModelForCausalLM, AutoTokenizer

    base_dir = fetch_dataset("sham-merged-checkpoint")
    assert base_dir, "could not fetch sham-merged-checkpoint (Kaggle credentials?)"
    ckpt = sorted(Path(base_dir).rglob("final_merged.pt"))[0]
    tok_json = sorted(ckpt.parent.rglob("sham_small_tokenizer.json"))[0]
    base, _, _ = load_checkpoint(ckpt, map_location="cpu")
    S_all = base.token_embedding.weight.detach().float()
    vocab = Tokenizer.from_file(str(tok_json)).get_vocab()
    results = {}
    for donor in donors:
        print(f"=== {donor}", flush=True)
        dtok = AutoTokenizer.from_pretrained(donor)
        dm = AutoModelForCausalLM.from_pretrained(donor, torch_dtype=torch.float32)
        E = dm.get_input_embeddings().weight.detach().float()
        rows_d, rows_s = [], []
        for token, idx in vocab.items():
            if idx >= TEXT_VOCAB_SIZE or idx >= S_all.shape[0]:
                continue
            text = token_text(token)
            ids = dtok(text, add_special_tokens=False)["input_ids"] if text else []
            if ids:
                rows_d.append(E[torch.tensor(ids)].mean(0))
                rows_s.append(S_all[idx])
        D, S = torch.stack(rows_d), torch.stack(rows_s)
        r = probe(D, S)
        results[donor] = r
        print(json.dumps(r, ensure_ascii=False, indent=1), flush=True)
        del dm, E
    Path("/tmp/decompose_probe.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
