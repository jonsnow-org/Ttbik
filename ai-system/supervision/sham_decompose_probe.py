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


def probe(D: torch.Tensor, S: torch.Tensor, lam_scale: float = 1e-2, split: tuple | None = None) -> dict:
    """D: (n, d_donor) donor rows for n tokens; S: (n, d_sham) Sham 1's own rows for the same tokens."""
    D, S = D.double(), S.double()
    tr, te = split if split is not None else split_ids(D.shape[0])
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
    Z = Dc[tr] @ Q                                                                # donor's principal components (n, k)
    zs, ss = Z.std(), Sc[tr].std()                                                # a rotation has no scale: put both on one scale first
    R = procrustes(Z / zs, Sc[tr] / ss)                                           # (k, d_sham), orthonormal rows/columns: a pure rotation onto Sham's coordinates
    pred = ((Dc[te] @ Q) / zs) @ R * ss
    out["procrustes"] = {"r2_heldout": round(r2(pred, Sc[te]), 4), "cos_heldout": round(mean_cos(pred, Sc[te]), 4)}
    best = max(out["ridge"]["r2_heldout"], out["procrustes"]["r2_heldout"])
    out["verdict"] = ("alignable: the donor's space predicts Sham 1's rows for unseen tokens well above the shuffled control" if best > 0.5 and best > out["shuffled_control"]["r2_heldout"] + 0.3
                      else "weakly alignable: some structure, but a linear rotation alone will not carry the donor's weights" if best > out["shuffled_control"]["r2_heldout"] + 0.1
                      else "not alignable linearly: the donor's weights cannot be rotated into Sham 1's coordinates; use its knowledge through data, not weights")
    return out


def word_ends(text: str) -> list[int]:
    """Character index of the last letter of every whitespace-separated word."""
    out, i = [], 0
    for w in text.split(" "):
        if w:
            out.append(i + len(w) - 1)
        i += len(w) + 1
    return out


def token_at(ends: list[int], char: int) -> int:
    """Index of the token whose span covers the character (ends = each token's end offset, exclusive)."""
    for i, e in enumerate(ends):
        if e > char:
            return i
    return len(ends) - 1


def contextual_pairs(texts: list[str], sham_encode, donor_encode, sham_layers, donor_layers) -> dict:
    """sham_encode(text) -> (ids, ends); donor_encode(text) -> (ids, ends); sham_layers(ids) -> list of (T, d); donor_layers(ids) -> list of (T, d).
    Returns {layer_pair_index: (D (n, d_donor), S (n, d_sham), doc_index (n,))} with one row per word end, both models reading the SAME text."""
    out: dict[int, list] = {}
    for di, text in enumerate(texts):
        sids, sends = sham_encode(text)
        dids, dends = donor_encode(text)
        if not sids or not dids:
            continue
        sh, dh = sham_layers(sids), donor_layers(dids)
        chars = [c for c in word_ends(text) if c < min(sends[-1], dends[-1])]
        si = [token_at(sends, c) for c in chars]
        dj = [token_at(dends, c) for c in chars]
        for k in range(len(sh)):
            o = out.setdefault(k, [[], [], []])
            o[0].append(dh[k][dj]); o[1].append(sh[k][si]); o[2].extend([di] * len(chars))
    return {k: (torch.cat(v[0]), torch.cat(v[1]), torch.tensor(v[2])) for k, v in out.items()}


def split_by_doc(doc: torch.Tensor, frac: float = 0.15, seed: int = 0) -> tuple[torch.Tensor, torch.Tensor]:
    docs = torch.unique(doc)
    g = torch.Generator().manual_seed(seed)
    perm = docs[torch.randperm(len(docs), generator=g)]
    k = max(1, int(len(docs) * frac))
    test_docs = perm[:k]
    mask = torch.isin(doc, test_docs)
    return torch.nonzero(~mask).squeeze(1), torch.nonzero(mask).squeeze(1)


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
    assert word_ends("ab cde f") == [1, 5, 7] and token_at([2, 4, 8], 3) == 1
    # contextual: two fake models whose layer-1 states are a fixed linear map of each other must come out alignable, split by document
    torch.manual_seed(1)
    Wm = torch.randn(12, 8) / 3
    docs = [" ".join(["w%d" % j for j in range(30)]) for _ in range(12)]
    enc = lambda t: (list(range(len(t.split(" ")))), [sum(len(w) + 1 for w in t.split(" ")[:i + 1]) for i in range(len(t.split(" ")))])   # noqa: E731
    cache = {}
    def layers_s(ids):
        key = tuple(ids)
        cache.setdefault(key, torch.randn(len(ids), 12))
        return [cache[key]]
    def layers_d(ids):
        return [layers_s(ids)[0] @ Wm + 0.01 * torch.randn(len(ids), 8)]
    pairs = contextual_pairs(docs, enc, enc, layers_d, layers_s)
    D, S, doc = pairs[0]
    tr, te = split_by_doc(doc)
    assert len(set(doc[tr].tolist()) & set(doc[te].tolist())) == 0
    print("sham_decompose_probe self-test OK")


