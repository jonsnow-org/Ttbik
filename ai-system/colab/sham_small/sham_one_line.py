"""Sham 1's one line: what a session trains on, and how the trained copy reaches the line (owner 2026-12-09, path A).

Two parts, both used by `kaggle_notebooks/sham_one/sham_one.ipynb`:

1. `build_mix`: ONE mixture for the one line: Arabic and English Wikipedia text, Arabic + code + maths + general dialogues (every source of `sham_chat._chat_plan`),
   many-turn conversations, self-correction pairs and "search then answer" examples. Nothing is trained in a separate notebook any more.

2. `decompose_merge`: the weight take-apart / measure / repair / merge path, run on the line itself. The session trains a COPY. The copy is taken apart into pieces of every size
   (a (layer, attention) or (layer, MLP) component, a whole layer, one family across all layers, the embeddings, the whole copy), each piece is blended into the line at a few strengths
   and measured PAIRED on frozen windows (`supervision/sham_frozen_eval.py`, the project's own yardstick); the winners are confirmed on windows the selection never saw, composed,
   measured once more on a third slice, and checked against guard sets (English, Arabic, code, maths, Arabic web, dialogue): a guard that gets worse drops the piece that hurts it most
   (repair) and the rest is composed again. The line only changes by what passed; a session that gained nothing measurable leaves it as it was.
   Before this, a whole-copy gate was all-or-nothing: five copies, five refusals, no progress (Sham 1's merge log, 2026-12-09).
"""
from __future__ import annotations

import copy
import importlib.util
import math
import random
import time
from pathlib import Path
from statistics import NormalDist

import torch
import torch.nn.functional as F

Key = str


# ---------------------------------------------------------------------------------------------------------------------------------------------- pieces
def param_groups(model) -> dict[Key, list[str]]:
    """Parameter names by component: `L<j>:attn` (input norm + attention), `L<j>:mlp` (post-attention norm + MLP), `embed` (tied token embedding + final norm)."""
    groups: dict[Key, list[str]] = {}
    for name, _ in model.named_parameters():
        parts = name.split(".")
        if parts[0] == "layers":
            fam = "mlp" if (parts[2] == "mlp" or parts[2] == "post_attention_norm") else "attn"
            groups.setdefault(f"L{parts[1]}:{fam}", []).append(name)
        else:
            groups.setdefault("embed", []).append(name)
    return groups


def taking_apart_levels(keys: list[Key]) -> dict[str, list[Key]]:
    """Every size of piece: each component, each whole layer, each family across every layer, the embeddings alone, and the whole copy. A piece that repeats another's parts is left out."""
    out: dict[str, list[Key]] = {}
    seen: set = set()

    def add(label: str, members: list[Key]) -> None:
        sig = tuple(sorted(members))
        if members and sig not in seen:
            seen.add(sig)
            out[label] = list(members)

    layered = [k for k in keys if k != "embed"]
    for k in keys:
        add(k, [k])
    for j in sorted({k.split(":")[0] for k in layered}, key=lambda s: int(s[1:])):
        add(f"{j}:*", [k for k in layered if k.startswith(j + ":")])
    for fam in ("attn", "mlp"):
        add(f"*:{fam}", [k for k in layered if k.endswith(":" + fam)])
    add("layers:*", layered)
    add("*:*", list(keys))
    return out


class Blender:
    """In-place and exactly reversible: live = base + alpha * (candidate - base) for the named components; `restore()` puts the base back bit for bit."""

    def __init__(self, live, cand_state: dict[str, torch.Tensor]):
        self.live, self.cand, self.groups, self.saved = live, cand_state, param_groups(live), {}

    def blend(self, spec: dict[Key, float]) -> None:
        self.restore()
        params = dict(self.live.named_parameters())
        with torch.no_grad():
            for key, alpha in spec.items():
                for n in self.groups.get(key, []):
                    src = self.cand.get(n)
                    if src is None or tuple(src.shape) != tuple(params[n].shape):
                        continue
                    self.saved.setdefault(n, params[n].detach().clone())
                    params[n].add_(alpha * (src.to(device=params[n].device, dtype=params[n].dtype) - params[n]))

    def restore(self) -> None:
        if self.saved:
            params = dict(self.live.named_parameters())
            with torch.no_grad():
                for n, w in self.saved.items():
                    params[n].copy_(w)
            self.saved = {}

    def keep(self) -> None:
        self.saved = {}


