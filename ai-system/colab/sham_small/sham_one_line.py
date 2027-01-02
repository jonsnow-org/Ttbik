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

import sham_clean
import torch
import torch.nn.functional as F

Key = str


# ---------------------------------------------------------------------------------------------------------------------------------------------- pieces
def param_groups(model) -> dict[Key, list[str]]:
    """Parameter names by component: `L<j>:attn` (input norm + attention), `L<j>:mlp` (post-attention norm + MLP), `embed` (tied token embedding + final norm)."""
    groups: dict[Key, list[str]] = {}
    for name, _ in model.named_parameters():
        parts = name.split(".")
        if parts[0] == "layers" and len(parts) >= 3:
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
        out.append(float(loss) if torch.isfinite(loss) else 1e9)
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


def has_media(row) -> bool:
    """An (ids, labels) row that carries a picture, a sound or a clip."""
    from model import SpecialTokens
    starts = {SpecialTokens.IMAGE_START, SpecialTokens.AUDIO_START, SpecialTokens.VIDEO_START}
    return any(int(t) in starts for t in row[0])


def load_frozen_sets(supervision_dir: str | Path, scan: int = 96, confirm: int = 96, final: int = 192, chat_rows: list | None = None, encode=None) -> dict[str, dict]:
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
        # Pictures, sounds and clips are guarded on their own: inside one dialogue average, a media regression hides behind a text gain.
        media_rows = [r for r in chat_rows if has_media(r)]
        if len(media_rows) >= 8:
            sets["guard:media"] = {"kind": "ragged", "rows": media_rows}
            chat_rows = [r for r in chat_rows if not has_media(r)]
        if chat_rows:
            sets["guard:dialogue"] = {"kind": "ragged", "rows": list(chat_rows)}
    if encode is not None:
        try:
            sets["target:identity"] = {"kind": "ragged", "rows": smalltalk_examples(encode, max_len=256)}
        except Exception:
            pass
    return sets


def smalltalk_examples(encode, max_len: int = 512) -> list:
    """Every (question, answer) of sham_chat.SMALLTALK, in a fixed order: who are you, greetings, how are you, thanks, goodbye, what can you do. The same rows train the line
    (a small cycled group) and measure it (`target:identity`): Sham must answer these the same way every time, so learning them by heart is the point."""
    from sham_chat import SMALLTALK, build_chat_example
    rows = []
    for questions, answers, fixed in SMALLTALK:
        for i, q in enumerate(questions):
            a = fixed.get(q) or answers[i % len(answers)]
            rows.append(build_chat_example(encode(q), encode(a), max_len=max_len))
    return rows


def date_examples(encode, n: int = 240, seed: int = 0, max_len: int = 512) -> list:
    """Questions about the date answered from the date line in front of them, on random days. The served chat puts that line before a date question; the line had never been
    trained on it (live 2026-12-28: «ماهو تاريخ اليوم» was answered with scattered words although the date was in its context)."""
    from sham_chat import build_date_example
    rng = random.Random(seed)
    return [build_date_example(encode, rng) for _ in range(n)]


# ---------------------------------------------------------------------------------------------------------------------------------------------- our own other lines as donors
def donor_round(line, donor_path, sets: dict, deadline: float, log=print) -> tuple[dict, dict]:
    """Take another of OUR checkpoints apart and measure its pieces against the line. -> (the donor's tensors of the line's shape, decompose_merge's result).
    2026-12-28: Sham 1's self-development (sham-self-update-auto) writes into sham-merged-checkpoint, which nothing serves; measured there the served line is better
    everywhere but Arabic web text, so only what measures better may cross, never the whole."""
    from checkpoint import load_checkpoint
    donor, step, _ = load_checkpoint(donor_path, map_location="cpu")
    own = line.state_dict()
    state = {k: v.detach().cpu() for k, v in donor.state_dict().items() if k in own and tuple(v.shape) == tuple(own[k].shape)}
    log(f"donor line step {step:,}: {len(state)} of {len(own)} tensors fit")
    if not state:
        return state, {"decision": "no-change", "reason": "no tensor of the donor fits the line", "spec": {}}
    return state, decompose_merge(line, state, sets, alphas=(0.1, 0.25), deadline=deadline, hard_deadline=deadline, log=log)


