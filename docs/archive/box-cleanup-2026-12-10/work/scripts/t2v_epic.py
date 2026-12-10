import sys, time, torch
from diffusers import AnimateDiffPipeline, MotionAdapter, EulerDiscreteScheduler
import imageio_ffmpeg, subprocess, tempfile, os
from safetensors.torch import load_file
steps=int(sys.argv[1]); frames=int(sys.argv[2]); side=int(sys.argv[3]); prompt=sys.argv[4]
torch.set_num_threads(8)
t=time.time()
ad=MotionAdapter()
ad.load_state_dict(load_file(f"/workspace/work/video/lightning/animatediff_lightning_{steps}step_diffusers.safetensors"))
pipe=AnimateDiffPipeline.from_pretrained("/workspace/work/video/epic",motion_adapter=ad,torch_dtype=torch.float32,variant="fp16",safety_checker=None)
pipe.scheduler=EulerDiscreteScheduler.from_config(pipe.scheduler.config,timestep_spacing="trailing",beta_schedule="linear")
pipe.vae.enable_slicing(); pipe.enable_attention_slicing()
print("load",round(time.time()-t,1),flush=True)
t=time.time()
out=pipe(prompt=prompt,guidance_scale=1.0,num_inference_steps=steps,num_frames=frames,height=side,width=side,generator=torch.manual_seed(0))
print("gen",round(time.time()-t,1),flush=True)
d=tempfile.mkdtemp()
for i,f in enumerate(out.frames[0]): f.save(f"{d}/f{i:03d}.png")
subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-y","-v","error","-framerate","8","-i",f"{d}/f%03d.png","-c:v","libx264","-pix_fmt","yuv420p",f"/workspace/work/video/epic_{steps}_{frames}_{side}.mp4"],check=True)
import resource; print("peak_rss_gb",round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1e6,2))
