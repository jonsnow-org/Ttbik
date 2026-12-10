import sys,time,torch
sys.path.insert(0,"/workspace/shamfix-wt/ai-system/colab/sham_small")
from sham_gguf import LlamaCppModel
for p in ("Qwen3-1.7B-Q8_0.gguf","rq-Q4_K_M.gguf"):
    m=LlamaCppModel(p,n_ctx=512,threads=2); _,_,st=m(torch.randint(4,30000,(1,128)))
    t=time.time()
    for _ in range(48): _,_,st=m(torch.tensor([[7]]),past_key_values=st)
    print(p,"%.1f tok/s (2 threads)"%(48/(time.time()-t)),flush=True); m.llm.close()
