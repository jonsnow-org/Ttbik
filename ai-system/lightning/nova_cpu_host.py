"""Nova's isolated CPU host for a free Lightning AI Studio.

This is intentionally separate from ai-system/lightning/studio_job.py (Sham's
workspace) and never contacts ModelScope. It downloads Nova's exact public
GGUF + mmproj from Hugging Face into persistent storage, then starts the
existing Gradio/llama.cpp service.

Run inside the dedicated Nova Lightning Studio:
  python -u ai-system/lightning/nova_cpu_host.py

Do NOT expose port 7860 publicly until API Builder token or basic auth is enabled.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MODEL_REPO = "unsloth/Qwen3.5-9B-GGUF"
MODEL_FILE = "Qwen3.5-9B-Q4_K_M.gguf"
MMPROJ_FILE = "mmproj-F16.gguf"
MODEL_BYTES = 5_680_522_464
MMPROJ_BYTES = 918_166_080
GRADIO_VERSION = "6.30.0"
BRANCH = "claude/free-services-marketplace-h6rwk2"
REPO_URL = "https://github.com/jonsnow-org/Ttbik.git"


def persistent_root() -> Path:
    """Lightning's Studio volume is persistent across machine sleep/restart."""
    preferred = Path("/teamspace/studios/this_studio")
    if preferred.is_dir() and os.access(preferred, os.W_OK):
        return preferred / "nova-runtime"
    return Path.home() / "nova-runtime"


def ensure_repo(root: Path) -> Path:
    repo = root / "Ttbik"
    root.mkdir(parents=True, exist_ok=True)
    if (repo / ".git").is_dir():
        subprocess.run(
            ["git", "-C", str(repo), "fetch", "--depth=1", "origin", BRANCH],
            check=True,
            timeout=300,
        )
        subprocess.run(
            ["git", "-C", str(repo), "reset", "--hard", "FETCH_HEAD"],
            check=True,
            timeout=120,
        )
    else:
        subprocess.run(
            ["git", "clone", "--depth=1", "--branch", BRANCH, REPO_URL, str(repo)],
            check=True,
            timeout=600,
        )
    return repo


def ensure_dependencies() -> None:
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
            f"gradio=={GRADIO_VERSION}", "huggingface_hub",
        ],
        check=True,
        timeout=900,
    )


def ensure_weights(app_dir: Path) -> tuple[Path, Path]:
    """Resumeable direct HF download; exact lengths reject partial/corrupt files."""
    from huggingface_hub import hf_hub_download

    cache = app_dir / "_models" / MODEL_REPO.replace("/", "--")
    cache.mkdir(parents=True, exist_ok=True)
    local_model = cache / MODEL_FILE
    local_mmproj = cache / MMPROJ_FILE
    missing_bytes = sum(
        expected for target, expected in (
            (local_model, MODEL_BYTES),
            (local_mmproj, MMPROJ_BYTES),
        ) if not target.is_file() or target.stat().st_size != expected
    )
    free_before = shutil.disk_usage(cache).free
    required_free = missing_bytes + 1_000_000_000
    if free_before < required_free:
        raise RuntimeError(
            f"insufficient persistent disk before download: need {required_free:,} bytes, "
            f"have {free_before:,}; no model files were downloaded"
        )

    for name, target, expected in (
        (MODEL_FILE, local_model, MODEL_BYTES),
        (MMPROJ_FILE, local_mmproj, MMPROJ_BYTES),
    ):
        if target.is_file() and target.stat().st_size == expected:
            print(f"[nova-host] cached {name}: {expected:,} bytes", flush=True)
            continue
        if target.exists():
            print(f"[nova-host] removing incomplete {name}", flush=True)
            target.unlink()
        print(f"[nova-host] downloading {MODEL_REPO}/{name} from Hugging Face", flush=True)
        downloaded = Path(
            hf_hub_download(
                repo_id=MODEL_REPO,
                filename=name,
                local_dir=str(cache),
            )
        )
        if not downloaded.is_file() or downloaded.stat().st_size != expected:
            got = downloaded.stat().st_size if downloaded.exists() else -1
            raise RuntimeError(
                f"{name} size mismatch: expected {expected:,}, got {got:,}"
            )
        print(f"[nova-host] verified {name}: {expected:,} bytes", flush=True)

    # The Nova server searches recursively under app_dir/_models for mmproj-F16.gguf.
    return local_model, local_mmproj


def memory_preflight(model: Path, mmproj: Path) -> None:
    import shutil

    free = shutil.disk_usage(model.parent).free
    if free < 1_000_000_000:
        raise RuntimeError(f"less than 1 GB free disk after model download: {free:,} bytes")
    try:
        import psutil  # optional: use /proc if installed
        available = int(psutil.virtual_memory().available)
    except Exception:
        available = 0
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    available = int(line.split()[1]) * 1024
                    break
        except Exception:
            pass
    print(
        f"[nova-host] disk_free={free:,} bytes, model={model.stat().st_size:,}, "
        f"mmproj={mmproj.stat().st_size:,}, mem_available={available:,} bytes",
        flush=True,
    )


def run_server(app_dir: Path, model: Path) -> int:
    env = os.environ.copy()
    env.update(
        CODER_MODEL_PATH=str(model),
        CODER_VISION="on",
        CODER_CTX=os.environ.get("CODER_CTX", "16384"),
        CODER_THREADS=os.environ.get("CODER_THREADS", "4"),
        CODER_UBATCH=os.environ.get("CODER_UBATCH", "64"),
        CODER_BATCH=os.environ.get("CODER_BATCH", "64"),
        PORT=os.environ.get("PORT", "7860"),
        NOVA_TLDM="0",       # T-LDM head is not part of the public GGUF restore.
        NOVA_MESH="0",       # Keep this deployment isolated until its own secrets are provisioned.
        PYTHONUNBUFFERED="1",
    )
    if env.get("CODER_CTX", "16384").isdigit() and int(env["CODER_CTX"]) < 8192:
        raise ValueError("CODER_CTX must be >= 8192")
    print(
        "[nova-host] starting the existing Nova Gradio service "
        f"(CPU threads={env['CODER_THREADS']}, ctx={env['CODER_CTX']}, port={env['PORT']})",
        flush=True,
    )
    return subprocess.call([sys.executable, "app.py"], cwd=str(app_dir), env=env)


def main() -> int:
    root = persistent_root()
    repo = ensure_repo(root)
    app_dir = repo / "ai-system" / "modelscope-coder"
    if not (app_dir / "app.py").is_file():
        raise FileNotFoundError(f"Nova app.py missing from {app_dir}")
    ensure_dependencies()
    model, mmproj = ensure_weights(app_dir)
    memory_preflight(model, mmproj)
    return run_server(app_dir, model)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("[nova-host] interrupted", flush=True)
        raise SystemExit(130)
    except Exception as exc:
        print(f"[nova-host] startup failed: {type(exc).__name__}: {str(exc)[:500]}", flush=True)
        raise SystemExit(1)
