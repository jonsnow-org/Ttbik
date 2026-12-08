#!/usr/bin/env python3
"""Read-only ModelScope China asset audit for Nova and Sham Pro.

This script lists only repository/file metadata. It never downloads or uploads weights,
never creates Studios, and never prints the access token.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

CN = "https://modelscope.cn"
REPOS = (
    ("sham_body", "novaai2026/sham-v2", "model", {
        "final_merged.pt", "sham_small_tokenizer.json",
        "image_tokenizer.pt", "audio_tokenizer.pt",
        "motion_tokenizer.pt", "motion_rows.pt",
        "motion_tokenizer_progress.json", "motion_rows_progress.json",
        "media_stage_report.json",
    }),
    ("sham_pro_head", "novaai2026/sham2-tldm-head", "model", {
        "sham2_heads.pt", "sham2_results.json", "sham2_heads_body_sha256.txt",
    }),
    ("nova_gguf", "42ailab/Qwen3.5-9B-GGUF", "model", {
        "Qwen3.5-9B-Q4_K_M.gguf", "mmproj-F16.gguf",
    }),
)

def field(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    if isinstance(obj, dict):
        for name in names:
            if obj.get(name) is not None:
                return obj[name]
    return default

def main() -> int:
    token = (os.environ.get("MODELSCOPE_API_TOKEN") or os.environ.get("MODELSCOPE_TOKEN") or "").strip()
    if not token:
        print("ERROR: MODELSCOPE_TOKEN is not configured in GitHub Actions secrets.", file=sys.stderr)
        return 2

    try:
        from modelscope_hub import HubApi
        api = HubApi(endpoint=CN, token=token, user_agent={"app": "Ttbik-models-recovery", "purpose": "read-only asset inventory"})
    except Exception as exc:
        print(f"ERROR: cannot initialize ModelScope Hub client: {type(exc).__name__}: {str(exc)[:180]}", file=sys.stderr)
        return 2

    try:
        user = api.whoami()
        print("AUTH=" + json.dumps({
            "ok": True,
            "username": field(user, "username", "name", default="unknown"),
            "endpoint": CN,
        }, ensure_ascii=False), flush=True)
    except Exception as exc:
        print(f"AUTH=FAILED type={type(exc).__name__} message={str(exc)[:220]}", flush=True)
        return 3

    failed = False
    for label, repo_id, repo_type, expected in REPOS:
        print(f"\n=== {label} {repo_id} ===", flush=True)
        try:
            info = api.get_repo(repo_id, repo_type=repo_type)
            print("REPO=" + json.dumps({
                "id": field(info, "repo_id", "id", default=repo_id),
                "visibility": field(info, "visibility", default="unknown"),
            }, ensure_ascii=False), flush=True)
            files = api.list_repo_files(repo_id, repo_type=repo_type, recursive=True)
            found: dict[str, dict[str, Any]] = {}
            for item in files:
                path = str(field(item, "path", "Path", "name", default="") or "")
                if not path:
                    continue
                base = path.rsplit("/", 1)[-1]
                if base in expected:
                    row = {
                        "path": path,
                        "size": field(item, "size", "Size", default=None),
                        "sha256": field(item, "sha256", "Sha256", default=None),
                    }
                    found[base] = row
                    print("FILE=" + json.dumps(row, ensure_ascii=False), flush=True)
            missing = sorted(expected - set(found))
            print("EXPECTED_FOUND=" + json.dumps(sorted(found)), flush=True)
            print("EXPECTED_MISSING=" + json.dumps(missing), flush=True)
            # Required core Pro files are strict; media and motion are reported separately.
            required = {
                "sham_body": {"final_merged.pt", "sham_small_tokenizer.json"},
                "sham_pro_head": {"sham2_heads.pt", "sham2_results.json", "sham2_heads_body_sha256.txt"},
                "nova_gguf": {"Qwen3.5-9B-Q4_K_M.gguf", "mmproj-F16.gguf"},
            }[label]
            absent_required = sorted(required - set(found))
            if absent_required:
                failed = True
                print("REQUIRED_ASSETS_MISSING=" + json.dumps(absent_required), flush=True)
        except Exception as exc:
            failed = True
            print(f"REPO_AUDIT_FAILED type={type(exc).__name__} message={str(exc)[:260]}", flush=True)

    print("\nAUDIT_RESULT=" + ("INCOMPLETE" if failed else "REQUIRED_ASSETS_VISIBLE"), flush=True)
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
