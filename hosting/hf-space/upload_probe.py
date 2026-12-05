import os
from huggingface_hub import HfApi
api = HfApi(token=os.environ["HF_TOKEN"])
rid = "Novasy/nova-image-space"
api.upload_file(path_or_fileobj="hosting/hf-space/probe_app.py", path_in_repo="app.py", repo_id=rid, repo_type="space", commit_message="Resource probe (replaces the broken image demo; old code stays in git history)")
api.upload_file(path_or_fileobj=b"", path_in_repo="requirements.txt", repo_id=rid, repo_type="space", commit_message="empty requirements")
print("UPLOADED", api.get_space_runtime(rid).stage)
