"""Qalam's training on a free CPU runner, THROUGH ITS OWN TAKE-APART / MEASURE / REPAIR / MERGE PATH (owner's order 2026-12-09; qalam/src/qalam/decompose.py holds the decisions).

One run = one round (a round may be longer than the old slice): restore the state from QALAM_STATE (tokenizer, live weights, ledger), train a COPY of the live model on fresh data for the time budget
(language, code and episodes for EVERY tool of the registry), take the copy apart into components, measure each on windows the copy never saw, repair what hurts a guard slice (Arabic, English, code,
tool use), merge the rest into the live weights as the next version of the ONE line, check the live weights against the replaced ones and roll back exactly if they are worse, then write the ledger and
the status the owner's report reads. Nothing here reads a secret or a commercial model's output (qalam.data.admit refuses them) and no other model's weight is used: the candidate is Qalam's own copy.

  QALAM_STATE       directory that survives between runs                        (default qalam/artifacts/state)
  QALAM_SIZE        base (default, the full design) | small (Qalam mini) | tiny (plumbing test only)
  QALAM_BUDGET_MIN  minutes the copy may train                                  default 200
  QALAM_ARTICLES    Wikipedia articles per language                             default 1500
  QALAM_SEQ / QALAM_BATCH                                                        default 512 / 8
  QALAM_PER_TOOL    episodes per tool in the training set                       default 24
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import math
import os
import random
import shutil
import sys
import time
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "notebooks"))

from qalam import Qalam, tools, toolcorpus  # noqa: E402
from qalam.checkpoint import load_checkpoint, save_checkpoint  # noqa: E402
from qalam.config import FROZEN_HASH, ModelConfig, config_hash, small_config, tiny_config  # noqa: E402
from qalam.data import Record, admit, chat_example, dedup, leak_report, pack  # noqa: E402
from qalam.dataquality import assess  # noqa: E402
from qalam.decompose import Policy, append_ledger, decompose_round, live_check, merge, rollback, row_losses  # noqa: E402
from qalam.lora import weights_hash  # noqa: E402
from qalam.tokenizer import QalamTokenizer  # noqa: E402
from qalam.predict import NextLatent  # noqa: E402
from qalam.training import cpu_bf16, joint_loss  # noqa: E402

STATE = Path(os.environ.get("QALAM_STATE", ROOT / "artifacts" / "state"))
SIZE = os.environ.get("QALAM_SIZE", "base")          # the full design; "small" is Qalam mini, on request
BUDGET_S = float(os.environ.get("QALAM_BUDGET_MIN", "200")) * 60
ARTICLES = int(os.environ.get("QALAM_ARTICLES", "1500"))
MAX_CHARS = int(os.environ.get("QALAM_MAX_CHARS", "6000"))
SEQ = int(os.environ.get("QALAM_SEQ", "512"))
BATCH = int(os.environ.get("QALAM_BATCH", "8"))
LR = float(os.environ.get("QALAM_LR", "3e-4"))
LR_DECAY = os.environ.get("QALAM_LR_DECAY", "1") != "0"      # warm-up + decay to 10% inside one round; QALAM_LR_DECAY=0 is the old constant rate
PER_TOOL = int(os.environ.get("QALAM_PER_TOOL", "24"))
SLICE_ROWS = int(os.environ.get("QALAM_SLICE_ROWS", "24"))       # rows per measuring slice (scan / confirm / final / audit); guard slices use half
MIX = {"ar": 0.20, "en": 0.15, "code": 0.10, "tools": 0.20, "chat": 0.15, "think": 0.10, "agent": 0.10}       # what a round trains on
LONG_SEQ = int(os.environ.get("QALAM_LONG_SEQ", "2048"))         # long context: every LONG_EVERY-th step reads one document this long instead of the short rows
LONG_EVERY = int(os.environ.get("QALAM_LONG_EVERY", "10"))
# owner 2026-12-27: direct, full training of the model is the main path (every path of the model, not parts picked from a copy). "take-apart" is kept for donor work.
MODE = os.environ.get("QALAM_MODE", "direct")
# Measured 2026-12-28 on the step-66,335 checkpoint, 60 steps: at 3e-4 ar/en/code got worse (4.620->4.663, 4.167->4.193, 4.975->5.070; the first real direct round at that rate
# was rolled back). At 5e-5 they held (4.614, 4.156, 4.977) while chat 4.79->4.52, reasoning 5.61->3.30, agents 5.52->2.37.
DIRECT_LR = float(os.environ.get("QALAM_DIRECT_LR", "5e-5"))
MAX_WORSE = float(os.environ.get("QALAM_MAX_WORSE", "1.05"))      # a direct round whose held-out loss grows past this on any path is not saved
DOMAINS = tuple(MIX)
# A path the model already answers almost perfectly is judged against this floor: 0.079 -> 0.085 is +7.6% and nothing (2026-12-31: it threw away a round whose tool loss
# fell from 0.85 to 0.38).
MEMORISED_LOSS = float(os.environ.get("QALAM_MEMORISED_LOSS", "0.15"))


def grown(before: dict, after: dict) -> list:
    """The paths that got worse than the gate allows (a missing or broken number counts as worse)."""
    return [d for d in before if not after[d] <= max(before[d], MEMORISED_LOSS) * MAX_WORSE]
_T0 = time.time()


def say(msg: str) -> None:
    print(f"[{time.time() - _T0:7.0f}s] {msg}", flush=True)


def data_offset() -> int:
    """Where in each Wikipedia the round reads. The round text says «fresh data», but every round read articles 0..ARTICLES (the same ones as the pre-training slices), so each round
    re-trained the same copy on the same 2.4M tokens and the measuring slices could not move (six rounds on 2026-12-09/10: five ended `no-change`). Each round now moves on by
    ARTICLES, counted from the rounds already in the ledger (the ledger travels with the state); QALAM_OFFSET fixes it by hand."""
    if os.environ.get("QALAM_OFFSET"):
        return max(0, int(os.environ["QALAM_OFFSET"]))
    led = STATE / "selfimprove_ledger.jsonl"
    rounds = sum(1 for ln in led.read_text(encoding="utf-8").splitlines() if ln.strip()) if led.exists() else 0
    return ARTICLES * (1 + rounds % 400)


def config():
    return tiny_config() if SIZE == "tiny" else ModelConfig() if SIZE == "base" else small_config()


# ------------------------------------------------------------------------------------------------ data: one pack per domain, train and held-out
def reading_records(folder: str) -> dict:
    """{"ar": [...], "en": [...]} from the model's own public web reading (scripts/ops/fetch_model_reading.py); the quality filters judge it like any other text."""
    out: dict = {"ar": [], "en": []}
    path = Path(folder) / "reading.txt" if folder else None
    if not path or not path.exists():
        return out
    for i, doc in enumerate(d.strip() for d in path.read_text(encoding="utf-8").split("\n\n")):
        if len(doc) >= 200:
            lang = "ar" if sum("\u0600" <= c <= "\u06ff" for c in doc) > len(doc) / 4 else "en"
            out[lang].append(Record(doc[:MAX_CHARS], f"reading/{i}", "external_reviewed", "public web page", lang))
    return out


