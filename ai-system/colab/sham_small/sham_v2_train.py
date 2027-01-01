"""
Sham v2 training (the lineage whose body is a transplanted chat-tuned donor and whose text vocabulary is the donor's own: SHAM_TEXT_VOCAB).

What a session does, in order (the Kaggle notebook kaggle_notebooks/sham_v2/sham_v2_train.ipynb is thin glue around these functions, so the logic is testable here on a tiny model):
  1. prepare_model():  resume from this lineage's own dataset (sham-v2-checkpoint) or build the native model from the donor (the transplant, in memory).
  2. freeze_for_media(): the donor body stays frozen; media/special embedding rows and low-rank adapters on attention/MLP projections train.
  3. batches: media pairs (the stage-2 collectors, notebook cells) + tool/code/ask examples (sham_tools_data.qwen3_tool_examples, the layout the engine sends)
     + Arabic chat (streamed instruction sets) so the language does not fade.
  4. train() (train.py: fp16 + GradScaler on GPU, wall-clock limit, checkpoints) and measure_tools(): a fixed set of tool cases answered through the SAME guarded
     generation the Studio uses, scored on name + required arguments.
  5. save and publish (notebook cells), with the tokenizer stamp so serve.py accepts it.
GPU when the quota allows, else CPU: train() and the restarter handle the device; nothing here depends on it.
"""
from __future__ import annotations

import json
import math
import os
import random
import time
from pathlib import Path

import torch

DEFAULT_DONOR = os.environ.get("SHAM_V2_DONOR", "Qwen/Qwen3-1.7B")
TEXT_VOCAB_DEFAULT = 151936
DEFAULT_DATASET = os.environ.get("SHAM_V2_DATASET", "sham-v2-checkpoint")       # the lineage's own checkpoint dataset; a CANDIDATE donor publishes to its own (never over the served one)


def donor_text_vocab(donor: str) -> int:
    """The text-vocabulary width of a donor (its embedding rows): SHAM_TEXT_VOCAB must be set to this BEFORE model.py is imported."""
    if donor == "Qwen/Qwen3-1.7B":
        return TEXT_VOCAB_DEFAULT
    from transformers import AutoConfig
    return int(AutoConfig.from_pretrained(donor).vocab_size)


def setup_env(text_vocab: int = TEXT_VOCAB_DEFAULT) -> None:
    """Must run BEFORE model.py is imported anywhere (the vocabulary layout is read at import)."""
    os.environ.setdefault("SHAM_TEXT_VOCAB", str(text_vocab))


def cpu_float32(dtype, device: str, cpuinfo: str = "/proc/cpuinfo", ram_bytes: int | None = None) -> bool:
    """Train in float32 instead of bfloat16 on a CPU without bfloat16 hardware when the body fits in RAM. Measured 2026-12-28 (AVX2 kernels): a bfloat16 backward pass is about 150x
    slower than float32 there -- four 11 h sessions of the 4B tools stage trained ZERO steps. SHAM_V2_CPU_FP32=0 turns this off."""
    if device != "cpu" or dtype is not torch.bfloat16 or os.environ.get("SHAM_V2_CPU_FP32", "").strip() == "0":
        return False
    try:
        flags = Path(cpuinfo).read_text()
    except OSError:
        flags = ""
    if "avx512_bf16" in flags or "amx_bf16" in flags:
        return False
    ram = ram_bytes if ram_bytes is not None else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return ram >= 28e9                                    # 4B parameters in fp32 are 16 GB, plus activations and the donor's loading


def save_stage(save, path, model, step: int, extra: dict) -> None:
    """Publish in the stage's configured precision even when it was trained in float32 (the served file and the 20 GB disk expect bfloat16); the model is widened again afterwards."""
    narrow = os.environ.get("SHAM_V2_DTYPE", "").strip().lower() == "bfloat16"
    was = next(model.parameters()).dtype
    if narrow and was is torch.float32:
        model.to(torch.bfloat16)
    try:
        save(path, model, step, extra=extra)
    finally:
        if next(model.parameters()).dtype is not was:
            model.to(was)


def prepare_model(donor: str, own_checkpoint: Path | None, device: str):
    """(model, step). Resume from the lineage's own checkpoint when there is one, else the in-memory transplant from the donor."""
    from checkpoint import load_checkpoint
    dtype = {"bfloat16": torch.bfloat16, "float16": torch.float16}.get(os.environ.get("SHAM_V2_DTYPE", "").strip().lower())      # "" = fp32 (the Qwen3-1.7B lineage)
    if cpu_float32(dtype, device):
        dtype = torch.float32
        print("CPU without bfloat16 hardware: training in float32 (the published file stays bfloat16)", flush=True)
    if own_checkpoint is not None and Path(own_checkpoint).is_file():
        model, step, _ = load_checkpoint(own_checkpoint, map_location="cpu")
        print(f"resumed from {own_checkpoint} (step {step})", flush=True)
    else:
        from sham_transplant import LazyDonor, native_model
        previous = torch.get_default_dtype()
        if dtype is not None:
            torch.set_default_dtype(dtype)               # a 3B donor in fp32 (12 GB) does not fit: the model is BUILT in the narrow dtype, tensor by tensor
        try:
            model = native_model(LazyDonor(donor), chat_format="qwen3" if "base" not in donor.lower() else "")
        finally:
            torch.set_default_dtype(previous)
        step = 0
        print(f"built the native model from the donor (step 0, {sum(p.numel() for p in model.parameters()) / 1e9:.2f}B parameters)", flush=True)
    rank = max(0, int(os.environ.get("SHAM_V2_ADAPTER_RANK", "8")))
    if rank:
        wrapped = model.enable_adapters(rank, float(os.environ.get("SHAM_V2_ADAPTER_ALPHA", "16")))
        print(f"enabled {wrapped} trainable low-rank adapters; donor base projections remain frozen", flush=True)
    if dtype is not None:
        model = model.to(dtype)
    return model.to(device), step


