"""
The GitHub-hosted merge + repair + evaluation job ("الدمج والتقييم على CPU").

Merging checkpoints is CPU work: until now it ran inside the chat-stage notebook and spent hours of the weekly
Kaggle GPU quota on it. This job does the same thing — the same repair stage, the same guarded merge, the same gate —
on the free GitHub Actions runner, and publishes the result to its OWN dataset `sham-merged-checkpoint`. It never
overwrites another lineage: the chat stage (and anything else) finds it by the `sham*` discovery rule and merges it
as one more source, through its own gate.

    1. base      the chat stage's checkpoint (else the multimodal stage's); our own merged lineage continues
                 only while no newer base appeared
    2. sources   every model dataset of the account (KNOWN_SOURCES + sham-crawl-* + any other sham* dataset),
                 each repaired (sham_repair) and merged only if it improves EVERY skill on the held-out gate
    3. gate      text (the general mixture), chat (held-out dialogues) and image/audio (fixed pairs), all held out
    4. report    before/after on the same held-out sets → Telegram (if the bot secrets exist)

    python sham_ci_merge.py
"""

from __future__ import annotations

import copy
import json
import re
import os
import shutil
import time
from pathlib import Path

import torch
from sham_plain_report import plain_summary

OWN = "sham-merged-checkpoint"
WORK = Path(os.environ.get("SHAM_WORK", "/tmp/sham_ci_merge"))
MAX_SOURCES_PER_RUN = 12



def _fingerprint(path) -> str:
    """Content fingerprint of a checkpoint file: size + sha1 of its first and last MiB (cheap; two different training runs never collide)."""
    import hashlib
    try:
        size = os.path.getsize(path)
        h = hashlib.sha1(str(size).encode())
        with open(path, "rb") as f:
            h.update(f.read(1 << 20))
            f.seek(max(0, size - (1 << 20)))
            h.update(f.read(1 << 20))
        return h.hexdigest()
    except Exception:
        return ""

def _step_of(path: Path) -> int:
    return int(torch.load(path, map_location="cpu", weights_only=False, mmap=True).get("step") or 0)


MAIN_LINE = (("sham-chat-checkpoint", "final_chat.pt"), ("sham-multimodal-checkpoint", "final_multimodal.pt"), ("sham-crawl-checkpoint", "final.pt"),
             ("sham-grown-checkpoint", "final_grown.pt"))
# The ONE line that is served (sham_one_line, owner 2026-12-09). Until 01-01 this job did not know it and merged onto a retired lineage tens of thousands of steps behind, so what it
# published could only reach the line as a few donor pieces. When the line is there it IS the base; the list above is the fallback.
SERVED_LINE = ("sham-one-checkpoint", "final_merged.pt")
HYSTERESIS = 1.05      # the recorded base stays unless another main-line checkpoint is better by more than 5%


from sham_base_select import make_probe  # noqa: E402,F401  (the measured-base probe now lives in one shared module)


def pick_base(fetch, own_name: str = OWN, probe=None, log=print):
    """(checkpoint, folder, label, progress). The base is the MEASURED-best main-line checkpoint (probe), not the first by name. Our merged
    lineage continues only while that base is still the best and has not moved on."""
    cands = []
    for name, pattern in MAIN_LINE:
        root = fetch(name)
        hits = sorted(root.rglob(pattern)) if root else []
        toks = sorted(root.rglob("sham_small_tokenizer.json")) if root else []
        if hits:
            cands.append((hits[0], hits[0].parent, name, toks[0] if toks else None))
    own = fetch(own_name)
    own_ckpt = sorted(own.rglob("final_merged.pt")) if own else []
    progress = {}
    if own:
        for p in own.rglob("merge_progress.json"):
            try:
                progress = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    line = fetch(SERVED_LINE[0])
    line_hits = sorted(line.rglob(SERVED_LINE[1])) if line else []
    line_toks = sorted(line.rglob("sham_small_tokenizer.json")) if line else []
    served = (line_hits[0], line_hits[0].parent, SERVED_LINE[0], None) if line_hits and line_toks else None
    if not cands and not served:
        raise FileNotFoundError("لا توجد نقطة حفظ للمحادثة ولا للمرحلة الثانية.")
    main = served or cands[0]
    if served is None and probe is not None and len(cands) > 1:
        from sham_base_select import choose_base
        edge = {}
        try:
            from sham_media_edge import EDGE_TOLERANCE, better_tokenizer_lineages
            current = (own_ckpt[0].parent if own_ckpt else cands[0][1])
            edge = better_tokenizer_lineages([(c[2], c[1]) for c in cands], current, log=log)
        except Exception as exc:
            log(f"⚠ مقارنة مُرمِّزات الصور بين السلالات لم تعمل: {type(exc).__name__}: {str(exc)[:100]}")
        best, scores = choose_base([(c[2], c[0], c[3]) for c in cands], probe, keep=progress.get("base"), log=log,
                                   prefer=("sham-grown-checkpoint",), edge=edge)
        if scores:
            main = next(c for c in cands if c[2] == best)
    main = (main[0], main[1], main[2])
    main_step = _step_of(main[0])
    if own_ckpt and progress.get("base") == main[2] and int(progress.get("base_step", -1)) >= main_step:
        return own_ckpt[0], own_ckpt[0].parent, f"{own_name} (يكمل من ناتجه السابق)", progress
    return main[0], main[1], main[2], {"base": main[2], "base_step": main_step, "merged": {}}