# ---------------------------------------------------------------------------------------------------------------------------------------------- measuring
@torch.no_grad()
def fixed_losses(model, windows: torch.Tensor, batch: int = 8) -> torch.Tensor:
    """Per-window mean next-token loss of equal-length windows, (W,)."""
    was = model.training
    model.train(False)
    dev = next(model.parameters()).device
    out = []
    for i in range(0, len(windows), batch):
        x = windows[i:i + batch].to(dev)
        logits = model(x)[0]
        lp = F.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1), reduction="none").view(x.shape[0], -1)
        out.append(lp.mean(1).cpu())
    model.train(was)
    return torch.cat(out) if out else torch.zeros(0)


@torch.no_grad()
def ragged_losses(model, rows: list, ignore_index: int = -100) -> torch.Tensor:
    """Per-example loss of (ids, labels) rows of any length (dialogues: the loss is on the answer only)."""
    was = model.training
    model.train(False)
    dev = next(model.parameters()).device
    out = []
    for ids, labels in rows:
        x = torch.as_tensor(ids, dtype=torch.long).view(1, -1).to(dev)
        y = torch.as_tensor(labels, dtype=torch.long).view(1, -1).to(dev)
        logits = model(x)[0]
        loss = F.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), y[:, 1:].reshape(-1), ignore_index=ignore_index)
        out.append(float(loss) if torch.isfinite(loss) else 0.0)
    model.train(was)
    return torch.tensor(out)


def set_losses(model, spec_set: dict) -> torch.Tensor:
    return fixed_losses(model, spec_set["windows"]) if spec_set["kind"] == "fixed" else ragged_losses(model, spec_set["rows"])


def paired(cand: torch.Tensor, base: torch.Tensor) -> dict:
    d = cand - base
    n = len(d)
    if n < 2:
        return {"mean_diff": 0.0, "se": 1.0, "windows": int(n)}
    return {"mean_diff": float(d.mean()), "se": float(d.std() / math.sqrt(n)) or 1e-9, "windows": int(n)}


def band(se: float, n_tests: int, family_wise: float) -> float:
    """Bonferroni: the one-sided band for a family of n tests."""
    return NormalDist().inv_cdf(1 - family_wise / max(n_tests, 1)) * se


def verdict(r: dict, n_tests: int, family_wise: float, min_gain: float) -> str:
    b = band(r["se"], n_tests, family_wise)
    if r["mean_diff"] < -max(b, min_gain):
        return "BETTER"
    if r["mean_diff"] > b:
        return "WORSE"
    return "no detectable change"


def load_frozen_sets(supervision_dir: str | Path, scan: int = 96, confirm: int = 96, final: int = 192, chat_rows: list | None = None) -> dict[str, dict]:
    """The project's frozen yardstick (`sham_frozen_eval.load`: 2,048 fixed windows of English + Arabic Wikipedia, never trained on, hash-checked) cut into disjoint slices, plus the frozen guard sets
    (code, maths, Arabic web) and, when given, held-out dialogue rows. -> {name: {"kind": "fixed"|"ragged", "windows"|"rows"}}"""
    sup = Path(supervision_dir)
    spec = importlib.util.spec_from_file_location("sham_frozen_eval_line", sup / "sham_frozen_eval.py")
    FE = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(FE)
    wins = FE.load()
    sets = {
        "scan": {"kind": "fixed", "windows": wins[0::4][:scan]},
        "confirm": {"kind": "fixed", "windows": wins[1::4][:confirm]},
        "final": {"kind": "fixed", "windows": wins[2::4][:final]},
    }
    lang = torch.tensor([i % 2 for i in range(len(sets["final"]["windows"]))])           # windows 4i+2: document i, English on even i, Arabic on odd i
    sets["guard:english"] = {"kind": "fixed", "windows": sets["final"]["windows"][lang == 0]}
    sets["guard:arabic"] = {"kind": "fixed", "windows": sets["final"]["windows"][lang == 1]}
    import gzip
    import json
    f = sup / "frozen_guard.json.gz"
    if f.exists():
        for name, rows in json.loads(gzip.open(f, "rt", encoding="utf-8").read()).get("sets", {}).items():
            if len(rows) >= 16:
                sets[f"guard:{name}"] = {"kind": "fixed", "windows": torch.tensor(rows)}
    if chat_rows:
        sets["guard:dialogue"] = {"kind": "ragged", "rows": list(chat_rows)}
    return sets


