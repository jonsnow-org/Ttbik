"""Which body should Sham Pro have? The same everyday tasks, scored automatically, for each candidate body (read-only; nothing is published).

Owner 2026-12-09: «replace the donor weights with better, more experienced weights trained on more things such as tools and media: analyse, decide, execute». The tasks are the ones Sham Pro fails
live: arithmetic, short facts, an Arabic greeting that must read as a sentence, and choosing the right tool from a list (native tool-calling template of each model). Output lines start with
`BODY |` so the workflow log is a table. Usage: python body_compare.py <hf model id>"""
import json
import re
import sys
import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL = sys.argv[1]
ARITH = [("كم يساوي 17 × 23؟ أجب بالرقم فقط.", "391"), ("What is 48 + 76? Answer with the number only.", "124"), ("ما ناتج 144 ÷ 12؟ أجب بالرقم فقط.", "12"),
         ("كم يساوي 25 × 4؟ أجب بالرقم فقط.", "100"), ("What is 15% of 200? Answer with the number only.", "30"), ("احسب 9 × 9 + 1. أجب بالرقم فقط.", "82")]
FACTS = [("ما عاصمة سوريا؟ أجب بكلمة واحدة.", ["دمشق", "Damascus"]), ("What is the capital of France? One word.", ["Paris", "باريس"]),
         ("ما أكبر كوكب في المجموعة الشمسية؟ أجب بكلمة.", ["المشتري", "Jupiter"]), ("من كتب رواية البؤساء؟", ["هوغو", "هيجو", "Hugo"])]
TOOLS = [
    {"type": "function", "function": {"name": "web_search", "description": "Search the web for current information.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a file from the user's computer.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "make_media", "description": "Make a picture, a sound or a short video.", "parameters": {"type": "object", "properties": {"kind": {"type": "string"}, "prompt": {"type": "string"}}, "required": ["kind", "prompt"]}}},
    {"type": "function", "function": {"name": "memory_save", "description": "Remember a lasting fact about the user.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "view_image", "description": "Look at a picture from a URL.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "github_create_branch", "description": "Create a branch in a GitHub repository.", "parameters": {"type": "object", "properties": {"repo": {"type": "string"}, "branch": {"type": "string"}}, "required": ["repo", "branch"]}}},
]
TOOL_TASKS = [("ابحث في الإنترنت عن آخر أخبار الذكاء الاصطناعي.", "web_search"), ("اقرأ الملف notes.txt من جهازي.", "read_file"), ("ارسم لي صورة قطة في الحديقة.", "make_media"),
              ("تذكّر أنني أحب الشاي بدون سكر.", "memory_save"), ("انظر إلى الصورة https://example.com/a.png وقل ماذا فيها.", "view_image"), ("أنشئ فرعًا باسم fix-login في المستودع octocat/hello.", "github_create_branch")]

t0 = time.time()
tok = AutoTokenizer.from_pretrained(MODEL)
try:
    model = AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.bfloat16)
except Exception as e:                                           # a vision-language model keeps its text decoder behind another class
    from transformers import AutoModelForImageTextToText
    model = AutoModelForImageTextToText.from_pretrained(MODEL, dtype=torch.bfloat16)
model.eval()
torch.set_num_threads(4)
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


def digits(s):
    return re.sub(r"[^0-9٠-٩]", "", s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))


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
