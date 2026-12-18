#!/usr/bin/env python3
"""llama-cpp-python built for THIS CPU (speed round 2026-12-16).

Measured on a free GitHub runner (AMD EPYC 9V45, 4 vCPU, AVX-512), Qwen3-4B Q4_0 = Sham Pro's body shape, 512-token prompt (llama-cpu-speed-bench.yml):
  prebuilt CPU wheel (AVX2 only):     prefill 33 tok/s, decode 13.7 tok/s
  native build (GGML_NATIVE=ON):      prefill 72 tok/s, decode 14.8 tok/s
A prompt is read about 2.2x faster, which is most of the wait before Sham Pro's first word. The build takes ~3 minutes on the runner, so it is cached per CPU
(the key is a hash of the CPU's model name and flags: a copy built with AVX-512 must never load on a CPU without it).

    llama_native.py sig            # print the CPU signature (cache key)
    llama_native.py build DIR      # build into DIR unless DIR already holds a working copy for this CPU; exit 0 when DIR is usable
"""
from __future__ import annotations

import hashlib, os, platform, shutil, subprocess, sys
from pathlib import Path

VERSION = "0.3.38"          # the same llama-cpp-python as the prebuilt wheel (hosting/gh-runner/host.py llama_runtime)


def sig() -> str:
    model = flags = ""
    try:
        for line in open("/proc/cpuinfo", errors="ignore"):
            if not model and line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
            if not flags and line.startswith(("flags", "Features")):
                flags = " ".join(sorted(line.split(":", 1)[1].split()))
            if model and flags:
                break
    except OSError:
        pass
    return hashlib.sha1(f"{VERSION}|{platform.machine()}|{model}|{flags}".encode()).hexdigest()[:16]


def usable(d: str | Path) -> bool:
    """DIR holds a llama_cpp built for this very CPU and it imports."""
    d = Path(d)
    try:
        if (d / "SIG").read_text().strip() != sig():
            return False
    except OSError:
        return False
    if not list((d / "llama_cpp" / "lib").glob("libllama*")):
        return False
    # llama_cpp imports numpy, which the model's own environment provides (the workflow step that builds runs before it is installed)
    if subprocess.run(f"cd /tmp && {sys.executable} -c 'import numpy'", shell=True, capture_output=True, timeout=60).returncode != 0:
        return True
    r = subprocess.run(f"cd /tmp && PYTHONPATH={d} {sys.executable} -c 'import llama_cpp'", shell=True, capture_output=True, timeout=120)
    return r.returncode == 0


def build(d: str | Path, jobs: int | None = None) -> bool:
    d = Path(d)
    if usable(d):
        return True
    if platform.machine() not in ("x86_64", "AMD64"):
        return False          # aarch64 (Oracle) has its own N1 wheel
    tmp = d.with_name(d.name + ".build")
    shutil.rmtree(tmp, ignore_errors=True)
    env = {**os.environ, "CMAKE_ARGS": "-DGGML_NATIVE=ON", "FORCE_CMAKE": "1", "CMAKE_BUILD_PARALLEL_LEVEL": str(jobs or os.cpu_count() or 2)}
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", str(tmp), "--no-deps", "--no-binary=llama-cpp-python",
                        f"llama-cpp-python=={VERSION}", "diskcache", "jinja2", "MarkupSafe", "typing_extensions"], env=env, timeout=1800)
    if r.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    (tmp / "SIG").write_text(sig())
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    return usable(d)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "sig":
        print(sig())
    elif len(sys.argv) > 2 and sys.argv[1] == "build":
        ok = build(sys.argv[2])
        print(f"llama.cpp native build {'ready' if ok else 'NOT available'} in {sys.argv[2]}")
        sys.exit(0 if ok else 1)
    else:
        print(__doc__)
