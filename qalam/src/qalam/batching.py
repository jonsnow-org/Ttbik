"""Several agents of Qalam write AT THE SAME TIME on one server: one forward pass per step for all of them, never a request queue (owner's rule 2026-12-26).

Each request reads its own prompt (model.prefill, in its own thread), then joins one shared step: a single scheduler thread decodes the next token of every
active request in one batch. Their caches are left-padded to a common length and a mask hides the padding, so every agent gets the tokens it would get alone.
Requests join and leave between steps (continuous batching). The model code and its weights are untouched.
"""
from __future__ import annotations

import threading

import torch


class _Seq:
    def __init__(self, cache, hidden, max_new, temperature, top_p, stop, seed):
        self.cache, self.hidden = cache, hidden                       # its own prompt cache; the last hidden state (1, width)
        self.pos = cache[0][0].shape[2]                               # position of the next token
        self.max_new, self.temperature, self.top_p, self.stop = max_new, temperature, top_p, stop
        self.gen = None if seed is None else torch.Generator(device="cpu").manual_seed(int(seed))
        self.out: list[int] = []
        self.error = ""
        self.done = threading.Event()


class QalamBatcher:
    def __init__(self, model):
        self.model = model.eval()
        self.stats = {"steps": 0, "tokens": 0, "max_together": 0}
        self._cv = threading.Condition()
        self._new: list[_Seq] = []
        self._active: list[_Seq] = []
        self._kv: list = []                                           # batched caches, one (K, V) per cycle x block, rows in the order of _active
        self._valid = torch.zeros(0, 0, dtype=torch.bool)             # [agents, cached length]: False = left padding
        self._thread: threading.Thread | None = None

    @torch.no_grad()
    def generate(self, prefix: torch.Tensor, max_new: int, temperature: float = 0.0, top_p: float = 1.0, stop_id=None, seed: int | None = None, allowed: list[int] | None = None) -> torch.Tensor:
        """Same arguments, same sampling and same result as model.generate for one prompt."""
        if prefix.shape[0] != 1 or max_new < 1 or temperature < 0 or not 0 < top_p <= 1:
            raise ValueError("batch 1, max_new >= 1, temperature >= 0, 0 < top_p <= 1")
        h, cache = self.model.prefill(prefix)
        stop = set() if stop_id is None else ({stop_id} if isinstance(stop_id, int) else set(stop_id))
        seq = _Seq(cache, h[:, -1], max_new, temperature, top_p, stop, seed)
        seq.allowed = allowed                                                 # None = text only; an agent also writes its tool tokens
        with self._cv:
            self._new.append(seq)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, daemon=True, name="qalam-batch")
                self._thread.start()
            self._cv.notify_all()
        seq.done.wait()
        if seq.error:
            raise RuntimeError(seq.error)
        return torch.tensor([seq.out], device=prefix.device)

    # ---- the scheduler thread ----

    def _run(self) -> None:
        with torch.no_grad():
            while True:
                with self._cv:
                    if not self._new and not self._active:
                        if not self._cv.wait(timeout=30) and not self._new:
                            self._thread = None
                            return
                        continue
                    joining, self._new = self._new, []
                try:
                    for s in joining:
                        self._join(s)
                    self._step()
                except Exception as exc:  # noqa: BLE001
                    for s in self._active + [j for j in joining if j not in self._active]:
                        s.error = f"agent batch failed: {type(exc).__name__}: {str(exc)[:160]}"
                        s.done.set()
                    self._active, self._kv, self._valid = [], [], torch.zeros(0, 0, dtype=torch.bool)

    @staticmethod
    def _pad(t: torch.Tensor, length: int) -> torch.Tensor:
        """Left-pad a [b, heads, n, dim] cache with zeros up to `length` positions."""
        return t if t.shape[2] == length else torch.nn.functional.pad(t, (0, 0, length - t.shape[2], 0))

    def _join(self, s: _Seq) -> None:
        n = s.cache[0][0].shape[2]
        if not self._active:
            self._kv = list(s.cache)
            self._valid = torch.ones(1, n, dtype=torch.bool, device=s.cache[0][0].device)
        else:
            length = max(n, self._valid.shape[1])
            self._kv = [(torch.cat([self._pad(k, length), self._pad(k1, length)]), torch.cat([self._pad(v, length), self._pad(v1, length)]))
                        for (k, v), (k1, v1) in zip(self._kv, s.cache)]
            old = torch.nn.functional.pad(self._valid, (length - self._valid.shape[1], 0), value=False)
            mine = torch.zeros(1, length, dtype=torch.bool, device=old.device)
            mine[:, length - n:] = True
            self._valid = torch.cat([old, mine])
        s.cache = None
        self._active.append(s)

    def _sample(self, s: _Seq, logits: torch.Tensor) -> int:
        if s.temperature == 0:
            return int(logits.argmax())
        p = torch.softmax(logits / s.temperature, dim=-1)
        if s.top_p < 1:
            sp, si = p.sort(descending=True)
            cut = sp.cumsum(0) - sp > s.top_p
            sp[cut] = 0
            p = torch.zeros_like(p).scatter(0, si, sp / sp.sum())
        return int(torch.multinomial(p.cpu(), 1, generator=s.gen))

    def _leave(self, keep: list[int]) -> None:
        for i, s in enumerate(self._active):
            if i not in keep:
                s.done.set()
        self._active = [self._active[i] for i in keep]
        if not keep:
            self._kv, self._valid = [], torch.zeros(0, 0, dtype=torch.bool)
            return
        idx = torch.tensor(keep, device=self._valid.device)
        valid = self._valid.index_select(0, idx)
        drop = int((~valid.any(dim=0)).sum())                          # leading positions that are padding for everyone who stays
        self._valid = valid[:, drop:]
        self._kv = [(k.index_select(0, idx)[:, :, drop:], v.index_select(0, idx)[:, :, drop:]) for k, v in self._kv]

    def _step(self) -> None:
        if not self._active:
            return
        m = self.model
        keep_logits = torch.full((len(self._active), m.cfg.vocab_size), float("-inf"), dtype=m.embed.weight.dtype, device=m.embed.weight.device)
        for i, s in enumerate(self._active):
            keep_logits[i, s.allowed or m.cfg.text_and_end_ids()] = 0.0
        logits = (m.lm_head(torch.cat([s.hidden for s in self._active])) + keep_logits).float()
        tokens, stay = [], []
        for i, s in enumerate(self._active):
            t = self._sample(s, logits[i])
            s.out.append(t)
            tokens.append(t)
            if len(s.out) < s.max_new and t not in s.stop and s.pos + 1 < m.cfg.max_seq:
                stay.append(i)
        self.stats["tokens"] += len(tokens)
        self.stats["max_together"] = max(self.stats["max_together"], len(tokens))
        tokens = [tokens[i] for i in stay]
        self._leave(stay)
        if not self._active:
            return
        b = len(self._active)
        ids = torch.tensor(tokens, device=m.embed.weight.device).view(b, 1)
        x = m.embed(ids)
        ropes = [m._rope(s.pos, 1, x) for s in self._active]
        rope = (torch.cat([c for c, _ in ropes]).view(b, 1, 1, -1), torch.cat([s for _, s in ropes]).view(b, 1, 1, -1))
        length = self._valid.shape[1]
        self._valid = torch.cat([self._valid, torch.ones(b, 1, dtype=torch.bool, device=self._valid.device)], dim=1)
        mask = self._valid.view(b, 1, 1, length + 1)
        new = []
        for c in range(m._cycles(None)):
            x = x + m.cycle_embed.weight[c]
            for i, blk in enumerate(m.blocks):
                x, kv = blk(x, rope, True, self._kv[c * len(m.blocks) + i], mask)
                new.append(kv)
        self._kv = new
        hidden = m.final_norm(x)[:, -1]
        for i, s in enumerate(self._active):
            s.hidden, s.pos = hidden[i:i + 1], s.pos + 1
        self.stats["steps"] += 1
