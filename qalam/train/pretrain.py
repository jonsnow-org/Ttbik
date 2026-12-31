"""Qalam pre-training on a free CPU runner, in resumable slices (owner's order 2026-12-07: begin training Qalam slowly on GitHub).

One run = one slice: it restores the state (tokenizer, weights, optimizer, step) from QALAM_STATE, trains until its time budget is spent, evaluates the held-out loss on a fixed schedule,
saves an atomic checkpoint with lineage (qalam.checkpoint), appends one line per evaluation to progress.jsonl, and stops. The next run goes on from the saved step, so a 6-hour runner limit never
loses work and the learning-rate curve follows the GLOBAL step. Nothing here reads a secret or a commercial model's output (qalam.data.admit refuses them). Which configuration trains is fixed by the
architecture hash (config.FROZEN_HASH); a changed architecture refuses to resume.

  QALAM_STATE       directory that survives between runs (default qalam/artifacts/state)
  QALAM_SIZE        base | small (Qalam mini) | tiny (plumbing test)  default base
  QALAM_BUDGET_MIN  minutes this slice may train                     default 330
  QALAM_TOTAL_STEPS planned steps of the whole schedule              default 60000
  QALAM_ARTICLES    Wikipedia articles per language                  default 1500
  QALAM_SEQ / QALAM_BATCH                                           default 512 / 8
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import sys
import time
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "notebooks"))

from qalam import Qalam  # noqa: E402
from qalam.checkpoint import load_checkpoint, save_checkpoint  # noqa: E402
from qalam.config import FROZEN_HASH, ModelConfig, config_hash, small_config, tiny_config  # noqa: E402
from qalam.data import admit, dedup, leak_report, pack  # noqa: E402
from qalam.dataquality import Governor, assess  # noqa: E402
from qalam.tokenizer import QalamTokenizer  # noqa: E402
from qalam.training import joint_loss  # noqa: E402

STATE = Path(os.environ.get("QALAM_STATE", ROOT / "artifacts" / "state"))
SIZE = os.environ.get("QALAM_SIZE", "base")
BUDGET_S = float(os.environ.get("QALAM_BUDGET_MIN", "330")) * 60
TOTAL = int(os.environ.get("QALAM_TOTAL_STEPS", "60000"))
ARTICLES = int(os.environ.get("QALAM_ARTICLES", "1500"))
MAX_CHARS = int(os.environ.get("QALAM_MAX_CHARS", "6000"))     # an article is cut to its first MAX_CHARS characters: whole Wikipedia articles average ~19,000 and made the admission / de-duplication stage run for hours
SEQ = int(os.environ.get("QALAM_SEQ", "512"))
BATCH = int(os.environ.get("QALAM_BATCH", "8"))
LR = float(os.environ.get("QALAM_LR", "3e-4"))
EVAL_EVERY = int(os.environ.get("QALAM_EVAL_EVERY", "200"))
SAVE_EVERY = int(os.environ.get("QALAM_SAVE_EVERY", "200"))


_T0 = time.time()


def say(msg: str) -> None:
    """Every phase prints a timestamped line at once (the first slice ran 5 h 53 min and printed nothing: python buffered its output and `| tail` held the rest)."""
    print(f"[{time.time() - _T0:7.0f}s] {msg}", flush=True)


def config():
    return tiny_config() if SIZE == "tiny" else small_config() if SIZE == "small" else ModelConfig()


def tldm_weight(step: int) -> float:
    """3.0 early (the diffusion writer learns late), falling to 0.15 by 30% of the whole schedule."""
    return 3.0 + (0.15 - 3.0) * min(1.0, step / max(1, 0.3 * TOTAL))


def lr_at(step: int) -> float:
    warm = max(1, int(0.02 * TOTAL))
    if step < warm:
        return LR * (step + 1) / warm
    return LR * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, (step - warm) / max(1, TOTAL - warm)))))


def build_data(tok, cfg):
    """Wikipedia ar/en (CC-BY-SA-4.0, through the HF datasets server, cached under STATE/raw) plus this repository's own code; admitted, de-duplicated, held out by document hash with a leak check."""
    from _common import code_records, fetch_wikipedia  # noqa: PLC0415
    import _common  # noqa: PLC0415
    _common.ART = STATE
    raw = []
    if SIZE != "tiny":
        raw += fetch_wikipedia("ar", ARTICLES, cache=STATE / "raw") + fetch_wikipedia("en", ARTICLES, cache=STATE / "raw")
        import dataclasses  # noqa: PLC0415
        raw = [dataclasses.replace(r, text=r.text[:MAX_CHARS]) for r in raw]
        say(f"fetched {len(raw)} Wikipedia articles (cut to {MAX_CHARS} characters each)")
    if SIZE == "tiny":                                       # plumbing test: a fixed synthetic corpus, no files and no network
        from qalam.data import Record  # noqa: PLC0415
        words = ["alpha", "beta", "gamma", "delta", "kappa", "sigma", "omega", "lambda", "theta", "zeta"]
        rng = random.Random(7)
        raw += [Record(" ".join(rng.choice(words) for _ in range(80)) + f" doc{i}", f"synthetic/{i}", "owner_curated", "owner", "en") for i in range(60)]
    else:
        raw += code_records([ROOT.parent / "src", ROOT / "src"])
    ok = [r for r in raw if admit(r)[0]]
    say(f"admitted {len(ok)} of {len(raw)}")
    quality: dict = {}                                       # owner 2026-11-28: quality before quantity: Arabic / English / code rules with written reasons (qalam/dataquality.py)
    good = []
    for r in ok:
        v = assess(r.text)
        quality[v.domain] = quality.get(v.domain, 0) + 1
        if v.keep or SIZE == "tiny":
            good.append(r)
        else:
            for why in v.reasons[:1]:
                key = "dropped: " + "".join(c for c in why if not c.isdigit())[:60]
                quality[key] = quality.get(key, 0) + 1
    ok = good
    say(f"quality filter kept {len(ok)}")
    kept, _ = dedup(ok)
    say(f"de-duplicated to {len(kept)}")
    held = [r for r in kept if int(hashlib.sha256(r.source.encode()).hexdigest(), 16) % 20 == 0]
    if not held and len(kept) > 3:                          # a tiny corpus (the plumbing test): hold out the last documents so the evaluation still runs
        held = kept[-2:]
    held_ids = {id(r) for r in held}
    train = [r for r in kept if id(r) not in held_ids]
    rep = leak_report(train, held)
    held = [r for i, r in enumerate(held) if i not in set(rep["leaked"])]
    say(f"leak check done: {len(train)} train, {len(held)} held-out documents")
    assert held and train, "no data"
    docs = lambda rs: [tok.encode(r.text) for r in rs]   # noqa: E731
    ptr, phe = pack(cfg, docs(train), SEQ), pack(cfg, docs(held), SEQ)
    say(f"packed {tuple(ptr['ids'].shape)} train rows, {tuple(phe['ids'].shape)} held-out rows")
    return ptr, phe, {"raw": len(raw), "kept": len(kept), "train_docs": len(train), "held_docs": len(held), "quality": quality}