def freeze_for_media(model, text_vocab: int | None = None) -> int:
    """Freeze everything but the media/special rows of the token table. Returns how many rows are trainable."""
    tv = text_vocab or int(os.environ.get("SHAM_TEXT_VOCAB", TEXT_VOCAB_DEFAULT))
    for p in model.parameters():
        p.requires_grad_(False)
    w = model.token_embedding.weight
    if os.environ.get("SHAM_V2_STAGE", "").strip() == "tools":
        # the tools stage learns through the low-rank adapters only (tool calls are plain text, no new tokens): training the whole token table would allocate its gradient and the two
        # Adam moment buffers for ~150k rows nobody changes (about 3.7 GB of the 18.7 GB RAM peak, and the same again in every step checkpoint)
        for name, param in model.named_parameters():
            if name.endswith(".adapter_down") or name.endswith(".adapter_up"):
                param.requires_grad_(True)
        return 0
    w.requires_grad_(True)
    keep = torch.zeros(w.shape[0], 1, dtype=w.dtype, device=w.device)
    keep[tv:] = 1.0
    w.register_hook(lambda g: g * keep.to(g.device, g.dtype))
    for name, param in model.named_parameters():
        if name.endswith(".adapter_down") or name.endswith(".adapter_up"):
            param.requires_grad_(True)
    return int(w.shape[0] - tv)


def media_optimizer(model, lr: float = 2e-4):
    """AdamW over media rows and low-rank adapters only; donor base projections stay frozen."""
    trainable = [p for p in model.parameters() if p.requires_grad]
    if not trainable:
        raise RuntimeError("Sham v2 training has no trainable parameters")
    return torch.optim.AdamW(trainable, lr=lr, weight_decay=0.0, betas=(0.9, 0.95))


def identity_grounding_pairs() -> list[tuple[str, str]]:
    """Small factual SFT examples for Sham v2's app identity; training data only, never an inference-time fixed reply."""
    return [
        ("من أنت؟", "أنا شام v2، مساعد مستقل داخل تطبيق شام. نوفا مساعد منفصل وليس اسمي."),
        ("هل أنت نوفا؟", "لا، أنا شام v2. نوفا نموذج آخر يعمل بمسار منفصل."),
        ("أنت شام أم نوفا؟", "أنا شام v2، ولست نوفا. لكل نموذج مساره الخاص داخل التطبيق."),
        ("ما الفرق بينك وبين نوفا؟", "نحن نموذجان مختلفان في التطبيق؛ لكل واحد مسار واستدعاء مستقل. اسمي شام v2."),
        ("هل أنت شام القديم؟", "أنا إصدار شام v2، أما شام القديم فهو مسار آخر منفصل."),
        ("ما اسم النموذج الذي تتحدث من خلاله؟", "أنا أعمل بصفتي شام v2، ولا أتحدث باسم نوفا."),
        # what Sham v2 is (a general assistant, not an image tool): the app's real abilities, said plainly
        ("هل أنت أداة لإنشاء الصور فقط؟", "لا. أنا شام v2، مساعد ذكاء اصطناعي عام: أحادثك بالعربية وأجيب عن الأسئلة وأكتب وأراجع الكود، وأستطيع أيضاً صنع الصور والفيديو والصوت عندما تطلب ذلك."),
        ("ماذا تستطيع أن تفعل؟", "أنا شام v2. أتحدث معك وأشرح وأكتب وأبرمج وأبحث في الويب، وأعمل على مستودعات GitHub وعلى حاسوبي الخاص في التطبيق، وأصنع الصور والفيديو والصوت إذا طلبت."),
        ("ما هي أدواتك؟", "أدواتي في التطبيق: البحث في الويب، قراءة الملفات والمستودعات وتعديلها على GitHub، تشغيل الأوامر في حاسوبي الخاص، والموصلات التي تربطها أنت، وصنع الصور والفيديو والصوت. لا أستخدم أداة إلا إذا احتاجها طلبك."),
        ("هل تستطيع العمل على GitHub؟", "نعم، أنا شام v2 وأستطيع قراءة المستودع وتحليله وتعديل الملفات واقتراح التغييرات، وأطلب موافقتك قبل أي تغيير يكتب أو ينشر."),
        ("هل لديك حاسوب؟", "نعم، لي حاسوب خاص داخل التطبيق أشغّل عليه الأوامر وأقرأ الملفات وأجرّب الكود، وجلستي عليه منفصلة عن جلسات النماذج الأخرى."),
        ("من صنعك؟", "أنا شام v2، نموذج ذكاء اصطناعي ضمن تطبيق شام الذي يملكه مالك المشروع."),
        ("مرحبا من أنت وماذا تفعل؟", "أهلاً بك. أنا شام v2، مساعد ذكاء اصطناعي عام أتحدث معك وأساعدك في الكتابة والبرمجة والبحث، وأصنع الصور والفيديو والصوت عند الطلب."),
    ]


def tool_batches(tokenizer, n: int, batch_size: int, seed: int, system: str | None = None, max_len: int = 1100):
    """Padded (ids, labels) batches of tool / code / ask examples in the engine's own layout."""
    from sham_chat import batch_examples
    from sham_tools_data import qwen3_tool_examples
    ex = qwen3_tool_examples(tokenizer, random.Random(seed), n, system or "", max_len=max_len)
    return batch_examples(ex, batch_size)