# ---------------------------------------------------------------------------------------------------------------------------------------------- the round
def decompose_merge(live, cand_state: dict[str, torch.Tensor], sets: dict[str, dict], alphas=(0.5, 1.0), family_wise: float = 0.05, min_gain: float = 2e-4,
                    max_pieces: int = 24, max_repairs: int = 6, guard_slack: float = 0.0, deadline: float | None = None, log=print) -> dict:
    """Take the trained copy (`cand_state`) apart, measure each piece against `live` (the line as it was), repair, and return the decision. `live` is left EXACTLY as it was;
    apply `result["spec"]` with `Blender(live, cand_state).blend(spec); .keep()` to make the merge. {"decision": "candidate"|"no-change", "reason", "spec": {key: alpha}, ...}"""
    bl = Blender(live, cand_state)
    keys = [k for k, names in bl.groups.items() if any(n in cand_state for n in names)]
    pieces = taking_apart_levels(keys)
    base_cache: dict[str, torch.Tensor] = {}

    def base(name: str) -> torch.Tensor:
        if name not in base_cache:
            base_cache[name] = set_losses(live, sets[name])
        return base_cache[name]

    def evaluate(spec: dict[Key, float], name: str) -> dict:
        b = base(name)
        bl.blend(spec)
        try:
            c = set_losses(live, sets[name])
        finally:
            bl.restore()
        return paired(c, b)

    res: dict = {"pieces": len(pieces), "scan": [], "selected": {}, "confirmed": {}, "repaired": [], "final": {}, "guards": {}, "decision": "no-change", "reason": "", "spec": {}}
    tests = [(label, members, a) for label, members in pieces.items() for a in alphas]
    best: dict[str, dict] = {}
    cut_short = False
    for label, members, a in tests:
        if deadline is not None and time.time() > deadline:
            cut_short = True
            break
        r = evaluate({m: a for m in members}, "scan")
        t = {"piece": label, "alpha": a, "parts": len(members), **r, "verdict": verdict(r, len(tests), family_wise, min_gain)}
        res["scan"].append(t)
        if t["verdict"] == "BETTER" and (label not in best or t["mean_diff"] < best[label]["mean_diff"]):
            best[label] = t
    log(f"scan: {len(res['scan'])}/{len(tests)} tests ({len(pieces)} pieces), {len(best)} pieces BETTER" + (" (time ran out)" if cut_short else ""))
    ranked = sorted(best.items(), key=lambda kv: kv[1]["mean_diff"])[:max_pieces]
    res["selected"] = {label: v["alpha"] for label, v in ranked}
    if not ranked:
        res["reason"] = "no (piece, strength) was BETTER on the scan slice"
        return res
    confirmed: dict[str, float] = {}
    for label, v in ranked:                                       # winner's-curse guard: again, alone, on windows the selection never saw
        if verdict(evaluate({m: v["alpha"] for m in pieces[label]}, "confirm"), len(ranked), family_wise, min_gain) == "BETTER":
            confirmed[label] = v["alpha"]
    res["confirmed"] = dict(confirmed)
    if not confirmed:
        res["reason"] = "nothing replicated on the confirmation slice (the scan wins were selection noise)"
        return res
    spec: dict[Key, float] = {}
    for label, a in confirmed.items():                            # the most significant piece first; a component keeps the strength of the first piece that named it
        for m in pieces[label]:
            spec.setdefault(m, a)
    guards = [n for n in sets if n.startswith("guard:")]
    worst = None
    for attempt in range(max_repairs + 1):
        fin = evaluate(spec, "final")
        res["final"] = {"parts": len(spec), **fin, "verdict": verdict(fin, 1, family_wise, min_gain)}
        if res["final"]["verdict"] != "BETTER":
            res["reason"] = "the composed copy is not BETTER on the untouched final slice"
            return res
        worst, worst_excess = None, 0.0
        res["guards"] = {}
        for g in guards:
            rg = evaluate(spec, g)
            lim = guard_slack + band(rg["se"], len(guards), family_wise)
            res["guards"][g] = {**rg, "limit": lim}
            if rg["mean_diff"] > lim and rg["mean_diff"] - lim > worst_excess:
                worst, worst_excess = g, rg["mean_diff"] - lim
        if worst is None:
            res["decision"] = "candidate"
            res["spec"] = dict(spec)
            res["reason"] = "every stage passed" + (f" (after repairing {len(res['repaired'])} component(s))" if res["repaired"] else "")
            return res
        if attempt == max_repairs or len(spec) <= 1:
            break
        harm = {k: evaluate({k: a}, worst)["mean_diff"] for k, a in spec.items()}        # REPAIR: drop the component whose own blend hurts the offending guard most
        drop = max(harm, key=harm.get)
        res["repaired"].append({"component": drop, "guard": worst, "harm": round(harm[drop], 6)})
        spec.pop(drop)
        log(f"repair: dropped {drop} (it hurts {worst})")
    res["reason"] = f"a guard ({worst}) stayed worse after {len(res['repaired'])} repair(s)"
    return res


