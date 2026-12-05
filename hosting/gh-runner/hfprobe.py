import os, sys, json, urllib.request
t=os.environ["HF_TOKEN"]
def call(m,u,b=None):
    r=urllib.request.Request("https://huggingface.co"+u,method=m,data=json.dumps(b).encode() if b is not None else None,headers={"Authorization":"Bearer "+t,"Content-Type":"application/json"})
    try:
        x=urllib.request.urlopen(r,timeout=30); return x.status,x.read()[:400]
    except urllib.error.HTTPError as e: return e.code,e.read()[:400]
for t_,n in (("model","probe-x"),("dataset","probe-z"),("space","probe-y")):
    print("delete",n,call("DELETE","/api/repos/delete",{"name":n,"type":t_}))