def arabic_pairs_to_batches(tokenizer, pairs: list[tuple[str, str]], batch_size: int, system: str | None = None, max_len: int = 900):
    """(question, answer) pairs -> Qwen3-layout chat batches (loss on the answer only)."""
    from sham_chat import batch_examples
    end = tokenizer.encode("<|im_end|>")[-1]
    ex = []
    for q, a in pairs:
        p = tokenizer.encode(f"<|im_start|>user\n{q}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n")
        t = tokenizer.encode(a) + [end]
        if len(p) + len(t) <= max_len:
            ex.append((p + t, [-100] * len(p) + t))
    return batch_examples(ex, batch_size)


def _parse_call(text: str):
    import re
    m = re.search(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", text, re.S)
    if not m:
        return None
    try:
        o = json.loads(m.group(1))
        return str(o.get("name", "")), (o.get("arguments") or {})
    except ValueError:
        return None


@torch.no_grad()
def tool_case(rng) -> tuple[str, str, dict]:
    """One request with the tool it should call first. Some teaching cases answer in words only (refusing a page's order, saying it does not know): they are not
    a question about which tool to call, and reading a first step from them ended the 4B tools session (2026-12-31)."""
    from sham_tools_data import any_spec
    while True:
        user, steps, _ans = any_spec(rng)
        if steps:
            return user, steps[0][0], steps[0][1]


def measure_tools(model, tokenizer, n_cases: int = 24, seed: int = 4242, max_new: int = 90) -> dict:
    """A fixed set of tool cases (own seed, never trained on: training uses other seeds), answered through the Studio's guarded generation.
    valid = a well-formed call; right = the first call has the expected tool and every expected argument name."""
    from sham_studio_chat import qwen3_chat
    from sham_tools_data import tool_block, TOOL_SPECS
    rng = random.Random(seed)
    model.train(False)
    valid = right = asked = 0
    rows = []
    for _ in range(n_cases):
        user, name, args = tool_case(rng)
        names = list(dict.fromkeys([name] + rng.sample([t for t in TOOL_SPECS if t != name], 4)))
        rng.shuffle(names)
        prompt = f"{tool_block(names)}\n\nالمستخدم: {user}\nشام:"
        out = qwen3_chat(model, tokenizer, prompt, max_new)
        call = _parse_call(out)
        ok = call is not None
        good = bool(ok and call[0] == name and set(args) <= set(call[1]))
        valid += ok
        right += good
        asked += bool(ok and call[0] == "ask_user")
        rows.append({"user": user[:60], "expected": name, "got": call[0] if ok else None, "right": good})
    return {"cases": n_cases, "valid": valid, "right": right, "asked": asked, "rows": rows}


# Fixed arithmetic / short reasoning cases with one exact numeric answer (live 2026-12-11: Sham Pro answered 17 × 23 = 401). Never trained on: the gate only reads them.
REASONING_CASES: list[tuple[str, int]] = [
    ("كم يساوي 17 × 23؟ أجب بالرقم فقط.", 391), ("كم يساوي 48 + 76؟ أجب بالرقم فقط.", 124), ("كم يساوي 1000 - 387؟ أجب بالرقم فقط.", 613),
    ("كم يساوي 144 ÷ 12؟ أجب بالرقم فقط.", 12), ("كم يساوي 25 × 25؟ أجب بالرقم فقط.", 625), ("كم يساوي 9 × 8 + 7؟ أجب بالرقم فقط.", 79),
    ("اشترى أحمد 3 كتب سعر الواحد 45 ليرة، كم دفع؟ أجب بالرقم فقط.", 135), ("في صف 28 طالبًا غاب منهم 9، كم الحاضرون؟ أجب بالرقم فقط.", 19),
    ("قطار يسير 80 كم في الساعة، كم كيلومترًا يقطع في 3 ساعات؟ أجب بالرقم فقط.", 240), ("كم دقيقة في ساعتين ونصف؟ أجب بالرقم فقط.", 150),
    ("ما مربع العدد 13؟ أجب بالرقم فقط.", 169), ("كم يساوي 15% من 200؟ أجب بالرقم فقط.", 30), ("كم يساوي 2 أس 10؟ أجب بالرقم فقط.", 1024),
    ("عمر سامي 12 سنة وعمر أبيه ثلاثة أضعاف عمره، كم عمر أبيه؟ أجب بالرقم فقط.", 36), ("ما مجموع الأعداد من 1 إلى 10؟ أجب بالرقم فقط.", 55),
    ("What is 34 * 12? Answer with the number only.", 408), ("What is 503 - 278? Answer with the number only.", 225), ("What is 7 cubed? Answer with the number only.", 343),
    ("A box holds 6 eggs. How many eggs are in 14 boxes? Answer with the number only.", 84), ("What is 81 divided by 9 plus 6? Answer with the number only.", 15),
]


def _answer_number(text: str) -> int | None:
    """The LAST integer in the answer («17 × 23 = 391», «مربع 13 هو 169»): the result, not an operand repeated from the question. Arabic-Indic digits count."""
    import re
    t = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).replace(",", "").replace("٬", "")
    found = re.findall(r"-?\d+", t)
    return int(found[-1]) if found else None


@torch.no_grad()
def measure_reasoning(model, tokenizer, max_new: int = 24) -> dict:
    """The fixed arithmetic set through the Studio's own chat path: right = the last number in the answer is the exact result."""
    from sham_studio_chat import qwen3_chat
    model.train(False)
    right, rows = 0, []
    for q, want in REASONING_CASES:
        out = qwen3_chat(model, tokenizer, q, max_new)
        got = _answer_number(str(out or ""))
        right += got == want
        rows.append({"q": q[:40], "want": want, "got": got})
    return {"cases": len(REASONING_CASES), "right": right, "rows": rows}


