"""Builds the measuring windows of one model's self-evolution from OUR OWN files (docs, code, the terminal task sets): python scripts/evolve/build_corpus.py nova|sham_pro OUT_DIR.
Slices (disjoint by construction, deterministic by content hash): scan confirm final audit gap_pool + guard_arabic / guard_code / guard_english / guard_terminal / guard_math / guard_tools. Every slice mixes the domains the model is used for
(the mix differs per model), so a blend has to help in general, not on one kind of text. Each model gets its own corpus; nothing is shared."""
import glob
import hashlib
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "ai-system", "tldm", "data"))
MIX = {"nova": {"code": 5, "terminal": 5, "arabic": 3, "english": 3}, "sham_pro": {"arabic": 4, "terminal": 2, "english": 2, "code": 2, "math": 3, "tools": 3}}   # per 16-window slice (weights)
# Owner 2026-12-10: the evolution must spend more of its rounds where the model is WEAK. Per-domain scores of the served donor (Qwen3-4B-Instruct-2507) on the fixed 80-item eval
# (docs/DONOR_EVAL.md: tools 15/20, Arabic MSA Q&A + summaries 15/20, reasoning 9/10, English 9/10, code 10/10). A domain's weight grows with its error:
# weight = base x (1 + WEAK_GAIN x (1 - score)), so the measuring windows (scan / confirm / final / gap_pool) where a donor piece has to win lean towards tools and Arabic.
# The guard sets keep their fixed size per domain: nothing may get worse anywhere.
WEAK_SCORES = {"sham_pro": {"tools": 15 / 20, "arabic": 15 / 20, "math": 9 / 10, "english": 9 / 10, "code": 10 / 10}}
WEAK_GAIN = 4.0


def weighted_mix(model: str) -> dict:
    sc = WEAK_SCORES.get(model, {})
    return {d: round(w * (1 + WEAK_GAIN * (1 - sc[d])), 2) if d in sc else w for d, w in MIX[model].items()}


SIZES = {"scan": 16, "confirm": 16, "final": 16, "audit": 16, "gap_pool": 24}
GUARD = 12
h = lambda s: int(hashlib.md5(s.encode()).hexdigest(), 16)


def chunks(files, size=700, minlen=300):
    out = []
    for f in files:
        try:
            t = open(f, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        out += [t[i:i + size].strip() for i in range(0, len(t), size) if len(t[i:i + size].strip()) >= minlen]
    return out


def math_texts(n: int = 400) -> list:
    """Worked arithmetic and word problems, deterministic: windows on which a blend must show the donor really calculates (a model that guesses 17 x 23 = 401 loses here)."""
    import random
    rng = random.Random(20261208)
    out = []
    for _ in range(n):
        a, b = rng.randint(11, 99), rng.randint(11, 99)
        kind = rng.randrange(4)
        if kind == 0:
            out.append(f"السؤال: كم يساوي {a} × {b}؟\nالحل: {a} × {b} = {a * (b // 10 * 10)} + {a * (b % 10)} = {a * b}.\nالجواب: {a * b}")
        elif kind == 1:
            out.append(f"السؤال: كم يساوي {a * b} ÷ {b}؟\nالحل: لأن {a} × {b} = {a * b} فإن {a * b} ÷ {b} = {a}.\nالجواب: {a}")
        elif kind == 2:
            c = rng.randint(2, 9)
            out.append(f"السؤال: اشترى أحمد {c} كتب سعر الكتاب {a} ليرة ودفع {a * c + b} ليرة. كم بقي له؟\nالحل: ثمن الكتب {c} × {a} = {c * a}. الباقي {b}.\nالجواب: {b}")
        else:
            out.append(f"Question: what is {a} + {b} × 2?\nSolution: multiply first, {b} × 2 = {b * 2}, then add {a}: {a} + {b * 2} = {a + b * 2}.\nAnswer: {a + b * 2}")
    return out


def tool_texts(n: int = 300) -> list:
    """Tool-use conversations in Sham's own spelling (ai-system/colab/sham_small/sham_tools_data.py): a blend must keep / improve how the model writes calls and reads results."""
    import random
    sys.path.insert(0, os.path.join(ROOT, "ai-system", "colab", "sham_small"))
    try:
        import sham_tools_data as D
    except ModuleNotFoundError:
        # the corpus is built on a plain runner without torch: the module only needs two token names and a special-tokens class for ITS TRAINING helpers, never for the text we use here
        import types
        sys.modules.setdefault("model", types.SimpleNamespace(SpecialTokens=type("SpecialTokens", (), {})))
        sys.modules.setdefault("sham_decoding", types.SimpleNamespace(SHAM_TURN="\nشام:", USER_TURN="\nالمستخدم:"))
        import sham_tools_data as D
    rng = random.Random(20261208)
    out = []
    for _ in range(n):
        user, steps, answer = D.any_spec(rng)
        t = f"المستخدم: {user}\nشام: "
        for name, args, result in steps:
            t += D.tool_call_text(name, args) + D.result_text(name, str(result)[:400])
        out.append((t + " " + answer).strip())
    return out


def domains() -> dict:
    docs = chunks(sorted(glob.glob(ROOT + "/docs/*.md")))
    code = chunks(sorted(glob.glob(ROOT + "/ai-system/terminal/*.py") + glob.glob(ROOT + "/ai-system/tldm/evolution/*.py")), 900)
    ar = [c for c in docs if len(re.findall(r"[\u0600-\u06FF]", c)) > len(c) * 0.4]
    en = [c for c in docs if len(re.findall(r"[A-Za-z]", c)) > len(c) * 0.6]
    import terminal_tasks as T
    import rewordings as RW
    term = [f"المهمة: {t}\n$ {c}" for t, c in list(T.TRAIN) + list(T.HELDOUT) + list(RW.HELDOUT2)]
    return {k: sorted(set(v), key=h) for k, v in {"arabic": ar, "english": en, "code": code, "terminal": term, "math": math_texts(), "tools": tool_texts()}.items()}


def take(pool: dict, used: set, counts: dict, n: int) -> list:
    tot = sum(counts.values())
    out = []
    for dom, w in counts.items():
        k = max(1, round(n * w / tot))
        got = [t for t in pool[dom] if t not in used][:k]
        used.update(got)
        out += got
    return out


def main(model: str, out_dir: str) -> dict:
    pool, used, rep = domains(), set(), {}
    os.makedirs(out_dir, exist_ok=True)
    mix = weighted_mix(model)
    rep["mix"] = mix

    def w(name, texts):
        with open(os.path.join(out_dir, name + ".jsonl"), "w", encoding="utf-8") as f:
            for t in texts:
                f.write(json.dumps({"text": t}, ensure_ascii=False) + "\n")
        rep[name] = len(texts)
    for name, n in SIZES.items():
        w(name, take(pool, used, mix, n))
    for dom in ("arabic", "code", "english", "terminal", "math", "tools"):
        if pool.get(dom):
            w("guard_" + dom, take(pool, used, {dom: 1}, GUARD))
    return rep


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1], sys.argv[2])))
