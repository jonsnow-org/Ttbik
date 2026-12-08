#!/usr/bin/env python3
"""Refuse to start Nova while a protected Sham training/media process is active."""
from __future__ import annotations

import glob
import os
import sys

BLOCKED = (
    "media_factory.py",
    "tokenizer_job.py",
    "sham_live.py",
    "sham_live.run",
    "sham_v2_train.py",
    "train_sham_gpu.sh",
    "modelscope-sham",
    "sham-trainer",
)


def main() -> int:
    found: list[tuple[int, str]] = []
    own_pid = os.getpid()
    for entry in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            pid = int(entry.split("/")[2])
            if pid == own_pid:
                continue
            raw = open(entry, "rb").read().replace(b"\0", b" ").decode("utf-8", "ignore").lower()
            hit = next((marker for marker in BLOCKED if marker.lower() in raw), None)
            if hit:
                found.append((pid, hit))
        except (OSError, ValueError, IndexError):
            continue

    if found:
        for pid, marker in found:
            print(f"protected active process: pid={pid} kind={marker}", flush=True)
        return 42

    print("no protected Sham training/media process is active", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
