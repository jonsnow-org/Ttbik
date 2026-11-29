"""A small frozen reader for the T-LDM head: paraphrase-multilingual-MiniLM-L12-v2 (12 layers, width 384, Apache-2.0), run once per request.

Why (owner 2026-11-29: "we reached 1139 tok/s and lost it"): the 1139 tok/s of docs/experiments/TLDM_WRITER_SPEED_NOTES.md was the head on a SMALL frozen reader (this MiniLM, the
2026-11-18 gate's winning arm: held-out 0.917 / 0.667 / 0.75, held-out-2 0.857 / 0.786 / 0.786), int8, two passes. Nova's head was then moved to its own 35B / 9B body as the reader:
the final layer through a second llama-server (3-5 tokens/s of reading on 2 vCPUs: the whole latency) or the token-embedding rows (no context: held-out 0.555 / 0.595, under the 0.6 gate).
This reader restores the fast, context-aware reader. Same interface as LlamaReader / GgufEmbedReader (`d`, `cache`, `secs`, `calls`, `mode`, `feats(id_lists, n)`, `probe()`), so the same
trainer, evaluator and gate run unchanged. Independence: reads only the encoder directory it is given; imports nothing from Sham.
"""
from __future__ import annotations

import time

try:
    import torch
except Exception:  # noqa: BLE001
    torch = None


class _Bert:
    """paraphrase-multilingual-MiniLM-L12-v2 is a BertModel (12 layers, width 384, 12 heads, GELU, post-LayerNorm): its forward pass in plain torch from model.safetensors.
    No `transformers` package: on the Studio its import failed (ImportError) after a clean pip install (live 2026-11-29, nova_tldm_err), and a plain forward pass is ~30 lines.
    Training and serving use THIS class, so the head sees identical features in both."""

    def __init__(self, donor_dir: str):
        import json
        import os
        from safetensors.torch import load_file
        cfg = json.load(open(os.path.join(donor_dir, "config.json"), encoding="utf-8"))
        self.d, self.nl, self.nh = int(cfg["hidden_size"]), int(cfg["num_hidden_layers"]), int(cfg["num_attention_heads"])
        self.eps = float(cfg.get("layer_norm_eps", 1e-12))
        w = load_file(os.path.join(donor_dir, "model.safetensors"))
        w = {(k[len("bert."):] if k.startswith("bert.") else k): v.float() for k, v in w.items()}
        self.w = w

    def __call__(self, ids):
        F = torch.nn.functional
        w, d, nh, eps = self.w, self.d, self.nh, self.eps
        L = ids.shape[1]
        x = w["embeddings.word_embeddings.weight"][ids] + w["embeddings.position_embeddings.weight"][:L] + w["embeddings.token_type_embeddings.weight"][0]
        x = F.layer_norm(x, (d,), w["embeddings.LayerNorm.weight"], w["embeddings.LayerNorm.bias"], eps)
        dh = d // nh
        for i in range(self.nl):
            p = f"encoder.layer.{i}."
            q, k, v = (F.linear(x, w[p + f"attention.self.{n}.weight"], w[p + f"attention.self.{n}.bias"]).view(1, L, nh, dh).transpose(1, 2) for n in ("query", "key", "value"))
            ctx = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(1, L, d)
            x = F.layer_norm(x + F.linear(ctx, w[p + "attention.output.dense.weight"], w[p + "attention.output.dense.bias"]), (d,), w[p + "attention.output.LayerNorm.weight"], w[p + "attention.output.LayerNorm.bias"], eps)
            h = F.linear(F.gelu(F.linear(x, w[p + "intermediate.dense.weight"], w[p + "intermediate.dense.bias"])), w[p + "output.dense.weight"], w[p + "output.dense.bias"])
            x = F.layer_norm(x + h, (d,), w[p + "output.LayerNorm.weight"], w[p + "output.LayerNorm.bias"], eps)
        return x


class MiniLMReader:
    def __init__(self, donor_dir: str, threads: int = 0):
        if threads and torch is not None:
            torch.set_num_threads(int(threads))
        self.model = _Bert(donor_dir)
        self.d = self.model.d
        self.cache, self.secs, self.calls, self.mode = {}, 0.0, 0, "minilm"

    @torch.no_grad()
    def _vectors(self, ids):
        self.calls += 1
        x = torch.tensor([list(ids) or [0]], dtype=torch.long)
        return self.model(x)[0].float()

    def feats(self, id_lists, n):
        """-> (B, n, d) float32 features padded with zeros, and the (B, n) pad mask (True = padding). Same contract as LlamaReader."""
        vecs = []
        for ids in id_lists:
            key = tuple(ids[:n])
            if key not in self.cache:
                t0 = time.time()
                self.cache[key] = self._vectors(key)[:n]
                self.secs += time.time() - t0
            vecs.append(self.cache[key])
        out, pad = torch.zeros(len(vecs), n, self.d), torch.ones(len(vecs), n, dtype=torch.bool)
        for i, v in enumerate(vecs):
            out[i, :len(v)] = v
            pad[i, :len(v)] = False
        return out, pad

    def probe(self) -> int:
        self._vectors([1, 2, 3])
        return self.d