_FROZEN: dict = {}      # {"text": the exact gate text}: stored in merge_progress.json so EVERY run (and every candidate) is measured on the same words




def _live_stamp() -> str:
    """When the live line was last updated, as Kaggle reports it ('' if unreadable). The self-update coordinator also publishes to this dataset; this job runs for hours on a base it downloaded at the start, so
    before publishing it re-reads the stamp: a changed stamp means an apply landed meanwhile and publishing this stale merge would overwrite it (race found 2026-12-05: merge-eval published at 06:47 from a 04:51 download)."""
    import subprocess
    try:
        r = subprocess.run(["kaggle", "datasets", "list", "--mine", "--search", "sham-merged-checkpoint", "--csv"], capture_output=True, text=True, timeout=120)
        for line in r.stdout.splitlines():
            if line.startswith("jonsnowjonsnow/sham-merged-checkpoint,"):
                return ",".join(line.split(",")[:4])
    except Exception:                                                       # noqa: BLE001
        pass
    return ""


def no_worse_than_current(current_root, score, after: dict, max_regress: float, device: str = "cpu") -> tuple[bool, str]:
    """Another writer published here while this merge ran. Until 01-01 this run's work was then thrown away, every time (the self-update writes every 3 h, this job takes
    4.6 h). Now both are measured on the same held-out sets: ours replaces it only when no skill is worse than the newer one's."""
    from checkpoint import load_checkpoint
    hits = sorted(current_root.rglob("final_merged.pt")) if current_root else []
    if not hits:
        return False, "النسخة الأحدث لم تُقرأ"
    other, _step, _ = load_checkpoint(hits[0], map_location=device)
    theirs = score(other)
    worse = {k: (theirs[k], after[k]) for k in after if after[k] > theirs.get(k, 0.0) * (1 + max_regress)}
    said = ", ".join(f"{k} {theirs.get(k, 0):.3f}→{v:.3f}" for k, v in after.items())
    return not worse, said


