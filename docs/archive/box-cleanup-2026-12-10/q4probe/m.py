import torch, numpy as np, llama_cpp, sys
def load(p): return llama_cpp.Llama(model_path=p, n_ctx=256, n_threads=8, logits_all=False, verbose=False)
g=torch.Generator().manual_seed(0)
rand=[torch.randint(4,30000,(32,),generator=g).tolist() for _ in range(6)]
texts=["ما عاصمة فرنسا؟ عاصمة فرنسا هي","The quick brown fox jumps over the","def fibonacci(n):\n    if n <","كم يساوي 17 ضرب 3؟ الجواب","Python is a programming language that","مرحبا، كيف يمكنني مساعدتك"]
def logits(m, toks):
    m.reset(); m.eval(toks); return np.array(m.scores[m.n_tokens-1],dtype=np.float64)
ref=load("Qwen3-1.7B-BF16.gguf")
tt=[ref.tokenize(t.encode(),add_bos=False) for t in texts]
R={n:[logits(ref,x) for x in s] for n,s in (("rand",rand),("text",tt))}
del ref
for q in ("Q4_K_M","RQ"):
    m=load("rq-Q4_K_M.gguf" if q=="RQ" else f"Qwen3-1.7B-{q}.gguf")
    for n,s in (("rand",rand),("text",tt)):
        a=near=0; cs=[]
        for x,r in zip(s,R[n]):
            c=logits(m,x); a+=int(c.argmax()==r.argmax()); near+=int(r.argmax() in np.argsort(-c)[:5] and c.argmax() in np.argsort(-r)[:5])
            f=np.isfinite(c)&np.isfinite(r); cs.append(float(c[f]@r[f]/np.linalg.norm(c[f])/np.linalg.norm(r[f])))
        print(q,n,"argmax",a,"/6 top5-mutual",near,"/6 cos min %.4f mean %.4f"%(min(cs),np.mean(cs)),flush=True)
    del m
