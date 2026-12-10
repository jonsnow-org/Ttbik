import sys; sys.path.insert(0,"/workspace/shamfix-wt/ai-system/colab/sham_small")
from sham_gguf import quantize_gguf
quantize_gguf("Qwen3-1.7B-Q8_0.gguf","rq-Q4_K_M.gguf","q4_k_m",requantize=True)
