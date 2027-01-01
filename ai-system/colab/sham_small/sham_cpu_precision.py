"""Sham trains in bf16 on a CPU whose hardware has it (owner 2027-01-01: faster training, same quality).

Measured on 4 cores with the model's default size: 10.40 s a step in fp32, 2.88 s in bf16, the same loss to 5 digits. Without the instructions
(avx512_bf16 / amx) bf16 is emulated and slower, so it stays off. Weights, optimizer and every gate measurement stay fp32. SHAM_CPU_BF16=0 turns it off.
"""
from __future__ import annotations

import os


def cpu_bf16(cpuinfo: str = "/proc/cpuinfo") -> bool:
    if os.environ.get("SHAM_CPU_BF16", "1") == "0":
        return False
    try:
        with open(cpuinfo, encoding="ascii", errors="ignore") as f:
            flags = f.read()
    except OSError:
        return False
    return "avx512_bf16" in flags or "amx_bf16" in flags
