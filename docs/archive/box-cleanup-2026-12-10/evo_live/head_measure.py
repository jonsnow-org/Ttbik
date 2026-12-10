import sys, json, time
sys.path.insert(0, "/workspace/t116/ai-system/modelscope-sham")
import sham_pro_evolve as E, sham_pro_self_train as S
G = E.HeadGate("/workspace/t116/ai-system/tldm", "/workspace/evo_live/head.pt")
reg = E.Registry("/workspace/evo_live/root_chat")
ents = {e["id"]: e for e in reg.entries() if e.get("path")}
res = {}
for vid in ("v0", "v1"):
    t = time.time(); res[vid] = G.measure({"id": vid, "path": ents[vid]["path"]}); print(vid, res[vid], round(time.time() - t), "s", flush=True)
print("head_ok(v0 -> v1):", S.head_ok(res["v0"], res["v1"]))
