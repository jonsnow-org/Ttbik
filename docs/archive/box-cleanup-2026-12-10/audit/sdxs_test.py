import time, torch, numpy as np, sys
from huggingface_hub import snapshot_download
t=time.time()
p = snapshot_download("IDKiro/sdxs-512-dreamshaper", allow_patterns=["*.json","*.txt","*.safetensors"], local_dir="/workspace/audit/models/sdxs")
print("downloaded", round(time.time()-t), "s", flush=True)
from diffusers import AutoPipelineForText2Image
torch.set_num_threads(8)
for dtype in (torch.float32, torch.bfloat16):
    try:
        pipe = AutoPipelineForText2Image.from_pretrained(p, torch_dtype=dtype, safety_checker=None, local_files_only=True)
    except Exception as e:
        print(dtype, "LOAD FAIL", type(e).__name__, str(e)[:300]); continue
    pipe.set_progress_bar_config(disable=True)
    t=time.time()
    img = pipe("a small red apple on a white table", num_inference_steps=1, guidance_scale=0.0, height=512, width=512, generator=torch.Generator().manual_seed(0)).images[0]
    a=np.asarray(img).astype(float)
    print(dtype, f"{time.time()-t:.1f}s", "mean",a.mean().round(1),"std",a.std().round(1), "black" if a.mean()<5 else "ok", flush=True)
    img.save(f"/workspace/audit/samples/sdxs_{str(dtype).split('.')[-1]}.png")