# ---------------------------------------------------------------------------------------------------------------------------------------------- the round
def decompose_merge(live, cand_state: dict[str, torch.Tensor], sets: dict[str, dict], alphas=(0.5, 1.0), family_wise: float = 0.05, min_gain: float = 2e-4,
                    max_pieces: int = 24, max_repairs: int = 6, guard_slack: float = 0.0, deadline: float | None = None, hard_deadline: float | None = None, log=print) -> dict:
    """Take the trained copy (`cand_state`) apart, measure each piece against `live` (the line as it was), repair, and return the decision. `live` is left EXACTLY as it was;
    apply `result["spec"]` with `Blender(live, cand_state).blend(spec); .keep()` to make the merge. {"decision": "candidate"|"no-change", "reason", "spec": {key: alpha}, ...}
    `deadline` ends the scan; `hard_deadline` ends every later stage too (2026-12-11: the confirm / final / guard / repair stages had no clock, so a CPU session could run past Kaggle's
    12 h limit and be killed before it published anything). Past `hard_deadline` the confirmation keeps what it has, and the final and repair stages answer "no-change"."""

    def out_of_time() -> bool:
        return hard_deadline is not None and time.time() > hard_deadline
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
        if (deadline is not None and time.time() > deadline) or out_of_time():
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
        res["reason"] = "no (piece, strength) was BETTER on the scan slice" + (" (time ran out)" if cut_short else "")
        return res
    confirmed: dict[str, float] = {}
    for label, v in ranked:                                       # winner's-curse guard: again, alone, on windows the selection never saw
        if out_of_time():
            log(f"confirm: time ran out after {len(confirmed)} confirmed piece(s)")
            cut_short = True
            break
        if verdict(evaluate({m: v["alpha"] for m in pieces[label]}, "confirm"), len(ranked), family_wise, min_gain) == "BETTER":
            confirmed[label] = v["alpha"]
    res["confirmed"] = dict(confirmed)
    if not confirmed:
        res["reason"] = "time ran out before a piece was confirmed" if out_of_time() else "nothing replicated on the confirmation slice (the scan wins were selection noise)"
        return res
    spec: dict[Key, float] = {}
    for label, a in confirmed.items():                            # the most significant piece first; a component keeps the strength of the first piece that named it
        for m in pieces[label]:
            spec.setdefault(m, a)
    guards = [n for n in sets if n.startswith("guard:")]
    worst = None
    for attempt in range(max_repairs + 1):
        if out_of_time():
            res["reason"] = "time ran out before the final and guard checks finished (the session limit comes first)"
            return res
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


def self_improve(model, tokenizer, holdout_rows: list, progress: dict, seed: int, device: str, seconds_left: float, log=print) -> list[str]:
    """What the old chat stage did after training and this line had dropped (found 2026-12-30): Sham learns from its OWN attempts (best against worst, sham_reward),
    from problems whose answer can be checked (sham_grpo, asleep until it solves enough of them), and measures whether it now repairs a damaged draft (sham_correct).
    Each round is kept only if the held-out dialogue loss goes down; after that the publish gate judges the whole copy as before."""
    reports: list[str] = []
    if seconds_left < 3600 or not holdout_rows:
        return ["self-improvement skipped: less than an hour left in this session"]

    def gate(m) -> float:
        was = m.training
        m.eval()
        try:
            return float(ragged_losses(m, holdout_rows[:48]).mean())
        finally:
            m.train(was)

    try:
        from sham_chat import load_arabic_dialogues
        qa, _ = load_arabic_dialogues(dict(progress), 48 if device != "cpu" else 16)      # a copy of the cursor: these rows are not consumed
        from sham_reward import guarded_self_reward
        reports.append(guarded_self_reward(model, tokenizer, qa, device, gate_fn=gate))
    except Exception as exc:  # noqa: BLE001 - one method failing must not cost the session its training
        reports.append(f"self-reward failed: {type(exc).__name__}: {str(exc)[:160]}")
    try:
        from sham_grpo import guarded_grpo
        reports.append(guarded_grpo(model, tokenizer, device, gate_fn=gate, seed=seed))
    except Exception as exc:  # noqa: BLE001
        reports.append(f"verified reasoning failed: {type(exc).__name__}: {str(exc)[:160]}")
    try:
        from sham_correct import format_gain, revision_gain
        held = [(q, a) for q, a in (qa or [])][:16]
        reports.append(format_gain(revision_gain(model, tokenizer.encode, held, device, seed=seed)))
    except Exception as exc:  # noqa: BLE001
        reports.append(f"self-correction measure failed: {type(exc).__name__}: {str(exc)[:160]}")
    for r in reports:
        log(r)
    return reports


_PEOPLE = {"name": ("سالم", "ليلى", "عمر", "هدى", "يزن", "رنا", "كريم", "سمر"), "city": ("دمشق", "حلب", "حمص", "اللاذقية", "حماة", "درعا", "طرطوس"),
           "age": ("19", "24", "31", "38", "45", "57"), "job": ("مهندسا", "معلما", "طبيبا", "نجارا", "محاسبا", "سائقا"), "likes": ("القراءة", "السباحة", "الرسم", "الطبخ", "الشطرنج")}


def memory_examples(encode, n: int = 300, seed: int = 0, max_len: int = 512) -> list:
    """Answering from what Sham REMEMBERS, in exactly the layout it is served: the facts line as a first turn, «حسناً، سأتذكّر ذلك.», then the question
    (sham_memory.memory_answer). Until 2026-12-30 no lesson showed that block, so a remembered fact stood in front of a model that had never read one."""
    from sham_chat import build_multiturn_example
    from sham_memory import _FACT_META, facts_line
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        keys = rng.sample(sorted(_PEOPLE), rng.randint(1, 3))
        facts = {k: rng.choice(_PEOPLE[k]) for k in sorted(keys, key=list(_FACT_META).index)}
        asked = rng.choice(list(facts))
        question, answer, _label = _FACT_META[asked]
        turns = [(encode(facts_line(facts)), encode("حسناً، سأتذكّر ذلك.")), (encode(question), encode(answer.format(v=facts[asked])))]
        rows.append(build_multiturn_example(turns, max_len=max_len))
    return rows


