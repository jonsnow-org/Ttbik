"""
Sham — GGUF export + llama.cpp decoding: the fast path for the CPU ("شام سريع").

Why: on a CPU, generating one token reads every weight once, so speed = memory bandwidth / bytes of weights. PyTorch eager reads fp32 (4 bytes per weight) with
generic kernels: about 7 tokens/s for the 515M model on this class of machine. llama.cpp reads the same weights as 8-bit or 4-bit blocks with hand-tuned CPU kernels
(AVX2 / AVX-512 / AMX), so the same machine does several times more tokens/s, and its prompt reading (prefill) is faster too.

Sham's blocks are exactly llama.cpp's "llama" architecture: pre-norm RMSNorm, grouped-query attention, SwiGLU, tied embeddings, and RoPE over INTERLEAVED pairs
(x[0::2], x[1::2]) which is llama.cpp's native pairing — so the weights map one to one, with no permutation. This file writes them as a GGUF file, can quantize it
(Q8_0 / Q4_0 ...), and gives `LlamaCppModel` — a drop-in for the model's forward used by sham_stream.iter_tokens (same tokens in, same logits out).

The tokenizer stays Sham's own (Python `tokenizers`); the GGUF only carries a placeholder vocabulary so llama.cpp accepts the file, token ids are fed directly.

    python sham_gguf.py            # self-test: parity with the PyTorch model on a small random model
    python sham_gguf.py --bench    # speed of the 515M-shaped model: PyTorch fp32 vs GGUF F16 / Q8_0 / Q4_0 (random weights; speed does not depend on the values)
"""
from __future__ import annotations

import threading
import contextlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import torch


def _eff(lin) -> torch.Tensor:
    """The weight a projection really applies: a plain Linear's weight, or an adapter projection's frozen weight plus its low-rank residual (merged, so llama.cpp needs no adapter support)."""
    if hasattr(lin, "adapter_down"):
        return lin.base.weight.detach().float() + lin.scale * (lin.adapter_up.detach().float() @ lin.adapter_down.detach().float())
    return lin.weight.detach().float()


