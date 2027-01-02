"""Sham 1's OWN donor search (owner 2027-01-02: the model searches for compatible donors; nobody names them).

The shape Sham 1 needs (attention head size and heads per key/value group) is read from Sham 1 itself; the hub is asked for open-licence text models, most used first, and each
candidate's config is checked against that shape. The search only proposes: whether anything of a donor enters is decided by Sham 1's measured gates after it is taken apart and repaired."""
from __future__ import annotations

import json
import urllib.request
from typing import Callable, Iterable

OPEN_LICENCES = ("apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "cc0-1.0")
# architectures (not models) whose layers are named the way the transplant reads them: self_attn.{q,k,v,o}_proj and mlp.{gate,up,down}_proj
ARCHITECTURES = ("llama", "mistral", "qwen2", "qwen3", "olmo2", "smollm3", "granite")
SKIP_WORDS = ("gguf", "gptq", "awq", "mlx", "onnx", "bnb", "4bit", "8bit", "int4", "int8", "quant", "exl2", "ggml", "rerank", "embedding", "guard", "reward", "tiny-random", "testing")
MAX_PARAMS = 1_200_000_000          # loaded in float32 on a free runner
MIN_PARAMS = 50_000_000
HUB = "https://huggingface.co"
QUERIES = ("pipeline_tag=text-generation", "pipeline_tag=text-generation&language=ar", "pipeline_tag=text-generation&filter=code")


def _get(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "donor-search"}), timeout=30) as r:
        return json.load(r)


def hub_list(query: str, limit: int) -> list[dict]:
    return _get(f"{HUB}/api/models?{query}&sort=downloads&direction=-1&limit={limit}&expand[]=safetensors&expand[]=tags&expand[]=downloads&expand[]=gated")


def hub_config(model_id: str) -> dict | None:
    try:
        return _get(f"{HUB}/{model_id}/resolve/main/config.json")
    except Exception:  # noqa: BLE001 - unreadable = not a candidate
        return None


def usable(row: dict) -> bool:
    """From the listing alone: open licence, real (unconverted) safetensors weights of a size a free runner holds, not gated."""
    mid, tags = str(row.get("id") or ""), [str(t).lower() for t in row.get("tags") or []]
    licence = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "")
    total = (row.get("safetensors") or {}).get("total") or 0
    return bool(mid) and not row.get("gated") and licence in OPEN_LICENCES and MIN_PARAMS <= total <= MAX_PARAMS and not any(w in (mid + " " + " ".join(tags)).lower() for w in SKIP_WORDS)


def fits(cfg: dict | None, head_dim: int, group: int) -> str | None:
    """"full" (attention head groups and neurons), "mlp" (neurons only: its head groups differ), or None (cannot be taken apart into this model)."""
    c = cfg or {}
    heads, hidden = c.get("num_attention_heads"), c.get("hidden_size")
    if c.get("model_type") not in ARCHITECTURES or not heads or not hidden or not c.get("intermediate_size") or not c.get("num_hidden_layers"):
        return None
    if (c.get("head_dim") or hidden // heads) != head_dim:
        return None
    return "full" if heads // (c.get("num_key_value_heads") or heads) == group else "mlp"


def discover(head_dim: int, group: int, exclude: Iterable[str] = (), limit: int = 2, scan: int = 200,
             list_models: Callable[[str, int], list] = hub_list, get_config: Callable[[str], dict | None] = hub_config) -> list[dict]:
    """-> [{"id", "fit", "downloads"}]: full fits first, the most used first, one per publisher so the experiences differ."""
    rows: dict[str, dict] = {}
    for query in QUERIES:
        try:
            for row in list_models(query, scan):
                rows.setdefault(str(row.get("id")), row)
        except Exception:  # noqa: BLE001 - one query may fail; the others still answer
            continue
    skip = {x.lower() for x in exclude}
    found: list[dict] = []
    owners: set[str] = set()
    partial: list[dict] = []
    for row in sorted(rows.values(), key=lambda r: -int(r.get("downloads") or 0)):
        mid = str(row.get("id") or "")
        owner = mid.split("/")[0].lower()
        if mid.lower() in skip or owner in owners or not usable(row):
            continue
        fit = fits(get_config(mid), head_dim, group)
        if fit:
            owners.add(owner)
            (found if fit == "full" else partial).append({"id": mid, "fit": fit, "downloads": int(row.get("downloads") or 0)})
            if len(found) >= limit:
                break
    return (found + partial)[:limit]
