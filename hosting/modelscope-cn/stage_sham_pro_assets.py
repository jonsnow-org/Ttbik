#!/usr/bin/env python3
"""Stage only the canonical Sham Pro asset lineage from ModelScope CN.

Downloads are allow-listed, checksum-verified, resumable, and written only to the
dedicated Sham Pro asset directory. No Sham 1 or other model repository is used.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ENDPOINT = "https://modelscope.cn"
REPOSITORIES = (
    ("body", "novaai2026/sham-v2", {
        "final_merged.pt", "sham_small_tokenizer.json",
        "image_tokenizer.pt", "audio_tokenizer.pt",
        "motion_tokenizer.pt", "motion_rows.pt",
        "image_tokenizer_progress.json", "audio_tokenizer_progress.json",
        "motion_tokenizer_progress.json", "motion_rows_progress.json",
        "media_stage_report.json",
    }),
    ("head", "novaai2026/sham2-tldm-head", {
        "sham2_heads.pt", "sham2_results.json",
        "sham2_heads_body_sha256.txt",
    }),
)
REQUIRED = {
    "body": {"final_merged.pt", "sham_small_tokenizer.json"},
    "head": {"sham2_heads.pt", "sham2_results.json", "sham2_heads_body_sha256.txt"},
}

def field(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
        if isinstance(obj, dict) and obj.get(name) is not None:
            return obj[name]
    return default

def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def files_by_basename(api: Any, repo_id: str) -> dict[str, list[Any]]:
    rows: dict[str, list[Any]] = {}
    for item in api.list_repo_files(repo_id, repo_type="model", recursive=True):
        remote = str(field(item, "path", "Path", "name", default="") or "")
        if remote:
            rows.setdefault(remote.rsplit("/", 1)[-1], []).append(item)
    return rows

def main() -> int:
    if len(sys.argv) != 2:
        print("usage: stage_sham_pro_assets.py ASSET_DIRECTORY", file=sys.stderr)
        return 2
    token = (os.environ.get("MODELSCOPE_API_TOKEN") or os.environ.get("MODELSCOPE_TOKEN") or "").strip()
    if not token:
        print("BLOCKED: private ModelScope CN access requires MODELSCOPE_TOKEN.", file=sys.stderr)
        return 2

    root = Path(sys.argv[1]).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    downloads = root / ".modelscope-downloads"
    downloads.mkdir(mode=0o700, exist_ok=True)

    try:
        from modelscope_hub import HubApi
        api = HubApi(endpoint=ENDPOINT, token=token, download_total_timeout=0,
                     user_agent={"app": "Ttbik-Sham-Pro-Lightning", "purpose": "verified asset staging"})
        user = api.whoami()
        print("MODELSCOPE_AUTH=ok user=" + str(field(user, "username", "name", default="unknown")))
    except Exception as exc:
        print(f"BLOCKED: ModelScope CN authentication failed ({type(exc).__name__}).", file=sys.stderr)
        return 3

    manifest: dict[str, Any] = {"model": "Sham Pro", "source": ENDPOINT, "repositories": {}, "files": {}}
    missing: list[str] = []
    for label, repo_id, allowed in REPOSITORIES:
        print(f"REPOSITORY={repo_id}", flush=True)
        try:
            api.get_repo(repo_id, repo_type="model")
            available = files_by_basename(api, repo_id)
        except Exception as exc:
            print(f"BLOCKED: cannot inspect {repo_id} ({type(exc).__name__}).", file=sys.stderr)
            return 4
        repo_manifest: dict[str, Any] = {}
        for name in sorted(allowed):
            matches = available.get(name, [])
            if len(matches) > 1:
                paths = [str(field(x, "path", "Path", "name", default="")) for x in matches]
                print(f"BLOCKED: ambiguous duplicate basename {name}: {paths}", file=sys.stderr)
                return 5
            if not matches:
                if name in REQUIRED[label]:
                    missing.append(f"{repo_id}:{name}")
                else:
                    print(f"OPTIONAL_MISSING={name}", flush=True)
                continue

            item = matches[0]
            remote_path = str(field(item, "path", "Path", "name", default="") or "")
            expected_sha = str(field(item, "sha256", "Sha256", default="") or "").lower()
            size_value = field(item, "size", "Size", default=None)
            try:
                expected_size = int(size_value) if size_value is not None else None
            except (TypeError, ValueError):
                expected_size = None
            target = root / name

            if target.is_file() and target.stat().st_size > 0:
                cached_sha = sha256(target)
                cached_ok = (expected_sha and cached_sha == expected_sha
                             and (expected_size is None or target.stat().st_size == expected_size))
                if cached_ok:
                    actual_sha = cached_sha
                    print(f"CACHED={name} bytes={target.stat().st_size} sha256={actual_sha}", flush=True)
                else:
                    actual_sha = ""
            else:
                actual_sha = ""

            if not actual_sha:
                local_dir = downloads / label
                local_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                kwargs: dict[str, Any] = {
                    "repo_id": repo_id, "repo_type": "model", "file_path": remote_path,
                    "local_dir": str(local_dir), "force": True,
                }
                if expected_sha:
                    kwargs["expected_sha256"] = expected_sha
                if expected_size is not None and expected_size > 0:
                    kwargs["file_size"] = expected_size
                try:
                    downloaded = Path(api.download_file(**kwargs))
                except Exception as exc:
                    print(f"DOWNLOAD_FAILED={name} type={type(exc).__name__}", file=sys.stderr)
                    return 6
                if not downloaded.is_file():
                    candidates = list(local_dir.rglob(Path(remote_path).name))
                    if len(candidates) != 1:
                        print(f"DOWNLOAD_FAILED={name}: expected one downloaded file, found {len(candidates)}", file=sys.stderr)
                        return 7
                    downloaded = candidates[0]
                actual_sha = sha256(downloaded)
                if expected_sha and actual_sha != expected_sha:
                    print(f"INTEGRITY_FAILED={name}: SHA-256 mismatch", file=sys.stderr)
                    return 8
                if expected_size is not None and expected_size > 0 and downloaded.stat().st_size != expected_size:
                    print(f"INTEGRITY_FAILED={name}: size mismatch", file=sys.stderr)
                    return 9
                os.replace(downloaded, target)
                print(f"STAGED={name} bytes={target.stat().st_size} sha256={actual_sha}", flush=True)

            repo_manifest[name] = {
                "path": remote_path, "bytes": target.stat().st_size,
                "sha256": actual_sha, "hub_sha256": expected_sha or None,
            }
            manifest["files"][name] = {"repo_id": repo_id, **repo_manifest[name]}
        manifest["repositories"][label] = repo_manifest

    if missing:
        print("REQUIRED_ASSETS_MISSING=" + json.dumps(missing), file=sys.stderr)
        return 10

    body_hash = manifest["files"]["final_merged.pt"]["sha256"]
    marker = (root / "sham2_heads_body_sha256.txt").read_text(encoding="utf-8").strip()
    if marker != body_hash:
        print("BLOCKED: Sham Pro T-LDM/identity head does not match the staged Sham v2 body SHA-256.", file=sys.stderr)
        return 11

    manifest["body_sha256"] = body_hash
    manifest["head_body_sha256"] = marker
    manifest_path = root / "model_scope_cn_asset_manifest.json"
    tmp = manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, manifest_path)
    print("SHAM_PRO_SOURCE_GATE=passed")
    print(f"ASSET_MANIFEST={manifest_path}")
    print("NOTE=Media/tokenizer/motion training gates are still validated by publish_full_pro.sh; source presence alone does not mark them trained.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