SAMPLE_PROMPTS = ["القاهرة هي", "مرحبا، أنا", "العلم يرفع بيوتا", "The capital of France is", "Once upon a time", "def add(a, b):\n    return", "1 + 1 =", "الماء يتكون من"]


@torch.no_grad()
def write_samples(model, tok, step: int, held: float) -> None:
    """Greedy completions of a fixed set of prompts after every slice: the owner panel's Qalam tab shows how the model's words change as it trains (no server, no bot command: a file in the release)."""
    was = model.training
    model.eval()
    out = []
    for text in SAMPLE_PROMPTS:
        try:
            ids = torch.tensor([tok.encode(text)], dtype=torch.long)
            new = model.generate(ids, max_new=40, temperature=0.0)
            out.append({"prompt": text, "completion": tok.decode([int(t) for t in new.reshape(-1).tolist()])[:400]})
        except Exception as exc:  # noqa: BLE001 - a sample that fails must never stop the slice
            out.append({"prompt": text, "completion": f"(failed: {type(exc).__name__})"})
    (STATE / "samples.json").write_text(json.dumps({"step": step, "held_loss": round(held, 4), "t": int(time.time()), "samples": out}, ensure_ascii=False), encoding="utf-8")
    if was:
        model.train()


@torch.no_grad()
def held_loss(model, held) -> float:
    model.eval()
    tot, cnt = 0.0, 0.0
    n_rows = held["ids"].shape[0]
    step_i = max(1, n_rows // 8)
    for i in list(range(0, n_rows, step_i))[:8]:
        ids, seg, lm = held["ids"][i:i + 8], held["segments"][i:i + 8], held["loss_mask"][i:i + 8]
        logits, _ = model(ids[:, :-1], segments=seg[:, :-1])
        per = torch.nn.functional.cross_entropy(logits.reshape(-1, logits.shape[-1]).float(), ids[:, 1:].reshape(-1), reduction="none")
        w = ((seg[:, 1:] >= 0) & (lm[:, 1:] > 0)).reshape(-1).float()
        tot += float((per * w).sum()); cnt += float(w.sum())
    model.train()
    return tot / max(cnt, 1.0)


def main() -> int:
    t_start = time.time()
    STATE.mkdir(parents=True, exist_ok=True)
    cfg = config()
    if SIZE != "tiny":
        assert config_hash(cfg) == FROZEN_HASH["small" if SIZE == "small" else "base"], "the frozen architecture changed: retraining from scratch is required"
    torch.set_num_threads(int(os.environ.get("QALAM_THREADS", "4")))
    torch.manual_seed(0); random.seed(0)

    tok_path = STATE / "tokenizer.json"
    if tok_path.exists():
        tok = QalamTokenizer.load(tok_path)
    else:                                                    # first slice: learn the tokenizer once from the same admitted text; it never changes afterwards
        from _common import code_records, fetch_wikipedia  # noqa: PLC0415
        recs = ([] if SIZE == "tiny" else fetch_wikipedia("ar", min(ARTICLES, 600), cache=STATE / "raw") + fetch_wikipedia("en", min(ARTICLES, 600), cache=STATE / "raw"))
        import dataclasses  # noqa: PLC0415
        recs = [dataclasses.replace(r, text=r.text[:MAX_CHARS]) for r in recs]
        say(f"learning the tokenizer from {len(recs)} articles")
        if SIZE == "tiny":
            from qalam.data import Record  # noqa: PLC0415
            recs += [Record("alpha beta gamma delta kappa sigma omega lambda theta zeta " * 20, "synthetic/tok", "owner_curated", "owner", "en")]
        else:
            recs += code_records([ROOT.parent / "src", ROOT / "src"])
        tok = QalamTokenizer.train((r.text for r in recs if admit(r)[0]), vocab_size=cfg.text_vocab)
        tok.save(tok_path)
    tok.check_contract(cfg)

    say("building the corpus")
    train, held, data_info = build_data(tok, cfg)
    n = train["ids"].shape[0]
    ckpt = STATE / "ckpt.pt"
    step, parent = 0, None
    tok_sha = hashlib.sha256(tok_path.read_bytes()).hexdigest()
    if ckpt.exists():
        model, side = load_checkpoint(ckpt, expect_hash=config_hash(cfg))
        step, parent = int(side["step"]), side["sha256"]
        meta = side.get("meta") or {}
        # ONE training path for this state: a checkpoint that another path wrote (a notebook run, a self-evolution merge, anything with another tokenizer) is never continued or overwritten here.
        if meta.get("stage", "pretrain") != "pretrain" or meta.get("notebook", "pretrain") != "pretrain":
            raise SystemExit(f"refusing to resume: {ckpt} was written by '{meta.get('notebook')}' / stage '{meta.get('stage')}', not by this pre-training path")
        if meta.get("tokenizer_sha256") and meta["tokenizer_sha256"] != tok_sha:
            raise SystemExit("refusing to resume: the tokenizer differs from the one this checkpoint was trained with (token ids would not mean the same thing)")
    else:
        model = Qalam(cfg)
    opt = torch.optim.AdamW(model.parameters(), lr=LR, betas=(0.9, 0.95), weight_decay=0.1)
    if (STATE / "opt.pt").exists() and ckpt.exists():
        blob = torch.load(STATE / "opt.pt", map_location="cpu", weights_only=True)
        if blob.get("step") == step:                         # an optimizer state from another step is dropped, never mixed in
            opt.load_state_dict(blob["opt"])
    model.train()

    def save(why: str) -> str:
        nonlocal parent
        parent = save_checkpoint(ckpt, model, step, parent_sha=parent, meta={"config_hash": config_hash(cfg), "notebook": "pretrain", "stage": "pretrain", "tokenizer_sha256": tok_sha, "why": why, "size": SIZE})
        tmp = STATE / "opt.pt.tmp"
        torch.save({"step": step, "opt": opt.state_dict()}, tmp)
        os.replace(tmp, STATE / "opt.pt")
        return parent

    first = held_loss(model, held)
    start_step = step
    say(f"resume at step {step}; held-out loss {first:.3f} (perplexity {math.exp(first):.0f}); data {data_info}; train rows {n}")
    last_eval, log = first, []
    last_save = time.time()
    g = torch.Generator().manual_seed(1000 + step)
    while step < TOTAL and time.time() - t_start < BUDGET_S:
        for gr in opt.param_groups:
            gr["lr"] = lr_at(step)
        idx = torch.randint(0, n, (BATCH,), generator=g)
        ids, seg, lm = train["ids"][idx], train["segments"][idx], train["loss_mask"][idx]
        opt.zero_grad(set_to_none=True)
        loss, info = joint_loss(model, ids, tldm_weight=tldm_weight(step), segments=seg, loss_mask=lm * (seg >= 0))
        if not torch.isfinite(loss):
            print("non-finite loss: stopping this slice without saving the bad step", flush=True)
            break
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        step += 1
        log.append(info["causal"])
        if step % 20 == 0:
            print(f"step {step} causal {info['causal']:.3f} tldm {info['tldm']:.3f} aux {info['aux']:.2f} lr {lr_at(step):.2e} ({time.time() - t_start:.0f}s)", flush=True)
        if step % EVAL_EVERY == 0:
            last_eval = held_loss(model, held)
            with open(STATE / "progress.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"step": step, "held_loss": round(last_eval, 4), "train_causal": round(sum(log[-EVAL_EVERY:]) / min(len(log), EVAL_EVERY), 4), "t": int(time.time())}) + "\n")
        if step % SAVE_EVERY == 0 or time.time() - last_save > 900:      # also every 15 minutes: a cancelled or timed-out job still leaves a checkpoint to upload
            save("periodic")
            last_save = time.time()
            say(f"checkpoint saved at step {step}")
    if step > start_step:
        last_eval = held_loss(model, held)
        sha = save("end of slice")
        write_samples(model, tok, step, last_eval)
        with open(STATE / "progress.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"step": step, "held_loss": round(last_eval, 4), "slice_steps": step - start_step, "sha256": sha, "t": int(time.time())}) + "\n")
    rec = None
    try:                                                     # the Governor RECOMMENDS (continue / plateau / investigate / candidate_to_stop); it never stops anything by itself
        hist = [json.loads(x) for x in (STATE / "progress.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        hist = [{"step": h["step"], "tokens": h["step"] * BATCH * SEQ, "metrics": {"neg_held_loss": -h["held_loss"]}} for h in hist if "held_loss" in h and "slice_steps" not in h]
        rec = Governor(targets={"neg_held_loss": -3.0}).assess(hist)          # target: held-out loss 3.0 (perplexity ~20), a placeholder the owner can change
    except Exception as exc:  # noqa: BLE001
        rec = {"recommendation": "measure", "why": f"no history yet ({type(exc).__name__})"}
    summary = {"governor": rec, "size": SIZE, "start_step": start_step, "end_step": step, "total_steps": TOTAL, "held_before": first, "held_after": last_eval, "seconds": round(time.time() - t_start), "data": data_info}
    (STATE / "last_slice.json").write_text(json.dumps(summary), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
