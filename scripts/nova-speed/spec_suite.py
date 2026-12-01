"""Speculative decoding on the repo's OWN task fixtures (scripts/modes-bench/fixtures.json: the bot's real system text + 62 tools, the chat / code / github tasks) against the Nova 9B, one config per run.
  CPUS=0,1 PORT=8400 python spec_suite.py NAME [llama-server args...]      (taskset-pinned; greedy; streams to read the first-token time)
Sets: LITE (short replies: greeting, thanks, a factual answer of 450 tokens, a code answer of 400) and FULL (system+tools, long prompt: chat 300, github 300). Prints one JSON line per task and writes NAME.json."""
import json, os, signal, subprocess, sys, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
FIX = json.load(open(os.path.join(HERE, "..", "modes-bench", "fixtures.json")))
LL = os.environ.get("LLAMA", "/workspace/nova9b_local/llama/llama-b11757/llama-server")
M9 = os.environ.get("M9", "/workspace/coderbench/gguf/Qwen3.5-9B-Q4_K_M.gguf")
TPL = os.path.join(HERE, "..", "..", "ai-system", "modelscope-coder", "nova-chat-template.jinja")
SYS, TOOLS, T = FIX["nova"]["system"], FIX["nova"]["tools"], FIX["tasks"]
LITE = "You are Nova AI, a helpful assistant. Reply in the user's language (Arabic or English), briefly and directly."
CODE = "You are Nova AI, an expert software engineer. Reply in the user's language (Arabic or English); code and identifiers stay in English."
TASKS = [("lite greeting", LITE, None, T["chat"], 200), ("lite thanks", LITE, None, "شكرا لك", 200), ("lite factual 450", LITE, None, "اشرح لي ما هو Docker باختصار", 450),
         ("code-lite 400", CODE, None, T["code"], 400), ("full chat 300", SYS, TOOLS, T["chat"], 300), ("full github 300", SYS, TOOLS, T["github"], 300)]


def stream(port, sysm, tools, user, ntok):
    body = {"messages": [{"role": "system", "content": sysm}, {"role": "user", "content": user}], "max_tokens": ntok, "temperature": 0, "top_k": 1, "seed": 1, "stream": True,
            "chat_template_kwargs": {"enable_thinking": False}, "cache_prompt": True}
    if tools:
        body["tools"] = tools
    t0, first, text, tm = time.time(), None, "", {}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=3600) as r:
        for line in r:
            line = line.decode().strip()
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            d = json.loads(line[5:])
            if d.get("timings"):
                tm = d["timings"]
            for c in d.get("choices", []):
                piece = (c.get("delta") or {}).get("content") or ""
                if (piece or (c.get("delta") or {}).get("tool_calls")) and first is None:
                    first = time.time() - t0
                text += piece
    return {"ttft_s": round(first or 0, 1), "total_s": round(time.time() - t0, 1), "gen_n": tm.get("predicted_n"), "gen_tps": round(tm.get("predicted_per_second", 0), 2), "prompt_n": tm.get("prompt_n"),
            "cache_n": tm.get("cache_n"), "draft_n": tm.get("draft_n"), "draft_acc": tm.get("draft_n_accepted"), "text": text}


def main():
    name, extra = sys.argv[1], sys.argv[2:]
    port, cpus = int(os.environ.get("PORT", "8400")), os.environ.get("CPUS", "0,1")
    cmd = ["taskset", "-c", cpus, LL, "-m", M9, "-c", "16384", "-t", "2", "-np", "1", "--jinja", "--chat-template-file", TPL, "--host", "127.0.0.1", "--port", str(port), "--no-webui", *extra]
    p = subprocess.Popen(cmd, stdout=open(f"{name}.log", "wb"), stderr=subprocess.STDOUT)
    rows = []
    try:
        for _ in range(300):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2)
                break
            except Exception:
                time.sleep(2)
        for label, sysm, tools, user, n in TASKS:
            r = {"task": label, **stream(port, sysm, tools, user, n)}
            rows.append(r)
            print(name, json.dumps({k: v for k, v in r.items() if k != "text"}, ensure_ascii=False), flush=True)
            json.dump(rows, open(f"{name}.json", "w"), ensure_ascii=False)
    finally:
        p.send_signal(signal.SIGTERM)
        time.sleep(2)
        p.kill()


if __name__ == "__main__":
    main()