def default_gate(model, tokenizer, base_dir: Path, device: str, build_media: bool = True):
    """Held-out batches per skill (text / chat / media). Never trained on by this job."""
    from sham_chat import _chat_plan, batch_examples, build_chat_example, load_arabic_dialogues, split_holdout
    import sham_text_mix

    gate: dict = {}
    max_len = min(1024, model.cfg.max_seq_len)
    # text: FROZEN. The "fixed-seed" stream returned different documents on different runs (23/24 sources, a live web stream): the SAME head scored text 4.105,
    # 4.141 and 4.404 on three runs (2026-10-19), a spread 5-10x larger than the effects the gate decides on. The first run now stores the exact text in
    # merge_progress.json and every later run (and every candidate in it) is scored on those very words.
    L = min(512, max_len)
    need = 40 * L
    text = _FROZEN.get("text")
    if not text:
        files = sham_text_mix.stream_mix(str(WORK / "gate_text"), max_documents=140, seed=4242, documents_per_file=70,
                                         sources=sham_text_mix.GATE_SOURCES)
        text = "\n".join(Path(f).read_text(encoding="utf-8") for f in files if f.endswith(".txt"))
        n_ids = max(len(tokenizer.encode(text)), 1)
        text = text[: int(len(text) * min(1.0, need * 1.15 / n_ids)) + 1]       # only what the 40 windows need (~100 KB)
        _FROZEN["text"] = text
    ids = tokenizer.encode(text)
    wins = [ids[i:i + L] for i in range(0, len(ids) - L + 1, L)][:40]
    gate["text"] = [torch.tensor(wins[i:i + 4]) for i in range(0, len(wins) - 3, 4)][:10]
    # chat: held-out dialogues
    try:
        dialogues, _ = load_arabic_dialogues({}, 800, plan=_chat_plan(extra=False))     # the four Arabic sets only: the yardstick must not move when training sources are added
        _, hold = split_holdout(dialogues, seed=7)
        ex = [build_chat_example(tokenizer.encode(q), tokenizer.encode(a), max_len=max_len) for q, a in hold]
        gate["chat"] = batch_examples(ex, 8)[:8]
    except Exception as exc:
        print(f"⚠ تعذّر ميزان المحادثة: {exc}")
    # media: the fixed image/audio pairs
    if build_media:
        try:
            from sham_data_sources import Ledger
            from sham_media_link import _examples, _pairs, collect_fixed_pairs
            from tokenizer_select import select_pretrained_tokenizer
            img = select_pretrained_tokenizer("image", base_dir)
            aud = select_pretrained_tokenizer("audio", base_dir)
            if img and aud:
                (itok, _s1, _), (atok, _s2, _) = img, aud
                itok, atok = itok.to("cpu").eval(), atok.to("cpu").eval()
                ledgers = {k: Ledger.load(k, name=f"ci_{k}") for k in ("image", "audio")}
                fixed = collect_fixed_pairs(("image", "audio"), ledgers, workdir=str(WORK / "fixed_pairs"),
                                            image_size=itok.cfg.image_size)
                media = []
                for kind, manifest in fixed.items():
                    pairs = _pairs(kind, manifest, tokenizer, itok if kind == "image" else atok)
                    gen, und = _examples(kind, pairs, True, tokenizer)   # returns (generation, understanding) lists, not one list
                    media += gen + und
                if media:
                    gate["media"] = batch_examples(media, 4)[:6]
        except Exception as exc:
            print(f"⚠ تعذّر ميزان الوسائط: {exc}")
    return {k: v for k, v in gate.items() if v}