MEMORISED_LOSS = 0.05


def whole_copy_check(live, cand_state: dict[str, torch.Tensor], sets: dict[str, dict], final_windows: int = 64, guard_windows: int = 32, tolerance: float = 0.01,
                     deadline: float | None = None, chat_gain: float | None = None, chat_tolerance: float | None = None, log=print) -> dict:
    """The fast first check (owner 2026-12-12: «منذ خمس شهور نقوم بتدريب شام 1 ... دون تقدم حقيقي»). The take-apart merge measures every piece of the copy on hundreds of
    windows; on Kaggle's CPU it never finished: session 2026-12-11 trained 412 steps for 8.4 h, then the merge ran 2.7 h and ended on «time ran out before the final and guard
    checks finished», so the session's training was dropped, like the sessions before it. Here the WHOLE copy is measured once against the line on a slice of the frozen
    yardstick and of every guard (minutes on a CPU). It passes when no mean loss is worse than the line's by more than `tolerance` (the yardstick) or 3 x `tolerance` (a
    guard, fewer windows). -> the same shape as decompose_merge: {"decision": "candidate"|"no-change", "reason", "spec": {key: 1.0 for every piece}, "checks"}.

    2026-12-27 (owner: «من انت» is answered with unrelated words): the yardstick is Wikipedia text, so the line only ever moved toward better Wikipedia loss, and a copy that learnt to
    answer (dialogue, identity) but lost 1% on Wikipedia was refused. Now the chat sets lead: when the copy is better on the dialogue and identity sets by at least `chat_gain`
    (relative, on average, neither of them worse), Wikipedia and the other guards may be worse by up to `chat_tolerance`. SHAM_GATE=wiki restores the old rule."""
    import os
    chat_first = os.environ.get("SHAM_GATE", "chat").strip().lower() != "wiki"
    chat_gain = float(os.environ.get("SHAM_CHAT_GAIN", "0.02")) if chat_gain is None else chat_gain
    chat_tolerance = float(os.environ.get("SHAM_CHAT_TOLERANCE", "0.03")) if chat_tolerance is None else chat_tolerance
    bl = Blender(live, cand_state)
    spec = {k: 1.0 for k, names in bl.groups.items() if any(n in cand_state for n in names)}
    res: dict = {"decision": "no-change", "reason": "", "spec": {}, "checks": {}, "final": {}, "guards": {}, "repaired": [], "gate": "chat" if chat_first else "wiki"}
    names = (["final"] if "final" in sets else []) + sorted(g for g in sets if g.startswith("guard:")) + sorted(g for g in sets if g.startswith("target:"))
    if not [n for n in names if not n.startswith("target:")]:
        res["reason"] = "no frozen set to measure"
        return res
    for name in names:
        if deadline is not None and time.time() > deadline:
            res["reason"] = f"the whole-copy check ran out of time at {name}"
            return res
        st = sets[name]
        cut = final_windows if name == "final" else (None if name.startswith("target:") else guard_windows)        # a target set is measured whole
        sub = {"kind": "fixed", "windows": st["windows"][:cut]} if st["kind"] == "fixed" else {"kind": "ragged", "rows": list(st["rows"])[:cut]}
        base = float(set_losses(live, sub).mean())
        bl.blend(spec)
        try:
            cand = float(set_losses(live, sub).mean())
        finally:
            bl.restore()
        rel = (cand - base) / max(abs(base), 1e-6)
        if name.startswith("target:") and max(base, cand) <= MEMORISED_LOSS:
            rel = 0.0           # both already say these rows by heart: a move from 0.00025 to 0.0058 read as +2223% and no copy could lead (measured 2026-12-30, step 142056)
        res["checks"][name] = {"line": round(base, 5), "copy": round(cand, 5), "relative": round(rel, 5)}
        log(f"whole copy vs line on {name}: {base:.4f} -> {cand:.4f} ({rel:+.2%})")
    chat = [res["checks"][n]["relative"] for n in ("guard:dialogue", "target:identity") if n in res["checks"]]
    d_rel = res["checks"].get("guard:dialogue", {}).get("relative")
    chat_better = (bool(chat) and max(chat) <= 0.0 and sum(chat) / len(chat) <= -chat_gain
                   and (d_rel is None or d_rel <= -chat_gain / 2))           # the held-out dialogues must improve too: the identity rows alone (trained on) cannot lead
    res["chat_relative"] = round(sum(chat) / len(chat), 5) if chat else None
    lead = chat_first and chat_better
    for name in names:
        if name.startswith("target:"):
            continue
        rel = res["checks"][name]["relative"]
        if name == "guard:dialogue" and lead:
            continue                                              # already better: it is part of what leads
        lim = chat_tolerance if lead else (tolerance if name == "final" else 3 * tolerance)
        if rel > lim:
            why = f"the whole copy is worse on {name} ({rel:+.2%})"
            if chat and not lead:
                why += f"; the chat sets moved {res['chat_relative']:+.2%}, not enough to lead (needs {-chat_gain:+.2%} on average, held-out dialogue {-chat_gain / 2:+.2%}, neither worse)" if chat_first else ""
            res["reason"] = why
            return res
    res.update(decision="candidate", spec=spec, final=res["checks"].get("final", {}), guards={k: v for k, v in res["checks"].items() if k != "final"},
               reason=f"the copy answers better (chat sets {res['chat_relative']:+.2%}) and holds Wikipedia and every guard within {chat_tolerance:.0%}" if lead
               else "the whole copy is no worse than the line on the frozen yardstick and every guard")
    return res


