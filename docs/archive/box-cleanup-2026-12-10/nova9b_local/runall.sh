cd /workspace/nova9b
P="python3 scripts/nova-speed/decode_bench.py --server /workspace/nova9b_local/llama/llama-b11757/llama-server --taskset 0,1"
$P --model /workspace/nova9b_local/Qwen3.5-9B-Q4_K_M.gguf --label draft08 --extra "--spec-type draft-simple -md /workspace/nova9b_local/Qwen3.5-0.8B-Q4_K_M.gguf --spec-draft-n-max 4" 2>&1 | tail -1 >> /workspace/nova9b_local/bench.jsonl
$P --model /workspace/nova9b_local/Qwen3.5-9B-IQ3_XXS.gguf --label iq3xxs 2>&1 | tail -1 >> /workspace/nova9b_local/bench.jsonl
$P --model /workspace/nova9b_local/Qwen3.5-9B-Q4_K_M.gguf --label ngram_mod --extra "--spec-type ngram-mod" 2>&1 | tail -1 >> /workspace/nova9b_local/bench.jsonl
[ -f /workspace/nova9b_local/Qwen3.5-9B-Q3_K_M.gguf ] && $P --model /workspace/nova9b_local/Qwen3.5-9B-Q3_K_M.gguf --label q3km 2>&1 | tail -1 >> /workspace/nova9b_local/bench.jsonl
echo done >> /workspace/nova9b_local/bench.done
