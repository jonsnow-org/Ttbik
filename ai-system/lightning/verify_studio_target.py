#!/usr/bin/env python3
"""Fail-closed identity check for the dedicated Nova and Sham Pro Lightning Studios."""
from __future__ import annotations

import json
import os
import sys
from typing import Any

LEGACY_STUDIOS = frozenset({"fantastic-bronze-a104f", "nova-small-training"})


def verify_target(model: str, studio: Any | None = None) -> dict[str, str]:
    if model not in {"nova", "sham-pro"}:
        raise ValueError("model must be 'nova' or 'sham-pro'")

    nova_name = os.environ.get("NOVA_LIGHTNING_STUDIO", "").strip()
    sham_name = os.environ.get("SHAM_PRO_LIGHTNING_STUDIO", "").strip()
    if not nova_name:
        raise RuntimeError("NOVA_LIGHTNING_STUDIO must name a new Nova-only Lightning Studio.")
    if not sham_name:
        raise RuntimeError("SHAM_PRO_LIGHTNING_STUDIO must name a new Sham Pro-only Lightning Studio.")
    if nova_name in LEGACY_STUDIOS or sham_name in LEGACY_STUDIOS:
        raise RuntimeError("A retired Lightning training workspace was selected; legacy spaces are not deployment targets.")
    if nova_name == sham_name:
        raise RuntimeError("Nova and Sham Pro must use two distinct Lightning Studios.")

    expected = nova_name if model == "nova" else sham_name
    if studio is None:
        try:
            from lightning_sdk import Studio
        except Exception as exc:
            raise RuntimeError(f"Lightning SDK is unavailable in this Studio: {type(exc).__name__}") from exc
        studio = Studio()

    actual = str(getattr(studio, "name", "") or "").strip()
    if not actual:
        raise RuntimeError("Lightning SDK did not expose the current Studio name.")
    if actual in LEGACY_STUDIOS:
        raise RuntimeError(f"Current Studio '{actual}' is a retired training workspace; deployment refused.")
    if actual != expected:
        raise RuntimeError(f"Current Studio is '{actual}', but this is the {model} deployment path for '{expected}'.")
    machine = str(getattr(studio, "machine", "CPU") or "CPU").strip()
    if "cpu" not in machine.lower():
        raise RuntimeError(f"Only the existing CPU tier is allowed; current machine is '{machine}'.")
    return {"model": model, "studio": actual, "machine": machine}


def main() -> int:
    try:
        if len(sys.argv) != 2:
            raise RuntimeError("usage: verify_studio_target.py nova|sham-pro")
        result = verify_target(sys.argv[1])
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except Exception as exc:
        print(f"Lightning Studio identity gate: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
