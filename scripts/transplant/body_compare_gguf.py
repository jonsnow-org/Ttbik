"""The same scored tasks as body_compare.py, answered through llama.cpp (llama-server, already started on :8090 with the candidate GGUF), with the wall time of each answer.

The prompt is the donor's OWN chat template rendered by its tokenizer (tools included), sent raw to /completion, so the scoring is identical to the PyTorch run; only the engine differs.
Usage: python body_compare_gguf.py <hf model id> <label>     Prints `BODY |` lines."""
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from body_tasks import ARITH, FACTS, TOOLS, TOOL_TASKS, digits, tool_hit  # noqa: E402
from transformers import AutoTokenizer  # noqa: E402

MODEL, LABEL = sys.argv[1], sys.argv[2]
tok = AutoTokenizer.from_pretrained(MODEL)
secs = []


def ask(text, tools=None, max_new=48):
    msgs = [{"role": "user", "content": text}]
    kw = {"tools": tools} if tools else {}
    try:
        prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False, **kw)
    except TypeError:
        prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, **kw)
    body = json.dumps({"prompt": prompt, "n_predict": max_new, "temperature": 0, "top_k": 1, "cache_prompt": False}).encode()
    t = time.time()
    r = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8090/completion", body, {"content-type": "application/json"}), timeout=1800))
    secs.append(time.time() - t)
    return r["content"].strip()


score = {}
for kind, items in (("arith", ARITH), ("fact", FACTS), ("tool", TOOL_TASKS)):
    ok = 0
    for q, a in items:
        r = ask(q, TOOLS, 80) if kind == "tool" else ask(q)
        hit = (a in digits(r)) if kind == "arith" else (any(x.lower() in r.lower() for x in a) if kind == "fact" else tool_hit(r, a))
        ok += hit
        print(f"BODY | {LABEL} | {kind} | {'OK' if hit else 'FAIL'} | {q[:30]} -> {r[:80]!r} | {secs[-1]:.1f}s", flush=True)
    score[kind] = f"{ok}/{len(items)}"
g = ask("مرحبا", None, 40)
print(f"BODY | {LABEL} | greeting | {g[:120]!r} | {secs[-1]:.1f}s", flush=True)
chat = sorted(secs[:len(ARITH) + len(FACTS)] + secs[-1:])
print(f"BODY | {LABEL} | SCORE arithmetic {score['arith']} facts {score['fact']} tools {score['tool']} | chat answer median {chat[len(chat) // 2]:.1f}s "
      f"| tool answer median {sorted(secs[len(ARITH) + len(FACTS):-1])[len(TOOL_TASKS) // 2]:.1f}s | all {sum(secs):.0f}s", flush=True)