def _unpermute(w: torch.Tensor, heads: int, hd: int) -> torch.Tensor:
    """Back from Sham's rotary layout (pairs 2i, 2i+1) to the donor's (pairs i, i + hd/2): the inverse of sham_transplant._permute_rows. Works for (heads*hd, in) weights and (hd,) per-head norm weights."""
    half = hd // 2
    perm = torch.tensor([(j // 2) if j % 2 == 0 else half + j // 2 for j in range(hd)])
    inv = torch.argsort(perm)
    if w.dim() == 1:                                   # a norm weight shared by every head: one permutation of its hd entries
        return w[inv].clone()
    return w.view(heads, hd, -1)[:, inv, :].reshape(heads * hd, -1).clone()


def _arch(cfg) -> str:
    """The llama.cpp architecture that computes exactly what this Sham computes. Plain Sham blocks = "llama" (rotates interleaved pairs, its native layout). A donor body with per-head q/k
    normalisation = "qwen3" (rotates i / i + hd/2, so q/k rows are un-permuted on export). A donor with NoPE layers and no q/k norm = "smollm3"."""
    if cfg.qkv_bias:
        raise ValueError("this exporter does not handle q/k/v biases (Qwen2-style donors)")
    if cfg.qk_norm:
        if tuple(cfg.nope_layers):
            raise ValueError("qk-norm together with NoPE layers has no llama.cpp architecture")
        return "qwen3"
    if tuple(cfg.nope_layers):
        step = 4
        if tuple(cfg.nope_layers) != tuple(i for i in range(cfg.n_layers) if (i + 1) % step == 0):
            raise ValueError("llama.cpp's smollm3 knows only 'every 4th layer has no rotary embedding'")
        return "smollm3"
    return "llama"


def write_gguf(model, path: str | Path, dtype: str = "f16") -> None:
    """ShamSmall -> GGUF. dtype: f32 | f16 | q8_0 (quantised while writing). Adapters are merged into the weights; the architecture follows _arch(cfg)."""
    import gguf
    cfg = model.cfg
    arch = _arch(cfg)
    unperm = arch == "qwen3"                           # llama.cpp's "llama" and "smollm3" rotate interleaved pairs like Sham; qwen3 rotates half-split pairs
    w = gguf.GGUFWriter(str(path), arch)
    w.add_name("sham")
    w.add_context_length(cfg.max_seq_len)
    w.add_embedding_length(cfg.d_model)
    w.add_block_count(cfg.n_layers)
    w.add_feed_forward_length(cfg.mlp_hidden)
    w.add_head_count(cfg.n_heads)
    w.add_head_count_kv(cfg.n_kv_heads)
    w.add_layer_norm_rms_eps(cfg.rms_norm_eps)
    w.add_rope_freq_base(cfg.rope_theta)
    w.add_rope_dimension_count(cfg.hd)
    w.add_key_length(cfg.hd)
    w.add_value_length(cfg.hd)
    w.add_vocab_size(cfg.vocab_size)
    w.add_file_type({"f16": gguf.LlamaFileType.MOSTLY_F16, "q8_0": gguf.LlamaFileType.MOSTLY_Q8_0}.get(dtype, gguf.LlamaFileType.ALL_F32))
    # placeholder vocabulary (ids are fed directly; Sham's own tokenizer does the text)
    w.add_tokenizer_model("llama")
    w.add_token_list([f"<t{i}>".encode() for i in range(cfg.vocab_size)])
    w.add_token_scores([0.0] * cfg.vocab_size)
    w.add_token_types([gguf.TokenType.NORMAL] * cfg.vocab_size)
    np_t = np.float16 if dtype == "f16" else np.float32

    def put(name: str, t: torch.Tensor, keep32: bool = False):
        arr = t.detach().float().cpu().numpy()
        if dtype == "q8_0" and not keep32 and arr.ndim == 2 and arr.shape[-1] % 32 == 0:
            # quantised while writing: a big model never needs the f16 file next to the quantised one (a free Studio has ~3 GB of disk)
            w.add_tensor(name, gguf.quants.quantize(arr, gguf.GGMLQuantizationType.Q8_0), raw_dtype=gguf.GGMLQuantizationType.Q8_0)
            return
        w.add_tensor(name, arr.astype(np.float32 if keep32 or arr.ndim == 1 else (np.float16 if dtype == "q8_0" else np_t)))

    put("token_embd.weight", model.token_embedding.weight)
    put("output_norm.weight", model.final_norm.weight, keep32=True)
    if not cfg.tie_embeddings:
        put("output.weight", model.lm_head.weight)
    for i, b in enumerate(model.layers):
        a = b.attention
        q, k = _eff(a.q_proj), _eff(a.k_proj)
        if unperm:
            q, k = _unpermute(q, cfg.n_heads, cfg.hd), _unpermute(k, cfg.n_kv_heads, cfg.hd)
        put(f"blk.{i}.attn_norm.weight", b.input_norm.weight, keep32=True)
        put(f"blk.{i}.attn_q.weight", q)
        put(f"blk.{i}.attn_k.weight", k)
        put(f"blk.{i}.attn_v.weight", _eff(a.v_proj))
        put(f"blk.{i}.attn_output.weight", _eff(a.o_proj))
        if cfg.qk_norm:
            put(f"blk.{i}.attn_q_norm.weight", _unpermute(a.q_norm.weight.detach().float(), 1, cfg.hd), keep32=True)
            put(f"blk.{i}.attn_k_norm.weight", _unpermute(a.k_norm.weight.detach().float(), 1, cfg.hd), keep32=True)
        put(f"blk.{i}.ffn_norm.weight", b.post_attention_norm.weight, keep32=True)
        put(f"blk.{i}.ffn_gate.weight", _eff(b.mlp.gate_proj))
        put(f"blk.{i}.ffn_up.weight", _eff(b.mlp.up_proj))
        put(f"blk.{i}.ffn_down.weight", _eff(b.mlp.down_proj))
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_tensors_to_file()
    w.close()


_FTYPE = {"q8_0": 7, "q4_0": 2, "iq4_nl": 25, "q4_1": 3, "q5_0": 8, "q5_1": 9, "q4_k_m": 15, "q5_k_m": 17, "q6_k": 18}


def quantize_gguf(src: str | Path, dst: str | Path, kind: str = "q8_0", requantize: bool = False) -> None:
    """llama.cpp's own quantiser. requantize=True lets it read an already-quantised (Q8_0) file: used when the disk cannot hold the f16 file next to the
    k-quant (Sham Pro's 2.09B body on a ~10 GB Studio: f16 4.2 GB + q4_k_m 1.3 GB did not fit, Q8_0 2.2 GB + q4_k_m 1.3 GB does). Q8_0 -> Q4_K_M adds ~0.1% loss."""
    import llama_cpp
    params = llama_cpp.llama_model_quantize_default_params()
    params.ftype = _FTYPE[kind]
    params.nthread = os.cpu_count() or 4
    if requantize:
        params.allow_requantize = True
    rc = llama_cpp.llama_model_quantize(str(src).encode(), str(dst).encode(), params)
    if rc != 0:
        raise RuntimeError(f"llama_model_quantize failed ({rc})")


# A time limit for the generation running on THIS thread (live 2026-12-30: the site stops waiting for an agent step after 180 s at most, but the step went on writing
# here and held its slot, so the retry and every later step waited «busy»). Checked once per decoded token by every model wrapper.
_LIMIT = threading.local()


@contextlib.contextmanager
def deadline(seconds: float):
    """Code under this block raises TimeoutError at the first token decoded after `seconds`; the block ending lifts it."""
    old, _LIMIT.at = getattr(_LIMIT, "at", None), time.monotonic() + seconds
    try:
        yield
    finally:
        _LIMIT.at = old


def check_deadline() -> None:
    at = getattr(_LIMIT, "at", None)
    if at is not None and time.monotonic() > at:
        raise TimeoutError("generation stopped: its caller no longer waits for it")


class LlamaCppModel:
    """Forward-compatible with ShamSmall for decoding: model(tokens, past_key_values=state, use_cache=True) -> (logits, None, state).
    The KV cache lives inside llama.cpp; `state` is just the number of tokens already read. A caller that restarts (rolling window) passes past_key_values=None."""

    def __init__(self, path: str | Path, n_ctx: int = 2048, threads: int | None = None, reuse_prefix: bool = False):
        from llama_cpp import Llama
        self.llm = Llama(model_path=str(path), n_ctx=n_ctx, n_threads=threads or os.cpu_count() or 4, n_batch=2048, n_ubatch=1024, flash_attn=True,
                         logits_all=False, verbose=False, use_mlock=os.environ.get("SHAM_GGUF_MLOCK", "0") == "1")   # mlock: the weights never page out under other containers' load
        self.n_ctx = n_ctx
        self.cfg = type("Cfg", (), {"max_seq_len": n_ctx})()
        # reuse_prefix (the prebuilt Sham Pro body, attach_prebuilt): a new turn that starts with the tokens already in llama.cpp's cache (system message + tool list + earlier
        # turns) reads only the new tail. Llama.eval drops every cached position from n_tokens on, so keeping the common prefix is exact (same logits as a full re-read).
        self.reuse_prefix = reuse_prefix
        self.reused = 0
        self.path = str(path)
        self._pin = None          # (token prefix every Sham Pro prompt starts with, llama.cpp state after reading it): see pin()
        # 2026-12-11 (bot, live): a probe, a picture or another chat between two turns of one conversation overwrote the cache, and the next turn re-read the whole history
        # (643 of 757 tokens, 51 s on the N1). The few latest conversations' states are kept in RAM (SHAM_GGUF_STATES, default 3, at most SHAM_GGUF_STATES_MB in all), and a
        # turn restores the one that shares the most tokens with it instead of reading them again. Exact: the same state llama.cpp had after reading those tokens.
        self._states: list[tuple[list[int], bytes]] = []
        self.states_max = int(os.environ.get("SHAM_GGUF_STATES", "3"))
        self.states_bytes = int(os.environ.get("SHAM_GGUF_STATES_MB", "600")) << 20

    def eval(self):
        return self

    def _state_bytes(self) -> bytes:
        import ctypes
        import llama_cpp
        ctx = self.llm._ctx.ctx
        size = llama_cpp.llama_state_get_size(ctx)
        buf = (ctypes.c_uint8 * int(size))()
        n = llama_cpp.llama_state_get_data(ctx, buf, size)
        return bytes(buf[:n])

    def _restore(self, prefix: list[int], data: bytes) -> None:
        import ctypes
        import llama_cpp
        buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        llama_cpp.llama_state_set_data(self.llm._ctx.ctx, buf, len(data))
        self.llm.input_ids[: len(prefix)] = prefix
        self.llm.n_tokens = len(prefix)
        self._pend = None

    def pin(self, prefix: list[int], cache_dir: str | Path | None = None) -> str:
        """Owner 2026-12-11: the identity prefix (system message up to the clock line) is read ONCE. Its llama.cpp state is kept in memory, so a turn that comes after a
        picture / a T-LDM head prompt (which overwrite the cache) restores it instead of reading ~120 tokens again (~5 s on the Oracle box), and on disk (cache_dir),
        so the first turn after a restart does not read it either. The file is keyed by the GGUF file and the exact tokens, so a changed identity or body never loads a stale one."""
        import hashlib
        prefix = [int(t) for t in prefix]
        if len(prefix) < 8:
            return "pin: prefix too short"
        key = hashlib.sha1((Path(self.path).name + ":" + str(Path(self.path).stat().st_size) + ":" + ",".join(map(str, prefix))).encode()).hexdigest()[:16]
        f = Path(cache_dir or os.environ.get("SHAM_GGUF_PIN_DIR", str(Path.home() / ".sham_pin"))) / f"pin_{key}.bin"
        how = "read"
        data = None
        if f.exists():
            try:
                data = f.read_bytes()
                self._restore(prefix, data)
                how = "loaded from disk"
            except Exception:  # noqa: BLE001
                data = None
        if data is None:
            self.llm.reset()
            self.llm.eval(prefix)
            data = self._state_bytes()
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                for old in f.parent.glob("pin_*.bin"):
                    old.unlink()
                f.write_bytes(data)
            except OSError:
                pass
        self._pin = (prefix, data)
        loaded = self._load_states(f.parent)
        return f"pin: {len(prefix)} tokens {how} ({len(data) >> 20} MiB)" + (f", {loaded} conversation(s) back from disk" if loaded else "")

    # ---- conversations kept on disk (owner 2026-12-11: the first message after a restart waited 49 s while the chat's history was read again) ----------------------------
    _MAGIC = b"SHST"

    def _states_dir(self, base: Path | None = None) -> Path:
        return Path(base or os.environ.get("SHAM_GGUF_PIN_DIR", str(Path.home() / ".sham_pin"))) / "states"

    def _body_tag(self) -> str:
        import hashlib
        return hashlib.sha1((Path(self.path).name + ":" + str(Path(self.path).stat().st_size)).encode()).hexdigest()[:12]

    def _save_state_file(self, toks: list[int], data: bytes) -> None:
        """Write one kept conversation (its tokens and llama.cpp state) beside the pin, in the background; only the newest states_max files of this body stay."""
        import hashlib
        import struct
        import threading

        d, tag = self._states_dir(getattr(self, "_states_base", None)), self._body_tag()

        def write():
            try:
                d.mkdir(parents=True, exist_ok=True)
                f = d / f"state_{tag}_{hashlib.sha1(struct.pack(f'<{len(toks)}i', *toks)).hexdigest()[:16]}.bin"
                tmp = f.with_suffix(".tmp")
                with open(tmp, "wb") as out:
                    out.write(self._MAGIC + struct.pack("<I", len(toks)) + struct.pack(f"<{len(toks)}i", *toks))
                    out.write(data)
                tmp.replace(f)
                files = sorted(d.glob("state_*.bin"), key=lambda q: q.stat().st_mtime, reverse=True)
                for i, q in enumerate(files):
                    if not q.name.startswith(f"state_{tag}_") or i >= max(1, self.states_max) + 1:
                        q.unlink(missing_ok=True)
            except Exception as exc:  # noqa: BLE001     a full disk only means the next restart reads the chat again
                print(f"sham_gguf: a conversation was not kept on disk ({type(exc).__name__})", flush=True)

        threading.Thread(target=write, daemon=True).start()

    def _load_states(self, base: Path | None = None) -> int:
        """At start (pin): the conversations kept on disk for THIS body come back into RAM, newest first."""
        import struct
        self._states_base = base
        if self.states_max <= 0:
            return 0
        d, tag = self._states_dir(base), self._body_tag()
        got = 0
        for f in sorted(d.glob(f"state_{tag}_*.bin"), key=lambda q: q.stat().st_mtime, reverse=True) if d.is_dir() else []:
            if got >= self.states_max:
                break
            try:
                raw = f.read_bytes()
                if raw[:4] != self._MAGIC:
                    continue
                n = struct.unpack("<I", raw[4:8])[0]
                toks = list(struct.unpack(f"<{n}i", raw[8:8 + 4 * n]))
                self._states.append((toks, raw[8 + 4 * n:]))
                got += 1
            except Exception:  # noqa: BLE001
                continue
        return got

    @staticmethod
    def _common(a: list[int], b: list[int]) -> int:
        n, lim = 0, min(len(a), len(b))
        while n < lim and a[n] == b[n]:
            n += 1
        return n

    def _from_states(self, toks: list[int], keep: int, pin_len: int) -> int:
        """Before a new prompt overwrites the cache: keep the conversation it holds when the new prompt drops most of it, then restore the kept conversation that shares the most
        tokens with the new prompt when that beats what the cache already shares. -> tokens now reusable from the cache."""
        have_n = int(self.llm.n_tokens or 0)
        if have_n > pin_len + 32 and keep < have_n - 64:
            have = [int(t) for t in self.llm.input_ids[:have_n].tolist()]
            self._states = [st for st in self._states if self._common(st[0], have) < len(st[0])]     # an older state this one extends is no longer needed
            try:
                self._states.insert(0, (have, self._state_bytes()))
                if os.environ.get("SHAM_GGUF_STATES_DISK", "1") != "0":
                    self._save_state_file(have, self._states[0][1])          # survives a restart
            except Exception:  # noqa: BLE001     no room: nothing is kept, the turn reads as before
                pass
            total = 0
            for i, st in enumerate(self._states):
                total += len(st[1])
                if i >= self.states_max or total > self.states_bytes:
                    del self._states[i:]
                    break
        lim = len(toks) - 1                              # at least one token is read, so llama.cpp computes the next-token logits
        best, best_n = None, keep
        for st in self._states:
            n = min(self._common(st[0], toks), lim)
            if n > best_n and n > pin_len:
                best, best_n = st, n
        if best is None:
            return keep
        self._restore(best[0], best[1])
        self._states.remove(best)
        self._states.insert(0, best)                     # most recently used first
        return best_n

    def set_threads(self, n: int) -> None:
        import llama_cpp
        # Speed round 2026-12-16: n is the best count for WRITING (one token at a time, memory-bound, measured by app.py _tune_fast). READING a prompt is compute-bound
        # and was held at the same 2 threads; it gets every CPU (bench: batch on 4 threads is the fastest prefill on the runner and on the Studio).
        nb = max(int(n), int(os.environ.get("SHAM_GGUF_BATCH_THREADS", "0") or 0) or (os.cpu_count() or int(n)))
        llama_cpp.llama_set_n_threads(self.llm._ctx.ctx, int(n), nb)
        self.threads = int(n)

    def forget(self) -> None:
        """Drop the cached tokens of the body and of its draft (the next call reads its whole prompt)."""
        self.llm.reset()
        self._pend = None
        if self.draft is not None:
            self.draft.llm.reset()

    def parameters(self):
        """generate.py moves the prompt to the model's device through its parameters: this copy lives on the CPU. (No token_embedding attribute on purpose: sham_stream
        reads a missing one as "no bank keys", which is what a caller that passes none expects.)"""
        yield torch.empty(0)

    # ---- speculative decoding (owner 2026-12-10: the 4B body as fast as the old 1.7B). A small draft of the SAME tokenizer guesses the next k tokens; the body reads
    # [token, guesses] in ONE pass and keeps the logits of every position. When the caller's next token is the guess, its logits are already here (no body pass);
    # otherwise the body's cache is cut back to the confirmed tokens. The caller samples from the body's own logits either way, so answers are exactly the body's.
    draft = None
    k = 4

    def attach_draft(self, path: str | Path, n_ctx: int = 4096, k: int = 4, threads: int | None = None) -> bool:
        try:
            self.draft = LlamaCppModel(path, n_ctx=n_ctx, threads=threads or self.llm.context_params.n_threads, reuse_prefix=True)
            self.draft_vocab = int(self.draft.llm.n_vocab())
            self.k, self._pend, self.spec = int(k), None, {"proposed": 0, "accepted": 0, "passes": 0}
            from llama_cpp import _internals
            self._vb = _internals.LlamaBatch(n_tokens=max(64, self.k + 1), embd=0, n_seq_max=1, verbose=False)
            print(f"sham_gguf: speculative decoding with the draft {Path(path).name} (k={self.k})", flush=True)
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"sham_gguf: no draft ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
            self.draft = None
            return False

    def _guesses(self, pos: int, t: int) -> list[int]:
        d = self.draft
        if d is None or t >= self.draft_vocab or pos + 1 + self.k >= d.n_ctx:
            return []
        ids = self.llm.input_ids[:pos].tolist() + [t]
        if max(ids) >= self.draft_vocab:
            return []
        out = []
        logits, _, n = d(torch.tensor([ids]))
        for _ in range(self.k):
            g = int(torch.argmax(logits[0, -1, : self.draft_vocab]))
            out.append(g)
            if len(out) == self.k:
                break
            logits, _, n = d(torch.tensor([[g]]), past_key_values=n)
        return out

    def _spec_step(self, t: int, pos: int):
        p = self._pend
        if p and p["pos"] == pos and p["i"] < len(p["toks"]) and p["toks"][p["i"]] == t:
            row = p["rows"][p["i"]]
            p["i"] += 1
            p["pos"] = pos + 1
            self.spec["accepted"] += 1
            return torch.from_numpy(row).view(1, 1, -1), None, pos + 1
        self._pend = None
        guesses = self._guesses(pos, t)
        batch = [t] + guesses
        ctx = self.llm._ctx
        ctx.kv_cache_seq_rm(-1, pos, -1)
        self._vb.set_batch(batch, n_past=pos, logits_all=True)
        ctx.decode(self._vb)
        nv = self.llm.n_vocab()
        rows = [np.ctypeslib.as_array(ctx.get_logits_ith(i), shape=(nv,)).astype(np.float32, copy=True) for i in range(len(batch))]
        self.llm.input_ids[pos:pos + len(batch)] = batch
        self.llm.n_tokens = pos + len(batch)
        self.spec["proposed"] += len(guesses)
        self.spec["passes"] += 1
        if guesses:
            self._pend = {"pos": pos + 1, "toks": guesses, "rows": rows[1:], "i": 0}
        if self.spec["proposed"] >= 400 and self.spec["accepted"] < 0.25 * self.spec["proposed"]:
            print(f"sham_gguf: the draft is accepted too rarely ({self.spec}): speculative decoding off", flush=True)
            self.draft = None
        return torch.from_numpy(rows[0]).view(1, 1, -1), None, pos + 1

    def __call__(self, input_ids: torch.Tensor, past_key_values=None, use_cache: bool = True):
        check_deadline()
        toks = input_ids[0].tolist()
        if self.draft is not None and past_key_values is not None and len(toks) == 1:
            pos = int(past_key_values)
            if pos <= self.llm.n_tokens and pos + 1 + self.k < self.n_ctx:
                return self._spec_step(toks[0], pos)
        if self.draft is not None:
            self._pend = None
            if past_key_values is not None and int(past_key_values) < self.llm.n_tokens:
                self.llm.n_tokens = int(past_key_values)          # unconfirmed guesses are dropped before a normal read
        if past_key_values is None:
            keep = 0
            if self.reuse_prefix and self.llm.n_tokens:
                have = self.llm.input_ids[: self.llm.n_tokens].tolist()
                lim = min(len(have), len(toks) - 1)          # at least one token is read, so llama.cpp computes the next-token logits
                while keep < lim and have[keep] == toks[keep]:
                    keep += 1
            pin = self._pin
            if self.reuse_prefix and self.states_max > 0:
                keep = self._from_states(toks, keep, len(pin[0]) if pin else 0)
            if pin and keep < len(pin[0]) < len(toks) and toks[: len(pin[0])] == pin[0]:
                self._restore(pin[0], pin[1])          # the cache holds another prompt (a picture, a head prompt): the identity prefix comes back without being read
                keep = len(pin[0])
            if keep:
                self.llm.n_tokens = keep
                toks = toks[keep:]
            else:
                self.llm.reset()
            self.reused = keep
            t0 = time.time()
        self.llm.eval(toks)
        n = self.llm.n_tokens
        if past_key_values is None:
            # what each new turn really cost to read: whole prompt, the part reused from the cache, seconds (status "prefill", owner 2026-12-11)
            PREFILL.append({"tokens": n, "reused": self.reused, "read": len(toks), "s": round(time.time() - t0, 2)})
            del PREFILL[:-12]
        # the last row of the context's output buffer (with logits_all=False this is the only row llama.cpp computes)
        row = np.ctypeslib.as_array(self.llm._ctx.get_logits(), shape=(self.llm.n_vocab(),))
        return torch.from_numpy(row.astype(np.float32, copy=True)).view(1, 1, -1), None, n

    def side(self, n_ctx: int = 2048):
        """A SECOND llama.cpp context over the SAME loaded weights (only its own KV cache, ~0.3 GB for a 4B body at 2048 positions): guided media spans need the conditional
        and the unconditional sequence at once, and one context holds only one. Built once, kept; None when this llama-cpp-python cannot build it (the caller stays on PyTorch)."""
        if getattr(self, "_side", None) is None:
            try:
                self._side = _SideContext(self, min(int(n_ctx), int(self.n_ctx)))
            except Exception as exc:  # noqa: BLE001
                print(f"sham_gguf: no second llama.cpp context ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
                self._side = False
        return self._side or None


class _SideContext:
    """Same call as LlamaCppModel (model(ids, past_key_values=n_read) -> (logits, None, n_read)) on a second context of the same llama.cpp model: no weight is loaded twice."""

    def __init__(self, fm: "LlamaCppModel", n_ctx: int):
        import ctypes

        import llama_cpp
        from llama_cpp import _internals
        src = fm.llm.context_params
        cp = llama_cpp.llama_context_params()
        ctypes.memmove(ctypes.addressof(cp), ctypes.addressof(src), ctypes.sizeof(cp))      # the same threads / attention settings as the main context
        cp.n_ctx, cp.n_batch, cp.n_ubatch = n_ctx, 512, 512
        self.n_ctx, self.n_vocab, self.cfg = n_ctx, fm.llm.n_vocab(), type("Cfg", (), {"max_seq_len": n_ctx})()
        self.ctx = _internals.LlamaContext(model=fm.llm._model, params=cp, verbose=False)
        self.batch = _internals.LlamaBatch(n_tokens=512, embd=0, n_seq_max=1, verbose=False)

    def parameters(self):
        yield torch.empty(0)

    def __call__(self, input_ids: torch.Tensor, past_key_values=None, use_cache: bool = True):
        check_deadline()
        toks = input_ids[0].tolist()
        n = int(past_key_values or 0)
        if not n:
            self.ctx.kv_cache_clear()
        for i in range(0, len(toks), 512):
            chunk = toks[i:i + 512]
            self.batch.set_batch(chunk, n_past=n, logits_all=False)
            self.ctx.decode(self.batch)
            n += len(chunk)
        row = np.ctypeslib.as_array(self.ctx.get_logits(), shape=(self.n_vocab,))
        return torch.from_numpy(row.astype(np.float32, copy=True)).view(1, 1, -1), None, n


def attach_prebuilt(model, path: str | Path, n_ctx: int | None = None, threads: int | None = None):
    """Sham Pro's body as a llama.cpp file built ONCE on a big runner (scripts/transplant/build_body.py --gguf: written from this same Sham-class body with write_gguf, quantised,
    and checked there against PyTorch with agreement_verdict). The host only maps it and registers it as the model's fast copy (cached_fast finds it), so the box never holds
    the fp32 body nor builds a copy. Refused (None) when it does not read as this model: other vocabulary width or non-finite logits. n_ctx: SHAM_GGUF_CTX, default 8192
    (the KV cache of a 4B body at 16384 positions alone is ~2.4 GB)."""
    path = Path(path)
    want = int(getattr(model.cfg, "vocab_size", 0) or 0)
    ctx = int(n_ctx or os.environ.get("SHAM_GGUF_CTX", "8192"))
    ctx = min(ctx, int(getattr(model.cfg, "max_seq_len", ctx) or ctx))
    fm = LlamaCppModel(path, n_ctx=ctx, threads=threads or int(os.environ.get("SHAM_GGUF_THREADS", "0") or 0) or os.cpu_count() or 4,
                       reuse_prefix=os.environ.get("SHAM_GGUF_PREFIX", "1") != "0")
    logits = fm(torch.tensor([[1, 2, 3, 4]]))[0][0, -1]
    if (want and logits.numel() != want) or not torch.isfinite(logits).all():
        print(f"sham_gguf: prebuilt {path.name} refused (vocabulary {logits.numel()} vs the model's {want}, finite {bool(torch.isfinite(logits).all())})", flush=True)
        fm.llm.close()
        return None
    kind = next((k for k in ("q4_k_m", "iq4_nl", "q4_0", "q5_k_m", "q6_k", "q8_0", "f16") if k in path.name.lower()), "gguf")
    _FAST[(id(model), "prebuilt")] = fm
    KIND[id(model)] = f"{kind}, prebuilt"
    print(f"sham_gguf: decoding with the prebuilt llama.cpp body {path.name} ({path.stat().st_size >> 20} MiB, context {ctx}, prefix reuse {fm.reuse_prefix})", flush=True)
    draft = draft_file()
    if draft is not None and fm.attach_draft(draft, n_ctx=int(os.environ.get("SHAM_GGUF_DRAFT_CTX", "4096")), k=int(os.environ.get("SHAM_GGUF_DRAFT_K", "4"))):
        KIND[id(model)] = f"{kind}, prebuilt, draft {draft.name} k={fm.k}"
    return fm


def draft_file() -> Path | None:
    """SHAM_GGUF_DRAFT: a local .gguf, or "<hf repo>:<file>" (fetched once into SHAM_GGUF_DRAFT_DIR). The draft must share the body's tokenizer (Qwen3 family);
    empty = no speculative decoding. Any failure leaves the body decoding alone."""
    spec = os.environ.get("SHAM_GGUF_DRAFT", "").strip()
    if not spec:
        return None
    try:
        if spec.endswith(".gguf") and Path(spec).exists():
            return Path(spec)
        repo, _, fname = spec.partition(":")
        from huggingface_hub import hf_hub_download
        return Path(hf_hub_download(repo, fname, local_dir=os.environ.get("SHAM_GGUF_DRAFT_DIR", str(Path.home() / ".sham_draft"))))
    except Exception as exc:  # noqa: BLE001
        print(f"sham_gguf: draft {spec} not available ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        return None


_FAST: dict = {}
PREFILL: list = []      # the last prompts read by a reuse_prefix copy (the served body), newest last
KIND: dict = {}           # id(model) -> the format the cached copy really uses (status shows it: "llama.cpp (q4_k_m)")
_TMP_PREFIX = "sham_gguf_"


def free_stale_exports(keep=()) -> int:
    """Delete earlier export folders (sham_gguf_*) in the temp dir that no live copy uses: a refused or crashed build used to leave a 2+ GB file behind
    on the Studio's small disk. Returns the bytes freed. Never touches a folder holding a file that a live llama.cpp copy has open."""
    live = {str(Path(p).resolve().parent) for p in keep}
    for fm in list(_FAST.values()):
        mp = getattr(getattr(fm, "llm", None), "model_path", None)
        if mp:
            live.add(str(Path(mp).resolve().parent))
    freed = 0
    root = Path(tempfile.gettempdir())
    for d in root.glob(_TMP_PREFIX + "*"):
        if not d.is_dir() or str(d.resolve()) in live:
            continue
        try:
            freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        except OSError:
            pass
        shutil.rmtree(d, ignore_errors=True)
    if freed:
        print(f"sham_gguf: freed {freed >> 20} MiB of stale export files", flush=True)
    return freed


def fast_kind(model) -> str:
    return KIND.get(id(model), "")


def _mem_available() -> int:
    """Bytes of memory the machine can still hand out (Linux /proc/meminfo); a huge number where it cannot be read, so the guard never blocks on other systems."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except Exception:
        pass
    return 1 << 62


def cached_fast(model):
    """The llama.cpp copy of `model` if one was ALREADY built (by the Studio's background thread), else None. Never builds anything: a reply must not wait for a 1-2 minute export."""
    for (mid, _kind), fm in list(_FAST.items()):
        if mid == id(model) and fm is not None:
            return fm
    return None


def plain_view(model):
    """A second module tree over the SAME tensors (no weight is copied): later module swaps on `model` (the Studio attaching its identity adapter for one turn) do not reach it,
    so a background export can read the plain projections for minutes while replies keep changing the live tree. Take it while `model` is in its plain state."""
    import copy
    memo = {}
    for m in model.modules():
        for v in list(m._parameters.values()) + list(m._buffers.values()) + [x for x in vars(m).values() if torch.is_tensor(x)]:
            if v is not None:
                memo[id(v)] = v
    view = copy.deepcopy(model, memo)
    for attr in ("_identity_gate", "_identity_active", "_identity_frozen"):
        view.__dict__.pop(attr, None)
    return view


def _build_copy(src, td: str, kind: str, n_params: int, free: int):
    """Write one llama.cpp copy of `src` in `kind` into `td`. -> (LlamaCppModel, path) or (None, None) when the disk cannot hold it.
    k-quants: f16 -> kind when the f16 file fits next to it (best), else Q8_0 written directly -> kind (requantised; peak = Q8_0 + kind, no f16 at all)."""
    f16_b, q8_b, k_b, slack = n_params * 2, int(n_params * 1.07), int(n_params * 0.7), 200 * 2**20
    if kind == "q8_0":
        if free < q8_b + slack:
            print(f"sham_gguf: q8_0 not built (only {free >> 20} MiB of disk free, {(q8_b + slack) >> 20} MiB needed)", flush=True)
            return None, None
        path = Path(td) / "sham-q8_0.gguf"
        write_gguf(src, path, "q8_0")
    elif kind == "f16":
        if free < f16_b + slack:
            print(f"sham_gguf: f16 not built (only {free >> 20} MiB of disk free)", flush=True)
            return None, None
        path = Path(td) / "sham-f16.gguf"
        write_gguf(src, path, "f16")
    else:
        path = Path(td) / f"sham-{kind}.gguf"
        if free >= f16_b + k_b + slack:
            first, first_kind, requant = Path(td) / "sham-f16.gguf", "f16", False
        elif free >= q8_b + k_b + slack:
            first, first_kind, requant = Path(td) / "sham-q8_0.gguf", "q8_0", True
            print(f"sham_gguf: disk too small for f16 + {kind} ({free >> 20} MiB free); writing Q8_0 first and requantising it to {kind}", flush=True)
        else:
            print(f"sham_gguf: {kind} not built (only {free >> 20} MiB of disk free, {(q8_b + k_b + slack) >> 20} MiB needed)", flush=True)
            return None, None
        try:
            write_gguf(src, first, first_kind)
            quantize_gguf(first, path, kind, requantize=requant)
        finally:
            first.unlink(missing_ok=True)
    return LlamaCppModel(path, n_ctx=int(src.cfg.max_seq_len), threads=os.cpu_count() or 4), path


WHEEL = "runtime_wheels/llama_cpp_python-0.3.38-py3-none-linux_x86_64.whl"     # built by sham-v2-runtime-wheels.yml (glibc; the GitHub CPU index cp311 wheels are musl-linked)


WHEEL_HOME = "novaai2026/sham-v2"      # sham-v2-runtime-wheels.yml uploads the wheel ONLY here; every Studio of the account may read it


def hub_wheel(repo: str | None = None, download=None) -> str | None:
    """The llama-cpp-python wheel from a ModelScope repo of the account (fast from the cn Studio), or None (other Python, no repo, not mirrored yet).
    With no repo given: the Studio's own model repo first, then WHEEL_HOME. Sham v1's repo (novaai2026/sham-merged) never held the wheel, so its Studio fell back to the GitHub
    index, which the cn network cuts («ReadTimeoutError … release-assets.githubusercontent.com», then a sha256 mismatch on the partial file; live Studio log 2026-11-29), and
    decoded in PyTorch for days: «llama.cpp copy refused or unavailable»."""
    name = os.environ.get("SHAM_GGUF_WHEEL", WHEEL)
    tag = "-cp%d%d-" % sys.version_info[:2]
    if repo is None:
        own = os.environ.get("SHAM_MS_MODEL", "")
        repos = [r for r in dict.fromkeys([own, WHEEL_HOME]) if r]
    else:
        repos = [repo] if repo else []
    if not repos or ("-cp" in name and tag not in name):       # a CPython-specific wheel for another Python is never offered (py3-none wheels are)
        return None
    if download is None:
        try:
            from modelscope.hub.file_download import model_file_download as download
        except Exception as exc:  # noqa: BLE001
            print(f"sham_gguf: modelscope download unavailable ({type(exc).__name__}); using the GitHub index", flush=True)
            return None
    for r in repos:
        try:
            path = str(download(r, name))
            if path.endswith(".whl") and os.path.isfile(path):
                return path
        except Exception as exc:  # noqa: BLE001 - not mirrored there / hub hiccup: the next repo, then the GitHub index
            print(f"sham_gguf: wheel not in {r} ({type(exc).__name__}); trying the next source", flush=True)
    return None


def agreement_verdict(kind: str, pairs) -> tuple[bool, int, str]:
    """Is a llama.cpp copy the same model as PyTorch? pairs = [(pytorch_logits, copy_logits)] for the 6 random test prompts. -> (use it, top-token agreement, detail).
    Top-token agreement alone refused Sham Pro's q4_k_m (live log 2026-11-25: 3/6, while its q8_0 got 5/6): on random tokens a fine-tuned body's next-token
    distribution is flat, so a ~2.7% quantisation shift flips near-ties without changing the model. The donor's own Q4_K_M (Qwen3-1.7B, measured on this
    box 2026-11-25) agrees 6/6. A k-quant is therefore also accepted when the copy keeps the same function: each side's top token is in the other's top 5 on
    at least 5/6 prompts AND the logits correlate (mean cosine >= 0.97, min >= 0.93). A broken export (wrong layout/merge) fails both (cosine ~0-0.5)."""
    agree, mutual, cos = 0, 0, []
    for ref, got in pairs:
        ref, got = ref.float().flatten(), got.float().flatten()
        f = torch.isfinite(ref) & torch.isfinite(got)
        r, c = ref[f], got[f]
        agree += int(int(r.argmax()) == int(c.argmax()))
        top_r, top_c = set(torch.topk(r, 5).indices.tolist()), set(torch.topk(c, 5).indices.tolist())
        mutual += int(int(r.argmax()) in top_c and int(c.argmax()) in top_r)
        rc, cc = r - r.mean(), c - c.mean()
        cos.append(float((rc @ cc) / (rc.norm() * cc.norm() + 1e-12)))
    n = max(1, len(pairs))
    need = 6 if kind == "f16" else 5 if kind in ("q8_0", "q6_k") else 4      # live log 2026-11-15: q8_0 agreed on 5/6 and was refused although the looser q6_k needs only 5
    cmean, cmin = sum(cos) / n, min(cos) if cos else 0.0
    why = f"top-5 mutual {mutual}/{len(pairs)}, logit cosine mean {cmean:.3f} min {cmin:.3f}"
    if agree >= need:
        return True, agree, why
    same_function = kind not in ("f16", "q8_0") and mutual >= 5 and cmean >= 0.97 and cmin >= 0.93
    return same_function, agree, why + (" -> same function, used" if same_function else "")


def fast_model(model, kind: str | None = None, source=None):
    """A llama.cpp copy of `model` for DECODING (several times more tokens/s on a CPU), or None when it cannot / should not be used: not a plain ShamSmall, llama-cpp-python
    missing (one background install attempt), no disk, or the copy does not agree with the PyTorch model. Built once per model and cached. SHAM_GGUF=0 turns it off;
    SHAM_GGUF=f16|q8_0|q6_k|q5_k_m|q4_k_m|q4_0 chooses the format. Default q4_k_m. Measured on a real model (SmolLM2-135M in Sham's own class, 2026-11-08, clean eval windows,
    loss change English / Arabic) and on the 515M shape (4 threads, writing tokens/s vs PyTorch fp32 14.2):
        q8_0   +0.24% / +0.29%   ~25-33 tok/s      q6_k   +1.05% / +1.49%   ~31 tok/s      q5_k_m +1.97% / +2.62%   ~31 tok/s
        q4_k_m +2.67% / +3.70%   ~45 tok/s (3.2x)  q4_0   +9.5%  / +12.1%   ~47 tok/s   <- the k-quant is 3x less lossy at the same size, so q4_0 is never chosen
    q4_k_m is the best speed/quality point: it makes a 4-bit-trained (QAT) model unnecessary, with no training at all.
    `source` (default `model`): the tree that is exported and checked (e.g. plain_view(model)); the copy is cached under `model`, so cached_fast(model) finds it."""
    src = model if source is None else source
    kind = (kind or os.environ.get("SHAM_GGUF", "q4_k_m")).strip().lower()
    if kind in ("0", "off", "false", "no", ""):
        return None
    key = (id(model), kind)
    if key in _FAST:
        return _FAST[key]
    _FAST[key] = None
    try:
        try:
            import gguf  # noqa: F401
            import llama_cpp  # noqa: F401
        except ImportError:
            if os.environ.get("SHAM_GGUF_INSTALL", "1") == "1":
                import subprocess
                # 2026-11-25 live log: "TimeoutExpired" after 600 s (the wheel index is slow from the cn Studio), so Sham Pro decoded in PyTorch after the deploy.
                # Only the prebuilt CPU wheel (never a 10+ minute source build on 2 vCPUs), a longer deadline, and one retry. This runs in the background thread.
                # 2026-11-25 live log, after the fix above: "ReadTimeoutError: HTTPSConnectionPool(host='release-assets.githubusercontent...')": the wheel
                # index points at GitHub release assets, which the cn Studio cannot read reliably. The same pinned wheel is mirrored into the model's OWN
                # repo (sham-v2-runtime-wheels.yml, sha256 checked); it is tried first, and the GitHub index stays as the fallback (longer socket timeout, retries).
                local = hub_wheel()
                for attempt in (1, 2):
                    pkgs = [local, "gguf"] if (local and attempt == 1) else ["--extra-index-url", "https://abetlen.github.io/llama-cpp-python/whl/cpu", "llama-cpp-python", "gguf"]
                    try:
                        pr = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--prefer-binary", "--only-binary=llama-cpp-python",
                                             "--timeout", "120", "--retries", "8", *pkgs], timeout=int(os.environ.get("SHAM_GGUF_PIP_TIMEOUT", "1800")), check=False,
                                            capture_output=True, text=True)
                    except subprocess.TimeoutExpired:
                        print(f"sham_gguf: pip install attempt {attempt} timed out", flush=True)
                        continue
                    if pr.returncode == 0:
                        break
                    # live log 2026-11-15 said only "No module named 'gguf'": the reason pip failed was swallowed
                    print("sham_gguf: pip install failed (exit %s): %s" % (pr.returncode, (pr.stderr or pr.stdout or "").strip()[-600:].replace("\n", " | ")), flush=True)
            import gguf  # noqa: F401,F811
            import llama_cpp  # noqa: F401,F811
        free_stale_exports()
        td = tempfile.mkdtemp(prefix=_TMP_PREFIX)
        n_params = sum(p.numel() for p in src.parameters())
        free = shutil.disk_usage(td).free
        if _mem_available() < int(n_params * 1.1) + 1500 * 2**20:
            shutil.rmtree(td, ignore_errors=True)
            print("sham_gguf: not used (not enough free memory for a second copy of the weights)", flush=True)
            return None
        tries = [kind] + (["q8_0"] if kind not in ("f16", "q8_0") else [])     # a k-quant that is refused (or does not fit) falls back to the 8-bit copy
        for k in tries:
            cand, path = _build_copy(src, td, k, n_params, shutil.disk_usage(td).free)
            if cand is None:
                continue
            # it must agree with the PyTorch model on what it would write next (agreement_verdict: same top token, or the same top-5 and the same logit shape)
            g = torch.Generator().manual_seed(0)
            pairs = []
            for _ in range(6):
                ids = torch.randint(4, max(5, min(int(src.cfg.vocab_size), 30000)), (1, 32), generator=g)
                with torch.no_grad():
                    ref = src(ids)[0][0, -1].float()
                pairs.append((ref, cand(ids)[0][0, -1].float()))
            ok, agree, why = agreement_verdict(k, pairs)
            if not ok:
                print(f"sham_gguf: the {k} copy agrees with PyTorch on {agree}/6 test prompts ({why}) — not used", flush=True)
                try:
                    cand.llm.close()
                except Exception:
                    pass
                del cand
                Path(path).unlink(missing_ok=True)
                continue
            _FAST[key] = cand
            KIND[id(model)] = k
            print(f"sham_gguf: decoding with llama.cpp ({k}, {Path(path).stat().st_size >> 20} MiB), agrees with PyTorch on {agree}/6 test prompts ({why}; disk free before: {free >> 20} MiB)", flush=True)
            return cand
        shutil.rmtree(td, ignore_errors=True)
        return None
    except Exception as exc:
        print(f"sham_gguf: not used ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        return None


def _randomise(model, seed: int) -> None:
    """Give every norm, q/k-norm and adapter residual a non-trivial value, so a layout or merge mistake cannot hide behind identity weights."""
    g = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, p in model.named_parameters():
            if name.endswith("adapter_up") or "norm" in name:
                p.copy_(torch.randn(p.shape, generator=g) * (0.2 if name.endswith("adapter_up") else 0.3) + (1.0 if "norm" in name else 0.0))


def _selftest_donor_bodies() -> None:
    """Sham v2's bodies: a Qwen3-style donor (q/k norm, head_dim wider than d_model / n_heads, rank-8 adapters, half-split rotary reached by permuted rows) and a SmolLM3-style
    donor (NoPE every 4th layer). llama.cpp must give the same logits as Sham's own PyTorch class, after the adapters are merged and the rows un-permuted."""
    from model import ShamSmall, ShamSmallConfig
    ids = torch.randint(5, 400, (1, 37))
    cases = {
        "qwen3 (qk-norm, head_dim 32 > 128/8, GQA, adapters)": dict(qk_norm=True, head_dim=32, adapter_rank=4),
        "qwen3 without adapters": dict(qk_norm=True, head_dim=32),
        "smollm3 (NoPE every 4th layer)": dict(nope_layers=(3,), adapter_rank=4),
    }
    for label, extra in cases.items():
        torch.manual_seed(1)
        cfg = ShamSmallConfig(vocab_size=500, d_model=128, n_layers=4, n_heads=8, n_kv_heads=4, mlp_hidden=256, max_seq_len=128, **extra)
        model = ShamSmall(cfg).eval()
        _randomise(model, 3)
        with torch.no_grad():
            ref = model(ids)[0][0, -1].float()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "v2.gguf"
            write_gguf(model, p, "f32")
            m = LlamaCppModel(p, n_ctx=128, threads=2)
            got = m(ids)[0][0, -1]
            diff = (got - ref).abs().max().item()
            assert torch.equal(got.argmax(), ref.argmax()) and diff < 1e-2, f"{label}: llama.cpp differs from PyTorch by {diff}"
            m2 = LlamaCppModel(p, n_ctx=128, threads=2)
            _, _, st = m2(ids[:, :30])
            got2 = m2(ids[:, 30:], past_key_values=st)[0][0, -1]
            assert (got2 - ref).abs().max().item() < 1e-2, f"{label}: cached decoding differs"
            q8 = Path(td) / "v2-q8.gguf"
            write_gguf(model, q8, "q8_0")
            mq = LlamaCppModel(q8, n_ctx=128, threads=2)
            gq = mq(ids)[0][0, -1]
            assert torch.equal(gq.argmax(), ref.argmax()), f"{label}: Q8_0 written directly changed the top token"
            assert q8.stat().st_size < p.stat().st_size / 2.5, "direct Q8_0 file should be far smaller than f32"
        print(f"  donor body OK: {label} (max logit diff {diff:.1e}; Q8_0 written directly agrees)")


def _selftest() -> None:
    from model import ShamSmall, ShamSmallConfig
    torch.manual_seed(0)
    cfg = ShamSmallConfig(vocab_size=500, d_model=128, n_layers=3, n_heads=8, n_kv_heads=4, mlp_hidden=256, max_seq_len=128)
    model = ShamSmall(cfg).eval()
    ids = torch.randint(5, 400, (1, 40))
    with torch.no_grad():
        ref = model(ids)[0][0, -1].float()
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "sham.gguf"
        write_gguf(model, p, "f32")
        m = LlamaCppModel(p, n_ctx=128, threads=2)
        got = m(ids)[0][0, -1]
        diff = (got - ref).abs().max().item()
        assert torch.equal(got.argmax(), ref.argmax()) and diff < 1e-2, f"logits differ from PyTorch by {diff}"
        # incremental decoding through the cache gives the same next-token logits as reading everything at once
        m2 = LlamaCppModel(p, n_ctx=128, threads=2)
        _, _, st = m2(ids[:, :30])
        got2 = m2(ids[:, 30:], past_key_values=st)[0][0, -1]
        assert (got2 - ref).abs().max().item() < 1e-2
        q = Path(td) / "sham-q8.gguf"
        quantize_gguf(p, q, "q8_0")
        mq = LlamaCppModel(q, n_ctx=128, threads=2)
        gq = mq(ids)[0][0, -1]
        assert torch.equal(gq.argmax(), ref.argmax()), "Q8_0 changed the top token on a random model"
    _selftest_donor_bodies()
    os.environ["SHAM_GGUF_INSTALL"] = "0"
    fm = fast_model(model, "q8_0")
    assert fm is not None and fast_model(model, "q8_0") is fm, "fast_model must build once and cache"
    assert fast_model(model, "0") is None
    print(f"sham_gguf self-test OK  (llama.cpp logits match PyTorch, max diff {diff:.1e}; cached decoding and Q8_0 agree; fast_model builds and caches)")


def _bench() -> None:
    from model import ShamSmall, ShamSmallConfig
    torch.set_num_threads(os.cpu_count() or 4)
    torch.manual_seed(0)
    cfg = ShamSmallConfig()                       # the real 515.5M shape
    model = ShamSmall(cfg).eval()
    prompt = torch.randint(5, 30000, (1, 256))
    print(f"515M-shaped Sham, {os.cpu_count()} threads | prompt 256 tokens, then 64 generated tokens (random weights: speed only)")
    print(f"{'engine':26s} {'read 256 tok':>13s} {'write tok/s':>12s}")
    with torch.no_grad():
        t0 = time.time()
        _, _, past = model(prompt, use_cache=True)
        read = time.time() - t0
        nxt = prompt[:, -1:]
        t0 = time.time()
        for _ in range(64):
            _, _, past = model(nxt, past_key_values=past, use_cache=True)
        wr = 64 / (time.time() - t0)
    print(f"{'PyTorch fp32 (today)':26s} {256 / read:10.0f}/s {wr:12.1f}", flush=True)
    del model
    model = ShamSmall(cfg).eval()
    with tempfile.TemporaryDirectory() as td:
        f16 = Path(td) / "sham-f16.gguf"
        write_gguf(model, f16, "f16")
        del model
        files = {"GGUF F16": f16}
        for kind in ("q8_0", "q4_0"):
            dst = Path(td) / f"sham-{kind}.gguf"
            quantize_gguf(f16, dst, kind)
            files[f"GGUF {kind.upper()} ({dst.stat().st_size / 1e6:.0f} MB)"] = dst
        for name, path in files.items():
            m = LlamaCppModel(path, n_ctx=1024)
            t0 = time.time()
            _, _, st = m(prompt[:, :256])
            read = time.time() - t0
            t0 = time.time()
            for _ in range(64):
                _, _, st = m(torch.tensor([[7]]), past_key_values=st)
            wr = 64 / (time.time() - t0)
            print(f"{name:26s} {256 / read:10.0f}/s {wr:12.1f}", flush=True)


if __name__ == "__main__":     # sham-ci: entrypoint (needs llama-cpp-python; the self-test runs where it is installed)
    if "--bench" in sys.argv:
        _bench()
    else:
        try:
            import llama_cpp  # noqa: F401
            import gguf  # noqa: F401
        except ImportError:
            print("sham_gguf: llama-cpp-python / gguf not installed — skipped")
            raise SystemExit(0)
        _selftest()
