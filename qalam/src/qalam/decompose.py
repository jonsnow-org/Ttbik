"""Qalam's own training path (owner 2026-12-09): TAKE APART, MEASURE, REPAIR, MERGE. Every round trains a COPY of Qalam on fresh data (language, code, and every tool), then takes the copy apart into
components (one per block and family: attention, experts, shared expert, router, norms, plus the embedding and the T-LDM parts), measures what each component's change really does on windows the
training never saw, blends only the components that help (a tiny step of the way), confirms them on other windows, REPAIRS what hurts a guard set (arithmetic-free: language, code, tool use), merges the
rest into the live weights as the next version of the ONE line, and rolls back exactly if the live weights turn out worse. Nothing foreign enters: the candidate is Qalam's own copy, trained on Qalam's own
admitted data. A donor enters only through qalam/donor.py (owner 2027-01-02: taken apart, repaired, then these same gates); never a weight as it is. This module holds the decisions and the exact weight arithmetic; `train/selfimprove.py` runs it on a free runner.

Nothing is merged without a number: scan -> select -> confirm (windows the selection never saw) -> compose once on an untouched slice -> guards (repair: drop the worst offender and re-compose, a few times)
-> record -> merge -> live paired check -> automatic rollback. The gate is this file; the model never edits it (governance protects it)."""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from statistics import NormalDist
from typing import Callable

import torch
import torch.nn.functional as F

from .lora import weights_hash

Paired = dict                     # {"mean_diff", "se", "windows"}; mean_diff < 0 means the blend is BETTER than the live weights on that slice
Key = tuple                       # (layer, family)

_PATTERNS = (
    (re.compile(r"^blocks\.(\d+)\.attn\."), "attn"),
    (re.compile(r"^blocks\.(\d+)\.moe\.experts\."), "experts"),
    (re.compile(r"^blocks\.(\d+)\.moe\.shared\."), "shared"),
    (re.compile(r"^blocks\.(\d+)\.moe\.router\."), "router"),
    (re.compile(r"^blocks\.(\d+)\.norm"), "norm"),
)


def components(model: torch.nn.Module) -> dict[Key, list[str]]:
    """Every trainable parameter belongs to exactly one component: (block, family) for the blocks, ("t", "tldm") for the compressor / reader / latent queries / cycle embedding,
    ("e", "embed") for the token table, ("e", "norm") for the final norm."""
    out: dict[Key, list[str]] = {}
    for name, _ in model.named_parameters():
        key: Key | None = None
        for pat, fam in _PATTERNS:
            m = pat.match(name)
            if m:
                key = (int(m.group(1)), fam)
                break
        if key is None:
            if name.startswith(("compressor.", "reader.")) or name in ("latent_queries", "cycle_embed.weight"):
                key = ("t", "tldm")
            elif name == "embed.weight":
                key = ("e", "embed")
            elif name.startswith("final_norm"):
                key = ("e", "norm")
            else:
                key = ("x", "other")
        out.setdefault(key, []).append(name)
    return out


def _band(se: float, n_tests: int, family_wise: float) -> float:
    return NormalDist().inv_cdf(1 - family_wise / (2 * max(1, n_tests))) * se


@dataclass
class Policy:
    alphas: tuple = (0.05, 0.1, 0.25, 0.5)
    family_wise: float = 0.05
    min_gain: float = 1e-4            # a win must also be this much lower loss, not merely detectable
    max_components: int = 24
    guard_slack: float = 0.0          # a guard slice may rise by at most this plus its own band
    max_repairs: int = 4              # how many times the worst offender is dropped before the round gives up
    live_slack: float = 0.0           # after the merge: the live weights may not be worse than before by more than this plus the band


def verdict(r: Paired, n_tests: int, p: Policy) -> str:
    b = _band(r["se"], n_tests, p.family_wise)
    if r["mean_diff"] < -max(b, p.min_gain):
        return "BETTER"
    if r["mean_diff"] > b:
        return "WORSE"
    return "no detectable change"