def apply_spec(live, cand_state: dict[str, torch.Tensor], spec: dict[Key, float]) -> None:
    """Make a passed spec the line's weights for good."""
    bl = Blender(live, cand_state)
    bl.blend(spec)
    bl.keep()


# ---------------------------------------------------------------------------------------------------------------------------------------------- the mixture
def mix_groups(groups: dict[str, tuple[list, float]], total: int, seed: int = 0, log=print) -> list:
    """`groups`: {name: (batches, share)}. -> `total` batches in which each group has its share (shares are normalised over the groups that exist). A small group is cycled (reshuffled)
    until it fills its share, so a session of any length keeps the whole mixture to the end instead of running out of the small groups first."""
    live = {k: (b, w) for k, (b, w) in groups.items() if b and w > 0}
    if not live:
        return []
    z = sum(w for _, w in live.values())
    rng = random.Random(seed)
    exact = {name: total * w / z for name, (_, w) in live.items()}
    needs = {name: max(1, int(x)) for name, x in exact.items()}
    for name in sorted(exact, key=lambda n: exact[n] - int(exact[n]), reverse=True):        # largest remainder: the counts add up to `total` (rounding each lost one)
        if sum(needs.values()) >= total:
            break
        needs[name] += 1
    pools = []
    for name, (batches, w) in live.items():
        need = needs[name]
        pool: list = []
        while len(pool) < need:
            chunk = list(batches)
            rng.shuffle(chunk)
            pool += chunk
        pools.append((name, pool[:need]))
    from sham_chat import interleave
    biggest = max(len(p) for _, p in pools)
    mixed = interleave([p for _, p in pools], [len(p) / biggest for _, p in pools], seed=seed)     # weights are items per round (<= 1): every group is spread over the whole session
    log("mixture of %d batches: %s" % (len(mixed), ", ".join(f"{n} {len(p):,}" for n, p in pools)))
    return mixed


def _shaped_rows(tokenizer, image_tokenizer, ds, rng: random.Random, every: int = 4) -> list:
    from PIL import Image
    from model import image_token_id_to_vocab_id
    from sham_chat import build_media_chat_examples
    from sham_shapes import SHAPES
    g, px = image_tokenizer.cfg.latent_grid_size, image_tokenizer.cfg.downsample_factor
    out: list = []
    for n, i in enumerate(range(0, len(ds.entries), every)):
        path, caption = ds.entries[i]
        label, _words, grid = SHAPES[n % len(SHAPES)]
        h, w = grid(g)
        try:
            im = Image.open(path).convert("RGB")
            # cropped to the shape, never squashed into it
            scale = max(w * px / im.width, h * px / im.height)
            im = im.resize((max(w * px, round(im.width * scale)), max(h * px, round(im.height * scale))), Image.BICUBIC)
            left, top = (im.width - w * px) // 2, (im.height - h * px) // 2
            im = im.crop((left, top, left + w * px, top + h * px))
        except OSError:
            continue
        t = torch.frombuffer(bytearray(im.tobytes()), dtype=torch.uint8).view(h * px, w * px, 3).permute(2, 0, 1).float() / 127.5 - 1.0
        with torch.no_grad():
            codes = image_token_id_to_vocab_id(image_tokenizer.encode(t.unsqueeze(0)).view(-1)).tolist()
        out += build_media_chat_examples(tokenizer.encode, f"{label}: {caption}", codes, "image", rng)[1:]     # asked for, then drawn
    return out


