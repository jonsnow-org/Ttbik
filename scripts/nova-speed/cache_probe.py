#!/usr/bin/env python3
"""Does llama-server reuse a conversation's history across turns? (the cache hypothesis of docs/NOVA_SPEED_HANDOFF_2026-12-01.md)

Runs a local llama-server (same flags as ai-system/modelscope-coder/app.py: -np 1, --jinja, --cache-ram, --ctx-checkpoints, the Studio's slot save / restore between
conversations) on the Nova GGUF and plays the same chat the live probe plays: conversation A turns 1-3, ANOTHER conversation B turn 1 (it takes the single slot), A turns 4-5.
Per turn it prints the prompt tokens, how many came from the cache and how many were read now. Variants: --template stock | nova (ai-system/modelscope-coder/nova-chat-template.jinja).
Env/args: --server (llama-server binary), --model, --threads, --template, --restore (use slot save/restore like the Studio), --out (json lines).
"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--server", required=True); ap.add_argument("--model", required=True)
ap.add_argument("--threads", type=int, default=2); ap.add_argument("--template", default="stock")
ap.add_argument("--restore", action="store_true"); ap.add_argument("--out", default="")
ap.add_argument("--port", type=int, default=8123); ap.add_argument("--max-tokens", type=int, default=14)
ap.add_argument("--ctx", type=int, default=8192); ap.add_argument("--extra", default=""); ap.add_argument("--turns", type=int, default=5)
a = ap.parse_args()
HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "..", "..", "ai-system", "modelscope-coder", "nova-chat-template.jinja")
slots = "/tmp/nova_cache_probe_slots"; os.makedirs(slots, exist_ok=True)
cmd = [a.server, "-m", a.model, "-c", str(a.ctx), "-t", str(a.threads), "-np", "1", "-n", "-1", "--jinja", "--cache-ram", "1024", "--ctx-checkpoints", "8",
       "--slot-save-path", slots, "--host", "127.0.0.1", "--port", str(a.port)]
import shlex
cmd += shlex.split(a.extra)
if a.template == "nova":
    cmd += ["--chat-template-file", TPL]
env = dict(os.environ, LD_LIBRARY_PATH=os.path.dirname(a.server))
log = open("/tmp/nova_cache_probe_server.log", "wb")
proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=log)
base = f"http://127.0.0.1:{a.port}"

def post(path: str, body: dict, t: float = 3600) -> dict:
    r = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=t).read())

try:
    for _ in range(600):
        try:
            if json.loads(urllib.request.urlopen(base + "/health", timeout=3).read()).get("status") == "ok": break
        except Exception: time.sleep(2)
    else: raise SystemExit("server did not start")
    sysm = {"role": "system", "content": "You are Nova AI, a helpful assistant. Answer briefly.\nThe user writes Arabic: reply in Arabic only (Arabic letters), never in English."}
    para = " ".join(["أريد أن أفهم موضوعاً جديداً بالتفصيل وأقارنه بما ناقشناه سابقاً مع ذكر الأمثلة والأسباب"] * 6)
    stamp = time.strftime("%H%M%S")
    last = {"conv": ""}
    def turn(tag: str, i: int, hist: list) -> None:
        hist.append({"role": "user", "content": f"({tag}{i} {stamp}) السؤال رقم {i}: {para}\n\n(أجب بجملة واحدة قصيرة بالعربية فقط.)"})
        if a.restore and last["conv"] != tag:             # the Studio restores a conversation's saved state when the slot holds another one
            f = f"conv_{tag}.bin"
            if os.path.exists(os.path.join(slots, f)):
                try: post("/slots/0?action=restore", {"filename": f}, 120)
                except Exception as e: print("restore failed", e)
        t0 = time.time()
        r = post("/v1/chat/completions", {"messages": [sysm, *hist], "max_tokens": a.max_tokens, "temperature": 0.3, "cache_prompt": True, "stream": False,
                                          "chat_template_kwargs": {"enable_thinking": False}})
        tm = r.get("timings", {}); u = r.get("usage", {})
        text = r["choices"][0]["message"].get("content") or "حسناً"
        hist.append({"role": "assistant", "content": text})
        row = {"template": a.template, "restore": a.restore, "conv": tag, "turn": i, "prompt_tokens": u.get("prompt_tokens"), "cached": tm.get("cache_n"), "read_now": tm.get("prompt_n"),
               "prompt_tok_s": round(tm.get("prompt_per_second") or 0, 1), "gen_tok_s": round(tm.get("predicted_per_second") or 0, 2), "wall_s": round(time.time() - t0, 1)}
        print(json.dumps(row, ensure_ascii=False), flush=True)
        if a.out: open(a.out, "a").write(json.dumps(row, ensure_ascii=False) + "\n")
        if a.restore:
            try: post("/slots/0?action=save", {"filename": f"conv_{tag}.bin"}, 120)
            except Exception as e: print("save failed", e)
        last["conv"] = tag
    A: list = []; B: list = []
    for i in range(1, 4): turn("A", i, A)
    turn("B", 1, B)
    for i in range(4, a.turns + 1): turn("A", i, A)
finally:
    proc.terminate()
