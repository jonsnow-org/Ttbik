"""Sham Pro's self-evolution COORDINATOR and real weight host (owner t125u, 2026-12-02): Sham Pro's OWN code; imports only sham_pro_self_train (the decisions). Nothing of Sham 1, Nova or any other model.

What runs by itself, in this order of authority, one at a time:
  1. EXISTING methods of Sham Pro (head training, LoRA rounds, the T-LDM evolution engine ...) keep working untouched. They only ask this file for the SLOT (`slot("legacy:<name>")`): while one holds it,
     no weight-changing cycle starts, and while a cycle holds it they wait. Two methods can therefore never write the live weights at the same time.
  2. NEW "donor": the weights of an open-licence model of Sham Pro's family are taken apart layer by layer (safetensors, one tensor at a time) and each (layer, family) piece is blended into Sham Pro at a tiny alpha and
     MEASURED with Sham Pro's metrics (paired windows). 3. NEW "text": Sham Pro reads (its verified runs + fetched passages: surprising-but-learnable ones), a copy is trained on a part of them, and that copy is taken
     apart and measured exactly like a donor, on the part Sham Pro never trained on.
  The order, the thresholds and the "nothing without a number" gate are `sham_pro_self_train.choose_work` / `run_cycle` / `should_promote`; the automatic rollback is `rollback_needed`.
  Every weight state is a VERSION in an append-only registry (`versions.jsonl`: id, parent, method, metrics, status); the live pointer moves atomically; a rollback is the pointer going back to the parent.
Training happens only where `sham_pro_self_train.cycle_allowed` says (Kaggle / cn Studio); the international Studio never runs this.
CLI:  python sham_pro_evolve.py run --root DIR --model DIR --corpus DIR [--donor ID_OR_DIR ...] [--experience FILE]     |  status --root DIR
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import socket
import sys
import tempfile
import time
import uuid

import sham_pro_self_train as S

LOCK_TTL = 6 * 3600            # a holder that did not heartbeat for this long is dead: its slot is taken over
FAMILY_KEYS = {"attn": ("self_attn", "attention", "linear_attn"), "mlp": ("mlp", "feed_forward")}


# ------------------------------------------------------------------ the slot: ONE weight-changing method at a time
class SlotBusy(RuntimeError):
    pass


class Slot:
    def __init__(self, root: str, name: str, ttl: float = LOCK_TTL):
        self.path, self.name, self.ttl, self.token = os.path.join(root, "evolve.lock"), name, ttl, uuid.uuid4().hex
        os.makedirs(root, exist_ok=True)

    def _read(self) -> dict | None:
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def acquire(self) -> "Slot":
        for _ in range(3):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)       # atomic: exactly one creator wins
            except FileExistsError:
                cur = self._read()
                if cur and time.time() - cur.get("beat", 0) < self.ttl:
                    raise SlotBusy(f"{cur.get('name')} holds the evolution slot (pid {cur.get('pid')} on {cur.get('host')})")
                with contextlib.suppress(OSError):
                    os.remove(self.path)                                            # a dead holder: take over
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"name": self.name, "token": self.token, "pid": os.getpid(), "host": socket.gethostname(), "beat": time.time()}, f)
            return self
        raise SlotBusy("could not take the evolution slot")

    def heartbeat(self) -> None:
        cur = self._read()
        if cur and cur.get("token") == self.token:
            cur["beat"] = time.time()
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(cur, f)

    def release(self) -> None:
        cur = self._read()
        if cur and cur.get("token") == self.token:
            with contextlib.suppress(OSError):
                os.remove(self.path)

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *a):
        self.release()


def slot(root: str, name: str) -> Slot:
    """For Sham Pro's existing methods: `with slot(root, "legacy:head-train"): ...train and write weights...`"""
    return Slot(root, name)