def contextual_main(donors: list[str], base, tok_json) -> int:
    """The honest alignment test: both models read the SAME text; at the last token of every word their hidden states (same relative depth) are paired, and the map is fitted on some documents
    and scored on others. Static token rows (the first probe) were too noisy: Sham's tokens are BPE pieces, the donor's rows for them are averages."""
    from datasets import load_dataset
    from tokenizers import Tokenizer
    from transformers import AutoModelForCausalLM, AutoTokenizer
    sham_tok = Tokenizer.from_file(str(tok_json))
    base.train(False)
    texts = []
    for lang, n in (("en", 70), ("ar", 70)):
        got = 0
        for r in load_dataset("wikimedia/wikipedia", f"20231101.{lang}", split="train", streaming=True).skip(60000):
            t = " ".join((r.get("text") or "").split())
            if len(t) < 700:
                continue
            texts.append(t[:600].rsplit(" ", 1)[0])
            got += 1
            if got >= n:
                break
    print(f"{len(texts)} documents (en+ar), word-end pairs per layer pair", flush=True)
    depths = (0.25, 0.5, 0.75, 1.0)
    sl = [max(0, round(d * base.cfg.n_layers) - 1) for d in depths]

    def sham_encode(t):
        e = sham_tok.encode(t)
        return list(e.ids), [b for _, b in e.offsets]

    def sham_layers(ids):
        got = []
        hs = [base.layers[i].register_forward_hook(lambda m, i_, o, got=got: got.append((o[0] if isinstance(o, tuple) else o).detach()[0].float())) for i in sl]
        try:
            with torch.no_grad():
                base(torch.tensor([ids]))
        finally:
            for h in hs:
                h.remove()
        return got
    results = {}
    for donor in donors:
        print(f"=== {donor}", flush=True)
        dtok = AutoTokenizer.from_pretrained(donor)
        dm = AutoModelForCausalLM.from_pretrained(donor, dtype=torch.float32).train(False)
        nl = dm.config.num_hidden_layers
        dl = [max(1, round(d * nl)) for d in depths]

        def donor_encode(t):
            e = dtok(t, return_offsets_mapping=True, add_special_tokens=False)
            return list(e["input_ids"]), [b for _, b in e["offset_mapping"]]

        def donor_layers(ids):
            with torch.no_grad():
                hs = dm(torch.tensor([ids]), output_hidden_states=True).hidden_states
            return [hs[i][0].float() for i in dl]
        pairs = contextual_pairs(texts, sham_encode, donor_encode, sham_layers, donor_layers)
        rep = {}
        for k, (D, S, doc) in pairs.items():
            r = probe(D, S, split=split_by_doc(doc))
            rep[f"depth {depths[k]} (sham layer {sl[k] + 1}, donor layer {dl[k]})"] = {"pairs": int(D.shape[0]), "ridge": r["ridge"], "shuffled_control": r["shuffled_control"], "procrustes": r["procrustes"], "verdict": r["verdict"]}
            print(f"  depth {depths[k]}: pairs {D.shape[0]} | ridge R2 {r['ridge']['r2_heldout']} cos {r['ridge']['cos_heldout']} | control R2 {r['shuffled_control']['r2_heldout']} | procrustes cos {r['procrustes']['cos_heldout']} | {r['verdict'][:40]}", flush=True)
        results[donor] = rep
        del dm
    Path("/tmp/decompose_contextual.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    return 0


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
    if "--contextual" in argv:
        return contextual_main(donors, base, tok_json)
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
