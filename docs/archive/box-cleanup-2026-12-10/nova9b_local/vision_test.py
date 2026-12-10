import base64, io, json, os, subprocess, sys, time, urllib.request
from PIL import Image, ImageDraw
img = Image.new("RGB", (448, 448), "white"); d = ImageDraw.Draw(img)
d.rectangle([40, 60, 200, 220], fill=(220, 30, 30)); d.ellipse([240, 240, 400, 400], fill=(30, 30, 220)); d.text((60, 20), "NOVA 123", fill="black")
buf = io.BytesIO(); img.save(buf, "JPEG"); uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
extra = sys.argv[1:]
cmd = ["taskset", "-c", "0,1", "/workspace/nova9b_local/llama/llama-b11757/llama-server", "-m", "/workspace/nova9b_local/Qwen3.5-9B-Q4_K_M.gguf", "--mmproj", "/workspace/nova9b_local/mmproj-F16.gguf",
       "-c", "8192", "-t", "2", "-np", "1", "--jinja", "--host", "127.0.0.1", "--port", "8140"] + extra
log = open("/tmp/vision_test.log", "wb")
p = subprocess.Popen(cmd, env=dict(os.environ, LD_LIBRARY_PATH="/workspace/nova9b_local/llama/llama-b11757"), stdout=log, stderr=log)
base = "http://127.0.0.1:8140"
try:
    for _ in range(600):
        try:
            if json.loads(urllib.request.urlopen(base + "/health", timeout=3).read()).get("status") == "ok": break
        except Exception: time.sleep(2)
        if p.poll() is not None: raise SystemExit("server exited: " + open("/tmp/vision_test.log", errors="replace").read()[-600:])
    t0 = time.time()
    body = {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": uri}}, {"type": "text", "text": "ماذا ترى في الصورة؟ أجب بجملة قصيرة بالعربية."}]}], "max_tokens": 60, "temperature": 0.2, "chat_template_kwargs": {"enable_thinking": False}}
    r = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=1200).read())
    print(json.dumps({"extra": extra, "wall_s": round(time.time() - t0, 1), "prompt_tokens": r["usage"]["prompt_tokens"], "timings": {k: round(v, 2) for k, v in r["timings"].items() if isinstance(v, (int, float))}, "text": r["choices"][0]["message"]["content"]}, ensure_ascii=False))
finally:
    p.terminate()
