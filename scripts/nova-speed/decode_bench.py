#!/usr/bin/env python3
"""Generation speed of a local llama-server variant on Arabic chat prose + one code edit (what the owner waits for after the prompt is read).
usage: decode_bench.py --server BIN --model GGUF [--threads 2] [--extra "--spec-type draft-simple -md X.gguf"] [--taskset 0,1] --label NAME
Prints one json line: label, tok/s per request (prose x3, code x1), prompt tok/s, draft acceptance when the server reports it."""
from __future__ import annotations
import argparse, json, os, shlex, subprocess, time, urllib.request
ap = argparse.ArgumentParser()
ap.add_argument("--server", required=True); ap.add_argument("--model", required=True); ap.add_argument("--threads", type=int, default=2)
ap.add_argument("--extra", default=""); ap.add_argument("--taskset", default=""); ap.add_argument("--label", default="run"); ap.add_argument("--port", type=int, default=8124)
ap.add_argument("--max-tokens", type=int, default=120); ap.add_argument("--ctx", type=int, default=4096)
a = ap.parse_args()
cmd = [a.server, "-m", a.model, "-c", str(a.ctx), "-t", str(a.threads), "-np", "1", "--jinja", "--host", "127.0.0.1", "--port", str(a.port)] + shlex.split(a.extra)
if a.taskset: cmd = ["taskset", "-c", a.taskset] + cmd
log = open(f"/tmp/decode_bench_{a.label}.log", "wb")
p = subprocess.Popen(cmd, env=dict(os.environ, LD_LIBRARY_PATH=os.path.dirname(a.server)), stdout=log, stderr=log)
base = f"http://127.0.0.1:{a.port}"
def post(path, body):
    r = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"}); return json.loads(urllib.request.urlopen(r, timeout=3600).read())
try:
    for _ in range(900):
        try:
            if json.loads(urllib.request.urlopen(base + "/health", timeout=3).read()).get("status") == "ok": break
        except Exception: time.sleep(2)
    else: raise SystemExit("no start")
    prompts = [("prose", "اشرح لي بإيجاز كيف يعمل الإنترنت وكيف تنتقل الرسائل بين الحواسيب."), ("prose", "ما الفرق بين الذكاء الاصطناعي والتعلم الآلي؟ أجب بفقرة واحدة."),
               ("prose", "لماذا السماء زرقاء في النهار وحمراء عند الغروب؟"), ("code", "Write a Python function that returns the n-th Fibonacci number with memoization, and a tiny test.")]
    res = []
    for kind, q in prompts:
        r = post("/v1/chat/completions", {"messages": [{"role": "user", "content": q}], "max_tokens": a.max_tokens, "temperature": 0.3, "cache_prompt": False, "stream": False,
                                          "chat_template_kwargs": {"enable_thinking": False}})
        t = r["timings"]
        res.append({"kind": kind, "gen_tok_s": round(t["predicted_per_second"], 2), "gen_n": t["predicted_n"], "prompt_tok_s": round(t.get("prompt_per_second") or 0, 1),
                    "draft_n": t.get("draft_n"), "draft_accepted": t.get("draft_n_accepted")})
    prose = [x["gen_tok_s"] for x in res if x["kind"] == "prose"]
    out = {"label": a.label, "prose_avg_tok_s": round(sum(prose) / len(prose), 2), "code_tok_s": res[-1]["gen_tok_s"], "detail": res}
    print(json.dumps(out, ensure_ascii=False))
finally:
    p.terminate()