def row_losses(model: torch.nn.Module, rows: dict, batch: int = 8, cycles: int | None = None) -> list[float]:
    """Mean next-token loss of each row, only where the loss mask is 1 and inside one document (the same rule the trainer uses): paired comparisons need ONE number per window."""
    was = model.training
    model.eval()
    out: list[float] = []
    ids_all, seg_all, lm_all = rows["ids"], rows["segments"], rows["loss_mask"]
    with torch.no_grad():
        for i in range(0, ids_all.shape[0], batch):
            ids, seg, lm = ids_all[i:i + batch], seg_all[i:i + batch], lm_all[i:i + batch]
            logits, _ = model(ids[:, :-1], cycles=cycles, segments=seg[:, :-1])
            per = F.cross_entropy(logits.reshape(-1, logits.shape[-1]).float(), ids[:, 1:].reshape(-1), reduction="none").view(ids.shape[0], -1)
            w = ((seg[:, 1:] >= 0) & (seg[:, 1:] == seg[:, :-1]) & (lm[:, 1:] > 0)).float()
            out += [float((per[r] * w[r]).sum() / w[r].sum().clamp(min=1.0)) for r in range(ids.shape[0])]
    model.train(was)
    return out


def paired(cand: list[float], base: list[float]) -> Paired:
    d = [c - b for c, b in zip(cand, base)]
    n = len(d)
    if n < 2:
        return {"mean_diff": 0.0, "se": 1.0, "windows": n}
    m = sum(d) / n
    var = sum((x - m) ** 2 for x in d) / (n - 1)
    return {"mean_diff": m, "se": math.sqrt(var / n) or 1e-9, "windows": n}


class Blender:
    """Blends components of a CANDIDATE copy into the live model, in place and exactly reversible: `blend(spec)` sets live = base + alpha * (candidate - base) for the named components
    (the base is remembered), `restore()` puts the base back bit for bit. `spec` is {(layer, family): alpha}."""

    def __init__(self, live: torch.nn.Module, candidate_state: dict[str, torch.Tensor]) -> None:
        self.live, self.cand = live, candidate_state
        self.comps = components(live)
        self.saved: dict[str, torch.Tensor] = {}

    def blend(self, spec: dict[Key, float]) -> None:
        self.restore()
        params = dict(self.live.named_parameters())
        with torch.no_grad():
            for key, alpha in spec.items():
                for n in self.comps.get(key, []):
                    src = self.cand.get(n)
                    if src is None or tuple(src.shape) != tuple(params[n].shape):
                        continue
                    self.saved.setdefault(n, params[n].detach().clone())
                    params[n].add_(alpha * (src.to(params[n].dtype) - params[n]))

    def restore(self) -> None:
        if not self.saved:
            return
        params = dict(self.live.named_parameters())
        with torch.no_grad():
            for n, w in self.saved.items():
                params[n].copy_(w)
        self.saved = {}

    def keep(self) -> None:
        """The blend becomes the live weights for good (the saved base is dropped)."""
        self.saved = {}


@dataclass
class Round:
    candidate: str                                         # what the copy was trained on, in words
    scan: list = field(default_factory=list)
    selected: dict = field(default_factory=dict)
    confirmed: dict = field(default_factory=dict)
    repaired: list = field(default_factory=list)           # components dropped because a guard slice got worse
    final: dict = field(default_factory=dict)
    guards: dict = field(default_factory=dict)
    decision: str = "open"                                 # "candidate" | "no-change"
    reason: str = ""
    spec: dict = field(default_factory=dict)
    started: float = field(default_factory=time.time)


def taking_apart_levels(keys: list) -> dict[str, list]:
    """The pieces the copy is taken apart into, at every size: each (block, family) component, each whole block (all its families), each family across every block, and the whole copy.
    One piece alone may be too small to show against the noise (69 single tests: none cleared the family-wise band while the trained copy had clearly improved); the bigger pieces
    carry the sum of the small gains with far fewer tests. Pieces that would repeat another piece's parts are left out."""
    out: dict[str, list] = {}
    seen: set = set()

    def add(label: str, members: list) -> None:
        sig = tuple(sorted(map(str, members)))
        if members and sig not in seen:
            seen.add(sig)
            out[label] = list(members)

    for k in keys:
        add(f"{k[0]}:{k[1]}", [k])
    for layer in sorted({k[0] for k in keys}, key=str):
        add(f"{layer}:*", [k for k in keys if k[0] == layer])
    for fam in sorted({k[1] for k in keys}, key=str):
        add(f"*:{fam}", [k for k in keys if k[1] == fam])
    add("*:*", list(keys))
    return out