def apply_spec(live, cand_state: dict[str, torch.Tensor], spec: dict[Key, float]) -> None:
    """Make a passed spec the line's weights for good."""
    bl = Blender(live, cand_state)
    bl.blend(spec)
    bl.keep()


# ---------------------------------------------------------------------------------------------------------------------------------------------- the mixture
def build_mix(tokenizer, progress: dict, start_step: int, text_batches: list, max_len: int = 512, chat_batch: int = 8, n_dialogues: int = 6000,
              n_conversations: int = 1500, n_search: int = 1500, chat_share: float = 0.6, log=print) -> tuple[list, list, dict]:
    """-> (mixed batches, held-out dialogue rows, progress). `text_batches` are plain text windows (tensor batches). The dialogue side is everything `sham_chat` knows: every source of the chat plan
    (Arabic, code, maths, general, the extra Arabic sets), many-turn conversations, self-correction and search-then-answer examples. `chat_share` of the batches are dialogue."""
    from sham_chat import (batch_examples, build_chat_example, build_search_example, interleave, load_arabic_dialogues, load_wiki_articles, split_holdout)
    dialogues, progress = load_arabic_dialogues(progress, n_dialogues)
    train_d, hold_d = split_holdout(dialogues, seed=start_step)
    enc = tokenizer.encode
    examples = [build_chat_example(enc(q), enc(a), max_len=max_len) for q, a in train_d]
    holdout_rows = [build_chat_example(enc(q), enc(a), max_len=max_len) for q, a in hold_d][:96]
    log(f"dialogues: {len(examples):,} train, {len(holdout_rows)} held-out")
    try:
        from sham_chat import conversation_examples, load_arabic_conversations, multiturn_enabled
        if multiturn_enabled():
            convs, progress = load_arabic_conversations(progress, n_conversations)
            mt = conversation_examples(convs, enc, max_len=max_len)
            examples += mt
            log(f"many-turn conversations: {len(mt):,}")
    except Exception as exc:                                    # an older sham_chat: the line goes on without it
        log(f"many-turn conversations skipped ({type(exc).__name__})")
    try:
        from sham_correct import correction_examples
        corr = correction_examples(enc, train_d, share=0.25, seed=start_step, max_len=max_len)
        examples += corr
        log(f"self-correction pairs: {len(corr):,}")
    except Exception as exc:
        log(f"self-correction skipped ({type(exc).__name__})")
    try:
        arts = load_wiki_articles(n_search, skip=int(progress.get("search_skip", 0)))
        progress["search_skip"] = int(progress.get("search_skip", 0)) + len(arts)
        rng = random.Random(start_step)
        search = [build_search_example(enc, title, text, rng) for title, text in arts]
        examples += [s for s in search if s]
        log(f"search-then-answer examples: {len([s for s in search if s]):,}")
    except Exception as exc:
        log(f"search examples skipped ({type(exc).__name__})")
    chat_batches = batch_examples(examples, chat_batch, seed=start_step)
    if not chat_batches:
        return text_batches, holdout_rows, progress
    w = chat_share / max(1e-6, 1 - chat_share) * len(text_batches) / max(1, len(chat_batches))
    mixed = interleave([text_batches, chat_batches], [1.0, w], seed=start_step)
    log(f"mixture: {len(text_batches):,} text batches + {len(chat_batches):,} dialogue batches = {len(mixed):,}")
    return mixed, holdout_rows, progress
