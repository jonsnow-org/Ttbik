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

    def get(self, name: str):
        fn = self.idx.get(name)
        return self.h[fn].get_tensor(name) if fn else None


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
                 serving: dict | None = None, heads: dict | None = None, layer_stride: int = 1, log=print):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch, self.AM, self.root, self.corpus, self.max_len, self.train_steps, self.lr, self.serving, self.heads, self.log = torch, AutoModelForCausalLM, root, corpus, max_len, train_steps, lr, serving or {}, heads or {}, log
        self.reg = Registry(root)
        self.live_ptr = self.reg.live()
        self.tok = AutoTokenizer.from_pretrained(self.live_ptr["path"])
        self.model = AutoModelForCausalLM.from_pretrained(self.live_ptr["path"], torch_dtype=torch.float32).eval()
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
                ids = self.tok(t, return_tensors="pt", truncation=True, max_length=self.max_len)["input_ids"]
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
        sd = dict(self.model.named_parameters())
        for layer, fams in spec.items():
            for fam, alpha in fams.items():
                for n in _components(sd, fam).get(int(layer), []):
                    src = self.src.get(n)
                    if src is None or tuple(src.shape) != tuple(sd[n].shape):
                        continue
                    self.saved.setdefault(n, sd[n].data.clone())
                    sd[n].data.add_(alpha * (src.to(sd[n].dtype) - sd[n].data))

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

    def layers_for(self, work: dict) -> list:
        return sorted(_components(dict(self.model.named_parameters()), "mlp"))[:: self.layer_stride]

    def guard_sets(self) -> list:
        return self.corpus.guards()

    def gap_set_for(self, work: dict):
        return "gap" if work["kind"] == "donor" and self._gap else None

    # -- the two sources
    def _prepare(self, work: dict) -> None:
        if getattr(self, "_prepared", None) == work:
            return
        if work["kind"] == "donor":
            self._prepared_donor = work["donor"]
            self.src = SafeDir(self._donor_dir(work["donor"]))
            self._gap = self._find_gap()
        else:
            self.src = SafeDir(self._read_and_train())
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
        donor = self.AM.from_pretrained(self._donor_dir(self._prepared_donor), torch_dtype=self.torch.float32).eval()
        own, oth = self._losses(self.model, pool), self._losses(donor, pool)
        del donor
        bpb = lambda loss, t: loss * max(1, len(self.tok(t)["input_ids"])) / (max(1, len(t.encode())) * math.log(2))
        idx = S.gap_windows([bpb(a, t) for a, t in zip(own, pool)], [bpb(b, t) for b, t in zip(oth, pool)])
        self.log(f"gap windows: {len(idx)} of {len(pool)}")
        return [pool[i] for i in idx]

    def _read_and_train(self) -> str:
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
        torch = self.torch
        copy = self.AM.from_pretrained(self.live_ptr["path"], torch_dtype=torch.float32)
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
        new = self.AM.from_pretrained(path, torch_dtype=self.torch.float32).eval()         # the artifact as WRITTEN, not the in-memory blend
        name = "audit" if self.corpus.texts("audit") else "final"
        r = self._paired(self._losses(new, self._slice(name)), self._base(name))
        del new
        self.reg.promote(vid, parent, method, path, {**metrics, "audit": r})
        return r

    def rollback(self, to_id: str) -> None:
        self.reg.rollback(to_id, self.pending_vid, "automatic: worse than its parent on the audit slice")

    def head_accuracy(self) -> dict:
        """The T-LDM head (`sham2-tldm-head`) measured on the LIVE body: {"heldout": (acc, n), "heldout2": (acc, n)}. Injected (`heads["measure"]`): the head and its gate sets live with Sham Pro's serving code."""
        return self.heads["measure"](self.reg.live()) if self.heads.get("measure") else {}

    def regenerate_serving_copy(self) -> None:
        if self.serving.get("regenerate"):
            self.serving["regenerate"](self.reg.live())

    def compressed_vs_full(self) -> dict:
        return self.serving["measure"]() if self.serving.get("measure") else {"mean_diff": 0.0, "se": 1.0, "windows": 0, "note": "no serving copy configured here"}

    def publish_serving_copy(self) -> None:
        if self.serving.get("publish"):
            self.serving["publish"](self.reg.live())


def run(root: str, model_dir: str, corpus_dir: str, donors: list, experience: str | None = None, order: S.StandingOrder | None = None, policy: S.Policy | None = None,
        env: dict | None = None, host_factory=None, log=print) -> dict:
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
                            compressed_vs_full=host.compressed_vs_full, publish_serving_copy=host.publish_serving_copy, head_accuracy=host.head_accuracy, log=log)
            return S.tick(state_path, ledger, host_h, order, policy, env)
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
