import json, subprocess, sys, time, urllib.request, os, signal
LL = "/workspace/nova9b_local/llama/llama-b11757/llama-server"
M9 = "/workspace/coderbench/gguf/Qwen3.5-9B-Q4_K_M.gguf"
D08 = "/workspace/spec_bench/Qwen3.5-0.8B-Q4_K_M.gguf"
PROMPTS = [
 "Explain in two short paragraphs why the sky is blue.",
 "اكتب فقرة قصيرة تشرح فيها فوائد القراءة اليومية.",
 "Write a Python function that returns the n-th Fibonacci number, with a short docstring.",
 "List five tips for keeping a laptop battery healthy, one line each.",
]
def run(name, extra, port, ntok=80, threads=2, cpus="0,1"):
    cmd = ["taskset","-c",cpus,LL,"-m",M9,"-c","4096","-t",str(threads),"--host","127.0.0.1","--port",str(port),"--no-webui","-np","1"]+extra
    log = open(f"/workspace/spec_bench/{name}.log","wb")
    p = subprocess.Popen(cmd, stdout=log, stderr=log)
    try:
        for _ in range(240):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2); break
            except Exception: time.sleep(2)
        else: return {"name":name,"error":"no start"}
        rows=[]
        for q in PROMPTS:
            body={"messages":[{"role":"user","content":q}],"max_tokens":ntok,"temperature":0,"top_k":1,"seed":1,"chat_template_kwargs":{"enable_thinking":False},"cache_prompt":False,"stream":False}
            t=time.time()
            r=json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",json.dumps(body).encode(),{"content-type":"application/json"}),timeout=900))
            dt=time.time()-t; tm=r.get("timings",{})
            rows.append({"text":r["choices"][0]["message"]["content"],"wall":round(dt,1),"pp_ms":round(tm.get("prompt_ms",0)),"gen_tps":round(tm.get("predicted_per_second",0),2),"n":tm.get("predicted_n"),"draft_n":tm.get("draft_n"),"draft_acc":tm.get("draft_n_accepted")})
        return {"name":name,"rows":rows}
    finally:
        p.send_signal(signal.SIGTERM); time.sleep(2); p.kill()
if __name__=="__main__":
    name=sys.argv[1]; extra=sys.argv[2:]
    out=run(name, extra, int(os.environ.get("PORT","8200")), cpus=os.environ.get("CPUS","0,1"))
    json.dump(out, open(f"/workspace/spec_bench/{name}.json","w"), ensure_ascii=False)
    for r in out.get("rows",[]): print(name, {k:v for k,v in r.items() if k!="text"})
    print(out.get("error",""))
