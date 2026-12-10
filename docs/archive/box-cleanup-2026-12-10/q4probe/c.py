import sys,torch
sys.path.insert(0,"/workspace/shamfix-wt/ai-system/colab/sham_small")
from sham_gguf import agreement_verdict, LlamaCppModel
g=torch.Generator().manual_seed(0)
rand=[torch.randint(4,30000,(1,32),generator=g) for _ in range(6)]
def run(p):
    m=LlamaCppModel(p,n_ctx=256,threads=8); out=[m(t)[0][0,-1].clone() for t in rand]; m.llm.close(); return out
R=run("Qwen3-1.7B-BF16.gguf")
for name in ("Qwen3-1.7B-Q8_0.gguf","Qwen3-1.7B-Q4_K_M.gguf","rq-Q4_K_M.gguf"):
    C=run(name)
    print(name, agreement_verdict("q4_k_m", list(zip(R,C))), flush=True)
print("wrong pairing:", agreement_verdict("q4_k_m", list(zip(R,C[1:]+C[:1]))))
