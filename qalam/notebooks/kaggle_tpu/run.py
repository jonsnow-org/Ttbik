"""Qalam on Kaggle's free TPU v5e-8: one session of qalam/train/tpu_train.py (owner 2026-12-30). It trains a copy from the live qalam-state weights and keeps it in the private dataset
qalam-tpu-copy; it never writes to qalam-state. Pushed by ai-system/supervision/sham_restarter.py at most twice a week (the free TPU quota is 20 hours a week, a session at most 9)."""
import os
import subprocess
import sys

try:
    import torch_xla
    import torch_xla.core.xla_model as xm  # noqa: F401
except Exception as exc:  # noqa: BLE001
    print("QALAM_TPU no torch_xla in this image:", type(exc).__name__, str(exc)[:200], flush=True)
    import torch
    base = torch.__version__.split("+")[0]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", f"torch_xla[tpu]=={base}", "-f", "https://storage.googleapis.com/libtpu-releases/index.html"], check=False)
    try:
        import torch_xla
    except Exception as exc2:  # noqa: BLE001
        print("QALAM_TPU torch_xla could not be installed:", type(exc2).__name__, str(exc2)[:200], "-- nothing is trained", flush=True)
        sys.exit(1)
print("QALAM_TPU torch_xla", torch_xla.__version__, "TPU env", sorted(k for k in os.environ if k.startswith(("TPU", "PJRT"))), flush=True)

for mod, pkg in (("tokenizers", "tokenizers>=0.19,<1"), ("yaml", "pyyaml"), ("kaggle", "kaggle")):
    try:
        __import__(mod)
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", pkg], check=True)

REPO = "/kaggle/working/Ttbik"
if not os.path.exists(REPO):
    subprocess.run(["git", "clone", "--depth", "1", "--branch", "claude/free-services-marketplace-h6rwk2", "https://github.com/jonsnow-org/Ttbik.git", REPO], check=True)
os.environ.setdefault("QALAM_TPU_HOURS", "7.0")          # training time; the held-out measure, the save and the publish need the rest of Kaggle's 9-hour session
os.environ.setdefault("PJRT_DEVICE", "TPU")
done = subprocess.run([sys.executable, f"{REPO}/qalam/train/tpu_train.py"])
subprocess.run(["rm", "-rf", REPO, "/kaggle/working/qalam_tpu/live", "/kaggle/working/qalam_tpu/domains.pt", "/kaggle/working/qalam_tpu/trained.pt"])
sys.exit(done.returncode)
