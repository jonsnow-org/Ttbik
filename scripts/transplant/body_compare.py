"""Which body should Sham Pro have? The same everyday tasks, scored automatically, for each candidate body (read-only; nothing is published).

Owner 2026-12-09: «replace the donor weights with better, more experienced weights trained on more things such as tools and media: analyse, decide, execute». The tasks are the ones Sham Pro fails
live: arithmetic, short facts, an Arabic greeting that must read as a sentence, and choosing the right tool from a list (native tool-calling template of each model). Output lines start with
`BODY |` so the workflow log is a table. Usage: python body_compare.py <hf model id>"""
import json
import sys
import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL = sys.argv[1]
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from body_tasks import ARITH, FACTS, TOOLS, TOOL_TASKS, digits  # noqa: E402

t0 = time.time()
tok = AutoTokenizer.from_pretrained(MODEL)
try:
    model = AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.float32 if __import__('os').environ.get('BODY_FP32') == '1' else torch.bfloat16)
except Exception as e:                                           # a vision-language model keeps its text decoder behind another class
    from transformers import AutoModelForImageTextToText
    model = AutoModelForImageTextToText.from_pretrained(MODEL, dtype=torch.bfloat16)
model.eval()
torch.set_num_threads(int(__import__('os').environ.get('BODY_THREADS', '4')))
print(f"BODY | {MODEL} | loaded in {time.time() - t0:.0f}s | params {sum(p.numel() for p in model.parameters()) / 1e9:.2f}B", flush=True)


def ask(text, tools=None, max_new=48):
    msgs = [{"role": "user", "content": text}]
    kw = {"tools": tools} if tools else {}
    try:
        prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False, **kw)
    except TypeError:
        prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, **kw)
    ids = tok(prompt, return_tensors="pt")
    with torch.no_grad():
        out = model.generate(**ids, max_new_tokens=max_new, do_sample=False)
    return tok.decode(out[0, ids["input_ids"].shape[1]:], skip_special_tokens=False).strip()



ok = 0
for q, a in ARITH:
    r = ask(q)
    hit = a in digits(r)
    ok += hit
    print(f"BODY | {MODEL} | arith | {'OK' if hit else 'FAIL'} | {q[:30]} -> {r[:70]!r}", flush=True)
arith = ok
ok = 0
for q, alts in FACTS:
    r = ask(q)
    hit = any(a.lower() in r.lower() for a in alts)
    ok += hit
    print(f"BODY | {MODEL} | fact | {'OK' if hit else 'FAIL'} | {q[:30]} -> {r[:70]!r}", flush=True)
facts = ok
ok = 0
for q, name in TOOL_TASKS:
    r = ask(q, TOOLS, 80)
    hit = f'"name": "{name}"' in r or f'"name":"{name}"' in r or name in r
    ok += hit
    print(f"BODY | {MODEL} | tool | {'OK' if hit else 'FAIL'} | {q[:30]} -> {r[:90]!r}", flush=True)
tools = ok
g = ask("مرحبا", None, 40)
print(f"BODY | {MODEL} | greeting | {g[:120]!r}", flush=True)
print(f"BODY | {MODEL} | SCORE arithmetic {arith}/{len(ARITH)} facts {facts}/{len(FACTS)} tools {tools}/{len(TOOL_TASKS)} | total {time.time() - t0:.0f}s", flush=True)
# Speed the way the host feels it (BODY_SPEED=1): a 512-token prompt read once, then 32 tokens written, in this dtype and thread count.
if __import__("os").environ.get("BODY_SPEED") == "1":
    ids = torch.randint(1000, 20000, (1, 512))
    with torch.no_grad():
        t1 = time.time()
        out = model(ids, use_cache=True)
        pp = time.time() - t1
        past, nxt = out.past_key_values, ids[:, -1:]
        t1 = time.time()
        for _ in range(32):
            out = model(nxt, past_key_values=past, use_cache=True)
            past = out.past_key_values
        tg = time.time() - t1
    print(f"BODY | {MODEL} | SPEED torch {next(model.parameters()).dtype} threads {torch.get_num_threads()} | prompt 512 tok {512 / pp:.1f} tok/s | write {32 / tg:.2f} tok/s", flush=True)
