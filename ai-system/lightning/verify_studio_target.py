#!/usr/bin/env python3
"""Fail-closed identity check for the dedicated Nova and Sham Pro Lightning Studios."""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

LEGACY_STUDIOS = frozenset({"fantastic-bronze-a104f", "nova-small-training"})
SHARED_FREE_STUDIO = "fantastic-bronze-a104f"
# The one retired training space is never a deployment target, not even in shared mode.
RETIRED_TRAINING_STUDIO = "nova-small-training"
SAFE_STUDIO_NAME = re.compile(r"[a-z0-9][a-z0-9-]{2,62}")


def verify_target(model: str, studio: Any | None = None) -> dict[str, str]:
    if model not in {"nova", "sham-pro"}:
        raise ValueError("model must be 'nova' or 'sham-pro'")

    shared_mode = os.environ.get("LIGHTNING_SHARED_STUDIO_MODE", "").strip() == "1"
    shared_name = os.environ.get("LIGHTNING_SHARED_STUDIO_NAME", "").strip()
    nova_name = os.environ.get("NOVA_LIGHTNING_STUDIO", "").strip()
    sham_name = os.environ.get("SHAM_PRO_LIGHTNING_STUDIO", "").strip()
    if shared_mode:
        # The owner approved ONE shared free Studio for both services. That Studio was deleted and re-created,
        # so the check is on the shape of the name and on the retired training space, not on one frozen name:
        # the caller passes the Studio this terminal is actually running in (ONE_STUDIO_NAME / SDK name).
        if not shared_name or not SAFE_STUDIO_NAME.fullmatch(shared_name):
            raise RuntimeError("Shared mode needs the real Lightning Studio name (ONE_STUDIO_NAME).")
        if shared_name == RETIRED_TRAINING_STUDIO:
            raise RuntimeError("The retired nova-small-training training workspace is never a deployment target.")
        if nova_name != shared_name or sham_name != shared_name:
            raise RuntimeError("Both model identities must be assigned to the exact approved shared Studio.")
        expected = shared_name
    else:
        if not nova_name:
            raise RuntimeError("NOVA_LIGHTNING_STUDIO must name a Nova Lightning Studio.")
        if not sham_name:
            raise RuntimeError("SHAM_PRO_LIGHTNING_STUDIO must name a Sham Pro Lightning Studio.")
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
    if actual in LEGACY_STUDIOS and not (shared_mode and actual == SHARED_FREE_STUDIO):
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
