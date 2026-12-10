import sys, json, time, base64, io, urllib.request
sys.path.insert(0, "/workspace/work/w2/ai-system/app")
import nova_media_probe as P
import numpy as np
from PIL import Image
B = "http://127.0.0.1:7871"
def call(api, payload):
    r = urllib.request.Request(f"{B}/gradio_api/call/v2/{api}", data=json.dumps({"body": json.dumps(payload)}).encode(), headers={"content-type": "application/json"})
    ev = json.load(urllib.request.urlopen(r, timeout=60))["event_id"]
    txt = urllib.request.urlopen(f"{B}/gradio_api/call/{api}/{ev}", timeout=300).read().decode()
    return P._unwrap(txt)
for prompt in ["A majestic lion, golden mane, natural lighting, photorealistic style", "أسد", "a majestic lion"]:
    for seed in (0, 1, 2):
        t = time.time(); r = call("image", {"prompt": prompt, "seed": seed})
        if not r or r.get("type") != "image": print(prompt[:20], seed, "->", str(r)[:150]); continue
        im = np.asarray(Image.open(io.BytesIO(base64.b64decode(r["b64"]))).convert("L"), dtype=float)
        print(f"{prompt[:22]!r} seed={seed} std={im.std():.1f} mean={im.mean():.1f} min={im.min():.0f} max={im.max():.0f} {time.time()-t:.1f}s", flush=True)
