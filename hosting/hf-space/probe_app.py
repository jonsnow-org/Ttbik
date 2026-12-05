import os, shutil, subprocess, urllib.request
import gradio as gr
try:
    import spaces
    @spaces.GPU
    def _gpu_stub(x: str = "") -> str:      # ZeroGPU wants one GPU function; never used
        return "gpu"
except Exception:
    spaces = None

def info() -> str:
    def sh(c):
        try: return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e: return str(e)
    net = {}
    for u in ("https://github.com", "https://www.kaggle.com", "https://huggingface.co", "https://api.github.com"):
        try: net[u] = urllib.request.urlopen(u, timeout=10).status
        except Exception as e: net[u] = type(e).__name__
    return "\n".join([
        "nproc: " + sh("nproc"), sh("free -m | head -2"), "disk: " + sh("df -h / /tmp | tail -2"),
        "python: " + sh("python --version"), "cpu: " + sh("grep -m1 'model name' /proc/cpuinfo"),
        "cgroup mem: " + sh("cat /sys/fs/cgroup/memory.max 2>/dev/null"), "net: " + str(net),
        "spaces module: " + str(spaces is not None), "env: " + ",".join(k for k in os.environ if k.startswith(("SPACE", "HF_")))])

demo = gr.Interface(info, None, gr.Textbox(label="info"), api_name="info", flagging_mode="never")
demo.launch()