def build_media_examples(tokenizer, image_tokenizer, audio_tokenizer, rng: random.Random, start_step: int, max_media: int = 600, max_videos: int = 60, keyframes: int = 2,
                         workdir: str = "/kaggle/working", log=print) -> tuple[list, list, list]:
    """Pictures and sounds inside the dialogue, and video with its sound (the code of the old chat stage, now inside the one line). -> (image+audio examples, video examples, held-out
    image+audio examples). The media tokenizers are the ones saved with the line (never retrained here), so every media row keeps meaning the same pictures and sounds."""
    import json
    import soundfile as sf
    from PIL import Image
    from dataset import AudioTranscriptDataset, AudioMultimodalCollator, ImageCaptionDataset, MultimodalCollator
    from model import image_token_id_to_vocab_id
    from sham_chat import build_media_chat_examples, build_video_chat_examples, split_holdout
    from sham_data_sources import Ledger, collect
    from sham_media_link import collect_fixed_pairs, data_report

    size = image_tokenizer.cfg.image_size
    media: list = []
    chat_ledgers = {k: Ledger.load(k, name=f"chat_{k}") for k in ("image", "audio")}
    collect_fixed_pairs(("image", "audio"), chat_ledgers, image_size=size)
    for kind in ("image", "audio"):
        ledger = chat_ledgers[kind]
        manifest, stats = collect(kind, f"{workdir}/corpus/{kind}", max_media, ledger, image_size=size)
        ledger.save(f"{workdir}/checkpoints")
        try:
            import sham_media_shards
            manifest = sham_media_shards.with_factory(kind, manifest, f"{workdir}/corpus/{kind}_factory", k=1, limit=1_500) or manifest
        except Exception as exc:
            log(f"media factory skipped ({type(exc).__name__})")
        if kind == "image":
            ds = ImageCaptionDataset(manifest, image_size=size)
            encode = MultimodalCollator(tokenizer, image_tokenizer).encode_batch_images
        else:
            ds = AudioTranscriptDataset(manifest, n_mels=audio_tokenizer.cfg.n_mels, segment_frames=audio_tokenizer.cfg.segment_frames, max_segments=4)
            encode = AudioMultimodalCollator(tokenizer, audio_tokenizer).encode_batch_audio
        data_report("image" if kind == "image" else "audio", stats, ds)
        for s in range(0, len(ds), 16):
            items = [ds[i] for i in range(s, min(s + 16, len(ds)))]
            with torch.no_grad():
                ids = encode(items)
            for (caption, _), m in zip(items, ids):
                media += build_media_chat_examples(tokenizer.encode, caption, m.tolist(), kind, rng)
        if kind == "image":                                                  # other sizes of the same pictures (sham_shapes.py): every fourth, in turn
            try:
                media += _shaped_rows(tokenizer, image_tokenizer, ds, rng)
            except Exception as exc:                            # noqa: BLE001 - shapes never cost the session its pictures
                log(f"picture shapes skipped ({type(exc).__name__}: {str(exc)[:120]})")
    media, held = split_holdout(media, seed=start_step + 1)
    log(f"image/sound in dialogue: {len(media):,} (+{len(held)} held out)")

    def frame_tensor(path):
        im = Image.open(path).convert("RGB").resize((size, size))
        return torch.tensor(list(im.getdata()), dtype=torch.float32).view(size, size, 3).permute(2, 0, 1) / 127.5 - 1.0

    video: list = []
    try:
        vledger = Ledger.load("video", name="chat_video")
        vmanifest, _ = collect("video", f"{workdir}/corpus/videos", max_videos, vledger, image_size=size, num_frames=8)
        vledger.save(f"{workdir}/checkpoints")
        vroot = Path(vmanifest).parent
        for line in open(vmanifest, encoding="utf-8"):
            rec = json.loads(line)
            paths = rec["frames"]
            picks = [paths[round(i * (len(paths) - 1) / max(keyframes - 1, 1))] for i in range(keyframes)]
            with torch.no_grad():
                frames = torch.stack([frame_tensor(vroot / p) for p in picks])
                grids = image_tokenizer.encode(frames)
                frame_ids = image_token_id_to_vocab_id(grids.view(len(picks), -1)).tolist()
                audio_ids = None
                if rec.get("audio"):
                    wave, sr = sf.read(str(vroot / rec["audio"]), dtype="float32", always_2d=False)
                    wave = torch.from_numpy(wave.mean(axis=1) if wave.ndim > 1 else wave)
                    from sham_media_codec import audio_vocab_ids
                    audio_ids = audio_vocab_ids(audio_tokenizer, wave, sr, max_segments=3)
            video += build_video_chat_examples(tokenizer.encode, rec["caption"], frame_ids, audio_ids, rng)
    except Exception as exc:                                    # video never stops the rest of the session
        log(f"video skipped this session: {type(exc).__name__}: {str(exc)[:120]}")
    if len(video) >= 8:                                     # a few clips are never trained on: a merge that breaks video shows on them
        video, held_video = split_holdout(video, seed=start_step + 2)
        held = held[:40] + held_video[:8]
    log(f"video in dialogue: {len(video):,}")
    return media, video, held