def run(fetch=None, publish=None, gate_builder=default_gate, sources=None, device: str = "cpu", publish_on_change: bool = True,
        max_sources: int = MAX_SOURCES_PER_RUN, auto_hook=None) -> dict:
    from checkpoint import load_checkpoint, save_checkpoint
    from sham_inputs import fetch_dataset, publish_dataset
    import sham_merge
    from sham_merge import KNOWN_SOURCES, batches_loss, guarded_merge, latest_checkpoint, load_source
    from text_tokenizer import ShamTextTokenizer

    fetch, publish = fetch or fetch_dataset, publish or publish_dataset
    t0 = time.time()
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    stamp_at_start = _live_stamp() if fetch is fetch_dataset else ""
    ckpt, base_dir, label, progress = pick_base(fetch, probe=make_probe(device) if fetch is fetch_dataset else None)
    model, step, _ = load_checkpoint(ckpt, map_location=device)
    tokenizer = ShamTextTokenizer.load(str(sorted(base_dir.rglob("sham_small_tokenizer.json"))[0]))
    print(f"نقطة الانطلاق: {label} — الخطوة {step:,}")
    # the repair stage compares foreign image/audio rows with the base's own tokenizers kept in /kaggle/working
    ref = Path("/kaggle/working")
    if ref.exists() and os.access(ref, os.W_OK):
        for f in ("sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt"):
            for src in base_dir.rglob(f):
                shutil.copy2(src, ref / f)
                break
    _FROZEN.clear()
    if progress.get("gate_text"):
        _FROZEN["text"] = progress["gate_text"]
    gate = gate_builder(model, tokenizer, base_dir, device)
    new_gate = False
    if _FROZEN.get("text") and progress.get("gate_text") != _FROZEN["text"]:
        progress["gate_text"] = _FROZEN["text"]
        new_gate = True
    assert gate, "لا ميزان (لا نص ولا محادثة ولا وسائط) — لا دمج بلا ميزان"
    print("الميزان: " + ", ".join(f"{k}={len(v)} دفعة" for k, v in gate.items()))
    score = lambda m: {k: batches_loss(m, v, device) for k, v in gate.items()}
    before = score(model)

    merged = progress.setdefault("merged", {})
    # 2026-10-17 (review): a source was never tried again at the same step, even after the gate's rule changed — candidates refused under the old rule
    # stayed refused forever. The rule is now part of the record: when it changes, every source gets one new try.
    from sham_merge import default_tolerance
    from sham_merge import skill_tolerance
    rule = f"tol={default_tolerance()};chat={skill_tolerance('chat', default_tolerance())};text={skill_tolerance('text', default_tolerance())};anchor=1;grid=7;gate=frozen-text-v2"
    if progress.get("merge_rule") != rule:
        if merged:
            report_note = f"🔁 قاعدة البوابة تغيّرت ({progress.get('merge_rule')} → {rule}): كل المصادر تُجرَّب مرة جديدة"
            print(report_note)
        merged.clear()
        progress.pop("tried_fp", None)
        progress["merge_rule"] = rule
    tried_fp = progress.setdefault("tried_fp", {})
    candidates, report = [], []
    changed = False
    # 2026-10-17: after the rule change every source is new at once; holding ALL their models in memory together (up to 12 x ~0.5 GB + the repair copies) starved the
    # runner twice ("received a shutdown signal" after 55-74 min, nothing published). Candidates are now merged through the gate in rounds of CHUNK and freed.
    chunk = max(1, int(os.environ.get("SHAM_MERGE_CHUNK", "3")))
    # 2026-12-17: checkpoints grew (cpu-track 4.6 GB, sham-checkpoint 2.6 GB): three of them in one round, plus the base and the repair copies, outgrew the
    # runner's 16 GB and the job was killed (exit 137, runs 50162385368 and the 11:56 one). A round now also closes once the candidates it holds reach a memory budget.
    budget = float(os.environ.get("SHAM_MERGE_BUDGET_GB", "5")) * 1e9
    held = 0

    def _bytes(m) -> int:
        try:
            return sum(t.numel() * t.element_size() for t in m.state_dict().values())
        except Exception:
            return 0

    accepted_steps: list = []
    max_regress = float(os.environ.get("SHAM_PUBLISH_MAX_REGRESS", "0.002"))     # the publish gate's own limit (below), also the limit on drift while merging

    def flush():
        nonlocal changed, held
        held = 0
        if candidates:
            lines = guarded_merge(model, list(candidates), score, anchor=before, drift=max_regress)
            report.extend(lines)
            changed = changed or any(l.startswith("✅") for l in lines)
            for l in lines:             # 2026-11-11: the head's step never moved (61,555) although trainers' work was merged in — carry the accepted candidate's step
                m = re.match(r"✅ .*\(خطوة ([\d,]+)\)", l)
                if m:
                    accepted_steps.append(int(m.group(1).replace(",", "")))
            candidates.clear()
            import gc
            gc.collect()
    tried_this_run = 0
    for name, pattern, rows in (sources if sources is not None else list(KNOWN_SOURCES)):
        if name in (label.split(" ")[0], OWN):      # 2026-10-17: the chat lineage is a candidate too (it used to be skipped by name: its skill never reached the merged model unless it was the base)
            continue
        if tried_this_run >= max_sources:
            report.append(f"⏭ {name}: يؤجَّل للتشغيل القادم (الحد {max_sources} مصدراً في التشغيل)")
            continue
        root = fetch(name)
        if not root:
            continue
        # 2026-10-19 (measured): a source counted as "tried" when its STEP NUMBER was <= the last tried one. Every trainer restarts from the merged head (step 61,555,
        # which never moved because nothing was accepted) and reaches ~62,6xx again, so every new checkpoint of sham-crawl-gh (holdout: image -22%, audio -45%, chat -10%)
        # was skipped as "tried before" and never reached the gate. "Tried" now means the SAME FILE CONTENT (size + head/tail hash), not the same step.
        fp = _fingerprint(latest_checkpoint(root, pattern))
        if fp and tried_fp.get(name) == fp:
            report.append(f"⏭ {name}: النقطة نفسها جُرّبت سابقاً (البصمة {fp[:8]})")
            shutil.rmtree(root, ignore_errors=True)
            continue
        loaded, why = load_source(root, pattern, model, tokenizer)
        if loaded is None:
            report.append(f"⏭ {name}: {why}")
            shutil.rmtree(root, ignore_errors=True)   # the runner's disk is small: keep only what is merged now
            continue
        other, other_step = loaded
        if not fp and merged.get(name, -1) >= other_step:      # no file to fingerprint: fall back to the old step rule
            report.append(f"⏭ {name}: الخطوة {other_step:,} جُرّبت سابقاً")
            shutil.rmtree(root, ignore_errors=True)
            continue
        if fp:
            tried_fp[name] = fp
        try:        # the ruler: the candidate ALONE on the gate's own held-out sets, next to the base — so a trainer's own holdout numbers can be compared with this ruler
            raw = score(other)
            report.append(f"📏 {name} (خطوة {other_step:,}) وحده على الميزان: " + ", ".join(f"{k}={v:.3f}" for k, v in raw.items())
                          + " | الأساس: " + ", ".join(f"{k}={v:.3f}" for k, v in before.items()))
        except Exception as exc:
            report.append(f"⚠ تعذّر قياس {name} وحده: {type(exc).__name__}: {str(exc)[:80]}")
        size = _bytes(other)
        if candidates and held + size > budget:
            flush()
        candidates.append((f"{name} (خطوة {other_step:,})", other.to(device), rows))
        held += size
        tried_this_run += 1
        merged[name] = other_step
        shutil.rmtree(root, ignore_errors=True)
        if len(candidates) >= chunk or held >= budget:
            flush()
    flush()
    after = score(model)
    # 2026-11-11 no-regress publish gate (run 42827855870 published text 4.590→4.624: each merge was inside its own tolerance, the sum was not): the head
    # is published only when NO skill on the gate is worse than before by more than SHAM_PUBLISH_MAX_REGRESS (relative, default 0.2%). Otherwise the
    # base is kept unchanged (the record of tried sources is still published so the same files are not retried).
    worse = {k: (before[k], after[k]) for k in before if after.get(k, 0.0) > before[k] * (1 + max_regress)}
    if changed and worse:
        report.append("⛔ بوابة عدم التراجع: لا يُنشر الدمج (ساءت مهارة) — " + ", ".join(f"{k} {a:.3f}→{b:.3f}" for k, (a, b) in worse.items()))
        model, step, _ = load_checkpoint(ckpt, map_location=device)
        after, changed, accepted_steps = dict(before), False, []
    if changed and accepted_steps and max(accepted_steps) > step:
        report.append(f"🔢 خطوة الرأس تتقدم {step:,} → {max(accepted_steps):,} (أعلى خطوة مدموجة)")
        step = max(accepted_steps)
    progress.update(base=progress.get("base", label), base_step=progress.get("base_step", step), merged=merged,
                    updated=time.time(), gate_before=before, gate_after=after)

    # settings Sham decides by itself from what it measures (sham_auto_config): the hook runs its experiment on the merged model and
    # returns the new settings; they travel inside merge_progress.json, which every notebook can read when it starts
    auto_changed = False
    if auto_hook is not None:
        try:
            new_auto, auto_line, candidate = auto_hook(model, tokenizer, progress.get("auto", {}))
            auto_changed = new_auto != progress.get("auto", {})
            progress["auto"] = new_auto
            report.append(auto_line)
            if candidate is not None:       # the copy trained on worked solutions + replay: adopted only if NO skill got worse
                after_c = score(candidate)
                worse = {k: (after[k], after_c[k]) for k in after if after_c.get(k, 1e9) > min(after[k] * 1.01, before[k] * (1 + max_regress))}   # no-regress vs the published base too
                if not worse:
                    model, after, changed = candidate.to(device), after_c, True
                    progress["gate_after"] = after
                    report.append("✅ تُبنّيت نسخة التفكير المتسلسل: الميزان بعد = " + ", ".join(f"{k}={v:.3f}" for k, v in after.items()))
                else:
                    report.append("❌ نسخة التفكير المتسلسل رُفضت (ساءت مهارة على الميزان): "
                                  + ", ".join(f"{k} {a:.3f}→{b:.3f}" for k, (a, b) in worse.items()))
            del candidate
        except Exception as exc:
            report.append(f"⚠ تعذّر قرار الإعدادات الذاتية: {type(exc).__name__}: {str(exc)[:100]}")

    # 2026-10-17 (measured): the head carries a step-53 image tokenizer (error 0.111) while the account holds ones at 0.040-0.044. The head moves to the clearly
    # better tokenizer ONCE (sham_media_edge.plan_switch); the media rows of that kind restart and every lineage that continues from the head relearns the SAME new ids.
    media_plan = {}
    if publish_on_change and os.environ.get("SHAM_MEDIA_SWITCH", "1").strip().lower() not in ("0", "off", "false", "no"):
        from sham_media_edge import plan_switch
        media_plan = plan_switch(base_dir, log=report.append)
    published = None
    moved = publish_on_change and stamp_at_start and _live_stamp() not in ("", stamp_at_start)
    if moved:
        try:
            newer = fetch(OWN, fresh=True) if fetch is fetch_dataset else fetch(OWN)
            better, said = no_worse_than_current(newer, score, after, max_regress, device)
        except Exception as exc:  # noqa: BLE001 - unreadable: keep what is there
            better, said = False, f"{type(exc).__name__}: {str(exc)[:80]}"
        report.append(f"⚖ كُتبت نسخة أحدث أثناء الدمج؛ مقارنتها بنسختنا على الميزان: {said} ⇒ {'تُنشر نسختنا' if better else 'تبقى الأحدث'}")
        print(report[-1], flush=True)
        moved = not better
    if moved:
        report.append("لم يُنشر: الخط الحي تغيّر أثناء الدمج (تطبيق من التطوير الذاتي)؛ نشر هذه النسخة كان سيمحوه. الدورة القادمة تدمج على الخط الجديد.")
        print("SKIP PUBLISH: the live line moved while this merge ran; the next cycle merges onto the new line", flush=True)
        publish_on_change = False
    if publish_on_change and (changed or auto_changed or media_plan or new_gate or not fetch(OWN)):
        up = WORK / "upload"
        up.mkdir()
        from sham_tok_id import stamp
        if media_plan:
            from sham_media_edge import reset_media_rows
            reset_media_rows(model, list(media_plan), log=report.append)
            progress.setdefault("media_epochs", []).append({"at": time.strftime("%Y-%m-%d %H:%M", time.gmtime()),
                                                            **{k: {"error": round(v[1], 4), "was": round(v[2], 4)} for k, v in media_plan.items()}})
        save_checkpoint(up / "final_merged.pt", model, step, extra=stamp(tokenizer))     # which text tokenizer it was trained with (served checks it)
        tokenizer.save(str(up / "sham_small_tokenizer.json"))
        for f in ("image_tokenizer.pt", "audio_tokenizer.pt"):
            for src in base_dir.rglob(f):
                shutil.copy2(src, up / f)
                break
        for kind, (new_path, _e_new, _e_cur) in media_plan.items():
            shutil.copy2(new_path, up / f"{kind}_tokenizer.pt")
        hist = progress.setdefault("history", [])      # the published model's skills over time: a slow drift shows here
        hist.append({"at": time.strftime("%Y-%m-%d %H:%M", time.gmtime()), "step": step, **{k: round(v, 4) for k, v in after.items()}})
        del hist[:-200]
        (up / "merge_progress.json").write_text(json.dumps(progress, ensure_ascii=False), encoding="utf-8")
        published = publish(up, OWN, f"merged on CPU (GitHub) from {label} at step {step:,}")
        if published and os.environ.get("MODELSCOPE_TOKEN"):
            # 2026-11-15: the cn trainer Studio reads the head from the ModelScope model repo, which a separate job refreshed only every other day: a new head sat on Kaggle
            # while the trainer kept starting from the old one. The merge now refreshes that copy itself, right after the Kaggle publish (never fatal: Kaggle stays the source of truth).
            try:
                from sham_inputs import publish_modelscope
                ms_head = publish_modelscope(up, "sham-merged", f"head at step {step:,} ({label})")
                report.append(f"🪞 نسخة الرأس على ModelScope: {ms_head or 'لم تُحدَّث (يبقى Kaggle المرجع)'}")
            except Exception as exc:  # noqa: BLE001
                report.append(f"🪞 تعذّر تحديث نسخة الرأس على ModelScope: {type(exc).__name__}: {str(exc)[:80]}")
    elif not changed:
        report.append("لا دمج جديد — لا نسخة جديدة تُنشر")
        # the record of tried sources still has to survive: publish only the progress when something new was tried
    try:
        plain = plain_summary(label, step, before, after, report, published) + "\n\n— التفاصيل الرقمية —\n"
    except Exception as exc:   # the plain summary must never stop the notice
        plain = f"(تعذّر الملخص بالكلمات: {type(exc).__name__})\n"
    text = (plain + "🧩 الدمج والتقييم على CPU (GitHub)\n" + f"الأساس: {label} (خطوة {step:,})\n"
            + "قبل: " + ", ".join(f"{k}={v:.3f}" for k, v in before.items())
            + "\nبعد: " + ", ".join(f"{k}={v:.3f}" for k, v in after.items()) + "\n" + "\n".join(report)
            + (f"\nنُشر إلى {published}" if published else "") + f"\n({(time.time() - t0) / 60:.0f} دقيقة)")
    print(text)
    return {"before": before, "after": after, "changed": changed, "published": published, "report": text,
            "model": model, "tokenizer": tokenizer}


