"""GatedLatentThinker: the compressor + latent thinker of the T-LDM design, as an ADD-ON that lives inside Sham 1's own layer stack (owner's order 2026-12-07).

Same mechanics as the T-LDM parts (ai-system/tldm/sham_tldm/compressor.py and thinker.py), written here as Sham's own code, and made safe for a causal language model:

  COMPRESS   the hidden states are cut into chunks of `chunk` tokens; learned queries cross-attend INSIDE one chunk and turn it into `n_latents` vectors.
  THINK      `steps` rounds of a small transformer cell refine those latents (no word is written).
  READ       every position cross-attends to the latents of the chunks BEFORE its own chunk only, plus one always-visible null slot. A position never sees a latent built from
             its own chunk or a later one, so nothing leaks from the future (checked in verify_boost.py by changing future tokens).
  GATE       the result is added as x + tanh(g)·y with g = 0 at the start: Sham's output is bit-identical until the gate is trained open, and one_click_merge refuses the
             add-on if any skill gets worse.

What it is for: a long text is carried as a few latents per past chunk instead of every token, so the model can look far back at a small cost. Whether it HELPS is a measurement
(train_boost.py phase A with Sham frozen, then one_click_merge on the held-out gate), never an assumption.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class GatedLatentThinker(nn.Module):
    def __init__(self, d_model: int, n_latents: int = 8, chunk: int = 64, steps: int = 2, heads: int = 4):
        super().__init__()
        assert d_model % heads == 0
        self.d, self.n, self.chunk, self.steps, self.h = d_model, n_latents, chunk, steps, heads
        self.norm_in = nn.LayerNorm(d_model)
        self.queries = nn.Parameter(torch.randn(n_latents, d_model) * 0.02)
        self.compress = nn.MultiheadAttention(d_model, heads, batch_first=True)
        self.compress_norm = nn.LayerNorm(d_model)
        self.cell = nn.TransformerEncoderLayer(d_model, heads, 2 * d_model, dropout=0.0, batch_first=True, norm_first=True)
        self.null = nn.Parameter(torch.zeros(1, 1, d_model))
        self.norm_x = nn.LayerNorm(d_model)
        self.q = nn.Linear(d_model, d_model, bias=False)
        self.kv = nn.Linear(d_model, 2 * d_model, bias=False)
        self.o = nn.Linear(d_model, d_model, bias=False)
        for m in (self.q, self.kv, self.o):
            nn.init.normal_(m.weight, std=0.02)
        self.gate = nn.Parameter(torch.zeros(()))          # tanh(0) = 0: identity at the start

    def latents(self, x: torch.Tensor):
        """(B, T, D) -> (B, K, n, D) latents per chunk (K = ceil(T / chunk))."""
        B, T, D = x.shape
        K = (T + self.chunk - 1) // self.chunk
        pad = K * self.chunk - T
        h = self.norm_in(x)
        pad_mask = None
        if pad:
            h = F.pad(h, (0, 0, 0, pad))
            pm = torch.zeros(B, K * self.chunk, dtype=torch.bool, device=x.device)
            pm[:, T:] = True
            pad_mask = pm.view(B * K, self.chunk)
        h = h.view(B * K, self.chunk, D)
        q = self.queries[None].expand(B * K, -1, -1)
        z, _ = self.compress(q, h, h, key_padding_mask=pad_mask)
        z = self.compress_norm(z + q)
        for _ in range(self.steps):
            z = self.cell(z)
        return z.view(B, K, self.n, D)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        B, T, D = x.shape
        z = self.latents(x)                                  # (B, K, n, D)
        K = z.shape[1]
        slots = torch.cat([self.null.expand(B, -1, -1), z.reshape(B, K * self.n, D)], dim=1)
        pos_chunk = torch.arange(T, device=x.device) // self.chunk                     # chunk of every position
        slot_chunk = torch.arange(K, device=x.device).repeat_interleave(self.n)        # chunk of every latent
        allowed = slot_chunk[None, :] < pos_chunk[:, None]                             # strictly earlier chunks only
        mask = torch.cat([torch.ones(T, 1, dtype=torch.bool, device=x.device), allowed], dim=1)   # null slot always visible
        hd = D // self.h
        q = self.q(self.norm_x(x)).view(B, T, self.h, hd).transpose(1, 2)
        k, v = self.kv(slots).chunk(2, dim=-1)
        k = k.view(B, -1, self.h, hd).transpose(1, 2)
        v = v.view(B, -1, self.h, hd).transpose(1, 2)
        y = F.scaled_dot_product_attention(q, k, v, attn_mask=mask[None, None])
        y = self.o(y.transpose(1, 2).reshape(B, T, D))
        return x + torch.tanh(self.gate) * y