def _domain_records(tok, cfg) -> dict[str, list[Record]]:
    out: dict[str, list[Record]] = {d: [] for d in ("ar", "en", "code")}
    if SIZE == "tiny":                                       # plumbing test: a fixed synthetic corpus, no files and no network
        rng = random.Random(7)
        words = {"ar": ["القاهرة", "دمشق", "كتاب", "علم", "نهر", "جبل", "مدينة", "ماء"], "en": ["alpha", "beta", "gamma", "delta", "kappa", "sigma", "omega", "lambda"],
                 "code": ["def", "return", "import", "class", "if", "else", "for", "while"]}
        for d, ws in words.items():
            out[d] = [Record(" ".join(rng.choice(ws) for _ in range(80)) + f" doc{i}", f"synthetic/{d}/{i}", "owner_curated", "owner", "ar" if d == "ar" else "en") for i in range(40)]
        return out
    from _common import code_records, fetch_wikipedia  # noqa: PLC0415
    import _common  # noqa: PLC0415
    _common.ART = STATE
    off = data_offset()
    say(f"Wikipedia articles #{off:,} onward ({ARTICLES} per language)")
    for lang in ("ar", "en"):
        try:
            recs = fetch_wikipedia(lang, ARTICLES, offset=off, cache=STATE / "raw")
        except Exception as exc:  # noqa: BLE001 - the datasets server throttles (429): the mix below still feeds the round
            say(f"Wikipedia {lang} not read ({type(exc).__name__}); the mix supplies this language")
            recs = []
        out[lang] = [dataclasses.replace(r, text=r.text[:MAX_CHARS]) for r in recs]
    out["code"] = code_records([ROOT.parent / "src", ROOT / "src"])
    read = reading_records(os.environ.get("QALAM_READING_DIR", ""))
    if os.environ.get("QALAM_MIX", "1") != "0":
        # owner 2026-12-11: wider than Wikipedia -- a rotating mix (qalam/data/mix.json: Arabic web, Arabic books/news/dialogue, English web, code, math,
        # instructions/tool-use), each source at a new offset every round; the frozen held-out set is the first rows of each source, kept in the state.
        try:
            import mix_data  # noqa: PLC0415
            from qalam.data import Record as _R  # noqa: PLC0415
            mixed, rep = mix_data.rotating(STATE, ARTICLES, _R, say)
            MIX_REPORT.clear()
            MIX_REPORT.extend(rep)
            for d in ("ar", "en", "code"):
                out[d] = out[d] + mixed.get(d, []) if d == "code" else (mixed.get(d) or out[d])
            fro = mix_data.frozen(STATE, _R, say)
            FROZEN.clear()
            FROZEN.update({d: [dataclasses.replace(r, text=r.text[:MAX_CHARS]) for r in fro.get(d, [])] for d in ("ar", "en", "code")})
        except Exception as exc:  # noqa: BLE001
            say(f"mix not used ({type(exc).__name__}: {str(exc)[:120]}); Wikipedia only")
    for lang, recs in read.items():
        out[lang] = out[lang] + recs
    if any(read.values()):
        say(f"its own web reading: {len(read['ar'])} Arabic, {len(read['en'])} other documents")
    return out


MIX_REPORT: list = []
FROZEN: dict = {}


def _admit_and_split(recs: list[Record], tiny: bool) -> tuple[list[Record], list[Record]]:
    ok = [r for r in recs if admit(r)[0]]
    good = [r for r in ok if tiny or assess(r.text).keep]
    kept, _ = dedup(good)
    held = [r for r in kept if int(hashlib.sha256(r.source.encode()).hexdigest(), 16) % 10 == 0]
    if not held and len(kept) > 3:
        held = kept[-2:]
    train = [r for r in kept if r not in held]
    rep = leak_report(train, held)
    held = [r for i, r in enumerate(held) if i not in set(rep["leaked"])]
    return train, held


