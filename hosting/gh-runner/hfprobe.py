import os, sys, json, urllib.request
t=os.environ["HF_TOKEN"]
def call(m,u,b=None):
    r=urllib.request.Request("https://huggingface.co"+u,method=m,data=json.dumps(b).encode() if b is not None else None,headers={"Authorization":"Bearer "+t,"Content-Type":"application/json"})
    try:
        x=urllib.request.urlopen(r,timeout=30); return x.status,x.read()[:400]
    except urllib.error.HTTPError as e: return e.code,e.read()[:400]
print("whoami",call("GET","/api/whoami-v2")[0])
for s in ("nova-image-space","nova-video-space"):
    print(s,"runtime",call("GET",f"/api/spaces/Novasy/{s}/runtime"))
print("create model repo",call("POST","/api/repos/create",{"name":"probe-x","type":"model","private":True}))
print("create space gradio",call("POST","/api/repos/create",{"name":"probe-y","type":"space","sdk":"gradio","private":True}))
print("create dataset",call("POST","/api/repos/create",{"name":"probe-z","type":"dataset","private":True}))
