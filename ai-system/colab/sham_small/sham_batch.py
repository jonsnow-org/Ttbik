"""Several agents decode AT THE SAME TIME on one server: one llama.cpp context, one batch per step, one sequence per agent.

Owner's rule (2026-12-26): the models run a multi-agent system on one server, never a request queue. Before this file every agent step waited for the one before it.
Each BatchSlot is called exactly like sham_gguf.LlamaCppModel (model(ids, past_key_values=n_read) -> (logits, None, n_read)), so the sampling, stop, penalty and
tool-call code is unchanged: a slot's call hands its tokens to ONE scheduler thread, which decodes the tokens of every waiting slot in a single llama_decode.
Sequences that start with the same tokens (system message + tool list, the usual case for helper agents) copy that prefix from each other instead of reading it
again. Every llama.cpp call happens on the scheduler thread.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import pathlib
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
        self.total = self.reused = 0             # of a whole prompt: its length and how much was not read again
        self.t0 = time.time()
        self.error = ""
        self.done = threading.Event()


class BatchEngine:
    def __init__(self, model_path: str, slots: int = 3, ctx_per_slot: int = 4096, threads: int = 4, n_batch: int = 512, llm=None, cells: int = 0, park_mb: int = 512, park_dir: str = "", disk_mb: int = 2048):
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
        # Parked conversations: when a sequence is about to be given to another prompt, what it holds is kept in RAM (llama.cpp's own sequence state, exact) and comes
        # back when that conversation or a longer copy of its start returns, instead of being read again (reading 640 tokens takes ~50 s on the Studio's 4 cores).
        self.parked: list[tuple[list[int], object]] = []       # (tokens, ctypes buffer), oldest first
        self.park_bytes = int(park_mb) << 20
        self.stats = {"batches": 0, "tokens": 0, "max_together": 0, "shared_prefix": 0, "parked": 0, "resumed": 0}
        # ...and on disk, so that a long task resumes after the host restarts (the Studio is restarted by its provider every few hours) instead of reading it all again.
        # One file per parked conversation, named by the model file it belongs to; the newest are kept, at most disk_mb in all.
        self.disk = None
        self.disk_bytes = int(disk_mb) << 20
        if park_dir and self.park_bytes and self.disk_bytes:
            try:
                st = os.stat(model_path)
                tag = hashlib.sha256(f"{os.path.basename(str(model_path))}:{st.st_size}:{n_batch}".encode()).hexdigest()[:12]
                self.disk = pathlib.Path(park_dir) / tag
                self.disk.mkdir(parents=True, exist_ok=True)
                self._load_disk()
            except OSError as exc:
                print(f"sham_batch: conversations are not kept on disk ({exc})", flush=True)
                self.disk = None
        self._pending: list[_Request] = []
        self._leased: set[int] = set()
        self._quiet: set[int] = set()                    # slots that just finished an answer: their conversation is parked by the scheduler thread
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
        if getattr(self, "_writer", None) is not None:
            self._writer.join(timeout=60)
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

    PARK_MIN = 64          # shorter sequences are cheaper to read again than to keep
    DISK_MIN = 512

    def _park(self, seq: int) -> None:
        toks = self.cache[seq]
        if len(toks) < self.PARK_MIN or not self.park_bytes:
            return
        size = self.api.llama_state_seq_get_size(self.ctx, seq)
        if not size or size > self.park_bytes:
            return
        if any(t[: len(toks)] == toks for t, _ in self.parked):      # already kept (or a longer copy of it)
            return
        buf = (ctypes.c_uint8 * size)()
        if self.api.llama_state_seq_get_data(self.ctx, buf, size, seq) != size:
            return
        self.parked = [(t, b) for t, b in self.parked if toks[: len(t)] != t]
        self.parked.append((list(toks), buf))
        if len(toks) >= self.DISK_MIN:      # the long ones (tool list, files, a long task) are the costly ones to read again
            self._writer = threading.Thread(target=self._write_disk, args=(list(toks), buf), daemon=True, name="sham-park-write")
            self._writer.start()           # hundreds of MB: never on the thread that decodes
        while sum(len(b) for _, b in self.parked) > self.park_bytes:
            self.parked.pop(0)
        self.stats["parked"] += 1

    def _write_disk(self, toks: list[int], buf) -> None:
        if self.disk is None:
            return
        try:
            name = hashlib.sha256(np.asarray(toks, dtype=np.int32).tobytes()).hexdigest()[:24]
            tmp = self.disk / (name + ".tmp")
            with open(tmp, "wb") as f:
                f.write(len(toks).to_bytes(4, "little"))
                f.write(np.asarray(toks, dtype=np.int32).tobytes())
                f.write(bytes(buf))
            os.replace(tmp, self.disk / (name + ".park"))     # whole or absent: a restart in the middle of a write leaves no half file
            files = sorted(self.disk.glob("*.park"), key=lambda x: x.stat().st_mtime, reverse=True)
            total = 0
            for x in files:
                total += x.stat().st_size
                if total > self.disk_bytes:
                    x.unlink()
        except OSError as exc:
            print(f"sham_batch: a conversation was not written to disk ({exc})", flush=True)

    def _load_disk(self) -> None:
        total, found = 0, []
        for x in sorted(self.disk.glob("*.park"), key=lambda p: p.stat().st_mtime, reverse=True):
            raw = x.read_bytes()
            n = int.from_bytes(raw[:4], "little")
            state = raw[4 + 4 * n:]
            if not n or not state or total + len(state) > self.park_bytes:
                continue
            total += len(state)
            found.append((np.frombuffer(raw[4:4 + 4 * n], dtype=np.int32).tolist(), (ctypes.c_uint8 * len(state)).from_buffer_copy(state)))
        self.parked = found[::-1]               # oldest first, like the ones parked while running

    def _resume(self, seq: int, tokens: list[int], have: int, limit: int) -> int:
        """Puts the parked conversation that shares the longest start with `tokens` into `seq`, if it beats what is live by PARK_MIN; returns the tokens now held."""
        best, hit = have + self.PARK_MIN - 1, None
        for i, (toks, _) in enumerate(self.parked):
            k = self._common(toks, tokens, limit)
            if k > best:
                best, hit = k, i
        if hit is None:
            return 0
        toks, buf = self.parked[hit]
        self.api.llama_memory_seq_rm(self.mem, seq, -1, -1)
        if self.api.llama_state_seq_set_data(self.ctx, buf, len(buf), seq) != len(buf):      # no room in the shared pool: read it instead
            self.api.llama_memory_seq_rm(self.mem, seq, -1, -1)
            self.cache[seq] = []
            return 0
        self.parked.append(self.parked.pop(hit))
        self.api.llama_memory_seq_rm(self.mem, seq, best, -1)
        self.cache[seq] = toks[:best]
        self.stats["resumed"] += best
        return best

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
            if keep < len(self.cache[seq]):      # this sequence is about to forget part of what it holds: keep a copy
                self._park(seq)
            resumed = self._resume(seq, r.tokens, best, limit)
            if resumed:
                keep = resumed
            elif src != seq and best >= 16:
                self.api.llama_memory_seq_rm(self.mem, seq, -1, -1)
                self.api.llama_memory_seq_cp(self.mem, src, seq, 0, best)
                keep = best
                self.stats["shared_prefix"] += best
            else:
                self.api.llama_memory_seq_rm(self.mem, seq, keep, -1)
            self.cache[seq] = r.tokens[:keep]
            r.todo = r.tokens[keep:]
            r.total, r.reused = len(r.tokens), keep
        else:
            if r.past < len(self.cache[seq]):
                self.api.llama_memory_seq_rm(self.mem, seq, r.past, -1)
                del self.cache[seq][r.past:]
            r.todo = list(r.tokens)
        if len(self.cache[seq]) + len(r.todo) > self.ctx_per_slot:
            r.error = f"prompt longer than this agent's context ({self.ctx_per_slot} tokens)"

    def _note(self, r: _Request) -> None:
        log = _prefill_log()
        if log is not None:
            log.append({"tokens": r.total, "reused": r.reused, "read": r.total - r.reused, "s": round(time.time() - r.t0, 2), "slot": r.seq})
            del log[:-12]

    def _finish(self, r: _Request) -> None:
        r.done.set()
        self._pending.remove(r)

    def _run(self) -> None:
        while True:
            with self._cv:
                while not self._pending and not self._closed and not self._quiet:
                    self._cv.wait()
                quiet, self._quiet = self._quiet - self._leased, set()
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
            for seq in quiet:
                try:
                    self._park(seq)
                except Exception as exc:  # noqa: BLE001  (keeping a copy must never stop the answers)
                    print(f"sham_batch: not parked ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
            if not requests:
                continue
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
                    self._park(seq)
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
                if r.total:                      # what each new step really cost to read, in the host's status next to the primary's
                    self._note(r)
                with self._cv:
                    self._finish(r)


def _prefill_log():
    try:
        import sham_gguf
        return sham_gguf.PREFILL
    except Exception:  # noqa: BLE001  (a test or a tool without the model code)
        return None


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
        """The pool marks the slot as working, so the scheduler waits a few ms for it and decodes it together with the others. When it goes quiet its
        conversation is kept (on the scheduler thread), so a restart does not lose it."""
        with self.engine._cv:
            (self.engine._leased.add if on else self.engine._leased.discard)(self.seq)
            if not on:
                self.engine._quiet.add(self.seq)
            self.engine._cv.notify_all()

    def forward(self, input_ids: torch.Tensor, past_key_values=None, use_cache: bool = True):
        import sham_gguf
        sham_gguf.check_deadline()
        req = _Request(self.seq, [int(t) for t in input_ids[0].tolist()], None if past_key_values is None else int(past_key_values))
        self.engine.submit(req)
        return torch.from_numpy(req.logits).view(1, 1, -1), None, req.n
