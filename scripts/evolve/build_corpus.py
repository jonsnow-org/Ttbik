"""Builds the measuring windows of one model's self-evolution from OUR OWN files (docs, code, the terminal task sets): python scripts/evolve/build_corpus.py nova|sham_pro OUT_DIR.
Slices (disjoint by construction, deterministic by content hash): scan confirm final audit gap_pool + guard_arabic / guard_code / guard_english / guard_terminal. Every slice mixes the domains the model is used for
(the mix differs per model), so a blend has to help in general, not on one kind of text. Each model gets its own corpus; nothing is shared."""
import glob
import hashlib
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "ai-system", "tldm", "data"))
MIX = {"nova": {"code": 5, "terminal": 5, "arabic": 3, "english": 3}, "sham_pro": {"arabic": 6, "terminal": 4, "english": 3, "code": 3}}   # per 16-window slice (weights)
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


def domains() -> dict:
    docs = chunks(sorted(glob.glob(ROOT + "/docs/*.md")))
    code = chunks(sorted(glob.glob(ROOT + "/ai-system/terminal/*.py") + glob.glob(ROOT + "/ai-system/tldm/evolution/*.py")), 900)
    ar = [c for c in docs if len(re.findall(r"[\u0600-\u06FF]", c)) > len(c) * 0.4]
    en = [c for c in docs if len(re.findall(r"[A-Za-z]", c)) > len(c) * 0.6]
    import terminal_tasks as T
    import rewordings as RW
    term = [f"المهمة: {t}\n$ {c}" for t, c in list(T.TRAIN) + list(T.HELDOUT) + list(RW.HELDOUT2)]
    return {k: sorted(set(v), key=h) for k, v in {"arabic": ar, "english": en, "code": code, "terminal": term}.items()}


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
    mix = MIX[model]

    def w(name, texts):
        with open(os.path.join(out_dir, name + ".jsonl"), "w", encoding="utf-8") as f:
            for t in texts:
                f.write(json.dumps({"text": t}, ensure_ascii=False) + "\n")
        rep[name] = len(texts)
    for name, n in SIZES.items():
        w(name, take(pool, used, mix, n))
    for dom in ("arabic", "code", "english", "terminal"):
        w("guard_" + dom, take(pool, used, {dom: 1}, GUARD))
    return rep


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1], sys.argv[2])))
