"""Sham Pro's OWN donor search (owner 2026-12-08: "Sham Pro searches for weights by itself; nobody picks them by hand").

It reads the shape of its own body (the seed's config.json), asks the model hub for open-licence models of the same architecture, keeps only those whose layer shapes match
exactly (a donor is taken apart layer by layer, so shapes must line up), skips quantised / converted copies, and returns the most downloaded first. Nothing here names a model:
the family comes from the body itself. What is actually WORTH blending is decided later by the measured gate (bits per byte on the gap slice, guard sets for Arabic, code,
terminal, arithmetic and tool use) in sham_pro_self_train / sham_pro_evolve: the search only proposes candidates.
"""
from __future__ import annotations

import json
from typing import Callable, Iterable

OPEN_LICENCES = ("apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "cc-by-4.0", "openrail", "cc0-1.0")
SHAPE_KEYS = ("model_type", "hidden_size", "num_hidden_layers", "num_attention_heads", "num_key_value_heads", "intermediate_size", "head_dim")
SKIP_WORDS = ("gguf", "gptq", "awq", "mlx", "onnx", "bnb", "4bit", "8bit", "int4", "int8", "fp8", "quant", "exl2", "ggml", "tflite", "coreml", "openvino")


def shape_of(cfg: dict | None) -> tuple:
    c = cfg or {}
    return tuple(c.get(k) for k in SHAPE_KEYS)


def is_open(license_name: object) -> bool:
    return str(license_name or "").strip().lower() in OPEN_LICENCES


def looks_converted(model_id: str, tags: Iterable[str] = ()) -> bool:
    s = (model_id + " " + " ".join(tags)).lower()
    return any(w in s for w in SKIP_WORDS)


def discover(seed_cfg: dict, list_models: Callable[[str, int], list], get_config: Callable[[str], dict | None], limit: int = 3, scan: int = 80, exclude: Iterable[str] = ()) -> list[str]:
    """`list_models(model_type, scan)` -> [{"id", "downloads", "license", "tags"}] most downloaded first; `get_config(id)` -> config.json dict or None."""
    want = shape_of(seed_cfg)
    if not want[0]:
        return []
    skip = {x.lower() for x in exclude}
    out: list[str] = []
    for m in sorted(list_models(str(want[0]), scan), key=lambda r: -int(r.get("downloads") or 0)):
        mid = str(m.get("id") or "")
        if not mid or mid.lower() in skip or not is_open(m.get("license")) or looks_converted(mid, m.get("tags") or ()):
            continue
        try:
            cfg = get_config(mid)
        except Exception:        # noqa: BLE001  (one unreadable candidate must not end the search)
            continue
        if cfg and shape_of(cfg) == want:
            out.append(mid)
            if len(out) >= limit:
                break
    return out


def hub_list_models(model_type: str, scan: int) -> list[dict]:
    from huggingface_hub import HfApi
    rows = []
    for m in HfApi().list_models(filter=[model_type, "text-generation"], sort="downloads", limit=scan, cardData=True):
        card = getattr(m, "card_data", None)
        rows.append({"id": m.id, "downloads": getattr(m, "downloads", 0) or 0, "license": (card.get("license") if hasattr(card, "get") else getattr(card, "license", None)) if card else None, "tags": list(getattr(m, "tags", []) or [])})
    return rows


def hub_get_config(model_id: str) -> dict | None:
    from huggingface_hub import hf_hub_download
    try:
        with open(hf_hub_download(model_id, "config.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:            # noqa: BLE001
        return None


def done_from_status(status: dict | None) -> list[str]:
    """Donors already tried, read from the published status (history[].source is `donor:<cache path>/models--Org--Name/snapshots/<rev>`): each run asks for NEW ones only."""
    import re
    out: list[str] = []
    for r in (status or {}).get("history", []) or []:
        m = re.search(r"models--([^/]+?)--([^/]+)", str((r or {}).get("source") or ""))
        if m:
            out.append(f"{m.group(1)}/{m.group(2)}")
    return out


def published_status(repo: str, branch: str = "sham-pro-self-train-state") -> dict | None:
    import urllib.request
    try:
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{repo}/{branch}/status.json", timeout=20) as r:
            return json.load(r)
    except Exception:            # noqa: BLE001
        return None


def search_for_seed(seed_dir: str, limit: int = 3, exclude: Iterable[str] = ()) -> list[str]:
    """The kernel's entry: the seed directory holds the body's config.json."""
    with open(f"{seed_dir}/config.json", encoding="utf-8") as f:
        cfg = json.load(f)
    return discover(cfg, hub_list_models, hub_get_config, limit=limit, exclude=exclude)