# ------------------------------------------------------------------ the version registry
class Registry:
    def __init__(self, root: str):
        self.root, self.log, self.ptr = root, os.path.join(root, "versions.jsonl"), os.path.join(root, "live.json")
        os.makedirs(os.path.join(root, "versions"), exist_ok=True)

    def entries(self) -> list:
        out = []
        try:
            with open(self.log, encoding="utf-8") as f:
                out = [json.loads(x) for x in f if x.strip()]
        except OSError:
            pass
        return out

    def _append(self, e: dict) -> None:
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _point(self, vid: str, path: str) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.root)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"id": vid, "path": path, "at": time.time()}, f)
        os.replace(tmp, self.ptr)

    def live(self) -> dict | None:
        try:
            with open(self.ptr, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def seed(self, model_dir: str) -> dict:
        cur = self.live()
        if cur:
            return cur
        self._append({"id": "v0", "parent": None, "method": "initial", "at": time.time(), "path": model_dir, "status": "live", "metrics": {}})
        self._point("v0", model_dir)
        return self.live()

    def promote(self, vid: str, parent: str, method: str, path: str, metrics: dict) -> None:
        self._append({"id": vid, "parent": parent, "method": method, "at": time.time(), "path": path, "status": "live", "metrics": metrics})
        self._point(vid, path)

    def rollback(self, to_id: str, bad_id: str, why: str = "") -> None:
        target = next(e for e in self.entries() if e["id"] == to_id)
        self._append({"id": bad_id, "status": "rolled_back", "at": time.time(), "why": why})
        self._point(to_id, target["path"])

    def live_step(self) -> int:
        return sum(1 for e in self.entries() if e.get("status") == "live" and e.get("parent"))

    def next_id(self) -> str:
        return f"v{1 + max([int(e['id'][1:]) for e in self.entries() if e.get('id', '').startswith('v')] or [0])}"


# ------------------------------------------------------------------ real weights (torch + transformers + safetensors, imported only here)
def _components(names, family: str) -> dict:
    out: dict = {}
    for n in names:
        if ".layers." not in n and ".h." not in n:
            continue
        seg = n.split(".layers.")[-1] if ".layers." in n else n.split(".h.")[-1]
        try:
            layer = int(seg.split(".")[0])
        except ValueError:
            continue
        if any(f".{k}." in n for k in FAMILY_KEYS[family]) and n.endswith("weight"):
            out.setdefault(layer, []).append(n)
    return out


class SafeDir:
    """Lazy tensor reader over a directory of .safetensors: one tensor at a time, so a 9B donor never has to fit in memory."""
    def __init__(self, path: str):
        from safetensors import safe_open
        self.idx: dict = {}
        self.h: dict = {}
        for fn in sorted(os.listdir(path)):
            if fn.endswith(".safetensors"):
                f = safe_open(os.path.join(path, fn), "pt")
                self.h[fn] = f
                for k in f.keys():
                    self.idx[k] = fn

    ALT = (("model.layers.", "model.language_model.layers."), ("model.language_model.layers.", "model.layers."))

    def resolve(self, name: str):
        """The donor's own name for a tensor of ours (checkpoints of the same family differ in the prefix: model.layers.N vs model.language_model.layers.N)."""
        if name in self.idx:
            return name
        for a, b in self.ALT:
            if name.startswith(a) and b + name[len(a):] in self.idx:
                return b + name[len(a):]
        return None

    def get(self, name: str):
        key = self.resolve(name)
        return self.h[self.idx[key]].get_tensor(key) if key else None


# ------------------------------------------------------------------ the REAL serving copy: convert -> quantise -> measure paired against the full weights -> start it and ask it -> publish
class GgufServing:
    """Hooks for `TorchHost(serving=...)`. The compressed copy is a serving export of a FULL version: f16 GGUF (the reference) + `quant` GGUF made from the same files. `measure` compares them PAIRED per chunk on a frozen
    text with llama-perplexity (cumulative perplexities -> per-chunk NLL); `works` starts llama-server on the compressed file, asks it, and checks that it answers; `publish` writes a manifest (version, sha256, size,
    smoke result) and, only if an uploader is configured, hands the file to it. Without an uploader publish says so (False, why): nothing is claimed that did not happen."""

    def __init__(self, root: str, llama_dir: str, convert_script: str, ppl_text: str, quant: str = "Q4_K_M", ctx: int = 256, chunks: int = 32, python: str | None = None,
                 upload=None, port: int = 8391, threads: int = 0, log=print):
        self.root, self.llama, self.convert, self.ppl_text, self.quant, self.ctx, self.chunks = root, llama_dir, convert_script, ppl_text, quant, ctx, chunks
        self.python, self.upload, self.port, self.threads, self.log = python or sys.executable, upload, port, threads, log
        self.cur: dict | None = None

    def _run(self, cmd: list, timeout: int = 6 * 3600) -> str:
        import subprocess
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"{os.path.basename(cmd[0])} failed: {(r.stderr or r.stdout)[-400:]}")
        return (r.stdout or "") + (r.stderr or "")

    def regenerate(self, live: dict) -> None:
        d = os.path.join(self.root, "serving", live["id"])
        os.makedirs(d, exist_ok=True)
        full, comp = os.path.join(d, "model-f16.gguf"), os.path.join(d, f"model-{self.quant}.gguf")
        self._run([self.python, self.convert, live["path"], "--outfile", full, "--outtype", "f16"])
        self._run([os.path.join(self.llama, "llama-quantize"), full, comp, self.quant])
        self.cur = {"id": live["id"], "dir": d, "full": full, "comp": comp}

    def _chunk_nll(self, gguf: str) -> list:
        import re
        cmd = [os.path.join(self.llama, "llama-perplexity"), "-m", gguf, "-f", self.ppl_text, "-c", str(self.ctx), "--chunks", str(self.chunks), "-b", str(self.ctx)]
        if self.threads:
            cmd += ["-t", str(self.threads)]
        out = self._run(cmd)
        cum = [(int(n), float(v)) for n, v in re.findall(r"\[(\d+)\]\s*([0-9]+\.[0-9]+)", out)]
        nll, prev = [], 0.0
        for n, ppl in sorted(cum):
            tot = n * math.log(ppl)
            nll.append(tot - prev)
            prev = tot
        if not nll:
            raise RuntimeError("llama-perplexity printed no chunk perplexities")
        return nll

    def measure(self) -> dict:
        a, b = self._chunk_nll(self.cur["full"]), self._chunk_nll(self.cur["comp"])
        n = min(len(a), len(b))
        d = [b[i] - a[i] for i in range(n)]
        m = sum(d) / n
        var = sum((x - m) ** 2 for x in d) / max(1, n - 1)
        return {"mean_diff": m, "se": math.sqrt(var / n) or 1e-9, "windows": n}

    def works(self) -> tuple:
        import subprocess
        import urllib.request
        cmd = [os.path.join(self.llama, "llama-server"), "-m", self.cur["comp"], "-c", "512", "--host", "127.0.0.1", "--port", str(self.port), "--no-webui", "-np", "1"]
        if self.threads:
            cmd += ["-t", str(self.threads)]
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(180):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2)
                    break
                except Exception:
                    if p.poll() is not None:
                        return False, "the compressed copy did not start"
                    time.sleep(2)
            else:
                return False, "the compressed copy did not become healthy"
            body = {"prompt": "The capital of France is", "n_predict": 16, "temperature": 0, "top_k": 1, "cache_prompt": False}
            r = json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.port}/completion", json.dumps(body).encode(), {"content-type": "application/json"}), timeout=300))
            txt, tps = (r.get("content") or "").strip(), (r.get("timings") or {}).get("predicted_per_second", 0)
            if len(txt) < 3 or not any(c.isalpha() for c in txt):
                return False, f"the compressed copy answered nothing usable ({txt[:40]!r})"
            self.cur["smoke"] = {"answer": txt[:80], "tok_s": round(tps, 2)}
            return True, f"started, answered ({txt[:40]!r}, {tps:.1f} tok/s)"
        finally:
            p.terminate()
            try:
                p.wait(20)
            except Exception:
                p.kill()

    def publish(self, live: dict) -> tuple:
        import hashlib
        h = hashlib.sha256()
        with open(self.cur["comp"], "rb") as f:
            for blk in iter(lambda: f.read(1 << 22), b""):
                h.update(blk)
        man = {"version": live["id"], "file": self.cur["comp"], "sha256": h.hexdigest(), "bytes": os.path.getsize(self.cur["comp"]), "quant": self.quant, "smoke": self.cur.get("smoke"), "at": time.time()}
        with open(os.path.join(self.cur["dir"], "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(man, f)
        if not self.upload:
            return False, "measured, started and answered, but no upload target is configured: kept locally only (manifest written)"
        ok, why = self.upload(self.cur["comp"], man)
        return bool(ok), why

    def hooks(self) -> dict:
        return {"regenerate": self.regenerate, "measure": self.measure, "works": self.works, "publish": self.publish}


class HeadGate:
    """REAL measurement of Sham Pro's T-LDM head on a body VERSION (the gate of tldm/gate/thresholds.json: heldout and heldout2 same-effect >= 0.6). The version's weights are loaded, the final-norm hidden states feed the
    head exactly as training's BodyReader reads them, the head writes the gate tasks, `train_sham2.eval_head` judges them in the sandbox (same_effect). tldm_dir = the folder that holds scripts/ and training/ (ai-system/tldm)."""

    def __init__(self, tldm_dir: str, head_payload: str):
        self.dir, self.payload = tldm_dir, head_payload
        self.cache: dict = {}

    def _t2(self):
        import importlib.util
        if "train_sham2" in sys.modules:
            return sys.modules["train_sham2"]
        sys.path.insert(0, os.path.join(self.dir, "scripts"))
        sys.path.insert(0, self.dir)
        spec = importlib.util.spec_from_file_location("train_sham2", os.path.join(self.dir, "training", "train_sham2.py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules["train_sham2"] = m
        spec.loader.exec_module(m)
        return m

    def measure(self, live: dict) -> dict:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        t2 = self._t2()
        pay = torch.load(self.payload, map_location="cpu", weights_only=False)
        cfg = pay["cfg"]
        tok = AutoTokenizer.from_pretrained(live["path"])
        body = AutoModelForCausalLM.from_pretrained(live["path"], dtype=torch.float32).eval()
        reader = HFReader(body)
        head = t2.FeatureTLDM(**t2.head_args(cfg, reader.d, int(cfg["block"])))
        head.load_state_dict(pay["heads"]["writer"])
        head.eval()
        encode = lambda t, n: tok(t, add_special_tokens=False)["input_ids"][:n]
        out = {}
        for k, rows in (("heldout", t2.T.HELDOUT), ("heldout2", t2.RW.HELDOUT2)):
            out[k] = (float(t2.eval_head(head, reader, encode, rows, cfg)["same_effect"]), len(rows))
        del body
        return out


class HFReader:
    """What train_sham2.BodyReader does for the sham_small body, for a Hugging Face causal LM: final-norm hidden states per input at its OWN length (no padding through the body), cached."""

    def __init__(self, model):
        import torch
        self.torch, self.m, self.hs, self.cache = torch, model.eval(), [], {}
        dec = model.get_decoder() if hasattr(model, "get_decoder") else model.model
        dec.norm.register_forward_hook(lambda mod, inp, out: self.hs.append(out))
        self.d = model.config.hidden_size

    def feats(self, id_lists, n):
        torch = self.torch
        out, pad = torch.zeros(len(id_lists), n, self.d), torch.ones(len(id_lists), n, dtype=torch.bool)
        with torch.no_grad():
            for i, ids in enumerate(id_lists):
                key = tuple(ids[:n])
                if key not in self.cache:
                    self.hs.clear()
                    self.m(torch.tensor([list(key) or [0]]))
                    self.cache[key] = self.hs[-1][0].float()
                h = self.cache[key]
                out[i, :len(h)] = h
                pad[i, :len(h)] = False
        return out, pad


def load_donor(donor_dir: str, dtype):
    """A donor for MEASURING on text. A vision / speech model of the body's family has no AutoModelForCausalLM mapping (2026-12-27: the only new donor, Qwen3-VL-4B, was set
    aside and the round had nothing to measure); its text side is read through the image-text class instead."""
    import transformers
    try:
        return transformers.AutoModelForCausalLM.from_pretrained(donor_dir, dtype=dtype).eval()
    except ValueError as exc:
        if "Unrecognized configuration class" not in str(exc):
            raise
        return transformers.AutoModelForImageTextToText.from_pretrained(donor_dir, dtype=dtype).eval()


def donor_bpb(donor_dir: str, texts: list, max_len: int, dtype, cache_dir: str | None = None) -> list:
    """Bits per byte of a donor on `texts` with ITS OWN tokenizer (comparable across tokenizers). Cached on disk by donor and texts, so a memory-limited host can compute it once BEFORE the live body is loaded
    (the donor is dropped right after) and the cycle never holds two full models at once."""
    import hashlib
    import torch
    from transformers import AutoTokenizer
    key = hashlib.sha256((os.path.abspath(donor_dir) + str(max_len) + "".join(texts)).encode()).hexdigest()[:16]
    cp = os.path.join(cache_dir, f"donor_bpb_{key}.json") if cache_dir else None
    if cp and os.path.exists(cp):
        with open(cp, encoding="utf-8") as f:
            return json.load(f)
    tok = AutoTokenizer.from_pretrained(donor_dir)
    m = load_donor(donor_dir, dtype)
    out = []
    with torch.no_grad():
        for t in texts:
            ids = tok(t, return_tensors="pt", truncation=True, max_length=max_len)["input_ids"].to(m.device)
            n = max(1, ids.shape[1] - 1)
            loss = float(m(ids, labels=ids).loss) if ids.shape[1] > 1 else 0.0
            cut = tok.decode(ids[0], skip_special_tokens=True)
            out.append(loss * n / (max(1, len(cut.encode())) * math.log(2)))
    del m
    if cp:
        os.makedirs(cache_dir, exist_ok=True)
        with open(cp, "w", encoding="utf-8") as f:
            json.dump(out, f)
    return out


class FileCorpus:
    """<dir>/<slice>.jsonl, each line {"text": ...}. Slices: scan confirm final audit gap_pool + guards: guard_<name>.jsonl. Disjoint by construction (the owner of the files keeps them so)."""
    def __init__(self, path: str):
        self.path = path

    def texts(self, name: str) -> list:
        try:
            with open(os.path.join(self.path, name + ".jsonl"), encoding="utf-8") as f:
                return [json.loads(x)["text"] for x in f if x.strip()]
        except OSError:
            return []

    def guards(self) -> list:
        return sorted(f[:-6] for f in os.listdir(self.path) if f.startswith("guard_") and f.endswith(".jsonl"))


class TorchHost:
    def __init__(self, root: str, corpus: FileCorpus, donors: list, experience_file: str | None = None, max_len: int = 192, train_steps: int = 30, lr: float = 2e-5,
                 serving: dict | None = None, heads: dict | None = None, layer_stride: int = 1, dtype: str = "float32", device_map: str | None = None, donor_on_cpu: bool = True, gap_margin: float = 0.05, log=print):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch, self.AM, self.root, self.corpus, self.max_len, self.train_steps, self.lr, self.serving, self.heads, self.log = torch, AutoModelForCausalLM, root, corpus, max_len, train_steps, lr, serving or {}, heads or {}, log
        self.reg = Registry(root)
        self.live_ptr = self.reg.live()
        self.tok = AutoTokenizer.from_pretrained(self.live_ptr["path"])
        self.dtype, self.device_map, self.donor_on_cpu, self.gap_margin = getattr(torch, dtype), device_map, donor_on_cpu, gap_margin
        kw = {"device_map": device_map} if device_map else {}
        self.model = AutoModelForCausalLM.from_pretrained(self.live_ptr["path"], dtype=self.dtype, **kw).eval()
        self.donors, self.experience, self.layer_stride = donors, experience_file, layer_stride
        self.src: SafeDir | None = None
        self.base_loss: dict = {}
        self.saved: dict = {}
        self.pending_vid: str | None = None
        self._gap: list = []

    # -- measuring
    def _losses(self, model, texts: list) -> list:
        torch, out = self.torch, []
        with torch.no_grad():
            for t in texts:
                ids = self.tok(t, return_tensors="pt", truncation=True, max_length=self.max_len)["input_ids"].to(model.device)
                if ids.shape[1] < 2:
                    out.append(0.0)
                    continue
                out.append(float(model(ids, labels=ids).loss))
        return out

    def _slice(self, name: str) -> list:
        return self._gap if name == "gap" else self.corpus.texts(name)

    def _base(self, name: str) -> list:
        if name not in self.base_loss:
            self.base_loss[name] = self._losses(self.model, self._slice(name))
        return self.base_loss[name]

    @staticmethod
    def _paired(cand: list, base: list) -> dict:
        d = [c - b for c, b in zip(cand, base)]
        n = len(d)
        if n < 2:
            return {"mean_diff": 0.0, "se": 1.0, "windows": n}
        m = sum(d) / n
        var = sum((x - m) ** 2 for x in d) / (n - 1)
        return {"mean_diff": m, "se": math.sqrt(var / n) or 1e-9, "windows": n}

    # -- taking apart and blending (in place, then restored)
    def _blend(self, spec: dict) -> None:
        if self.src is None:
            return
        sd = dict(self.model.named_parameters())
        for layer, fams in spec.items():
            for fam, alpha in fams.items():
                for n in _components(sd, fam).get(int(layer), []):
                    src = self.src.get(n)
                    if src is None or tuple(src.shape) != tuple(sd[n].shape):
                        continue
                    self.saved.setdefault(n, sd[n].data.clone())
                    sd[n].data.add_(alpha * (src.to(device=sd[n].device, dtype=sd[n].dtype) - sd[n].data))

    def _restore(self) -> None:
        sd = dict(self.model.named_parameters())
        for n, v in self.saved.items():
            sd[n].data.copy_(v)
        self.saved = {}

    def evaluate_for(self, work: dict):
        self._prepare(work)

        def ev(spec: dict, slice_name: str) -> dict:
            texts = self._slice(slice_name)
            base = self._base(slice_name)
            self._blend(spec)
            try:
                return self._paired(self._losses(self.model, texts), base)
            finally:
                self._restore()
        return ev

    def cache_id(self, work: dict) -> str:
        import hashlib
        self._prepare(work)
        what = [work, self.live_step(), self.max_len, self.corpus.texts("scan")]
        return hashlib.sha256(json.dumps(what, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]

    def layers_for(self, work: dict) -> list:
        return sorted(_components(dict(self.model.named_parameters()), "mlp"))[:: self.layer_stride]

    def guard_sets(self) -> list:
        return self.corpus.guards()

    def gap_set_for(self, work: dict):
        return "gap" if work["kind"] == "donor" and self.corpus.texts("gap_pool") else None          # a donor must win where the model is weak; NO gap windows = the donor is nowhere clearly better = no change

    # -- the two sources
    def _prepare(self, work: dict) -> None:
        if getattr(self, "_prepared", None) == work:
            return
        if work["kind"] == "donor":
            self._prepared_donor = work["donor"]
            self.src = SafeDir(self._donor_dir(work["donor"]))
            names = [n for fam in FAMILY_KEYS for ls in _components(dict(self.model.named_parameters()), fam).values() for n in ls]
            hit = sum(1 for n in names if self.src.resolve(n))
            self.log(f"donor tensors matching this model: {hit} of {len(names)}")
            if not hit:
                raise RuntimeError("no tensor of the donor matches this model's names: the donor is not of this model's family")
            self._gap = self._find_gap()
        else:
            src_path = self._read_and_train()
            self.src = SafeDir(src_path) if src_path else None
            self._gap = []
        self._prepared = dict(work)

    def _donor_dir(self, d: str) -> str:
        if os.path.isdir(d):
            return d
        from huggingface_hub import snapshot_download
        return snapshot_download(d, allow_patterns=["*.safetensors", "*.json"])

    def _find_gap(self) -> list:
        """Texts where the donor predicts clearly better than Sham Pro (bits per byte): what Sham Pro lacks. Loaded donor object is dropped right after."""
        pool = self.corpus.texts("gap_pool")
        if not pool:
            return []
        oth = donor_bpb(self._donor_dir(self._prepared_donor), pool, self.max_len, self.torch.bfloat16 if self.device_map or self.dtype == self.torch.bfloat16 else self.dtype, os.path.join(self.root, "cache"))
        own = self._losses(self.model, pool)
        bpb = lambda loss, t: loss * max(1, min(self.max_len, len(self.tok(t)["input_ids"])) - 1) / (max(1, len(self.tok.decode(self.tok(t, truncation=True, max_length=self.max_len)["input_ids"], skip_special_tokens=True).encode())) * math.log(2))
        idx = S.gap_windows([bpb(a, t) for a, t in zip(own, pool)], oth, self.gap_margin)
        self.log(f"gap windows: {len(idx)} of {len(pool)}")
        return [pool[i] for i in idx]

    def _read_and_train(self) -> str | None:
        """Sham Pro reads: verified rows + fetched passages -> only the surprising-but-learnable ones -> a copy trained on a part, the rest stays unseen for the confirm/final slices of the cycle."""
        passages = []
        if self.experience and os.path.exists(self.experience):
            with open(self.experience, encoding="utf-8") as f:
                for line in f:
                    if '"verified": true' in line:
                        r = json.loads(line)
                        passages.append((r.get("task", "") + "\n" + r.get("ref_reply", "")).strip())
        passages += self.corpus.texts("reading")
        losses = self._losses(self.model, passages)
        keep = [passages[i] for i in S.surprising(losses)]
        self.log(f"reading: {len(passages)} passages, {len(keep)} worth learning")
        if not keep:
            self.log("reading: nothing worth learning, skipping full 4B load")
            return None
        torch = self.torch
        copy = self.AM.from_pretrained(self.live_ptr["path"], dtype=torch.float32)
        copy.train()
        opt = torch.optim.AdamW(copy.parameters(), lr=self.lr)
        for step in range(self.train_steps):
            t = keep[step % max(1, len(keep))] if keep else ""
            ids = self.tok(t, return_tensors="pt", truncation=True, max_length=self.max_len)["input_ids"]
            if ids.shape[1] < 2:
                continue
            copy(ids, labels=ids).loss.backward()
            opt.step()
            opt.zero_grad()
        out = os.path.join(self.root, "reader_copy")
        copy.save_pretrained(out, safe_serialization=True)
        return out

    # -- versions
    def live_step(self) -> int:
        return self.reg.live_step()

    def apply(self, c: S.Cycle) -> str:
        spec: dict = {}
        for (l, f), a in c.confirmed.items():
            spec.setdefault(l, {})[f] = a
        parent = self.reg.live()["id"]
        vid = self.reg.next_id()
        path = os.path.join(self.root, "versions", vid)
        self._blend(spec)
        self.model.save_pretrained(path, safe_serialization=True)
        self.tok.save_pretrained(path)
        self._restore()
        self.pending_vid = vid
        self._pending = (vid, parent, c.source, path, {"final": c.final, "confirmed": {f"{l}:{f}": a for (l, f), a in c.confirmed.items()}})
        return parent

    def after_vs_before(self) -> dict:
        vid, parent, method, path, metrics = self._pending
        new = self.AM.from_pretrained(path, dtype=self.dtype, **({"device_map": self.device_map} if self.device_map else {})).eval()         # the artifact as WRITTEN, not the in-memory blend
        name = "audit" if self.corpus.texts("audit") else "final"
        r = self._paired(self._losses(new, self._slice(name)), self._base(name))
        del new
        self._pending_audit = r
        return r

    def promote_pending(self) -> None:
        vid, parent, method, path, metrics = self._pending
        self.reg.promote(vid, parent, method, path, {**metrics, "audit": self._pending_audit})

    def head_accuracy_pending(self) -> dict:
        """The head on the CANDIDATE as written (not yet live): promotion waits for this gate, so measuring reg.live() here would measure the parent twice."""
        vid, parent, method, path, metrics = self._pending
        return self.heads["measure"]({"id": vid, "path": path}) if self.heads.get("measure") else {}

    def rollback(self, to_id: str) -> None:
        self.reg.rollback(to_id, self.pending_vid, "automatic: worse than its parent on the audit slice")

    def head_accuracy(self) -> dict:
        """The T-LDM head (`sham2-tldm-head`) measured on the LIVE body: {"heldout": (acc, n), "heldout2": (acc, n)}; `heads["measure"]` = HeadGate(...).measure (a REAL measurement: the body version is loaded, the head writes
        the gate tasks, the sandbox judges them). Without it the head gate returns {} and `head_ok` refuses the promotion (never approved blind)."""
        return self.heads["measure"](self.reg.live()) if self.heads.get("measure") else {}

    def regenerate_serving_copy(self) -> None:
        if self.serving.get("regenerate"):
            self.serving["regenerate"](self.reg.live())

    def compressed_vs_full(self) -> dict:
        if not self.serving.get("measure"):
            return {"mean_diff": float("inf"), "se": 1.0, "windows": 0, "note": "no serving copy configured: nothing is measured, so nothing is published"}
        return self.serving["measure"]()

    def serving_works(self) -> tuple:
        return self.serving["works"]() if self.serving.get("works") else (False, "no smoke test configured")

    def publish_serving_copy(self):
        return self.serving["publish"](self.reg.live()) if self.serving.get("publish") else (False, "no serving copy configured")


def run(root: str, model_dir: str, corpus_dir: str, donors: list, experience: str | None = None, order: S.StandingOrder | None = None, policy: S.Policy | None = None,
        env: dict | None = None, host_factory=None, dry_run: bool = False, log=print, stop=None) -> dict:
    """One coordinated step: take the slot (or report busy), tick Sham Pro's self-training with the real host, release. Safe to call every few minutes from anything (cron, a Kaggle loop, a Studio thread)."""
    try:
        with slot(root, "evolve:cycle") as sl:
            reg = Registry(root)
            reg.seed(model_dir)
            state_path, ledger = os.path.join(root, "state.json"), os.path.join(root, "ledger.jsonl")
            st = S._load(state_path)
            st["donors"] = list(dict.fromkeys(list(st.get("donors", [])) + donors))
            S._save(state_path, st)
            if experience:
                S.sync_reading_pending(state_path, experience)
            host = (host_factory or (lambda: TorchHost(root, FileCorpus(corpus_dir), donors, experience, log=log)))()
            sl.heartbeat()
            host_h = S.Host(evaluate_for=host.evaluate_for, layers_for=host.layers_for, guard_sets=host.guard_sets, gap_set_for=host.gap_set_for, live_step=host.live_step, apply=host.apply,
                            after_vs_before=host.after_vs_before, rollback=host.rollback, regenerate_serving_copy=host.regenerate_serving_copy,
                            compressed_vs_full=host.compressed_vs_full, publish_serving_copy=host.publish_serving_copy, serving_works=host.serving_works, head_accuracy=host.head_accuracy, promote_pending=host.promote_pending,
                            head_accuracy_pending=host.head_accuracy_pending, cache_id=getattr(host, "cache_id", None), log=log)
            out = S.tick(state_path, ledger, host_h, order, policy, env, dry_run=dry_run, stop=stop)
            S.publish_status(state_path, ledger)                        # status.json beside the state: what the owner panel reads
            return out
    except SlotBusy as e:
        return {"did": "nothing", "why": f"busy: {e}"}


def status(root: str) -> dict:
    reg = Registry(root)
    return {"live": reg.live(), "versions": [e for e in reg.entries()], "state": S._load(os.path.join(root, "state.json"))}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "status"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--model")
    ap.add_argument("--corpus")
    ap.add_argument("--donor", action="append", default=[])
    ap.add_argument("--experience")
    a = ap.parse_args()
    print(json.dumps(status(a.root) if a.cmd == "status" else run(a.root, a.model, a.corpus, a.donor, a.experience), ensure_ascii=False, default=str, indent=1))