def probe_hook(model, tokenizer, previous: dict):
    """Experiment on a COPY (publishes nothing) → the reasoning share Sham decides to train with from now on."""
    import sham_auto_config
    import sham_reasoning_probe
    pr = sham_reasoning_probe.probe(model, tokenizer, "cpu")
    new = sham_auto_config.decide_reasoning(pr, previous)
    candidate = pr.pop("trial", None) if (pr.get("ok") and new.get("reasoning_share", 0) > 0) else None
    if pr.get("ok"):
        line = (f"🔬 مسبار التفكير المتسلسل ({pr['steps']} خطوة، {pr['minutes']} د): خسارة الحلول {pr['before']['reason_loss']:.2f}→"
                f"{pr['after']['reason_loss']:.2f} | نص {pr['before']['text_loss']:.2f}→{pr['after']['text_loss']:.2f} | إصابة "
                f"{pr['before']['exact']:.0%}→{pr['after']['exact']:.0%} ⇒ قرار تلقائي: حصة التفكير المتسلسل {new.get('reasoning_share', 0):.0%}")
    else:
        line = f"🔬 مسبار التفكير المتسلسل لم يكتمل ({pr.get('error', '؟')}) — القرار السابق باقٍ: {previous.get('reasoning_share', 0):.0%}"
    return new, line, candidate