# the target share of each group of the one mixture (normalised over the groups that exist this session)
# 2026-12-23 (owner: «200k steps and it is the same»): the live eval of the served line (workflow sham1-eval) answers «what is the capital of France» with «Egypt» and writes fluent but empty Arabic:
# it has the FORMATS (chat, tools, search, media tags) and not the KNOWLEDGE. Only 28% of the batches were plain text, the rest teaching formats to a 165M model that had read about 0.4B tokens of
# real text in all. Text is now 60%; every other direction stays in the one mixture, smaller (a direction is never dropped). MIX_SHARES_OLD is the previous mix.
MIX_SHARES_OLD = {"text": 0.28, "dialogue": 0.24, "media": 0.08, "video": 0.04, "search": 0.06, "correction": 0.04, "reasoning": 0.07, "tools": 0.10, "rag": 0.05, "media_text": 0.0}
MIX_SHARES = {"text": 0.47, "crawl": 0.08, "dialogue": 0.14, "smalltalk": 0.02, "media": 0.04, "video": 0.02, "search": 0.03, "correction": 0.02, "reasoning": 0.05, "tools": 0.06, "rag": 0.04, "recall": 0.03, "media_text": 0.0}
# 2026-12-27 (owner: «من انت» is answered with unrelated words): the one line never trained sham_chat.SMALLTALK (who are you, greetings, thanks); only the retired sham_live path did.
# The published line's own answer to «من أنت؟» was «أنتَ كاتِبٌ فاعلُكُمْ ...» (sham1-eval 2026-12-23). The group is small and cycled, so the identity answers are learnt by heart.
# 2026-12-24 (owner's screenshot: «مرحبا كيف حالك» -> «البرازيل.»): the line already trains on dialogues, conversations, corrections, search, reasoning, tools and references, but at 14% + 22% of
# the batches, and a CPU session does only ~240 steps (about 2M tokens): too few chat examples to learn even the reply format. On CPU, pre-training text teaches almost nothing in that time and
# instruction/tool examples teach visibly, so a CPU session runs the CHAT mix (SHAM_MIX=chat, chosen by the notebook from the device; SHAM_MIX=pretrain forces the old one); a GPU session keeps the text-heavy mix.
# Measured 2026-12-31 (candidate 140769): with text + crawl at 19% the copy was 7.9% better on dialogue and 3-7% WORSE on every text yardstick, so the gate refused it and
# almost none of the session reached the line. General text is now replayed at 35%, the rise in Wikipedia-like text only: the crawl stays at 4% (measured the same day: over
# 90% of the GitHub collector's documents are Crossref abstracts and Hacker News comments).
MIX_SHARES_CHAT = {"text": 0.31, "crawl": 0.04, "dialogue": 0.30, "smalltalk": 0.03, "media": 0.03, "video": 0.01, "search": 0.04, "correction": 0.03, "reasoning": 0.06, "tools": 0.09, "rag": 0.04, "recall": 0.02, "media_text": 0.0}
PRETRAIN_SHARES = dict(MIX_SHARES)


# What the project's own crawlers collect (GitHub code and documentation, web pages): published as `sham-crawl-*-corpus` datasets and, until 2026-12-28, read by none of Sham 1's line
CRAWL_EXTRA = ("sham-crawl-corpus",)
CRAWL_MAX_BYTES = 30_000_000          # per session, a different slice each time: the whole corpus is hundreds of megabytes
CRAWL_MAX_WINDOWS = 4000


def crawl_texts(seed: int, max_bytes: int = CRAWL_MAX_BYTES, names=None, fetch=None, log=print) -> list[str]:
    """Documents of the crawl corpora, a fresh random slice per session, up to `max_bytes`. A corpus that cannot be fetched is skipped."""
    from pathlib import Path
    if names is None or fetch is None:
        from sham_inputs import crawl_dataset_names, fetch_dataset
        fetch = fetch or fetch_dataset
        if names is None:
            try:
                names = crawl_dataset_names()["corpora"]
            except Exception as exc:  # noqa: BLE001
                log(f"crawl corpora not listed ({type(exc).__name__})")
                names = []
            names = sorted(set(names) | set(CRAWL_EXTRA))
    files = []
    for name in names:
        try:
            root = fetch(name)
        except Exception as exc:  # noqa: BLE001
            log(f"crawl corpus {name} skipped ({type(exc).__name__})")
            continue
        if root:
            files += sorted(str(p) for p in Path(root).rglob("*.txt"))
    random.Random(seed).shuffle(files)
    docs, used = [], 0
    for f in files:
        if used >= max_bytes:
            break
        try:
            text = Path(f).read_text(encoding="utf-8", errors="ignore")[: max_bytes - used]
        except OSError:
            continue
        used += len(text.encode("utf-8"))
        docs += [d for d in text.split("\n\n") if d.strip()]
    docs, dropped = sham_clean.clean_documents(docs)
    log(f"crawled documents: {len(docs):,} kept ({used / 1e6:.1f} MB from {len(files):,} files), dropped {dropped}")
    return docs


BANK_URL = "https://github.com/jonsnow-org/Ttbik/releases/download/sham-bank/bank.tar.gz"


