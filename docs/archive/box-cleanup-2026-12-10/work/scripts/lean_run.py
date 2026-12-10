import os, sys, time, hashlib
sys.path.insert(0, ".")
os.environ.update(CPU_VIDEO_SIDE="384", CPU_VIDEO_FRAMES="8")
import cpu_video, media_quality as mq
cpu_video.CV_FULL_NEED = 10**15          # force the lean path on this big disk
root = "/workspace/work/lean"; os.makedirs(root, exist_ok=True)
t = time.time(); cpu_video.cv_fetch_weights(root); print("fetched", round(time.time()-t), "s", flush=True)
os.system(f"du -sh {root}/video_animatediff; find {root}/video_animatediff -name '*.safetensors' -printf '%p %s\\n'")
t = time.time(); data = cpu_video.cv_generate(root, "a red car driving on a coastal road", 1.0, 0)
open("/workspace/work/evidence/lean.mp4","wb").write(data)
print("generated", len(data), "bytes", round(time.time()-t), "s", mq.check_mp4(data), flush=True)
