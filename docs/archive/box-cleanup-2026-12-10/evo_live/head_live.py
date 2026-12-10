import sys, time, torch
sys.path.insert(0, "/workspace/t116/ai-system/modelscope-sham")
import sham_pro_evolve as E
from transformers import AutoModelForCausalLM, AutoTokenizer
G = E.HeadGate("/workspace/t116/ai-system/tldm", "/workspace/evo_live/head.pt")
t2 = G._t2()
cfg = t2.load_config("/workspace/t116/ai-system/tldm/configs/sham2.yaml") if hasattr(t2, "load_config") else None
cfg = dict(cfg); cfg["steps"] = int(sys.argv[1])
P = "/workspace/evo_live/models/Qwen2.5-0.5B"
tok = AutoTokenizer.from_pretrained(P); body = AutoModelForCausalLM.from_pretrained(P, torch_dtype=torch.float32).eval()
reader = E.HFReader(body)
enc = lambda t, n: tok(t, add_special_tokens=False)["input_ids"][:n]
n = int(cfg["in_len"])
rows = list(t2.T.TRAIN) + t2.RW.generate(per_command=int(cfg.get("rewordings_per_command", 24)))
print("rows", len(rows), flush=True)
xs = [t2.text_ids(enc, t, n) for t, _ in rows]; ys = [t2.encode_bytes(c, int(cfg["block"])) for _, c in rows]
t = time.time(); reader.feats(xs, n); print("features", round(time.time() - t), "s", flush=True)
head = t2.FeatureTLDM(**t2.head_args(cfg, reader.d, int(cfg["block"])))
t2.train_head(head, reader, xs, ys, n, cfg, 0, print)
torch.save({"cfg": cfg, "heads": {"writer": {k: v.detach().cpu() for k, v in head.state_dict().items()}}}, "/workspace/evo_live/head.pt")
print("saved", flush=True)