def bank_texts(seed: int, max_bytes: int, folder=None, log=print) -> list[str]:
    """Passages of the central knowledge bank (sham_bank.py: what the crawlers and notebooks collected, cleaned and de-duplicated) for TRAINING, a different random
    draw each session (owner 2027-01-02: the bank trains, it is not only searched). Nothing is written back to the bank."""
    import tarfile
    import tempfile
    import urllib.request
    import zlib
    from pathlib import Path

    import numpy as np
    if folder is None:
        folder = Path(tempfile.mkdtemp())
        archive = folder / "bank.tar.gz"
        urllib.request.urlretrieve(BANK_URL, archive)
        with tarfile.open(archive) as tar:
            for member in tar:
                name = member.name.rsplit("/", 1)[-1]
                if name in ("chunks.bin", "chunks.off.npy") and member.isfile():
                    (folder / name).write_bytes(tar.extractfile(member).read())
        archive.unlink()
    folder = Path(folder)
    off = np.load(folder / "chunks.off.npy")
    blob = np.memmap(folder / "chunks.bin", dtype=np.uint8, mode="r")
    order = list(range(len(off) - 1))
    random.Random(seed).shuffle(order)
    docs, used = [], 0
    for i in order:
        if used >= max_bytes:
            break
        text = zlib.decompress(bytes(blob[off[i]:off[i + 1]])).decode("utf-8")
        used += len(text.encode("utf-8"))
        docs.append(text)
    docs, dropped = sham_clean.clean_documents(docs)
    log(f"knowledge bank passages: {len(docs):,} kept of {len(off) - 1:,} ({used / 1e6:.1f} MB), dropped {dropped}")
    return docs


def crawl_batches(encode, docs: list, batch: int, max_len: int = 512, max_windows: int = CRAWL_MAX_WINDOWS) -> list:
    """Plain-text windows of `max_len` tokens from the crawled documents, stacked `batch` at a time (the shape of the text group)."""
    stream, windows = [], []
    for d in docs:
        stream += encode(d)
        while len(stream) >= max_len and len(windows) < max_windows:
            windows.append(stream[:max_len])
            stream = stream[max_len:]
        if len(windows) >= max_windows:
            break
    return [torch.tensor(windows[i:i + batch], dtype=torch.long) for i in range(0, len(windows) - batch + 1, batch)]


def active_shares() -> dict:
    import os
    return dict(MIX_SHARES_CHAT) if os.environ.get("SHAM_MIX", "pretrain").strip().lower() == "chat" else dict(PRETRAIN_SHARES)



TOOL_WINDOW = 1024
RECALL_WINDOW = 2048


def recall_batches(text_batches: list, rng: random.Random, n: int, budget: int = RECALL_WINDOW) -> list:
    """Looking back far: a passage sits somewhere in `budget` tokens of real text and the model must continue it when its first half comes again
    (sham_longctx_train.build_recall_example, built 2026-10-11 for the live trainer and never part of this line). One example a batch: memory grows with length squared."""
    from sham_chat import batch_examples
    from sham_longctx_train import build_recall_example
    from model import SpecialTokens
    need = budget - 1                                   # one place for BOS
    stream = [int(t) for b in text_batches for t in b.flatten().tolist()]
    docs = [stream[i:i + need + 256] for i in range(0, len(stream) - need - 255, need + 256)]
    examples = []
    for i in range(n if docs else 0):
        ids, labels = build_recall_example(docs[i % len(docs)], rng, need)
        examples.append(([SpecialTokens.BOS] + ids, [-100] + labels))
    return batch_examples(examples, 1, seed=rng.randrange(1 << 30)) if examples else []


