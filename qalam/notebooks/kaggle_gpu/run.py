"""Qalam on Kaggle's free GPU (owner 2026-12-31: 10 of the weekly GPU hours are Qalam's). One session of qalam/train/tpu_train.py on CUDA: it trains a copy of the live
qalam-state weights and keeps it in the private dataset qalam-gpu-copy; it never writes to qalam-state (the GitHub round adopts the copy only if it measures better).
Pushed by ai-system/supervision/sham_restarter.py at most twice a week, about 5 hours each."""
import os
import subprocess
import sys

import torch

if not torch.cuda.is_available():
    print("QALAM_GPU no GPU in this session: nothing is trained (the weekly hours are used up, or the GPU was not granted)", flush=True)
    sys.exit(1)
print("QALAM_GPU", torch.cuda.get_device_name(0), flush=True)

for mod, pkg in (("tokenizers", "tokenizers>=0.19,<1"), ("yaml", "pyyaml"), ("kaggle", "kaggle")):
    try:
        __import__(mod)
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", pkg], check=True)

REPO = "/kaggle/working/Ttbik"
if not os.path.exists(REPO):
    subprocess.run(["git", "clone", "--depth", "1", "--branch", "claude/free-services-marketplace-h6rwk2", "https://github.com/jonsnow-org/Ttbik.git", REPO], check=True)
os.environ.setdefault("QALAM_BACKEND", "gpu")
os.environ.setdefault("QALAM_TPU_HOURS", "3.8")          # training time; the held-out measure before and after, the save and the publish take the rest of about 5 hours
os.environ.setdefault("QALAM_TPU_AHEAD", "400")          # a data window neither the GitHub rounds nor the TPU sessions read
done = subprocess.run([sys.executable, f"{REPO}/qalam/train/tpu_train.py"])
subprocess.run(["rm", "-rf", REPO, "/kaggle/working/qalam_tpu/live", "/kaggle/working/qalam_tpu/domains.pt", "/kaggle/working/qalam_tpu/trained.pt"])
sys.exit(done.returncode)