def build_domains(tok, cfg) -> dict[str, dict]:
    """{domain: {"train": rows, "held": rows}} for ar, en, code and tools. Tools: episodes for EVERY tool; training uses some request shapes and the held-out rows use others."""
    tiny = SIZE == "tiny"
    recs = _domain_records(tok, cfg)
    out: dict[str, dict] = {}
    for d, rs in recs.items():
        train, held = _admit_and_split(rs, tiny)
        assert train and held, f"no {d} data"
        enc = lambda r: tok.encode(r.text)   # noqa: E731
        out[d] = {"train": pack(cfg, [enc(r) for r in train], SEQ), "held": pack(cfg, [enc(r) for r in held], SEQ)}
        say(f"{d}: {len(train)} train / {len(held)} rotating held-out documents")
        fz = [r for r in FROZEN.get(d, []) if admit(r)[0]]
        if fz:
            out[d]["rotating_held"] = out[d]["held"]
            out[d]["held"] = pack(cfg, [enc(r) for r in fz], SEQ)          # the measuring slices and guards read the frozen set: rounds stay comparable
            say(f"{d}: {len(fz)} frozen held-out documents (measuring)")
    enc_s = tok.encode
    tr = toolcorpus.episodes(cfg, enc_s, per_tool=PER_TOOL, seed=1, shapes=toolcorpus.TRAIN_SHAPES)
    he = toolcorpus.episodes(cfg, enc_s, per_tool=max(2, PER_TOOL // 6), seed=2, shapes=toolcorpus.HELD_SHAPES)
    seen = toolcorpus.coverage(tr)
    # 2026-12-23: episodes whose result is REAL (the call is executed, the answer is checked against the output and the files; nothing is graded by the model).
    _vn = int(os.environ.get("QALAM_VERIFIED_PER", "40"))
    if _vn > 0:
        tr += toolcorpus.verified_episodes(cfg, enc_s, per_scenario=_vn, seed=11)
        he += toolcorpus.verified_episodes(cfg, enc_s, per_scenario=max(2, _vn // 6), seed=12)
    missing = [t for t in tools.ORDER if seen.get(t, 0) == 0]
    assert not missing, f"tools without training episodes: {missing}"
    out["tools"] = {"train": pack(cfg, [x["ids"] for x in tr], SEQ, loss_masks=[x["mask"] for x in tr]), "held": pack(cfg, [x["ids"] for x in he], SEQ, loss_masks=[x["mask"] for x in he]),
                    "held_items": he}
    say(f"tools: {len(seen)} of {len(tools.ORDER)} tools, {len(tr)} training episodes, {len(he)} held-out episodes (shapes {toolcorpus.HELD_SHAPES})")
    out["chat"] = chat_domain(tok, cfg)
    out.update(path_domains(tok, cfg, recs))
    add_grounded(tok, cfg, out, recs)
    return out


def add_grounded(tok, cfg, domains: dict, recs: dict) -> None:
    """Answering from a source (grounded_data.py): rows on the chat path, their held-out ones measured apart."""
    import grounded_data  # noqa: PLC0415
    tiny = SIZE == "tiny"

    def rows(seed: str, n: int, texts: list[str]) -> list:
        return [chat_example(cfg, tok.encode, "", [("user", q), ("assistant", a)]) for q, a in grounded_data.pairs(random.Random(seed), texts, n)]
    train = rows(f"grounded-{len(recs['ar'])}", 8 if tiny else 400, [r.text for d in ("ar", "en") for r in recs[d]])
    held = rows("grounded-held", 4 if tiny else 40, [r.text for d in ("ar", "en") for r in FROZEN.get(d, [])])
    _join(cfg, domains, "grounded", [x for x in train if len(x[0]) <= SEQ], [x for x in held if len(x[0]) <= SEQ])


def add_vision(tok, cfg, domains: dict, step: int) -> None:
    """Pictures in training (vision_data.py): the rows join the chat path; the held-out pictures are measured on their own (`vision_held`)."""
    if SIZE == "tiny" or os.environ.get("QALAM_VISION", "1").strip() == "0":
        return
    import vision_data  # noqa: PLC0415
    src = os.environ.get("QALAM_CODEC_DIR", "").strip()
    try:
        codec, why = vision_data.pinned_codec(STATE, Path(src) if src else None)
        if codec is None:
            say(f"vision: off ({why})")
            return
        train, held = vision_data.vision_rows(cfg, tok.encode, codec, seed=step)
        train = [x for x in train if len(x[0]) <= SEQ]
        held = [x for x in held if len(x[0]) <= SEQ]
        if not train:
            say("vision: no picture fit this round")
            return
        rows = pack(cfg, [x[0] for x in train], SEQ, loss_masks=[x[1] for x in train])
        domains["chat"]["train"] = {k: torch.cat([v, rows[k]]) for k, v in domains["chat"]["train"].items()}
        if held:
            domains["vision"] = {"held": pack(cfg, [x[0] for x in held], SEQ, loss_masks=[x[1] for x in held])}
        import media_rows  # noqa: PLC0415 - drawing: the same pictures the other way round
        _join(cfg, domains, "draw", media_rows.draw_rows(cfg, tok.encode, train[::3]), media_rows.draw_rows(cfg, tok.encode, held))
        say(f"vision: {len(train)} picture rows ({why}), {len(held)} held out")
    except Exception as exc:  # noqa: BLE001 - a download that failed costs this round its pictures, not the round
        say(f"vision: skipped ({type(exc).__name__}: {str(exc)[:160]})")


def _join(cfg, domains: dict, name: str, train: list, held: list) -> None:
    """Media rows train along the chat path; their held-out rows are measured under their own name."""
    if train:
        rows = pack(cfg, [x[0] for x in train], SEQ, loss_masks=[x[1] for x in train])
        domains["chat"]["train"] = {k: torch.cat([v, rows[k]]) for k, v in domains["chat"]["train"].items()}
    if held:
        domains[name] = {"held": pack(cfg, [x[0] for x in held], SEQ, loss_masks=[x[1] for x in held])}
    say(f"{name}: {len(train)} rows, {len(held)} held out")


def publish_refiner() -> None:
    """The picture refiner trained in its own notebook joins the published state once it measures above a plain enlargement."""
    src = os.environ.get("QALAM_REFINER_DIR", "").strip()
    if not src:
        return
    import refiner_codec  # noqa: PLC0415
    if refiner_codec.better(Path(src)):
        blob = torch.load(Path(src) / "codec.pt", map_location="cpu", weights_only=True)
        torch.save({"model": blob["model"], "args": blob["args"], "step": blob["step"]}, STATE / "image_refiner.pt")
        say(f"picture refiner published (step {blob['step']})")
    else:
        say("picture refiner: none better than a plain enlargement yet")


def add_media(tok, cfg, domains: dict, step: int) -> None:
    """Hearing, speaking and moving a picture (media_rows.py), each from the round its codec is good enough; a failure costs the round that path only."""
    if SIZE == "tiny" or os.environ.get("QALAM_MEDIA", "1").strip() == "0":
        return
    import media_rows  # noqa: PLC0415
    import vision_data  # noqa: PLC0415

    def source(var: str):
        v = os.environ.get(var, "").strip()
        return Path(v) if v else None
    try:
        ear, why = vision_data.pinned_audio(STATE, source("QALAM_AUDIO_CODEC_DIR"))
        if ear is None:
            say(f"hearing and speech: off ({why})")
        else:
            rows = media_rows.sound_rows(cfg, tok.encode, ear, media_rows.spoken(240, step), SEQ)
            for name, r in rows.items():
                _join(cfg, domains, name, r["train"], r["held"])
    except Exception as exc:  # noqa: BLE001
        say(f"hearing and speech: skipped ({type(exc).__name__}: {str(exc)[:160]})")
    try:
        eye, why = vision_data.pinned_codec(STATE, source("QALAM_CODEC_DIR"))
        if eye is None:
            say(f"picture shapes: off ({why})")
        else:
            captions = vision_data.caption_slice(random.Random(step + 1))
            rows = media_rows.shaped_rows(cfg, tok.encode, eye, captions, media_rows.large_pictures(captions, 160, step), SEQ)
            _join(cfg, domains, "shapes", rows["train"], rows["held"])
    except Exception as exc:  # noqa: BLE001
        say(f"picture shapes: skipped ({type(exc).__name__}: {str(exc)[:160]})")
    try:
        eye, why_eye = vision_data.pinned_codec(STATE, source("QALAM_CODEC_DIR"))
        mover, why = media_rows.pinned_motion(STATE, source("QALAM_MOTION_CODEC_DIR"))
        if eye is None or mover is None:
            say(f"motion: off ({why_eye if eye is None else why})")
        else:
            rows = media_rows.motion_rows(cfg, tok.encode, eye, mover, media_rows.films_clips(step)[:200], SEQ)
            _join(cfg, domains, "motion", rows["train"], rows["held"])
    except Exception as exc:  # noqa: BLE001
        say(f"motion: skipped ({type(exc).__name__}: {str(exc)[:160]})")


def grow_state(ckpt: Path, cfg) -> bool:
    """Once, when the full size is asked for and the saved model is the small one: the same model, wider (grow.py), checked to answer as before, saved in its place.
    The small one is kept beside it (ckpt_small.pt), so going back loses nothing."""
    from qalam.grow import grow  # noqa: PLC0415
    small, side = load_checkpoint(ckpt)
    if side["config_hash"] != FROZEN_HASH["small"]:
        return False
    big = grow(small, cfg)
    probe = torch.arange(32, 96).reshape(1, -1) % small.cfg.text_vocab
    with torch.no_grad():
        a = small.eval().lm_head(small.forward_causal(probe)[0])
        b = big.eval().lm_head(big.forward_causal(probe)[0])
    gap = float((a - b).abs().max())
    assert gap < 1e-2, f"the grown model does not answer like the small one (largest difference {gap})"
    shutil.copy2(ckpt, ckpt.with_name("ckpt_small.pt"))
    save_checkpoint(ckpt, big, int(side["step"]), parent_sha=side["sha256"], meta={**(side.get("meta") or {}), "config_hash": config_hash(cfg), "grown_from": side["config_hash"]})
    (ckpt.with_name("opt.pt")).unlink(missing_ok=True)          # the optimiser's memory is shaped for the small model: it starts afresh
    say(f"grown to the full size: {small.count_parameters():,} -> {big.count_parameters():,} parameters, answers unchanged (largest difference {gap:.2e})")
    return True


def adopt_tpu(live: Qalam, domains: dict, cfg, step: int, parent, tok_sha: str):
    """A copy trained on Kaggle's TPU or GPU (train/tpu_train.py; datasets qalam-tpu-copy and qalam-gpu-copy) becomes the live model when the held-out rows say it is
    better: no path worse than the gate allows and the mean lower. Each copy is measured once (its hash is remembered in the state). -> (live, step, parent)"""
    seen_file = STATE / "tpu_seen.json"
    for folder in [x.strip() for x in os.environ.get("QALAM_TPU_COPY_DIR", "").split(",") if x.strip()]:
        copy = Path(folder) / "ckpt.pt"
        if not copy.exists():
            continue
        name = Path(folder).name
        try:
            other, side = load_checkpoint(copy, expect_hash=config_hash(cfg))
            seen = json.loads(seen_file.read_text(encoding="utf-8")) if seen_file.exists() else []
            if side["sha256"] in seen:
                continue
            if (side.get("meta") or {}).get("tokenizer_sha256") != tok_sha:
                say(f"{name}: refused (another tokenizer)")
                continue
            paths = [d for d in domains if d != "vision"]
            mine = {d: mean_loss(live, domains[d]["held"]) for d in paths}
            theirs = {d: mean_loss(other, domains[d]["held"]) for d in paths}
            worse = grown(mine, theirs)
            better = not worse and sum(theirs.values()) < sum(mine.values())
            say(f"{name}: " + ("adopted" if better else f"refused ({'worse on ' + ', '.join(worse) if worse else 'not better'})") + " | " + " ".join(f"{d} {mine[d]:.3f}->{theirs[d]:.3f}" for d in paths))
            seen_file.write_text(json.dumps((seen + [side["sha256"]])[-50:]), encoding="utf-8")
            if better:
                step = max(step + 1, int(side["step"]))
                parent = save_checkpoint(STATE / "ckpt.pt", other, step, parent_sha=parent, meta={"config_hash": config_hash(cfg), "notebook": "selfimprove", "stage": "copy-adopted", "tokenizer_sha256": tok_sha})
                (STATE / "opt.pt").unlink(missing_ok=True)
                live = other
        except Exception as exc:  # noqa: BLE001 - a broken or older-sized copy never stops the round
            say(f"{name}: skipped ({type(exc).__name__}: {str(exc)[:160]})")
    return live, step, parent


def add_lessons(tok, cfg, domains: dict) -> None:
    """The owner's picture and sound lessons (GET /learned on its server) join the chat path once their codec is pinned."""
    folder = os.environ.get("QALAM_READING_DIR", "").strip()
    path = Path(folder) / "lessons.json" if folder else None
    if SIZE == "tiny" or not path or not path.exists():
        return
    try:
        import vision_data  # noqa: PLC0415
        lessons = json.loads(path.read_text(encoding="utf-8"))
        src = os.environ.get("QALAM_CODEC_DIR", "").strip()
        sound = os.environ.get("QALAM_AUDIO_CODEC_DIR", "").strip()
        eye, _ = vision_data.pinned_codec(STATE, Path(src) if src else None)
        ear, why = vision_data.pinned_audio(STATE, Path(sound) if sound else None)
        rows = [x for x in vision_data.taught_rows(cfg, tok.encode, lessons, eye, ear) if len(x[0]) <= SEQ]
        if rows:
            packed = pack(cfg, [x[0] for x in rows], SEQ, loss_masks=[x[1] for x in rows])
            domains["chat"]["train"] = {k: torch.cat([v, packed[k]]) for k, v in domains["chat"]["train"].items()}
        say(f"lessons: {len(lessons)} taught, {len(rows)} rows" + ("" if ear else f" (hearing off: {why})"))
    except Exception as exc:  # noqa: BLE001
        say(f"lessons: skipped ({type(exc).__name__}: {str(exc)[:160]})")


def path_domains(tok, cfg, recs: dict) -> dict:
    """Reasoning, multi-step agent work and long context (think_data.py)."""
    import think_data  # noqa: PLC0415
    tiny = SIZE == "tiny"
    rnd = 0 if tiny else (STATE / "selfimprove_ledger.jsonl").read_text(encoding="utf-8").count("\n") if (STATE / "selfimprove_ledger.jsonl").exists() else 0

    def think(n: int, seed: str) -> dict:
        r = random.Random(seed)
        ex = [chat_example(cfg, tok.encode, "", [("user", t), ("assistant", a)]) for t, a in (think_data.reasoning_pair(r, i % 2 == 0) for i in range(n))]
        return pack(cfg, [x[0] for x in ex], SEQ, loss_masks=[x[1] for x in ex])

    def agent(n: int, seed: str) -> dict:
        r = random.Random(seed)
        ex = [x for x in (think_data.agent_episode(cfg, tok.encode, r) for _ in range(n)) if x]
        assert ex, "no agent episode ran"
        return pack(cfg, [x[0] for x in ex], SEQ, loss_masks=[x[1] for x in ex])

    filler = [r.text for d in ("ar", "en") for r in recs[d]]

    def long(n: int, seed: str, answer_only: bool, text: list | None = None) -> dict:
        r = random.Random(seed)
        length = min(LONG_SEQ, cfg.max_seq) - 2
        rows = []
        for _ in range(n):
            ids, mask = think_data.long_document(cfg, tok.encode, text or filler, r, length, answer_only)
            rows.append(pack(cfg, [ids], length + 1, loss_masks=[mask]))
        return {k: torch.cat([x[k] for x in rows]) for k in rows[0]}
    out = {"think": {"train": think(40 if tiny else 1200, f"think-{rnd}"), "held": think(16 if tiny else 120, "think-held")},
           "agent": {"train": agent(8 if tiny else 200, f"agent-{rnd}"), "held": agent(4 if tiny else 30, "agent-held")},
           "long": {"train": long(4 if tiny else 200, f"long-{rnd}", False), "held": long(2 if tiny else 8, "long-held", True,
                                                                                [r.text for d in ("ar", "en") for r in FROZEN.get(d, [])])}}      # the same documents every round, so rounds compare
    say("reasoning, agent and long-context rows ready: " + " ".join(f"{d}={v['train']['ids'].shape[0]}" for d, v in out.items()))
    return out


def chat_domain(tok, cfg) -> dict:
    """Conversation: only the assistant's tokens are trained on."""
    if SIZE == "tiny":
        train = [(f"ما هي المدينة {i}؟", "دمشق مدينة كتاب علم") for i in range(30)]
        held = [(f"name a letter {i}", "alpha beta gamma delta") for i in range(12)]
    else:
        import chat_data  # noqa: PLC0415
        import mix_data  # noqa: PLC0415
        train, held = chat_data.pairs(STATE / "raw", mix_data.round_index(STATE), max(100, int(ARTICLES * MIX["chat"])), say)
    assert train and held, "no chat data"

    def rows(ps):
        ex = [chat_example(cfg, tok.encode, "", [("user", u), ("assistant", a)]) for u, a in ps]
        return pack(cfg, [x[0] for x in ex], SEQ, loss_masks=[x[1] for x in ex])
    say(f"chat: {len(train)} train / {len(held)} frozen held-out conversations")
    import think_data  # noqa: PLC0415
    train_rows = rows(think_data.dated_pairs(train, random.Random(len(train))))
    r = random.Random(len(train))
    recall = [chat_example(cfg, tok.encode, "", think_data.memory_dialogue(r)) for _ in range(12 if SIZE == "tiny" else max(100, len(train) // 8))]
    extra = pack(cfg, [x[0] for x in recall], SEQ, loss_masks=[x[1] for x in recall])      # answers that are only in an earlier turn
    return {"train": {k: torch.cat([v, extra[k]]) for k, v in train_rows.items()}, "held": rows(held)}


def _take(rows: dict, idx: list[int]) -> dict:
    return {k: v[idx] for k, v in rows.items()}


def make_slices(domains: dict[str, dict]) -> tuple[dict[str, dict], list[str]]:
    """Measuring slices, disjoint rows, each mixing every domain: scan, confirm, final, audit; plus one GUARD slice per domain (language, code, tool use must not get worse)."""
    slices: dict[str, dict] = {}
    guards: list[str] = []
    cursor = {d: 0 for d in DOMAINS}
    per_slice = {"scan": SLICE_ROWS, "confirm": SLICE_ROWS, "final": SLICE_ROWS, "audit": SLICE_ROWS}

    def grab(d: str, n: int) -> dict:
        rows = domains[d]["held"]
        total = rows["ids"].shape[0]
        idx = [(cursor[d] + i) % total for i in range(n)]
        cursor[d] += n
        return _take(rows, idx)
    for name, n in per_slice.items():
        parts = [grab(d, max(2, round(n * MIX[d]))) for d in DOMAINS]
        slices[name] = {k: torch.cat([p[k] for p in parts]) for k in parts[0]}
    for d in DOMAINS:
        g = "guard_" + d
        slices[g] = grab(d, max(4, SLICE_ROWS // 2))
        guards.append(g)
    return slices, guards


# ------------------------------------------------------------------------------------------------ the candidate copy
def sample_batch(domains: dict[str, dict], rng: random.Random, g: torch.Generator) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    parts = []
    for d, w in MIX.items():
        k = max(0, round(BATCH * w)) if d != "tools" else max(1, round(BATCH * w))
        rows = domains[d]["train"]
        idx = torch.randint(0, rows["ids"].shape[0], (k,), generator=g)
        parts.append(_take(rows, idx.tolist()))
    ids = torch.cat([p["ids"] for p in parts]); seg = torch.cat([p["segments"] for p in parts]); lm = torch.cat([p["loss_mask"] for p in parts])
    return ids, seg, lm


def backward_in_parts(model: Qalam, ids, seg, lm, part: int, **kw) -> dict | None:
    """The same batch, computed `part` rows at a time with the gradients added up (each part weighted by its share): the full-size model's one batch of 8 peaks near
    14 GB and the free runner has 16, so it was shut down mid-round (2026-12-31, twice). The batch keeps every path. -> the last part's info, or None on a non-finite loss."""
    step = part if part > 0 else ids.shape[0]
    info = None
    for i in range(0, ids.shape[0], step):
        chunk = slice(i, i + step)
        loss, info = joint_loss(model, ids[chunk], segments=seg[chunk], loss_mask=lm[chunk] * (seg[chunk] >= 0), **kw)
        if not torch.isfinite(loss):
            return None
        (loss * (ids[chunk].shape[0] / ids.shape[0])).backward()
    return info


def train_copy(live: Qalam, domains: dict[str, dict], steps_done: int, budget_s: float, max_steps: int | None = None, opt_box: dict | None = None) -> tuple[Qalam, int, float]:
    cand = copy.deepcopy(live)
    cand.train()
    opt = torch.optim.AdamW(cand.parameters(), lr=LR, betas=(0.9, 0.95), weight_decay=0.1)
    if opt_box is not None:                                  # direct training goes on from its own optimizer state (same step only)
        if opt_box.get("state"):
            opt.load_state_dict(opt_box["state"])
        opt_box["opt"] = opt
    rng, g = random.Random(steps_done), torch.Generator().manual_seed(1000 + steps_done)
    # next-part prediction (qalam/predict.py, owner 2026-12-29: native in Qalam). Its own optimizer, so the copy's saved optimizer state keeps its shape; the predictor lives
    # for one round. What the copy gains or loses is still measured by the round's gate before anything is merged. QALAM_NEXT_LATENT=0 turns it off.
    ahead = NextLatent(cand.cfg.width) if os.environ.get("QALAM_NEXT_LATENT", "1").strip() != "0" else None
    ahead_opt = torch.optim.AdamW(ahead.parameters(), lr=LR) if ahead is not None else None
    half_cpu = cpu_bf16() and next(cand.parameters()).device.type == "cpu"
    if half_cpu:
        say("CPU bf16 training: on")
    t0, n, last = time.time(), 0, 0.0
    while time.time() - t0 < budget_s and (max_steps is None or n < max_steps):
        if "long" in domains and LONG_EVERY and (n + 1) % LONG_EVERY == 0:
            row = _take(domains["long"]["train"], [rng.randrange(domains["long"]["train"]["ids"].shape[0])])
            ids, seg, lm = row["ids"], row["segments"], row["loss_mask"]
        else:
            ids, seg, lm = sample_batch(domains, rng, g)
        opt.zero_grad(set_to_none=True)
        if LR_DECAY:
            # 2026-12-20: four rounds in a row (about 19 h) ended «no-change» at step 53426: a fresh AdamW at a constant 3e-4 leaves the copy noisy at the end of its round, so no piece beat the live
            # weights on the scan slice. A short warm-up and a decay to 10% over the round's own budget (by time, or by steps when max_steps is set) end the copy at a quiet point.
            frac = min(1.0, (n / max_steps) if max_steps else ((time.time() - t0) / max(1.0, budget_s)))
            lr_now = LR * min(1.0, (n + 1) / 50) * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * frac)))
            for gp in opt.param_groups:
                gp["lr"] = lr_now
        tl = 3.0 + (0.15 - 3.0) * min(1.0, (steps_done + n) / 18000)          # the T-LDM writer learns late: weight falls over the first 18k steps
        if ahead_opt is not None:
            ahead_opt.zero_grad(set_to_none=True)
        with torch.autocast("cpu", dtype=torch.bfloat16, enabled=half_cpu):          # the step only: every measurement below stays fp32
            info = backward_in_parts(cand, ids, seg, lm, int(os.environ.get("QALAM_MICRO", "0")), tldm_weight=tl, next_latent=ahead)
        if info is None:
            say("non-finite loss: the copy stops here (nothing of it is merged unless it measures better)")
            break
        torch.nn.utils.clip_grad_norm_(cand.parameters(), 1.0)
        opt.step()
        if ahead_opt is not None:
            ahead_opt.step()
        n += 1
        last = info["causal"]
        if n % 20 == 0:
            say(f"copy step {n} causal {last:.3f} tldm {info['tldm']:.3f}")
    return cand, n, last


@torch.no_grad()
def tool_id_accuracy(model: Qalam, cfg, items: list[dict]) -> float:
    """Teacher-forced: at the position right after TOOL_BEGIN, is the model's top token the right tool's id? (the tool CHOICE, measured on shapes never trained on)"""
    model.eval()
    sp = cfg.special_id("TOOL_BEGIN")
    ok = n = 0
    for it in items[:200]:
        ids = it["ids"]
        i = ids.index(sp)
        x = torch.tensor([ids[: i + 1][-(cfg.max_seq - 1):]])
        logits, _ = model(x)
        n += 1
        ok += int(int(logits[0, -1].argmax()) == ids[i + 1])
    return ok / max(1, n)


def mean_loss(model: Qalam, rows: dict) -> float:
    ls = row_losses(model, rows)
    return sum(ls) / max(1, len(ls))


def backoff_lr(ledger: Path, step: int, base: float) -> float:
    """The rate for this round: halved for every direct round in a row that was rolled back from this same step, down to an eighth. Each such round restarts from the same
    weights, so at the same rate it failed the same way (01-01: two rounds of 360 and 240 steps, every path a little worse both times). The gate does not change."""
    n = 0
    try:
        rows = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return base
    for row in reversed(rows):
        if row.get("decision") != "rolled-back" or row.get("step_before") != step:
            break
        n += 1
    return base / 2 ** min(n, 3)


# ------------------------------------------------------------------------------------------------ direct training: the model itself goes on
def direct_round(live: Qalam, domains: dict, cfg, step: int, parent, tok, tok_sha: str, before: dict, tool_acc_before: float, max_steps: int | None) -> int:
    global LR
    LR = backoff_lr(STATE / "selfimprove_ledger.jsonl", step, DIRECT_LR)
    say(f"direct round learning rate {LR:.2e}")
    opt_file = STATE / "opt.pt"
    box: dict = {}
    if opt_file.exists():
        blob = torch.load(opt_file, map_location="cpu", weights_only=True)
        # an optimizer state from another step OR another size is dropped, never mixed in (the small model's file stayed in the release after it was grown)
        if blob.get("step") == step and blob.get("config", FROZEN_HASH["small"]) == config_hash(cfg):
            box["state"] = blob["opt"]
    trained, n_steps, last_loss = train_copy(live, domains, step, BUDGET_S, max_steps=max_steps, opt_box=box)
    before = {**before, "long": mean_loss(live, domains["long"]["held"])}       # recall of the fact hidden in a long document
    after = {d: mean_loss(trained, domains[d]["held"]) for d in before}
    if "vision" in domains:
        say(f"vision held-out loss {mean_loss(live, domains['vision']['held']):.3f} -> {mean_loss(trained, domains['vision']['held']):.3f}")
    for name in ("grounded", "draw", "shapes", "hearing", "speech", "motion"):              # reported beside the gate: they are new paths, their first rounds must not refuse the others
        if name in domains:
            say(f"{name} held-out loss {mean_loss(live, domains[name]['held']):.3f} -> {mean_loss(trained, domains[name]['held']):.3f}")
    worse = grown(before, after)
    kept = n_steps > 0 and not worse
    start = step
    if kept:
        step += n_steps
        save_checkpoint(STATE / "ckpt.pt", trained, step, parent_sha=parent, meta={"config_hash": config_hash(cfg), "notebook": "selfimprove", "stage": "direct", "tokenizer_sha256": tok_sha})
        tmp = STATE / "opt.pt.tmp"
        torch.save({"step": step, "config": config_hash(cfg), "opt": box["opt"].state_dict()}, tmp)
        os.replace(tmp, opt_file)
    model, shown = (trained, after) if kept else (live, before)
    decision = "trained" if kept else ("rolled-back" if worse else "no-change")
    reason = f"held-out loss grew on {', '.join(worse)}" if worse else ("" if kept else "no step was trained")
    say(f"direct round: {decision} {reason} | " + " ".join(f"{d} {before[d]:.3f}->{after[d]:.3f}" for d in before))
    tool_acc_after = tool_id_accuracy(model, cfg, domains["tools"]["held_items"])
    gen = sum(shown.values()) / len(shown)
    try:
        from pretrain import write_samples  # noqa: PLC0415
        write_samples(model, tok, step, gen)
    except Exception as exc:  # noqa: BLE001
        say(f"samples skipped ({type(exc).__name__})")
    line = {"t": int(time.time()), "candidate": f"direct training, {n_steps} steps on {', '.join(before)}", "decision": decision, "reason": reason, "copy_steps": n_steps,
            "step_before": start, "step_after": step, "merged": kept, "loss_before": before, "loss_after": shown, "loss_trained": after,
            "tool_choice_before": round(tool_acc_before, 3), "tool_choice_after": round(tool_acc_after, 3), "tools": len(tools.ORDER)}
    with open(STATE / "selfimprove_ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    with open(STATE / "progress.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"step": step, "held_loss": round(gen, 4), "slice_steps": n_steps, "merged": kept, "t": int(time.time())}) + "\n")
    summary = {"path": "direct", "decision": decision, "reason": reason, "merged_components": [], "repaired": [], "end_step": step, "start_step": start, "total_steps": 0,
               "held_before": sum(before.values()) / len(before), "held_after": gen, "loss_before": before, "loss_after": shown, "tool_choice_before": tool_acc_before,
               "tool_choice_after": tool_acc_after, "tools": len(tools.ORDER), "seconds": round(time.time() - _T0), "t": int(time.time()), "data_mix": list(MIX_REPORT)}
    if SIZE != "tiny":
        try:
            import agent_exam  # noqa: PLC0415
            summary["agent_exam"] = agent_exam.run(model, tok.encode, tok.decode)
            say(f"agent exam: {summary['agent_exam']['passed']}/{summary['agent_exam']['total']} {summary['agent_exam']['by']}")
        except Exception as exc:  # noqa: BLE001 - the exam reports; it never costs the round
            say(f"agent exam not run ({type(exc).__name__}: {str(exc)[:120]})")
    (STATE / "last_slice.json").write_text(json.dumps(summary), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0


# ------------------------------------------------------------------------------------------------ one round
def practise_round(live, cfg, tok, domains: dict, step: int) -> None:
    """The model's own verified attempts join this round's reasoning rows (self_practice.py). QALAM_PRACTICE=0 turns it off; a failure costs nothing but this practice."""
    if os.environ.get("QALAM_PRACTICE", "1").strip() == "0" or "think" not in domains:
        return
    try:
        import self_practice  # noqa: PLC0415
        rows, stats = self_practice.practise(live, cfg, tok.encode, tok.decode, random.Random(step), tasks=2 if SIZE == "tiny" else 16, max_new=8 if SIZE == "tiny" else 120)
        if rows:
            extra = pack(cfg, [x[0] for x in rows], SEQ, loss_masks=[x[1] for x in rows])
            domains["think"]["train"] = {k: torch.cat([v, extra[k]]) for k, v in domains["think"]["train"].items()}
        with open(STATE / "practice_ledger.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"step": step, **stats}) + "\n")
        say(f"own practice: solved {stats['solved']} of {stats['tasks']} checkable problems (first try {stats['pass_at_1']:.0%})")
    except Exception as exc:  # noqa: BLE001
        say(f"own practice skipped: {type(exc).__name__}: {str(exc)[:160]}")


DONOR_EVERY = int(os.environ.get("QALAM_DONOR_EVERY", "6"))          # one round in six takes pieces from a donor (0 = never)


def donor_due(ledger: Path) -> bool:
    try:
        rounds = sum(1 for _ in open(ledger, encoding="utf-8"))
    except OSError:
        return False
    return DONOR_EVERY > 0 and SIZE == "base" and rounds % DONOR_EVERY == DONOR_EVERY - 1


def donors_tried(ledger: Path) -> list[str]:
    """The donors earlier rounds already measured, oldest first."""
    out: list[str] = []
    try:
        for line in open(ledger, encoding="utf-8"):
            one = json.loads(line).get("donor_id")
            if one:
                out.append(one)
    except (OSError, ValueError):
        pass
    return out


def find_donor(live: Qalam) -> str:
    """Qalam searches for its own donor by its own shape (qalam/donor_search.py); when every compatible one has been measured, the oldest comes round again."""
    from qalam import donor_search  # noqa: PLC0415
    attn = live.blocks[0].attn
    tried = donors_tried(STATE / "selfimprove_ledger.jsonl")
    found = donor_search.discover(attn.hd, attn.h // attn.kv, exclude=tried, limit=1) or donor_search.discover(attn.hd, attn.h // attn.kv, exclude=tried[-1:], limit=1)
    if not found:
        raise RuntimeError("the search found no compatible open donor")
    say(f"donor search: {found[0]['id']} ({found[0]['fit']} fit, {found[0]['downloads']} downloads)")
    return found[0]["id"]


def donor_copy(live: Qalam, domains: dict, tok, source=None) -> tuple[Qalam, str]:
    """A copy of the live model with a donor's pieces rewritten into it and repaired on Qalam's own rows (qalam/donor.py); the ordinary merge gates judge it next."""
    from qalam import donor as donor_mod  # noqa: PLC0415
    if source is None:
        from donor_source import HFDonor  # noqa: PLC0415
        source = HFDonor(find_donor(live))
    rng = random.Random(17)
    rows = [r for d in ("ar", "en", "code") if d in domains for r in domains[d]["train"]["ids"].tolist()]
    rng.shuffle(rows)
    texts = [tok.decode([t for t in r if 0 < t < tok.vocab_size]) for r in rows[:96]]

    def offsets(text):
        e = tok.tok.encode(text)
        return list(e.ids), list(e.offsets)

    steps = int(os.environ.get("QALAM_DONOR_REPAIR_STEPS", "60"))
    batches = [torch.tensor([rows[(k * 2 + i) % len(rows)][:256] for i in range(2)]) for k in range(steps)]
    return donor_mod.build_candidate(live, source, texts, offsets, batches, steps=steps, log=say), getattr(source, "id", "?")


def main() -> int:
    STATE.mkdir(parents=True, exist_ok=True)
    cfg = config()
    if SIZE != "tiny":
        assert config_hash(cfg) == FROZEN_HASH[SIZE], "the frozen architecture changed: retraining from scratch is required"
    torch.set_num_threads(int(os.environ.get("QALAM_THREADS", "4")))
    torch.manual_seed(0); random.seed(0)
    tok_path = STATE / "tokenizer.json"
    if not tok_path.exists():
        raise SystemExit("no tokenizer in the state: the tokenizer is learned once by train/pretrain.py's first slice (or tiny mode); this path never changes it")
    tok = QalamTokenizer.load(tok_path)
    tok.check_contract(cfg)
    tok_sha = hashlib.sha256(tok_path.read_bytes()).hexdigest()
    ckpt = STATE / "ckpt.pt"
    step, parent = 0, None
    if ckpt.exists():
        if SIZE == "base":
            grow_state(ckpt, cfg)
        live, side = load_checkpoint(ckpt, expect_hash=config_hash(cfg))
        step, parent = int(side["step"]), side["sha256"]
        meta = side.get("meta") or {}
        if meta.get("tokenizer_sha256") and meta["tokenizer_sha256"] != tok_sha:
            raise SystemExit("refusing to continue: the tokenizer differs from the one this checkpoint was trained with")
    else:
        live = Qalam(cfg)
    say(f"live weights at step {step}; building the data")
    domains = build_domains(tok, cfg)
    slices, guards = make_slices(domains)
    add_vision(tok, cfg, domains, step)
    add_media(tok, cfg, domains, step)
    publish_refiner()
    add_lessons(tok, cfg, domains)
    live, step, parent = adopt_tpu(live, domains, cfg, step, parent, tok_sha)
    practise_round(live, cfg, tok, domains, step)
    before = {d: mean_loss(live, domains[d]["held"]) for d in DOMAINS}
    tool_acc_before = tool_id_accuracy(live, cfg, domains["tools"]["held_items"])
    say(f"held-out loss before: " + " ".join(f"{d}={v:.3f}" for d, v in before.items()) + f" | tool choice {tool_acc_before:.2f}")

    max_steps = int(os.environ["QALAM_MAX_STEPS"]) if os.environ.get("QALAM_MAX_STEPS") else None
    cand, donor_id = None, None
    if MODE == "donor" or (MODE == "direct" and donor_due(STATE / "selfimprove_ledger.jsonl")):
        try:
            cand, donor_id = donor_copy(live, domains, tok)
        except Exception as exc:  # noqa: BLE001 - no donor this time: the ordinary round runs
            say(f"donor round skipped ({type(exc).__name__}: {str(exc)[:160]})")
    if cand is None and MODE in ("direct", "donor"):
        return direct_round(live, domains, cfg, step, parent, tok, tok_sha, before, tool_acc_before, max_steps)
    if cand is None:
        cand, n_steps, last_loss = train_copy(live, domains, step, BUDGET_S, max_steps=max_steps)
        say(f"the copy trained {n_steps} steps (last causal {last_loss:.3f}); taking it apart")
        alphas, what = os.environ.get("QALAM_ALPHAS", "0.25,0.5,1.0"), f"own copy, {n_steps} steps on language, code and {len(tools.ORDER)} tools"
    else:
        n_steps, alphas, what = 0, os.environ.get("QALAM_DONOR_ALPHAS", "0.05,0.1,0.25"), "donor pieces taken apart and repaired"
    policy = Policy(alphas=tuple(float(x) for x in alphas.split(",")), max_components=int(os.environ.get("QALAM_MAX_COMPONENTS", "24")))
    rnd, bl = decompose_round(live, cand.state_dict(), slices, guards, policy, candidate=what, log=say)
    say(f"round: {rnd.decision} ({rnd.reason})")
    extra: dict = {"donor": n_steps == 0, "donor_id": donor_id, "copy_steps": n_steps, "step_before": step, "live_before": weights_hash(live)[:16]}
    merged = False
    if rnd.decision == "candidate":
        new_hash, snap = merge(live, bl, rnd)
        ok, res = live_check(live, snap, slices["audit"], policy)
        extra["live_check"] = {**res, "ok": ok}
        if ok:
            merged, step = True, step + n_steps
            parent = save_checkpoint(ckpt, live, step, parent_sha=parent, meta={"config_hash": config_hash(cfg), "notebook": "selfimprove", "stage": "selfimprove", "tokenizer_sha256": tok_sha,
                                                                              "why": "merged components: " + ",".join(rnd.spec)})
            say(f"merged {len(rnd.spec)} components; version saved at step {step}")
        else:
            rollback(live, snap)
            rnd.decision, rnd.reason = "rolled-back", "the live check after the merge was worse than the weights it replaced"
            say("rolled back: " + rnd.reason)
    after = {d: mean_loss(live, domains[d]["held"]) for d in DOMAINS}
    tool_acc_after = tool_id_accuracy(live, cfg, domains["tools"]["held_items"])
    extra.update(merged=merged, step_after=step, loss_before=before, loss_after=after, tool_choice_before=round(tool_acc_before, 3), tool_choice_after=round(tool_acc_after, 3), tools=len(tools.ORDER))
    try:                                                                       # what Qalam writes now, for the owner's report (the same fixed prompts as the old slices)
        from pretrain import write_samples  # noqa: PLC0415
        write_samples(live, tok, step, gen_held := sum(after.values()) / len(after))
    except Exception as exc:  # noqa: BLE001 - samples are a courtesy, never a reason to fail the round
        say(f"samples skipped ({type(exc).__name__})")
    append_ledger(STATE / "selfimprove_ledger.jsonl", rnd, extra)
    gen = sum(after.values()) / len(after)
    with open(STATE / "progress.jsonl", "a", encoding="utf-8") as f:           # the report's curve: the mean held-out loss over the domains, one line per round
        f.write(json.dumps({"step": step, "held_loss": round(gen, 4), "slice_steps": n_steps, "merged": merged, "t": int(time.time())}) + "\n")
    summary = {"path": "decompose", "donor": extra["donor"], "decision": rnd.decision, "reason": rnd.reason, "merged_components": list(rnd.spec), "repaired": rnd.repaired, "end_step": step, "start_step": step - (n_steps if merged else 0),
               "total_steps": 0, "held_before": sum(before.values()) / len(before), "held_after": gen, "loss_before": before, "loss_after": after, "tool_choice_before": tool_acc_before,
               "tool_choice_after": tool_acc_after, "tools": len(tools.ORDER), "seconds": round(time.time() - _T0), "t": int(time.time()), "data_mix": list(MIX_REPORT)}
    rot = {d: domains[d]["rotating_held"] for d in DOMAINS if "rotating_held" in domains[d]}
    if rot:                                                                    # the round's own (rotating) held-out rows, beside the frozen set the decision uses
        summary["rotating_held_after"] = {d: mean_loss(live, rot[d]) for d in rot}
        summary["held_kind"] = "frozen (rows 0..frozen_rows of each mix source); rotating_held_after = this round's own held-out rows"
    (STATE / "last_slice.json").write_text(json.dumps(summary), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
