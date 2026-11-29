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


class MiniLMReader:
    def __init__(self, donor_dir: str, threads: int = 0):
        from transformers import AutoModel
        if threads and torch is not None:
            torch.set_num_threads(int(threads))
        self.model = AutoModel.from_pretrained(donor_dir).eval()
        self.d = int(self.model.config.hidden_size)
        self.cache, self.secs, self.calls, self.mode = {}, 0.0, 0, "minilm"

    @torch.no_grad()
    def _vectors(self, ids):
        self.calls += 1
        x = torch.tensor([list(ids) or [0]], dtype=torch.long)
        return self.model(input_ids=x, attention_mask=torch.ones_like(x)).last_hidden_state[0].float()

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
