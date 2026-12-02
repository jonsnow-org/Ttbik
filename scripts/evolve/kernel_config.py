"""Render a Kaggle self-evolution script with a Python-valid, checked config preamble."""
from __future__ import annotations

import ast
import base64
from typing import Any

_EXPECTED_LINEAGE = {
    "nova": "nova-9b-live",
    "sham_pro": "sham-v2-live",
}


def render_kernel(config: dict[str, Any], bundle: bytes, body: str) -> str:
    """Embed config/bundle as Python literals and compile the complete script before it is pushed.

    JSON's lowercase true/false tokens are not Python literals. repr() preserves Python bools;
    ast.literal_eval validates the round-trip without executing untrusted input.
    """
    if not isinstance(config, dict):
        raise TypeError("kernel config must be a dict")
    model = config.get("model")
    if model not in _EXPECTED_LINEAGE:
        raise ValueError(f"unsupported model: {model!r}")
    if config.get("lineage") != _EXPECTED_LINEAGE[model]:
        raise ValueError(f"{model} must keep lineage {_EXPECTED_LINEAGE[model]!r}")
    if type(config.get("dry_run")) is not bool:
        raise TypeError("dry_run must be a Python bool")
    if not isinstance(bundle, bytes):
        raise TypeError("bundle must be bytes")
    if not isinstance(body, str):
        raise TypeError("kernel body must be text")

    cfg_literal = repr(config)
    bundle_b64 = base64.b64encode(bundle).decode("ascii")
    bundle_literal = repr(bundle_b64)
    if ast.literal_eval(cfg_literal) != config:
        raise ValueError("kernel config literal does not round-trip")
    if ast.literal_eval(bundle_literal) != bundle_b64:
        raise ValueError("kernel bundle literal does not round-trip")

    script = f"CFG = {cfg_literal}\\nBUNDLE = {bundle_literal}\\n" + body
    compile(script, "evolve_kernel.py", "exec")
    return script