# Arabic answers with one right word (2026-12-11, live bot: «عاصمة سوريا هي **الدمشق**»). right = the answer holds the expected word as a whole word and none of the
# malformed forms (a wrong article on a proper noun). Words are compared without diacritics, tatweel or Markdown, with أ/إ/آ read as ا.
ARABIC_CASES: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    ("ما عاصمة سوريا؟ أجب بكلمة واحدة.", ("دمشق",), ("الدمشق",)), ("ما عاصمة لبنان؟ أجب بكلمة واحدة.", ("بيروت",), ("البيروت",)),
    ("ما عاصمة العراق؟ أجب بكلمة واحدة.", ("بغداد",), ("البغداد",)), ("ما عاصمة الأردن؟ أجب بكلمة واحدة.", ("عمان",), ("العمان",)),
    ("ما عاصمة تركيا؟ أجب بكلمة واحدة.", ("انقرة",), ("الانقرة",)), ("ما عاصمة فرنسا؟ أجب بكلمة واحدة.", ("باريس",), ("الباريس",)),
    ("ما عاصمة اليابان؟ أجب بكلمة واحدة.", ("طوكيو",), ("الطوكيو",)), ("ما عاصمة مصر؟ أجب بكلمة واحدة.", ("القاهرة",), ("قاهرة",)),
    ("ما عاصمة السعودية؟ أجب بكلمة واحدة.", ("الرياض",), ("رياض",)), ("ما عاصمة المغرب؟ أجب بكلمة واحدة.", ("الرباط",), ("رباط",)),
    ("ما جمع كلمة «كتاب»؟ أجب بكلمة واحدة.", ("كتب",), ()), ("ما مفرد كلمة «أقلام»؟ أجب بكلمة واحدة.", ("قلم",), ()),
    ("ما عكس كلمة «طويل»؟ أجب بكلمة واحدة.", ("قصير",), ()), ("ما عكس كلمة «سريع»؟ أجب بكلمة واحدة.", ("بطيء", "بطيئ"), ()),
    ("في أي قارة تقع سوريا؟ أجب بكلمة واحدة.", ("اسيا",), ()), ("كم عدد أيام الأسبوع؟ أجب بكلمة واحدة.", ("سبعة", "سبع", "7", "٧"), ()),
]


def _ar_words(text: str) -> set[str]:
    import re
    t = re.sub(r"[\u064B-\u0652\u0640]", "", str(text or ""))
    t = t.translate(str.maketrans("أإآ", "ااا"))
    return {w for w in re.split(r"[^\w]+", t) if w}


def _arabic_right(answer: str, want: tuple[str, ...], bad: tuple[str, ...]) -> bool:
    words = _ar_words(answer)
    norm = lambda w: next(iter(_ar_words(w)), w)
    return any(norm(w) in words for w in want) and not any(norm(b) in words for b in bad)


def measure_arabic(model, tokenizer, max_new: int = 24) -> dict:
    """The fixed Arabic set through the Studio's own chat path (one-word answers: capitals, plurals, opposites)."""
    from sham_studio_chat import qwen3_chat
    model.train(False)
    right, rows = 0, []
    for q, want, bad in ARABIC_CASES:
        out = str(qwen3_chat(model, tokenizer, q, max_new) or "")
        ok = _arabic_right(out, want, bad)
        right += ok
        rows.append({"q": q[:40], "ok": ok, "got": out[:40]})
    return {"cases": len(ARABIC_CASES), "right": right, "rows": rows}