def decompose_round(live: torch.nn.Module, candidate_state: dict[str, torch.Tensor], slices: dict[str, dict], guard_names: list[str], policy: Policy | None = None,
                    candidate: str = "own copy", log: Callable[[str], None] = lambda s: None) -> tuple[Round, Blender]:
    """`slices` maps a slice name ("scan", "confirm", "final", and every name in `guard_names`) to packed rows. Returns the Round and the Blender (left holding NOTHING blended: apply
    `round.spec` yourself with `blender.blend(...)` then `blender.keep()`). Nothing is applied here."""
    p = policy or Policy()
    bl = Blender(live, candidate_state)
    base_cache: dict[str, list[float]] = {}

    def base(name: str) -> list[float]:
        if name not in base_cache:
            base_cache[name] = row_losses(live, slices[name])
        return base_cache[name]

    def evaluate(spec: dict[Key, float], name: str) -> Paired:
        b = base(name)
        bl.blend(spec)
        try:
            c = row_losses(live, slices[name])
        finally:
            bl.restore()
        return paired(c, b)

    r = Round(candidate)
    keys = [k for k, names in bl.comps.items() if any(n in candidate_state for n in names)]
    groups = taking_apart_levels(keys)
    tests = [(label, members, a) for label, members in groups.items() for a in p.alphas]
    best: dict[str, dict] = {}
    for label, members, a in tests:
        res = evaluate({m: a for m in members}, "scan")
        t = {"layer": label.split(":")[0], "family": label.split(":")[1], "alpha": a, "parts": len(members), **res, "verdict": verdict(res, len(tests), p)}
        r.scan.append(t)
        if t["verdict"] == "BETTER" and (label not in best or t["mean_diff"] < best[label]["mean_diff"]):
            best[label] = t
    log(f"scan: {len(tests)} tests ({len(groups)} pieces at {len(p.alphas)} strengths), {len(best)} pieces BETTER")
    ranked = sorted(best.items(), key=lambda kv: kv[1]["mean_diff"])[: p.max_components]
    r.selected = {label: v["alpha"] for label, v in ranked}
    if not ranked:
        r.decision, r.reason = "no-change", "no (piece, strength) was BETTER on the scan slice"
        return r, bl
    confirmed_labels: dict[str, float] = {}
    for label, v in ranked:                                # winner's-curse guard: each survivor again, alone, on windows the selection never saw
        if verdict(evaluate({m: v["alpha"] for m in groups[label]}, "confirm"), len(ranked), p) == "BETTER":
            confirmed_labels[label] = v["alpha"]
    r.confirmed = dict(confirmed_labels)
    if not confirmed_labels:
        r.decision, r.reason = "no-change", "nothing replicated on the confirmation slice (the scan wins were selection noise)"
        return r, bl
    spec: dict[Key, float] = {}
    for label, a in confirmed_labels.items():              # the most significant piece first; a part already named keeps the strength of the piece that named it
        for m in groups[label]:
            spec.setdefault(m, a)
    def one_piece_alone() -> bool:
        """The composed set failed (its union was not BETTER, or a guard stayed worse): try each CONFIRMED piece on its own, the biggest first, through the same final slice and guards.
        Round 2 of Qalam (2026-12-09): 21 of 34 pieces were BETTER on the scan, but the union carried the embeddings, which hurt the Arabic guard by 1.72; once they were dropped nothing
        was left. A piece that holds by itself is still a real, measured gain."""
        order = sorted(confirmed_labels.items(), key=lambda kv: (-len(groups[kv[0]]), best[kv[0]]["mean_diff"]))
        for label, a in order:
            one = {m: a for m in groups[label]}
            fin1 = evaluate(one, "final")
            if verdict(fin1, 1, p) != "BETTER":
                continue
            gres, bad = {}, False
            for g in guard_names:
                rg = evaluate(one, g)
                lim = p.guard_slack + _band(rg["se"], len(guard_names), p.family_wise)
                gres[g] = {**rg, "limit": lim}
                bad = bad or rg["mean_diff"] > lim
            if not bad:
                r.final = {"spec": {f"{k[0]}:{k[1]}": al for k, al in one.items()}, **fin1, "verdict": "BETTER"}
                r.guards = gres
                r.decision, r.spec = "candidate", {f"{k[0]}:{k[1]}": al for k, al in one.items()}
                r.reason = f"the composed set failed; the piece {label} (strength {a}) passed alone on the final slice and every guard"
                log(f"fallback: the piece {label} alone passes")
                return True
        return False

    for attempt in range(p.max_repairs + 1):
        fin = evaluate(spec, "final")
        r.final = {"spec": {f"{k[0]}:{k[1]}": a for k, a in spec.items()}, **fin, "verdict": verdict(fin, 1, p)}
        if r.final["verdict"] != "BETTER":
            if one_piece_alone():
                return r, bl
            r.decision, r.reason = "no-change", "the composed copy is not BETTER on the untouched final slice"
            return r, bl
        worst, worst_excess = None, 0.0
        r.guards = {}
        for g in guard_names:
            rg = evaluate(spec, g)
            lim = p.guard_slack + _band(rg["se"], len(guard_names), p.family_wise)
            r.guards[g] = {**rg, "limit": lim}
            if rg["mean_diff"] > lim and rg["mean_diff"] - lim > worst_excess:
                worst, worst_excess = g, rg["mean_diff"] - lim
        if worst is None:
            r.decision, r.spec = "candidate", {f"{k[0]}:{k[1]}": a for k, a in spec.items()}
            r.reason = "every stage passed" + (f" (after repairing {len(r.repaired)} component(s))" if r.repaired else "")
            return r, bl
        if attempt == p.max_repairs or len(spec) <= 1:
            break
        # REPAIR: the component whose own blend hurts the offending guard slice the most is dropped, then the rest is composed again
        harm = {k: evaluate({k: a}, worst)["mean_diff"] for k, a in spec.items()}
        drop = max(harm, key=harm.get)
        r.repaired.append({"component": f"{drop[0]}:{drop[1]}", "guard": worst, "harm": round(harm[drop], 6)})
        spec.pop(drop)
        log(f"repair: dropped {drop} (it hurts {worst})")
    if one_piece_alone():
        return r, bl
    r.decision, r.reason = "no-change", f"a guard slice ({worst}) stayed worse after {len(r.repaired)} repair(s)"
    return r, bl


