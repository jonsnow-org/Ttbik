import os, sys, time, resource
sys.path.insert(0, ".")
os.environ.update(CPU_VIDEO_SIDE="384", CPU_VIDEO_FRAMES="8")
import cpu_video, media_quality as mq
root = "/workspace/work/lean"
t = time.time(); data = cpu_video.cv_generate(root, "a red car driving on a coastal road", 1.0, 0)
open("/workspace/work/evidence/lean2.mp4","wb").write(data)
print("generated", len(data), "bytes", round(time.time()-t), "s", mq.check_mp4(data), "peak RSS MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss//1024, flush=True)
