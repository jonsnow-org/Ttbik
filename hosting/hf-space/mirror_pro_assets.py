"""Copies Sham Pro's weights into a PRIVATE Hugging Face model repo, from a GitHub runner (credentials stay in GitHub secrets).
Kaggle: body + tokenizers. ModelScope cn: T-LDM head + motion assets (repo API only). Then the Sham Pro Space reads that repo with a read-only token."""
import os, shutil, subprocess, pathlib
from huggingface_hub import HfApi

REPO = "Novasy/sham-pro-assets"
W = pathlib.Path("/mnt/mirror"); W.mkdir(parents=True, exist_ok=True)
api = HfApi(token=os.environ["HF_TOKEN"])
api.create_repo(REPO, repo_type="model", private=True, exist_ok=True)
want = ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt", "motion_tokenizer.pt", "motion_rows.pt",
        "sham2_heads.pt", "sham2_minilm_head.pt", "sham2_results.json", "sham2_heads_body_sha256.txt")
got = {}
env = dict(os.environ, KAGGLE_USERNAME="jonsnowjonsnow")
for ds in ("sham-v2-checkpoint", "sham-image-tokenizer-v2-checkpoint", "sham-audio-tokenizer-v2-checkpoint"):
    t = W / "kg" / ds; t.mkdir(parents=True, exist_ok=True)
    subprocess.run(f"kaggle datasets download -d jonsnowjonsnow/{ds} -p {t} --unzip -q", shell=True, env=env, check=False)
    for f in t.rglob("*"):
        if f.is_file() and f.name in want and f.name not in got:
            got[f.name] = f
for repo, pats in (("novaai2026/sham2-tldm-head", None), ("novaai2026/sham-v2", ["motion_tokenizer.pt", "motion_rows.pt"])):
    try:
        from modelscope.hub.snapshot_download import snapshot_download
        d = snapshot_download(repo, cache_dir=str(W / "ms"), token=os.environ.get("MODELSCOPE_TOKEN"), **({"allow_patterns": pats} if pats else {}))
        for f in pathlib.Path(d).rglob("*"):
            if f.is_file() and f.name in want and f.name not in got:
                got[f.name] = f
    except Exception as e:  # noqa: BLE001
        print("MIRROR modelscope", repo, "skipped:", type(e).__name__, str(e)[:120])
print("MIRROR found", sorted(got))
for name, path in got.items():
    api.upload_file(path_or_fileobj=str(path), path_in_repo=name, repo_id=REPO, repo_type="model", commit_message=f"mirror {name}")
    print("MIRROR uploaded", name, path.stat().st_size)
print("MIRROR done", sorted(x.path for x in api.list_repo_tree(REPO))[:20] if hasattr(api, "list_repo_tree") else "")