def main():
    res = run(auto_hook=probe_hook)
    try:   # real-source soak of the endless text pipeline on this (small, 7 GB) runner: evidence before CPU sessions may use it
        import sham_pipeline_soak
        res["soak"] = sham_pipeline_soak.soak(float(os.environ.get("SHAM_SOAK_SECONDS", "420")))
    except Exception as exc:
        print(f"soak: {exc}")
    try:
        from telegram_report import send_training_report
        send_training_report(os.environ.get("TELEGRAM_BOT_TOKEN") or "", res["report"][:4000])
    except Exception as exc:
        print(f"telegram: {exc}")


if __name__ == "__main__":
    import sys

    # no Kaggle credentials (the PR checker runs every changed module with a scrubbed environment) = nothing real to merge: self-test
    if (len(sys.argv) > 1 and sys.argv[1] == "--selftest") or not (os.environ.get("KAGGLE_USERNAME") or os.environ.get("KAGGLE_API_TOKEN")):
        import tempfile

        from checkpoint import save_checkpoint
        from model import ShamSmall, ShamSmallConfig
        from text_tokenizer import ShamTextTokenizer

        torch.manual_seed(0)
        cfg = ShamSmallConfig(vocab_size=42256, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=64)
        tok_path = Path(__file__).with_name("sham_general_tokenizer.json")
        td = Path(tempfile.mkdtemp())
        WORK = td / "work"
        main_m, good = ShamSmall(cfg), ShamSmall(cfg)
        target = {n: p.detach().clone() for n, p in good.named_parameters()}
        # "main" is a noisy version of the better source, so merging the source in helps on a gate made from it
        with torch.no_grad():
            for n, p in main_m.named_parameters():
                p.copy_(target[n] + 0.5 * torch.randn_like(p))
        d = {}
        for name, m, fname in (("sham-chat-checkpoint", main_m, "final_chat.pt"), ("sham-crawl-good", good, "final.pt")):
            (td / name).mkdir()
            save_checkpoint(td / name / fname, m, 5)
            shutil.copy(tok_path, td / name / "sham_small_tokenizer.json")
            d[name] = td / name
        pubs = []
        fetch = lambda n: d.get(n)
        publish = lambda up, name, msg: (pubs.append((name, sorted(p.name for p in Path(up).iterdir()))), name)[1]

        def gate_builder(model, tokenizer, base_dir, device):
            g = torch.Generator().manual_seed(1)
            with torch.no_grad():
                ids = torch.randint(0, 2000, (4, 32), generator=g)
            return {"text": [ids]}

        # the gate: loss of a model on fixed ids — a model closer to "good" must not be worse; use the good model's own
        # predictions as targets so that merging toward it lowers the loss
        def gate_builder2(model, tokenizer, base_dir, device):
            with torch.no_grad():
                ids = torch.randint(0, 2000, (4, 32))
                logits = good(ids)[0]
                labels = logits.argmax(-1)
            return {"text": [(ids, labels)]}

        import sham_inputs as _si
        mirrored = []
        real_pm = getattr(_si, "publish_modelscope", None)
        _si.publish_modelscope = lambda up_dir, name, msg: (mirrored.append((name, sorted(p_.name for p_ in Path(up_dir).iterdir()))), f"modelscope:acct/{name}")[1]
        os.environ["MODELSCOPE_TOKEN"] = "test-token-not-real"
        try:
            res = run(fetch=fetch, publish=publish, gate_builder=gate_builder2,
                      sources=[("sham-crawl-good", "final*.pt", [(0, 42256)])])
        finally:
            os.environ.pop("MODELSCOPE_TOKEN", None)
            if real_pm is not None:
                _si.publish_modelscope = real_pm
        assert res["changed"] and res["after"]["text"] < res["before"]["text"], res
        assert mirrored and mirrored[0][0] == "sham-merged" and "final_merged.pt" in mirrored[0][1] and "modelscope:acct/sham-merged" in res["report"], (mirrored, res["report"][-300:])
        assert pubs and pubs[0][0] == OWN and "final_merged.pt" in pubs[0][1] and "merge_progress.json" in pubs[0][1], pubs
        # a verdict Sham reached by itself travels in merge_progress.json and is published even when nothing was merged
        pubs.clear()
        up_dir = {}
        publish2 = lambda up, name, msg: (up_dir.update(json=json.loads((Path(up) / "merge_progress.json").read_text(encoding="utf-8"))),
                                          pubs.append(name), name)[1]
        res2 = run(fetch=fetch, publish=publish2, gate_builder=gate_builder2, sources=[],
                   auto_hook=lambda m, t, prev: ({"reasoning_share": 0.1}, "line", None))
        assert not res2["changed"] and pubs == [OWN] and up_dir["json"]["auto"] == {"reasoning_share": 0.1}, (res2, pubs, up_dir)
        assert "line" in res2["report"]
        # the trained copy is ADOPTED only when no skill got worse on the gate; a worse one is refused
        pubs.clear()
        res3 = run(fetch=fetch, publish=publish, gate_builder=gate_builder2, sources=[],
                   auto_hook=lambda m, t, prev: ({"reasoning_share": 0.1}, "line", copy.deepcopy(good)))
        assert res3["changed"] and res3["after"]["text"] < res3["before"]["text"] and "تُبنّيت" in res3["report"], res3
        pubs.clear()
        torch.manual_seed(5)
        ruined = copy.deepcopy(good)
        with torch.no_grad():
            for p_ in ruined.parameters():
                p_.add_(3.0 * torch.randn_like(p_))
        res4 = run(fetch=fetch, publish=publish, gate_builder=gate_builder2, sources=[],
                   auto_hook=lambda m, t, prev: ({"reasoning_share": 0.1}, "line", ruined))
        assert not res4["changed"] and "رُفضت" in res4["report"], res4
        # no-regress publish gate: a merge round that makes a gate skill worse is NOT published; an accepted merge carries the candidate's step
        import sham_merge as _sm
        real_gm = _sm.guarded_merge
        try:
            def bad_gm(model, cands, score_fn, anchor=None, drift=None):
                with torch.no_grad():
                    for p_ in model.parameters():
                        p_.add_(2.0 * torch.randn_like(p_))
                return [f"✅ {cands[0][0]}: دُمج بنسبة 0.50"]
            _sm.guarded_merge = bad_gm
            (td / "sham-crawl-good").mkdir(exist_ok=True)         # the merge frees a merged source's files: put a fresh one back
            save_checkpoint(td / "sham-crawl-good" / "final.pt", good, 7)
            shutil.copy(tok_path, td / "sham-crawl-good" / "sham_small_tokenizer.json")
            res5 = run(fetch=fetch, publish=publish, gate_builder=gate_builder2, sources=[("sham-crawl-good", "final*.pt", [(0, 42256)])])
            assert not res5["changed"] and "عدم التراجع" in res5["report"] and res5["after"] == res5["before"], res5["report"]

            def good_gm(model, cands, score_fn, anchor=None, drift=None):
                with torch.no_grad():
                    for n_, p_ in model.named_parameters():
                        p_.copy_(target[n_])
                return [f"✅ {cands[0][0]}: دُمج بنسبة 1.00"]
            _sm.guarded_merge = good_gm
            (td / "sham-crawl-good").mkdir(exist_ok=True)
            save_checkpoint(td / "sham-crawl-good" / "final.pt", good, 9)        # a new file (new fingerprint) at a later step
            shutil.copy(tok_path, td / "sham-crawl-good" / "sham_small_tokenizer.json")
            res6 = run(fetch=fetch, publish=publish, gate_builder=gate_builder2, sources=[("sham-crawl-good", "final*.pt", [(0, 42256)])])
            assert res6["changed"] and "5 → 9" in res6["report"], res6["report"]
        finally:
            _sm.guarded_merge = real_gm
        print("sham_ci_merge self-test OK")
    else:
        main()