def data_scale(total: int) -> int:
    """How many times more data a session loads when it will take many steps (GPU: about 17,000, which read the same 6,000 dialogues three times over). The sources are far
    larger than any session, and their cursors move on, so loading more means fresher material, never less."""
    return max(1, min(6, total // 3000))


def build_mix(tokenizer, progress: dict, start_step: int, text_batches: list, total: int, max_len: int = 512, chat_batch: int = 8, n_dialogues: int = 6000,
              n_conversations: int = 1500, n_search: int = 1500, media=None, log=print) -> tuple[list, list, dict]:
    """-> (`total` mixed batches, held-out dialogue rows, progress). EVERYTHING the old chat stage trained, in the one line: plain text windows, every dialogue source (Arabic, code, maths,
    general), many-turn conversations, self-correction pairs, search-then-answer, step-by-step reasoning, tool calls (every tool of Sham's registry), reading references (RAG), and, when
    `media=(image_tokenizer, audio_tokenizer)` is given, pictures, sounds and video inside the dialogue."""
    from sham_chat import (batch_examples, build_chat_example, build_search_example, load_arabic_dialogues, load_wiki_articles, split_holdout)
    wide = data_scale(total)
    n_dialogues, n_conversations, n_search = n_dialogues * wide, n_conversations * wide, n_search * wide
    S = active_shares()
    enc = tokenizer.encode
    rng = random.Random(start_step)
    groups: dict[str, tuple[list, float]] = {"text": (text_batches, S["text"])}
    dialogues, progress = load_arabic_dialogues(progress, n_dialogues)
    train_d, hold_d = split_holdout(dialogues, seed=start_step)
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
    groups["dialogue"] = (batch_examples(examples, chat_batch, seed=start_step), S["dialogue"])
    try:
        st = smalltalk_examples(enc, max_len=max_len) + date_examples(enc, seed=start_step + 9, max_len=max_len)
        try:
            st += memory_examples(enc, seed=start_step + 12, max_len=max_len)
        except Exception as exc:
            log(f"memory lessons skipped ({type(exc).__name__})")
        groups["smalltalk"] = (batch_examples(st, chat_batch, seed=start_step + 8), S.get("smalltalk", 0.0))
        log(f"identity / greeting / date exchanges: {len(st):,}")
    except Exception as exc:
        log(f"identity / greeting exchanges skipped ({type(exc).__name__})")
    try:
        from sham_correct import correction_examples
        corr = correction_examples(enc, train_d, share=0.25, seed=start_step, max_len=max_len)
        groups["correction"] = (batch_examples(corr, chat_batch, seed=start_step + 4), S["correction"])
        log(f"self-correction pairs: {len(corr):,}")
    except Exception as exc:
        log(f"self-correction skipped ({type(exc).__name__})")
    articles: list = []
    try:
        skip = int(progress.get("search_skip", 0))
        articles = load_wiki_articles(n_search, skip)
        progress["search_skip"] = skip + len(articles)
        search = [x for x in (build_search_example(enc, title, text, rng) for title, text in articles) if x and len(x[0]) <= max_len]
        groups["search"] = (batch_examples(search, 4, seed=start_step + 3), S["search"])
        log(f"search-then-answer examples: {len(search):,}")
    except Exception as exc:
        log(f"search examples skipped ({type(exc).__name__})")
    try:
        from sham_reasoning_data import reasoning_examples, share as reasoning_share
        rs = reasoning_share()
        groups["reasoning"] = (batch_examples(reasoning_examples(enc, 2400, seed=start_step + 5, max_len=min(384, max_len)), chat_batch, seed=start_step + 5), S["reasoning"] if rs > 0 else S["reasoning"] * 0.5)
        log("step-by-step reasoning data ready")
    except Exception as exc:
        log(f"reasoning data skipped ({type(exc).__name__})")
    try:
        groups["recall"] = (recall_batches(text_batches, random.Random(start_step + 11), 400 * wide), S.get("recall", 0.0))
        log(f"long look-back batches ({RECALL_WINDOW} tokens): {len(groups['recall'][0]):,}")
    except Exception as exc:
        log(f"long look-back data skipped ({type(exc).__name__}: {str(exc)[:120]})")
    try:
        from sham_tools_data import tool_batches
        # Tool turns are longer than the line's 512-token window: measured 2026-12-30 with Sham 1's own tokenizer, only 56% fit 512 (the rest were thrown away)
        # and all fit 1024. The line's model takes 8192 positions, so this group alone is trained longer, in half-size batches (memory 2.6 GB a step on CPU).
        groups["tools"] = (tool_batches(enc, random.Random(start_step + 6), 900 * wide, max(1, chat_batch // 2), max_len=max(max_len, TOOL_WINDOW)), S["tools"])
        log(f"tool-call batches: {len(groups['tools'][0]):,}")
    except Exception as exc:
        log(f"tool-call data skipped ({type(exc).__name__})")
    try:
        from sham_rag_data import rag_batches
        groups["rag"] = (rag_batches(enc, articles, random.Random(start_step + 7), 400, 4, max_len=max_len), S["rag"])
    except Exception as exc:
        log(f"reading-references data skipped ({type(exc).__name__})")
    try:
        crawled = crawl_batches(enc, crawl_texts(start_step + 10, max_bytes=CRAWL_MAX_BYTES * wide, log=log), chat_batch, max_len=max_len, max_windows=CRAWL_MAX_WINDOWS * wide) if S.get("crawl", 0) > 0 else []
        if crawled:
            groups["crawl"] = (crawled, S["crawl"])
        log(f"crawled code / web batches: {len(crawled):,}")
        if S.get("crawl", 0) > 0:
            try:                                  # the bank's passages train too, a third as many again, inside the crawl share
                banked = crawl_batches(enc, bank_texts(start_step + 13, CRAWL_MAX_BYTES * wide // 3, log=log), chat_batch, max_len=max_len, max_windows=CRAWL_MAX_WINDOWS * wide // 3)
                groups["crawl"] = (crawled + banked, S["crawl"])
                log(f"knowledge bank batches: {len(banked):,}")
            except Exception as exc:              # noqa: BLE001 - a bank that cannot be read leaves the crawl group as it was
                log(f"knowledge bank skipped this session ({type(exc).__name__}: {str(exc)[:120]})")
    except Exception as exc:
        log(f"crawled data skipped this session ({type(exc).__name__}: {str(exc)[:120]})")
    held_media: list = []
    if media:
        try:
            m_ex, v_ex, held_media = build_media_examples(tokenizer, media[0], media[1], rng, start_step, log=log)
            if m_ex:
                groups["media"] = (batch_examples(m_ex, 4, seed=start_step + 1), S["media"])
            if v_ex:
                groups["video"] = (batch_examples(v_ex, 2, seed=start_step + 2), S["video"])
        except Exception as exc:
            log(f"media in dialogue skipped this session: {type(exc).__name__}: {str(exc)[:160]}")
    from sham_isolation import fingerprints, isolate
    groups = isolate(groups, fingerprints(), log=log)                                   # never train on the windows that judge the merge
    mixed = mix_groups(groups, total, seed=start_step, log=log)
    return mixed, holdout_rows + held_media[:48], progress
