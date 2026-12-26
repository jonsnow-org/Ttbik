"""Several agents decode AT THE SAME TIME on one server: one llama.cpp context, one batch per step, one sequence per agent.

Owner's rule (2026-12-26): the models run a multi-agent system on one server, never a request queue. Before this file every agent step waited for the one before it.
Each BatchSlot is called exactly like sham_gguf.LlamaCppModel (model(ids, past_key_values=n_read) -> (logits, None, n_read)), so the sampling, stop, penalty and
tool-call code is unchanged: a slot's call hands its tokens to ONE scheduler thread, which decodes the tokens of every waiting slot in a single llama_decode.
Sequences that start with the same tokens (system message + tool list, the usual case for helper agents) copy that prefix from each other instead of reading it
again. Every llama.cpp call happens on the scheduler thread.
"""
from __future__ import annotations

import ctypes
import threading
import time

import numpy as np
import torch


class _Request:
    def __init__(self, seq: int, tokens: list[int], past: int | None):
        self.seq, self.tokens, self.past = seq, tokens, past
        self.todo: list[int] | None = None      # the tokens still to decode (set by the scheduler at admission)
        self.logits = None
        self.n = 0
        self.error = ""
        self.done = threading.Event()


class BatchEngine:
    def __init__(self, model_path: str, slots: int = 3, ctx_per_slot: int = 4096, threads: int = 4, n_batch: int = 512, llm=None, cells: int = 0):
        import llama_cpp
        from llama_cpp import Llama
        self.api = llama_cpp
        # vocab_only=False: the weights are mmap-ed, so a second Llama over the same file costs no second copy of them. Its own context is kept tiny.
        self.llm = llm or Llama(model_path=str(model_path), n_ctx=64, n_batch=64, n_threads=threads, verbose=False)
        self.slots, self.ctx_per_slot, self.n_batch = int(slots), int(ctx_per_slot), int(n_batch)
        cp = llama_cpp.llama_context_default_params()
        # one pool of cells for all agents: a long agent may use up to ctx_per_slot of it, short ones leave the rest to the others
        cp.n_ctx = int(cells or self.slots * self.ctx_per_slot)
        cp.n_ctx = max(cp.n_ctx, self.ctx_per_slot)
        cp.n_batch, cp.n_ubatch = self.n_batch, self.n_batch
        cp.n_seq_max = self.slots
        cp.kv_unified = True                    # one cell pool: a shared prefix is stored once
        cp.n_threads = cp.n_threads_batch = int(threads)
        model = self.llm._model.model
        self.ctx = llama_cpp.llama_init_from_model(model, cp)
        if not self.ctx:
            raise RuntimeError("llama.cpp could not create the shared agent context")
        self.mem = llama_cpp.llama_get_memory(self.ctx)
        self.batch = llama_cpp.llama_batch_init(self.n_batch, 0, 1)
        self.n_vocab = self.llm.n_vocab()
        self.cache: list[list[int]] = [[] for _ in range(self.slots)]      # the tokens each sequence holds in llama.cpp's memory
        self.stats = {"batches": 0, "tokens": 0, "max_together": 0, "shared_prefix": 0}
        self._pending: list[_Request] = []
        self._leased: set[int] = set()
        self._cv = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="sham-batch")
        self._thread.start()

    def slot(self, i: int) -> "BatchSlot":
        return BatchSlot(self, i)

    def close(self) -> None:
        with self._cv:
            self._closed = True
            self._cv.notify_all()
        self._thread.join(timeout=30)
        self.api.llama_batch_free(self.batch)
        self.api.llama_free(self.ctx)

    def submit(self, req: _Request) -> None:
        with self._cv:
            if self._closed:
                raise RuntimeError("the agent engine is closed")
            self._pending.append(req)
            self._cv.notify_all()
        req.done.wait()
        if req.error:
            raise RuntimeError(req.error)

    # ---- everything below runs on the scheduler thread only ----

    @staticmethod
    def _common(a: list[int], b: list[int], limit: int) -> int:
        k, lim = 0, min(len(a), len(b), limit)
        while k < lim and a[k] == b[k]:
            k += 1
        return k

    def _admit(self, r: _Request) -> None:
        seq = r.seq
        if r.past is None:                       # a whole prompt: keep what this sequence already holds, or copy a longer start from another sequence
            limit = len(r.tokens) - 1            # at least one token is decoded, so llama.cpp computes the next-token logits
            keep = self._common(self.cache[seq], r.tokens, limit)
            src, best = seq, keep
            for other in range(self.slots):
                if other != seq:
                    k = self._common(self.cache[other], r.tokens, limit)
                    if k > best:
                        src, best = other, k
            if src != seq and best >= 16:
                self.api.llama_memory_seq_rm(self.mem, seq, -1, -1)
                self.api.llama_memory_seq_cp(self.mem, src, seq, 0, best)
                keep = best
                self.stats["shared_prefix"] += best
            else:
                self.api.llama_memory_seq_rm(self.mem, seq, keep, -1)
            self.cache[seq] = r.tokens[:keep]
            r.todo = r.tokens[keep:]
        else:
            if r.past < len(self.cache[seq]):
                self.api.llama_memory_seq_rm(self.mem, seq, r.past, -1)
                del self.cache[seq][r.past:]
            r.todo = list(r.tokens)
        if len(self.cache[seq]) + len(r.todo) > self.ctx_per_slot:
            r.error = f"prompt longer than this agent's context ({self.ctx_per_slot} tokens)"

    def _finish(self, r: _Request) -> None:
        r.done.set()
        self._pending.remove(r)

    def _run(self) -> None:
        while True:
            with self._cv:
                while not self._pending and not self._closed:
                    self._cv.wait()
                if self._closed:
                    for r in self._pending:
                        r.error = "the agent engine is closed"
                        r.done.set()
                    self._pending.clear()
                    return
                deadline = time.monotonic() + 0.03      # a few ms for the other working agents to hand in their next token: one batch for all of them
                while len(self._pending) < len(self._leased) and time.monotonic() < deadline and not self._closed:
                    self._cv.wait(deadline - time.monotonic())
                requests = list(self._pending)
            try:
                self._step(requests)
            except Exception as exc:  # noqa: BLE001
                with self._cv:
                    for r in requests:
                        if r in self._pending:
                            r.error = f"agent batch failed: {type(exc).__name__}: {str(exc)[:160]}"
                            self.api.llama_memory_seq_rm(self.mem, r.seq, -1, -1)
                            self.cache[r.seq] = []
                            self._finish(r)

    def _step(self, requests: list[_Request]) -> None:
        for r in requests:
            if r.todo is None:
                self._admit(r)
            if r.error:
                with self._cv:
                    self._finish(r)
        live = [r for r in requests if not r.error]
        # writers (one token) first; prompts being read share the rest, in small chunks while someone is writing so the writers do not stall
        live.sort(key=lambda r: len(r.todo))
        writing = any(len(r.todo) == 1 for r in live)
        chunk = 64 if writing else self.n_batch
        b, n, took = self.batch, 0, []
        for r in live:
            take = min(len(r.todo), chunk, self.n_batch - n)
            if take <= 0:
                break
            pos = len(self.cache[r.seq])
            for i, tok in enumerate(r.todo[:take]):
                b.token[n] = tok
                b.pos[n] = pos + i
                b.n_seq_id[n] = 1
                b.seq_id[n][0] = r.seq
                b.logits[n] = 1 if i == len(r.todo) - 1 else 0
                n += 1
            took.append((r, take, n - 1))
        if not n:
            return
        b.n_tokens = n
        rc = self.api.llama_decode(self.ctx, b)
        if rc == 1:                              # no free cell left: forget what the agents that are NOT working hold, and decode the same batch again
            working = {r.seq for r in requests}
            with self._cv:
                working |= self._leased
            for seq in range(self.slots):
                if seq not in working and self.cache[seq]:
                    self.api.llama_memory_seq_rm(self.mem, seq, -1, -1)
                    self.cache[seq] = []
            rc = self.api.llama_decode(self.ctx, b)
            if rc == 1:                          # still full: the longest prompt gives way, the others go on
                big = max((r for r, _, _ in took), key=lambda r: len(self.cache[r.seq]) + len(r.todo))
                big.error = "the agents' shared memory is full"
                self.api.llama_memory_seq_rm(self.mem, big.seq, -1, -1)
                self.cache[big.seq] = []
                with self._cv:
                    self._finish(big)
                return
        if rc != 0:
            raise RuntimeError(f"llama_decode returned {rc}")
        self.stats["batches"] += 1
        self.stats["tokens"] += n
        self.stats["max_together"] = max(self.stats["max_together"], len(took))
        for r, take, last in took:
            self.cache[r.seq].extend(r.todo[:take])
            r.todo = r.todo[take:]
            if not r.todo:
                row = self.api.llama_get_logits_ith(self.ctx, last)
                r.logits = np.ctypeslib.as_array(ctypes.cast(row, ctypes.POINTER(ctypes.c_float)), shape=(self.n_vocab,)).astype(np.float32, copy=True)
                r.n = len(self.cache[r.seq])
                with self._cv:
                    self._finish(r)


class BatchSlot(torch.nn.Module):          # a Module so that the callers' switch to inference mode works; it holds no weights
    """One agent's sequence in the shared context; same call shape as sham_gguf.LlamaCppModel."""

    def __init__(self, engine: BatchEngine, seq: int):
        super().__init__()
        self.engine, self.seq = engine, seq
        self.n_ctx, self.n_vocab = engine.ctx_per_slot, engine.n_vocab
        self.cfg = type("Cfg", (), {"max_seq_len": engine.ctx_per_slot})()

    def parameters(self, recurse: bool = True):
        yield torch.empty(0)

    def busy(self, on: bool) -> None:
        """The pool marks the slot as working, so the scheduler waits a few ms for it and decodes it together with the others."""
        with self.engine._cv:
            (self.engine._leased.add if on else self.engine._leased.discard)(self.seq)
            self.engine._cv.notify_all()

    def forward(self, input_ids: torch.Tensor, past_key_values=None, use_cache: bool = True):
        req = _Request(self.seq, [int(t) for t in input_ids[0].tolist()], None if past_key_values is None else int(past_key_values))
        self.engine.submit(req)
        return torch.from_numpy(req.logits).view(1, 1, -1), None, req.n
