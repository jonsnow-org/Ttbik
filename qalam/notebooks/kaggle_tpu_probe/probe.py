"""Does a pushed notebook really get Kaggle's free TPU, and how fast is one Qalam training step on it? Run once by .github/workflows/kaggle-tpu-probe.yml; nothing is kept."""
import os
import subprocess
import sys
import time

print("TPU_PROBE env:", sorted(k for k in os.environ if "TPU" in k or "PJRT" in k or "XLA" in k))
try:
    import torch_xla
    import torch_xla.core.xla_model as xm
    device = xm.xla_device()
    kinds = xm.get_xla_supported_devices() if hasattr(xm, "get_xla_supported_devices") else []
    print("TPU_PROBE torch_xla", torch_xla.__version__, "device", device, "devices", len(kinds))
except Exception as exc:  # noqa: BLE001
    print("TPU_PROBE no torch_xla:", type(exc).__name__, str(exc)[:200])
    sys.exit(1)

subprocess.run(["git", "clone", "--depth", "1", "--branch", "claude/free-services-marketplace-h6rwk2", "https://github.com/jonsnow-org/Ttbik.git", "/tmp/repo"], check=True)
sys.path.insert(0, "/tmp/repo/qalam/src")
import torch

from qalam.config import ModelConfig
from qalam.model import Qalam
from qalam.training import joint_loss

cfg = ModelConfig()          # the full size: what the TPU session trains
torch.manual_seed(0)
model = Qalam(cfg).to(device)
print("TPU_PROBE params", sum(p.numel() for p in model.parameters()))
opt = torch.optim.AdamW(model.parameters(), lr=3e-4)
ids = torch.randint(0, 250, (8, 512)).to(device)
for step in range(12):
    t = time.time()
    opt.zero_grad(set_to_none=True)
    loss = joint_loss(model, ids)[0]
    loss.backward()
    xm.optimizer_step(opt, barrier=True)
    print(f"TPU_PROBE step {step} loss {loss.item():.3f} seconds {time.time() - t:.2f}")
print("TPU_PROBE done")
