import os, sys, json, time
os.environ["PYTHONPATH"] = "/workspace/coderbench/llama.cpp/gguf-py"
sys.path.insert(0, "/workspace/t116/ai-system/modelscope-coder")
import nova_evolve as E
root = "/workspace/evo_live/root_chat"
g = E.GgufServing(root, "/workspace/nova9b_local/llama/llama-b11757", "/workspace/coderbench/llama.cpp/convert_hf_to_gguf.py", "/workspace/evo_live/ppl.txt", python="/workspace/tvenv/bin/python", chunks=24, threads=6)
live = E.Registry(root).live(); print("live", live["id"])
t = time.time(); g.regenerate(live); print("regen", round(time.time()-t), "s", os.path.getsize(g.cur["comp"]) >> 20, "MB vs", os.path.getsize(g.cur["full"]) >> 20)
t = time.time(); m = g.measure(); print("measure", m, round(time.time()-t), "s")
import nova_self_train as S
print("serving_ok", S.serving_ok(m))
print("works", g.works())
print("publish", g.publish(live))
