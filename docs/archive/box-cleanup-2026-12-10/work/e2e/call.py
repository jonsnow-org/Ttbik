import sys, json, base64, time, urllib.request
sys.path.insert(0,"/workspace/work/Ttbik/ai-system/colab/sham_small")
import media_quality as mq
BASE=sys.argv[1]; 
def call(api, payload, timeout=900):
    r=urllib.request.Request(f"{BASE}/gradio_api/call/v2/{api}", data=json.dumps(payload).encode(), headers={"Content-Type":"application/json"})
    ev=json.load(urllib.request.urlopen(r,timeout=60))["event_id"]
    body=urllib.request.urlopen(f"{BASE}/gradio_api/call/{api}/{ev}",timeout=timeout).read().decode()
    for line in body.splitlines():
        if line.startswith("event: error"): return {"type":"error","text":"gradio error event"}
        if line.startswith("data:"):
            d=json.loads(line[5:])
            if not isinstance(d,list): return {"type":"error","text":"Studio refused: "+str(d)[:100]}
            v=d[0]
            try: return json.loads(v)
            except Exception: return v
def show(tag,res):
    if isinstance(res,dict) and res.get("b64"):
        raw=base64.b64decode(res["b64"]); print(tag,res["type"],len(raw),"bytes")
        return raw
    print(tag,json.dumps(res,ensure_ascii=False)[:300])
if __name__=="__main__":
    t=time.time(); r=call("generate_media_from_panel",{"kind":"image","prompt":"a small red apple on a white table","backend_label":"المسار البديل (أوزان محلية جاهزة)","scenes_json":"[]","narration":""}); raw=show("ready/image",r); print(round(time.time()-t,1),"s")
    if raw: open("apple.png","wb").write(raw); print(mq.check_image(raw))
    r=call("generate_media_from_panel",{"kind":"audio","prompt":"مرحبا بكم في شام","backend_label":"المسار البديل (أوزان محلية جاهزة)","scenes_json":"[]","narration":""}); raw=show("ready/audio",r)
    if raw: print(mq.check_wav(raw))
    show("bad label",call("generate_media_from_panel",{"kind":"image","prompt":"x","backend_label":"المسار الخارجي (Hugging Face)","scenes_json":"[]","narration":""}))
    show("legacy generate_media (internal, model not loaded)",call("generate_media",{"kind":"image","prompt":"x"}))
    show("ready/video (current Wan path)",call("generate_media_from_panel",{"kind":"video","prompt":"a rabbit running","backend_label":"المسار البديل (أوزان محلية جاهزة)","scenes_json":"[]","narration":""}))