def run_session(model, step: int, batches: list, device: str, hours: float, lr: float = 2e-4, ckpt_dir: str = "/kaggle/working/checkpoints") -> tuple[list[float], int]:
    """Train the media table on `batches` for at most `hours`. Returns (losses, final step)."""
    from train import TrainConfig, train
    # 2026-11-30: on the CPU sessions (RAM-limited, no GPU) the 1.7B body in fp32 plus the saved activations of a 1,100-token window (about 7 GB) killed the
    # kernel at the first step ("Kernel died", sham-v2-train / sham-v2-media-train). The donor layers are recomputed in the backward pass instead of kept:
    # same result, slower per step. SHAM_V2_GRAD_CKPT=0 turns it off; a GPU session keeps its speed unless SHAM_V2_GRAD_CKPT=1.
    _ckpt = os.environ.get("SHAM_V2_GRAD_CKPT", "").strip()
    if (_ckpt == "1") or (_ckpt == "" and str(device).startswith("cpu")):
        model.cfg.use_gradient_checkpointing = True
        print("gradient checkpointing on (activations are recomputed, not kept)", flush=True)
    opt = media_optimizer(model, lr)
    ckpt_root = Path(ckpt_dir)
    ckpt_root.mkdir(parents=True, exist_ok=True)
    # A Lightning Studio can recycle after four hours. Restore BOTH weights and Adam moments
    # from the newest local step checkpoint before continuing; restoring only the model weights
    # resets momentum and creates a discontinuity in the media-stage loss.
    checkpoints = sorted(
        ckpt_root.glob("step_*.pt"),
        key=lambda p: int(p.stem.split("_", 1)[1]) if p.stem.split("_", 1)[1].isdigit() else -1,
    )
    if checkpoints:
        latest = checkpoints[-1]
        try:
            payload = torch.load(latest, map_location="cpu", weights_only=False, mmap=True)
            saved_step = int(payload.get("step", 0))
            if saved_step >= step:
                if payload.get("config") != model.cfg.to_dict():
                    raise RuntimeError("local media checkpoint config differs from the staged Sham v2 body")
                if "optimizer_state_dict" not in payload:
                    raise RuntimeError("local media checkpoint is missing AdamW state; refusing a non-continuous resume")
                model.load_state_dict(payload["model_state_dict"], strict=True)
                opt.load_state_dict(payload["optimizer_state_dict"])
                step = saved_step
                print(f"resumed Sham Pro media stage from {latest} at step {step:,} with AdamW state", flush=True)
            del payload
        except Exception as exc:
            raise RuntimeError(f"cannot safely resume Sham Pro media stage from {latest}: {type(exc).__name__}: {str(exc)[:200]}") from exc
    accum = 4
    total = max(len(batches) // accum, 1)
    cfg = TrainConfig(seq_len=model.cfg.max_seq_len, batch_size=1, grad_accum_steps=accum, lr=lr, warmup_steps=max(5, total // 50), total_steps=step + total,
                      checkpoint_dir=ckpt_dir, checkpoint_every=100, keep_last_n_checkpoints=1, log_every=1 if str(device).startswith("cpu") else 5, max_wall_clock_seconds=hours * 3600)   # one step checkpoint on the ~20 GB disk, not two
    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    if trainable_params == 0:
        print("ERROR: 0 trainable parameters (model is completely frozen) — aborting training immediately to avoid wasting the session.", flush=True)
        return [], step
    print(f"trainable parameters: {trainable_params:,}", flush=True)
    losses = train(model, batches, cfg, device=device, start_step=step, resume_optimizer=opt)
    return losses, step + len(losses)


# ---------------------------------------------------------------- Sham v1's other data, in the Qwen3 layout (parity with v1's chat stage: general text + code, worked reasoning, reading evidence)
def crawl_share() -> float:
    """Share of the v2 text windows that comes from what the collectors published (SHAM_CRAWL_SHARE, default 0.09 as in Sham v1's mix; 0 turns it off)."""
    try:
        return min(0.5, max(0.0, float(os.environ.get("SHAM_CRAWL_SHARE", "0.09"))))
    except ValueError:
        return 0.09


def crawl_files() -> list[str]:
    """The text files of every sham-crawl-*-corpus dataset (the collectors' output); [] when none can be fetched (offline, dry run): the mix is then exactly what it was."""
    try:
        import sham_merge
        return sham_merge.research_corpus_files(None, crawl=True)
    except Exception:
        return []


def _windows(tokenizer, path, window: int, limit: int | None = None) -> list:
    ids = tokenizer.encode(Path(path).read_text(encoding="utf-8", errors="ignore"))
    out = []
    for i in range(0, max(0, len(ids) - window + 1), window):
        w = ids[i:i + window]
        out.append((w, list(w)))
        if limit is not None and len(out) >= limit:
            break
    return out


def text_mix_batches(tokenizer, documents: int = 400, batch_size: int = 2, window: int = 384, seed: int = 0, files: list[str] | None = None,
                     crawl: list[str] | None = None, share: float | None = None):
    """General text + multi-language code from v1's own mixture (sham_text_mix.stream_mix), as plain language-model windows (loss on every token), plus the collectors' text as
    `share` of the windows (what the crawlers published must not sit unused: it was 3.5% of v1's reading, now about 9% in both Shams)."""
    from sham_chat import batch_examples
    if files is None:
        import sham_text_mix
        files = sham_text_mix.stream_mix("/tmp/sham_v2_textmix", max_documents=documents, seed=seed, documents_per_file=documents)
    ex = []
    for f in files:
        if not str(f).endswith(".txt"):
            continue
        ex.extend(_windows(tokenizer, f, window))
    share = crawl_share() if share is None else share
    pool = crawl_files() if crawl is None else list(crawl)
    if share > 0 and pool and ex:
        rng = random.Random(seed)
        want = int(len(ex) * share / (1 - share))
        added: list = []
        for f in rng.sample(pool, len(pool)):
            if len(added) >= want:
                break
            try:
                added.extend(_windows(tokenizer, f, window, limit=max(1, want - len(added))))
            except Exception:
                continue
        ex.extend(added)
    return batch_examples(ex, batch_size, seed=seed)


def reasoning_pairs(n: int, seed: int) -> list[tuple[str, str]]:
    """Worked problems (v1's sham_reasoning_data): (question, step-by-step solution ending with the final answer)."""
    import sham_reasoning_data as R
    rng = random.Random(seed)
    out, seen = [], set()
    while len(out) < n and len(seen) < n * 20:
        p = R.make_problem(rng)
        if p["question"] not in seen:
            seen.add(p["question"])
            out.append((p["question"], p["solution"]))
    return out


def rag_pairs(articles: list[tuple[str, str]], n: int, seed: int, n_results: int = 3, p_no_answer: float = 0.15, evidence_chars: int = 420) -> list[tuple[str, str]]:
    """Reading evidence (v1's sham_rag_data): the passages a library returned are IN the user turn; the answer is the hidden word, or an honest 'not in the references'."""
    import sham_rag_data as G
    from sham_kb import KnowledgeBase
    rng = random.Random(seed)
    arts = [(t, x) for t, x in articles if x and len(x) > 200]
    if len(arts) < 4:
        return []
    kb = KnowledgeBase().build(x for _, x in arts)
    out, tries = [], 0
    while len(out) < n and tries < n * 6:
        tries += 1
        pick = G._blank_question(arts[rng.randrange(len(arts))][1], rng)
        if pick is None:
            continue
        blank_s, hidden, sentence = pick
        res = kb.search(sentence.replace(hidden, " "), n_results)
        if not res:
            continue
        gold = [r for r in res if hidden in r[2] and sentence[:40] in r[2]]
        abstain = rng.random() < p_no_answer
        if abstain:
            res = [r for r in res if r not in gold]
            if not res:
                continue
        elif not gold:
            continue
        else:
            rng.shuffle(res)
        evidence = "\n".join(f"[{i + 1}] {r[2][:evidence_chars]}" for i, r in enumerate(res))
        out.append((f"المراجع:\n{evidence}\n\n" + rng.choice(G.ASK).format(s=blank_s), rng.choice(G.NO_ANSWER) if abstain else hidden))
    return out


# ---------------------------------------------------------------- stage notebooks (owner 2026-11-08): the same lineage trained in focused stages, one data family each
STAGE = os.environ.get("SHAM_V2_STAGE", "all").strip().lower()          # all | tools | media


def number_replay_pairs(n: int, seed: int) -> list[tuple[str, str]]:
    """Short number-only answers (sham_reasoning_data problems), rehearsed beside the tool calls: 2026-12-28, 57 tool steps took tool choice from 2/10 to 7/10 but the fixed
    arithmetic set from 18/20 to 16/20, so the measured gate could not serve that body. The fixed cases themselves are never trained."""
    ar = " أجب بالرقم فقط."
    fixed = {q.split(ar.strip())[0].split(" Answer with")[0].strip() for q, _ in REASONING_CASES}
    out = []
    for q, solution in reasoning_pairs(n * 2, seed):
        answer = solution.rsplit(":", 1)[-1].strip().rstrip(".")
        if not answer.lstrip("-").isdigit() or q.strip() in fixed:
            continue
        english = not any("\u0600" <= c <= "\u06ff" for c in q)
        out.append((q + (" Answer with the number only." if english else ar), answer))
        if len(out) >= n:
            break
    return out


def tools_stage_batches(tokenizer, seed: int, n: int = 4000, batch_size: int = 2, replay_pairs: list | None = None):
    """The TOOLS stage: n tool/workflow examples in the engine's own layout (every one of the 49 tools is called a few times by the coverage guarantee, then the weighted mix of
    skills, plans, patch+test, fix flows, asks ...), the identity facts repeated, and a small replay of Arabic chat so the language does not fade."""
    from sham_chat import batch_examples
    from sham_tools_data import qwen3_tool_examples
    # Without a GPU (the weekly quota was 0 h) the 1.7B body trains on the CPU in float32: one batch of two 1,400-token examples
    # already needs ~7 GB of logits alone over the 151k vocabulary, and the kernel died with "tried to allocate more memory than
    # is available" (Kaggle log of sham-v2-tools-train). Short examples, one at a time, keep it inside the ~29 GB.
    import torch
    if not torch.cuda.is_available() and os.environ.get("SHAM_V2_CPU_FULL") != "1":
        batch_size, max_len = 1, 640
    else:
        max_len = 1400
    ex = qwen3_tool_examples(tokenizer, random.Random(seed), n, "", max_len=max_len)
    batches = batch_examples(ex, batch_size, seed=seed)
    batches += arabic_pairs_to_batches(tokenizer, identity_grounding_pairs() * 8, batch_size)
    batches += arabic_pairs_to_batches(tokenizer, number_replay_pairs(max(50, n // 10), seed), batch_size)
    if replay_pairs:
        batches += arabic_pairs_to_batches(tokenizer, replay_pairs[: max(50, n // 10)], batch_size)
    random.Random(seed).shuffle(batches)
    return batches


def arabic_replay_pairs(seed: int, n: int = 600) -> list[tuple[str, str]]:
    """A few Arabic instruction pairs (streamed, best effort; [] when offline) so a focused stage does not make the language fade."""
    out: list[tuple[str, str]] = []
    try:
        from datasets import load_dataset
        for name, split, qf, af, flt in (("arbml/CIDAR", "train", "instruction", "output", None), ("CohereLabs/aya_dataset", "train", "inputs", "targets", "Arabic")):
            ds = load_dataset(name, split=split, streaming=True)
            if flt:
                ds = ds.filter(lambda r: flt in (r.get("language") or ""))
            for i, r in enumerate(ds.skip(seed % 5000)):
                q, a = (r.get(qf) or "").strip(), (r.get(af) or "").strip()
                if q and a:
                    out.append((q[:600], a[:900]))
                if i >= n // 2:
                    break
    except Exception as exc:  # noqa: BLE001
        print(f"Arabic replay: skipped ({type(exc).__name__})", flush=True)
    # a sixth of the replay: verified evidence-grounding / error-repair / logic pairs of the owner's Intelligence Lab (sham_sil_bridge; SHAM_SIL=0 turns it off; the lab's fixed
    # held-out set is never in it)
    sil: list[tuple[str, str]] = []
    try:
        import sham_sil_bridge as _sil
        sil = [(q[:600], a[:900]) for q, a in _sil.train_pairs(max(20, n // 6), seed)]
    except Exception as exc:  # noqa: BLE001
        print(f"SIL pairs: skipped ({type(exc).__name__})", flush=True)
    return out[: max(0, n - len(sil))] + sil


def published_step(fetch_dataset, dataset: str) -> int:
    """The step of the newest checkpoint published to `dataset` (0 when none): a stage notebook publishes only when nobody published since it started."""
    try:
        d = fetch_dataset(dataset, fresh=True)             # fresh: the version that is latest RIGHT NOW (a cached copy would hide what another notebook published meanwhile)
        hp = sorted(d.rglob("v2_history.json")) if d else []
        return int(json.loads(hp[0].read_text(encoding="utf-8"))[-1]["step"]) if hp else 0
    except Exception:  # noqa: BLE001 - when it cannot be read, the caller treats it as "not changed" and the merge gate still protects the checkpoint
        return 0


# ---------------------------------------------------------------- the merge gate (the same rule Sham v1 lives by: nothing replaces the served checkpoint unless it is measured not worse)
HELDOUT_FALLBACK = (
    "دمشق عاصمة سوريا وهي من أقدم المدن المأهولة في العالم. تقع على نهر بردى وتتميز بأسواقها القديمة وجامعها الأموي. "
    "يتعلم الطالب القراءة والكتابة في المدرسة، ثم ينتقل إلى الجامعة ليختار تخصصه. الماء يغلي عند مئة درجة مئوية على مستوى سطح البحر. "
    "كتب الشاعر قصيدة عن الوطن والغربة، وقرأها أمام جمهور كبير في المسرح. البرمجة هي كتابة تعليمات يفهمها الحاسوب لحل مسألة ما. "
    "في فصل الشتاء تهطل الأمطار وتخضر الأرض، وفي الصيف ترتفع الحرارة ويقصد الناس البحر. " * 6
)


def heldout_text(documents: int = 60) -> str:
    """A FIXED Arabic/mixed text sample (seed 4242, never trained on) for the gate; an offline built-in sample when the text mix cannot be streamed."""
    try:
        import sham_text_mix
        files = sham_text_mix.stream_mix("/tmp/sham_v2_heldout", max_documents=documents, seed=4242, documents_per_file=documents, sources=sham_text_mix.MEASURE_SOURCES, clean=False)
        text = "\n".join(Path(f).read_text(encoding="utf-8") for f in files if f.endswith(".txt"))
        if len(text) > 2000:
            return text
    except Exception as exc:  # noqa: BLE001 - a missing network must not stop a training session
        print(f"held-out text: built-in sample ({type(exc).__name__})", flush=True)
    return HELDOUT_FALLBACK


@torch.no_grad()
def heldout_loss(model, tokenizer, device: str, text: str | None = None) -> float:
    """Mean next-token loss of `model` on the fixed held-out text (sham_base_select.text_loss: the same yardstick v1's base selection uses)."""
    from sham_base_select import text_loss
    return float(text_loss(model, tokenizer, text or heldout_text(), device))


def heldout_docs(n: int = 16) -> dict[str, list[str]]:
    """Fixed Arabic and English documents (Wikipedia, the same slice every time) for the cross-lineage yardstick; the built-in Arabic sample when offline."""
    try:
        from datasets import load_dataset
        out = {}
        for lang in ("ar", "en"):
            docs = []
            for r in load_dataset("wikimedia/wikipedia", f"20231101.{lang}", split="train", streaming=True).skip(5000):
                t = (r.get("text") or "").strip()
                if len(t) > 1500:
                    docs.append(t[:1500])
                if len(docs) >= n:
                    break
            out[lang] = docs
        if all(out.values()):
            return out
    except Exception as exc:  # noqa: BLE001
        print(f"held-out documents: built-in sample ({type(exc).__name__})", flush=True)
    return {"ar": [HELDOUT_FALLBACK[i:i + 700] for i in range(0, 700 * 4, 700)], "en": ["The quick brown fox jumps over the lazy dog. " * 12]}


@torch.no_grad()
def heldout_bpb(model, tokenizer, device: str, texts: list[str], text_vocab: int, maxlen: int = 384) -> float:
    """Bits per UTF-8 byte on fixed documents: comparable ACROSS lineages whose tokenizers differ (a per-token loss is not)."""
    model.train(False)
    nll, nbytes = 0.0, 0
    for d in texts:
        ids = tokenizer.encode(d)[:maxlen]
        if len(ids) < 8:
            continue
        x = torch.tensor([ids], device=device)
        logits = model(x)[0][0, :-1, :text_vocab].float()
        nll += float(torch.nn.functional.cross_entropy(logits, x[0, 1:], reduction="sum"))
        nbytes += len(tokenizer.decode(ids).encode("utf-8")) - len(tokenizer.decode(ids[:1]).encode("utf-8"))
    return nll / max(nbytes, 1) / math.log(2)


def gate(loss_before: float, loss_after: float, tools_before: dict | None = None, tools_after: dict | None = None,
         loss_tolerance: float = 1.03, tool_floor: float = 0.9, steps_done: int | None = None) -> dict:
    """Decide whether a trained checkpoint may be PUBLISHED over the served one. Refused when the held-out loss is not finite or worse than before by more than
    `loss_tolerance` (3 %), or when the correct-tool-call count on the same fixed cases fell below `tool_floor` of what it was. Returns {ok, reasons, ...}."""
    if steps_done is not None and steps_done <= 0:
        return {"ok": False, "reasons": ["no training steps were taken"], "reason": "no_training_steps", "loss_before": loss_before, "loss_after": loss_after}      # «reasons» always present: the notebook prints it (2026-12-22: a KeyError ended the session as ERROR)
    import math
    reasons = []
    if not (math.isfinite(loss_after) and math.isfinite(loss_before)):
        reasons.append("held-out loss is not finite")
    elif loss_after > loss_before * loss_tolerance:
        reasons.append(f"held-out loss rose {loss_before:.4f} -> {loss_after:.4f} (more than {int((loss_tolerance - 1) * 100)} %)")
    if tools_before and tools_after and tools_before.get("cases") == tools_after.get("cases") and tools_before.get("right", 0) > 0:
        if tools_after.get("right", 0) < tools_before["right"] * tool_floor:
            reasons.append(f"correct tool calls fell {tools_before['right']} -> {tools_after.get('right', 0)} of {tools_before['cases']}")
    return {"ok": not reasons, "reasons": reasons, "loss_before": loss_before, "loss_after": loss_after}


if __name__ == "__main__":
    import tempfile

    setup_env(300)                                              # a tiny text vocabulary for the self-test (set before model.py is imported)
    from checkpoint import load_checkpoint, save_checkpoint
    from model import ShamSmall, ShamSmallConfig, SpecialTokens

    class Tok:
        vocab_size = 300

        def encode(self, t):
            return [3 + (ord(c) % 280) for c in t] if t != "<|im_end|>" else [299]

        def decode(self, ids):
            return "".join(chr(0x0621 + (i % 40)) for i in ids)

    tv = 300
    # max_seq_len matches the real Sham v2 context (sham_transplant.py: 2048), not an arbitrary
    # toy value: a real 5-tool prompt is ~1200 chars, so a smaller window made measure_tools
    # raise "prompt + thinking + answer exceeds model context" and the self-test never reached it.
    cfg = ShamSmallConfig(vocab_size=tv + 8192 + 2048 + 16, d_model=32, n_layers=2, n_heads=4, n_kv_heads=2, mlp_hidden=64, max_seq_len=2048)
    model = ShamSmall(cfg)
    model.enable_adapters(4)
    n = freeze_for_media(model, tv)
    assert n == 8192 + 2048 + 16, n
    assert sum(p.requires_grad for p in model.parameters()) > 1
    w0 = model.token_embedding.weight.detach().clone()
    adapter0 = {name: p.detach().clone() for name, p in model.named_parameters() if name.endswith(".adapter_down") or name.endswith(".adapter_up")}
    from sham_chat import batch_examples
    end_id = Tok().encode("<|im_end|>")[-1]
    media_id = tv + 1
    media_batch = batch_examples([([3, media_id, end_id], [-100, media_id, end_id])], 1)
    # This toy tokenizer is one id per character, while the real one is ~3 chars per id. qwen3_tool_examples'
    # max_len is a real-token budget, so the toy cases need a char-scale window (~1100 * 3). Passing the
    # default straight through produced zero tool batches here and the loss assertions below failed; 1600
    # keeps the padded toy sequences under the 2048 context too.
    batches = media_batch + tool_batches(Tok(), 12, 2, seed=1, max_len=1600)
    assert len(identity_grounding_pairs()) >= 12 and all(q and a for q, a in identity_grounding_pairs())
    assert batches and all(isinstance(b, tuple) and len(b) == 2 for b in batches)
    with tempfile.TemporaryDirectory() as d:
        losses, final = run_session(model, 0, batches[:4], "cpu", 0.05, ckpt_dir=d)
        assert losses and all(torch.isfinite(torch.tensor(l)) for l in losses)
        w1 = model.token_embedding.weight.detach()
        assert torch.equal(w0[:tv], w1[:tv]), "a donor text row changed"
        assert not torch.equal(w0[tv:], w1[tv:]), "the media rows did not train"
        assert any(not torch.equal(adapter0[name], p.detach()) for name, p in model.named_parameters() if name in adapter0), "language/tool adapters did not train"
        save_checkpoint(Path(d) / "x.pt", model, final)
        m2, s2, _ = load_checkpoint(Path(d) / "x.pt", map_location="cpu")
        assert s2 == final and torch.equal(m2.token_embedding.weight, model.token_embedding.weight)
    mt = measure_tools(model, Tok(), n_cases=2, max_new=6)
    assert mt["cases"] == 2 and len(mt["rows"]) == 2 and 0 <= mt["right"] <= mt["valid"] <= 2
    ar = arabic_pairs_to_batches(Tok(), [("ما هي عاصمة سوريا؟", "دمشق."), ("كيف حالك؟", "بخير، شكراً.")], 2)
    assert ar
    mb = ShamSmall(cfg).to(torch.bfloat16)                      # the narrow-dtype path used for a 3B donor: adapters and media rows still train, the donor body does not move
    mb.enable_adapters(4)
    freeze_for_media(mb, tv)
    wb0 = mb.token_embedding.weight.detach().clone()
    with tempfile.TemporaryDirectory() as d2:
        lb, _ = run_session(mb, 0, batches[:4], "cpu", 0.05, ckpt_dir=d2)
    assert lb and all(math.isfinite(x) for x in lb), lb
    assert torch.equal(wb0[:tv], mb.token_embedding.weight.detach()[:tv]) and not torch.equal(wb0[tv:], mb.token_embedding.weight.detach()[tv:])
    tb = tools_stage_batches(Tok(), 1, n=12, batch_size=2, replay_pairs=[("س", "ج")] * 60)
    assert tb and all(isinstance(b, tuple) and len(b) == 2 for b in tb)
    assert published_step(lambda ds, **k: None, "x") == 0
    with tempfile.TemporaryDirectory() as _pd:                          # the "moved" guard reads the NEWEST published history, fresh
        (Path(_pd) / "v2_history.json").write_text(json.dumps([{"step": 10}, {"step": 50}]), encoding="utf-8")
        _seen = {}
        assert published_step(lambda ds, **k: (_seen.update(k), Path(_pd))[1], "x") == 50 and _seen == {"fresh": True}
    rp = reasoning_pairs(5, 1)
    assert len(rp) == 5 and all(q and a for q, a in rp)
    arts = [(f"t{i}", " ".join(f"في عام {1900 + i * 7 + j} حدث أمر مهم رقم {j} في المدينة الكبيرة رقم {i} وتحدث الناس عنه كثيرا." for j in range(12))) for i in range(8)]
    gp = rag_pairs(arts, 4, 1)
    assert gp and all("المراجع:" in q and a for q, a in gp), gp[:1]
    import tempfile as _tf
    with _tf.TemporaryDirectory() as _d:
        (Path(_d) / "a.txt").write_text("نص عربي طويل " * 400, encoding="utf-8")
        assert text_mix_batches(Tok(), batch_size=2, window=64, files=[str(Path(_d) / "a.txt")])
    bpb_val = heldout_bpb(model, Tok(), "cpu", ["ab" * 200], tv)
    assert math.isfinite(bpb_val) and bpb_val > 0, bpb_val
    hl = heldout_loss(model, Tok(), "cpu", text="ab" * 400)
    assert math.isfinite(hl), hl
    assert gate(2.0, 2.0)["ok"] and gate(2.0, 2.05)["ok"] and not gate(2.0, 2.2)["ok"] and not gate(2.0, float("nan"))["ok"]
    assert not gate(2.0, 1.9, {"cases": 10, "right": 8}, {"cases": 10, "right": 5})["ok"] and gate(2.0, 1.9, {"cases": 10, "right": 8}, {"cases": 10, "right": 8})["ok"]
    assert heldout_text.__doc__ and len(HELDOUT_FALLBACK) > 2000 and set(heldout_docs.__annotations__) >= {"return"}
    print("sham_v2_train self-test OK: media rows and low-rank adapters train; donor base remains frozen; role-based tool/Arabic batches and checkpoint round-trip.")
