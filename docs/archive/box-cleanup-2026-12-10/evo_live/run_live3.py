import sys, json, time
sys.path.insert(0, "/workspace/t116/ai-system/modelscope-coder")
import nova_evolve as E, nova_self_train as S
root, kind = sys.argv[1], sys.argv[2]
corpus, model = "/workspace/evo_live/corpus2", "/workspace/evo_live/models/Qwen2.5-0.5B"
donor = "/workspace/evo_live/models/Qwen2.5-0.5B-Instruct"
order = S.StandingOrder(sources=(kind,), min_days_between_donors=0, reading_threshold=1, min_hours_between=0)
mk = lambda: E.TorchHost(root, E.FileCorpus(corpus), [donor], "/workspace/evo_live/exp.jsonl", layer_stride=4, gap_margin=0.02, train_steps=int(sys.argv[3]) if len(sys.argv) > 3 else 20)
t = time.time()
out = E.run(root, model, corpus, [donor], "/workspace/evo_live/exp.jsonl", order=order, env={"KAGGLE_KERNEL_RUN_TYPE": "live-test-harness"}, host_factory=mk)
print(json.dumps(out, ensure_ascii=False, default=str), round(time.time() - t), "s")