def parse_key(text: str) -> Key:
    layer, family = text.split(":")
    return (int(layer) if layer.isdigit() else layer, family)


def merge(live: torch.nn.Module, blender: Blender, rnd: Round) -> tuple[str, dict[str, torch.Tensor]]:
    """Make a passed round's blend the live weights. Returns (new weights hash, snapshot): `rollback(live, snapshot)` restores the replaced weights bit for bit."""
    blender.blend({parse_key(k): a for k, a in rnd.spec.items()})
    snapshot = dict(blender.saved)                         # the exact pre-merge weights of every touched tensor
    blender.keep()
    return weights_hash(live), snapshot


def rollback(live: torch.nn.Module, snapshot: dict[str, torch.Tensor]) -> str:
    params = dict(live.named_parameters())
    with torch.no_grad():
        for n, w in snapshot.items():
            params[n].copy_(w)
    return weights_hash(live)


def live_check(live: torch.nn.Module, snapshot: dict[str, torch.Tensor], rows: dict, policy: Policy | None = None) -> tuple[bool, Paired]:
    """After the merge: the live weights against the weights they replaced, on a slice kept for this only. Worse beyond the band = roll back."""
    p = policy or Policy()
    after = row_losses(live, rows)
    params = dict(live.named_parameters())
    merged = {n: params[n].detach().clone() for n in snapshot}
    with torch.no_grad():
        for n, w in snapshot.items():
            params[n].copy_(w)
    before = row_losses(live, rows)
    with torch.no_grad():
        for n, w in merged.items():
            params[n].copy_(w)
    res = paired(after, before)
    worse = res["mean_diff"] > p.live_slack + _band(res["se"], 1, p.family_wise)
    return (not worse), res


def ledger_line(rnd: Round, extra: dict | None = None) -> str:
    return json.dumps({"time": rnd.started, "candidate": rnd.candidate, "decision": rnd.decision, "reason": rnd.reason, "selected": rnd.selected, "confirmed": rnd.confirmed,
                       "repaired": rnd.repaired, "final": rnd.final, "guards": rnd.guards, **(extra or {})}, ensure_ascii=False, sort_keys=True)


def append_ledger(path: str | Path, rnd: Round, extra: dict | None = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(ledger_line(rnd, extra) + "\n")
