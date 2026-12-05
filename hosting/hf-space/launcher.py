# Runs inside a Hugging Face Space (ZeroGPU container: 16 vCPU, ~100 GB cgroup RAM, open internet). It does not use the GPU.
# The Space only needs to look like a ZeroGPU app (one @spaces.GPU function); the model server itself is the owner's own app, started by
# hosting/gh-runner/host.py in space mode on the Space's port 7860. HOST_MODEL and HOST_TOKEN are Space variables/secrets.
import os, subprocess, sys, runpy
import spaces


@spaces.GPU
def _stub() -> int:
    return 1


REPO = "https://github.com/jonsnow-org/Ttbik.git"
D = "/tmp/ttbik"
if not os.path.isdir(D):
    subprocess.run(["git", "clone", "--depth", "1", "--branch", os.environ.get("HOST_REF", "claude/free-services-marketplace-h6rwk2"), REPO, D], check=True)
os.environ["HOST_MODE"] = "space"
os.environ.setdefault("PORT", "7860")
sys.argv = ["host.py", os.environ["HOST_MODEL"]]
runpy.run_path(D + "/hosting/gh-runner/host.py", run_name="__main__")
