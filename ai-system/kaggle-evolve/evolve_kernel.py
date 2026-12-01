"""Kaggle kernel body for a model's self-evolution (one kernel per model: MODEL=nova | sham_pro). Runs the model's OWN coordinator in a loop; nothing here knows the other model.
Config comes from environment variables the push workflow sets (no secret is printed): EVOLVE_MODEL, EVOLVE_SEED (the live weights: a ModelScope / HF id or a mounted dataset dir), EVOLVE_DONORS (comma list of open-licence
model ids of the model's family), EVOLVE_CORPUS (a mounted dataset dir with scan/confirm/final/audit/gap_pool/reading/guard_*.jsonl), EVOLVE_EXPERIENCE (optional rows file), EVOLVE_ROOT (versions + state; a Kaggle dataset
mounted read-write copy is published back by the workflow), EVOLVE_HOURS."""
import json, os, subprocess, sys, time

MODEL = os.environ["EVOLVE_MODEL"]
ROOT = os.environ.get("EVOLVE_ROOT", "/kaggle/working/evolve")
REPO = os.environ.get("EVOLVE_REPO", "https://github.com/jonsnow-org/Ttbik.git")
BRANCH = os.environ.get("EVOLVE_BRANCH", "claude/free-services-marketplace-h6rwk2")
SRC = {"nova": "ai-system/modelscope-coder", "sham_pro": "ai-system/modelscope-sham"}[MODEL]
os.environ.setdefault("KAGGLE_KERNEL_RUN_TYPE", "Batch")

subprocess.run(["pip", "install", "-q", "torch", "transformers", "safetensors", "huggingface_hub"], check=False)
if not os.path.isdir("/kaggle/working/repo"):
    subprocess.run(["git", "clone", "--depth", "1", "-b", BRANCH, REPO, "/kaggle/working/repo"], check=True)
sys.path.insert(0, f"/kaggle/working/repo/{SRC}")
mod = __import__(f"{MODEL}_evolve")
S = __import__(f"{MODEL}_self_train")

seed = os.environ["EVOLVE_SEED"]
if not os.path.isdir(seed):
    from huggingface_hub import snapshot_download
    seed = snapshot_download(seed)
donors = [d for d in os.environ.get("EVOLVE_DONORS", "").split(",") if d]
corpus, exp = os.environ["EVOLVE_CORPUS"], os.environ.get("EVOLVE_EXPERIENCE")
end = time.time() + float(os.environ.get("EVOLVE_HOURS", "8")) * 3600
while time.time() < end:
    out = mod.run(ROOT, seed, corpus, donors, exp)
    print(json.dumps(out, ensure_ascii=False, default=str), flush=True)
    time.sleep(60 if out.get("did") == "nothing" else 5)      # a finished cycle is followed at once by the next decision; "nothing due" waits a minute
