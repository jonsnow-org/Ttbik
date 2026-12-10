import json,sys,urllib.request
d=json.load(open(sys.argv[1])); n=int(sys.argv[2])
for i in range(n):
    body={"messages":[{"role":"system","content":d["system"]},{"role":"user","content":d["text"]}],"tools":d["tools"],"temperature":0.3,"max_tokens":700,"chat_template_kwargs":{"enable_thinking":(len(sys.argv)>3)},"cache_prompt":True}
    r=json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8192/v1/chat/completions",json.dumps(body).encode(),{"Content-Type":"application/json"}),timeout=600))
    m=r["choices"][0]["message"]; print(i,json.dumps(m.get("tool_calls") or m.get("content"),ensure_ascii=False)[:300])
