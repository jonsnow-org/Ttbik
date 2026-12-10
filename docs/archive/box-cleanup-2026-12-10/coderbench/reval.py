import json,random,base64,zlib,pickle,re,subprocess,sys,time,concurrent.futures as cf,urllib.request,os,tempfile
MODE=sys.argv[1]; N=int(sys.argv[2]); MAXTOK=int(sys.argv[3])
rows=[json.loads(l) for l in open('test6.jsonl')]
random.seed(7)
easy=[r for r in rows if r['platform']=='atcoder' and r['difficulty']=='easy']
med=[r for r in rows if r['platform']=='atcoder' and r['difficulty']=='medium']
random.shuffle(easy); random.shuffle(med)
probs=(easy[:N//2]+med[:N-N//2])
if os.environ.get('IDS'): probs=[r for r in rows if r['question_id'] in os.environ['IDS'].split(',')]
def tests(r):
    t=json.loads(r['public_test_cases'])
    try: t+=json.loads(pickle.loads(zlib.decompress(base64.b64decode(r['private_test_cases']))))[:12]
    except Exception as e: pass
    return t
def run(code,tc):
    with tempfile.NamedTemporaryFile('w',suffix='.py',delete=False) as f: f.write(code); p=f.name
    try:
        for t in tc:
            try: o=subprocess.run([sys.executable,p],input=t['input'],capture_output=True,text=True,timeout=6)
            except subprocess.TimeoutExpired: return 'timeout'
            if o.stdout.split()!=t['output'].split(): return 'wrong' if o.returncode==0 else 'error'
        return 'pass'
    finally: os.unlink(p)
def solve(r):
    prompt=r['question_content']+"\n\nWrite a Python 3 program that reads from standard input and writes to standard output. Put the complete program in one ```python code block."
    body={"messages":[{"role":"user","content":prompt}],"max_tokens":MAXTOK,"temperature":0.6 if MODE=='think' else 0.7,"top_p":0.95 if MODE=='think' else 0.8,"top_k":20,
          "chat_template_kwargs":{"enable_thinking":MODE=='think'}}
    t=time.time()
    req=urllib.request.Request("http://127.0.0.1:8099/v1/chat/completions",json.dumps(body).encode(),{"Content-Type":"application/json"})
    d=json.load(urllib.request.urlopen(req,timeout=7200))
    m=d['choices'][0]['message']; txt=m.get('content') or ''
    blocks=re.findall(r"```(?:python|py)?\n(.*?)```",txt,re.S)
    res='no_code' if not blocks else run(blocks[-1],tests(r))
    if d['choices'][0]['finish_reason']=='length' and res=='no_code': res='budget_exhausted'
    return {"id":r['question_id'],"diff":r['difficulty'],"res":res,"comp_tokens":d['usage']['completion_tokens'],"reason_chars":len(m.get('reasoning_content') or ''),"sec":round(time.time()-t),"tail":txt[-300:]}
out=open(f'res_{MODE}{os.environ.get("TAG","")}.jsonl','w')
with cf.ThreadPoolExecutor(int(os.environ.get("W","4"))) as ex:
    for x in ex.map(solve,probs):
        print(json.dumps(x),flush=True); out.write(json.dumps(x)+"\n"); out.flush()
