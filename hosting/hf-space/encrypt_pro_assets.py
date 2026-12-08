"""Re-publishes Sham Pro's weights as ciphertext in a PUBLIC HF repo (no secret leaves GitHub; the key is derived from CRON_SECRET and set as a private Space secret)."""
import os, pathlib, sys
sys.path.insert(0, os.path.dirname(__file__))
from huggingface_hub import HfApi, snapshot_download
from assetcrypt import derive_key, encrypt_file

SRC, DST = "Novasy/sham-pro-assets", "Novasy/sham-pro-enc"
api = HfApi(token=os.environ["HF_TOKEN"])
api.create_repo(DST, repo_type="model", private=False, exist_ok=True)
W = pathlib.Path("/mnt/enc"); W.mkdir(parents=True, exist_ok=True)
plain = pathlib.Path(snapshot_download(SRC, local_dir=str(W / "plain"), token=os.environ["HF_TOKEN"]))
key = derive_key(os.environ["CRON_SECRET"], "shampro")
for f in sorted(plain.iterdir()):
    if not f.is_file() or f.name.startswith("."):
        continue
    out = W / (f.name + ".enc")
    encrypt_file(str(f), str(out), key, f.name)
    api.upload_file(path_or_fileobj=str(out), path_in_repo=f.name + ".enc", repo_id=DST, repo_type="model", commit_message=f"enc {f.name}")
    print("ENC uploaded", f.name, out.stat().st_size, flush=True)
    out.unlink()
print("ENC done")
