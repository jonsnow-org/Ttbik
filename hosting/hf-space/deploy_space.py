"""Deploy a model host into an existing Space: python deploy_space.py <model> <space-id>. Needs HF_TOKEN and CRON_SECRET (never leaves this process)."""
import hashlib, hmac, os, sys
from huggingface_hub import HfApi

model, rid = sys.argv[1], sys.argv[2]
api = HfApi(token=os.environ["HF_TOKEN"])
token = hmac.new(os.environ["CRON_SECRET"].strip().encode(), f"model-token:{model}".encode(), hashlib.sha256).hexdigest()
readme = "---\ntitle: %s\nemoji: 🏆\ncolorFrom: blue\ncolorTo: indigo\nsdk: gradio\nsdk_version: 6.30.0\npython_version: '3.12'\napp_file: app.py\npinned: false\n---\n" % rid.split("/")[1]
api.upload_file(path_or_fileobj=readme.encode(), path_in_repo="README.md", repo_id=rid, repo_type="space", commit_message=f"{model} host")
api.upload_file(path_or_fileobj="hosting/hf-space/launcher.py", path_in_repo="app.py", repo_id=rid, repo_type="space", commit_message=f"{model} launcher")
api.upload_file(path_or_fileobj=b"huggingface_hub\n", path_in_repo="requirements.txt", repo_id=rid, repo_type="space", commit_message="requirements")
api.add_space_variable(rid, "HOST_MODEL", model)
api.add_space_variable(rid, "HOST_REF", os.environ.get("HOST_REF", "claude/free-services-marketplace-h6rwk2"))
api.add_space_secret(rid, "HOST_TOKEN", token)
if model == "nova":      # Nova's Space also hosts Nova's media server under /media: its own derived token
    api.add_space_secret(rid, "HOST_TOKEN_MEDIA", hmac.new(os.environ["CRON_SECRET"].strip().encode(), b"model-token:media", hashlib.sha256).hexdigest())
if model == "nova":      # the computer hub under /computer: its own derived token
    api.add_space_secret(rid, "HOST_TOKEN_COMPUTER", hmac.new(os.environ["CRON_SECRET"].strip().encode(), b"model-token:computer", hashlib.sha256).hexdigest())
if model == "shampro":     # the weights are ciphertext in a public repo: this private Space secret is the only way to open them
    api.add_space_secret(rid, "ASSET_KEY", hmac.new(os.environ["CRON_SECRET"].strip().encode(), b"asset-key:shampro", hashlib.sha256).hexdigest())
api.restart_space(rid)      # the launcher clones the repo at container start: a restart is what makes a new host.py take effect (unchanged secrets do not restart the Space)
print("DEPLOYED", model, rid, api.get_space_runtime(rid).stage)
