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


BODY_KEYS = SHAPE_KEYS[1:]          # the layer shape; model_type is NOT compared: a vision / speech model of the family names its language backbone differently (qwen3_vl_text, qwen3_tts_talker ...)


def shape_of(cfg: dict | None) -> tuple:
    c = cfg or {}
    return tuple(c.get(k) for k in SHAPE_KEYS)


def backbones(cfg: dict | None) -> list[dict]:
    """Every language-backbone block of a config: the top level, `text_config` (vision-language models), `thinker_config.text_config` (omni models), `talker_config` (speech generators)."""
    c = cfg or {}
    out = [c]
    for key in ("text_config", "language_config", "llm_config", "talker_config"):
        if isinstance(c.get(key), dict):
            out.append(c[key])
    th = c.get("thinker_config")
    if isinstance(th, dict):
        out.append(th)
        if isinstance(th.get("text_config"), dict):
            out.append(th["text_config"])
    return out


def matching_backbone(want: tuple, cfg: dict | None) -> dict | None:
    """The block of `cfg` whose layer shape equals the body's, else None."""
    for b in backbones(cfg):
        if tuple(b.get(k) for k in BODY_KEYS) == want[1:] and want[1] is not None:
            return b
    return None


def is_open(license_name: object) -> bool:
    return str(license_name or "").strip().lower() in OPEN_LICENCES


def looks_converted(model_id: str, tags: Iterable[str] = ()) -> bool:
    s = (model_id + " " + " ".join(tags)).lower()
    return any(w in s for w in SKIP_WORDS)


def _scorer_not_writer(mid: str, tags) -> bool:
    """A reranker or an embedding model shares the backbone's shapes but was trained to score, not to write: its weights are no donor for a language model (2026-12-23: Qwen3-Reranker-4B cost 21 min of measuring)."""
    t = {str(x).lower() for x in tags}
    return any(w in mid.lower() for w in ("rerank", "embedding", "-guard", "reward")) or bool(t & {"text-ranking", "feature-extraction", "sentence-similarity", "text-classification"})


def discover(seed_cfg: dict, list_models: Callable[[str, int], list], get_config: Callable[[str], dict | None], limit: int = 3, scan: int = 80, exclude: Iterable[str] = (), per_kind: int = 2) -> list[str]:
    """`list_models(family, scan)` -> [{"id", "downloads", "license", "tags", "kind"}] most downloaded first; `get_config(id)` -> config.json dict or None.
    Donors of DIFFERENT strengths are wanted (text, vision, speech in, speech out): at most `per_kind` per kind, so the most downloaded text models do not crowd out the rest."""
    want = shape_of(seed_cfg)
    if not want[0]:
        return []
    skip = {x.lower() for x in exclude}
    out: list[str] = []
    kinds: dict[str, int] = {}
    for m in sorted(list_models(str(want[0]), scan), key=lambda r: -int(r.get("downloads") or 0)):
        mid = str(m.get("id") or "")
        kind = str(m.get("kind") or "text")
        if not mid or mid.lower() in skip or not is_open(m.get("license")) or looks_converted(mid, m.get("tags") or ()) or kinds.get(kind, 0) >= per_kind or _scorer_not_writer(mid, m.get("tags") or ()):
            continue
        try:
            cfg = get_config(mid)
        except Exception:        # noqa: BLE001  (one unreadable candidate must not end the search)
            continue
        if cfg and matching_backbone(want, cfg):
            out.append(mid)
            kinds[kind] = kinds.get(kind, 0) + 1
            if len(out) >= limit:
                break
    return out


KIND = {"image-text-to-text": "vision", "video-text-to-text": "vision", "visual-question-answering": "vision", "automatic-speech-recognition": "speech-in", "audio-text-to-text": "speech-in",
        "text-to-speech": "speech-out", "text-to-audio": "speech-out", "any-to-any": "omni", "text-to-image": "image-out", "text-to-video": "video-out"}


def hub_list_models(family: str, scan: int) -> list[dict]:
    """Models whose name carries the body's family (model_type, e.g. "qwen3") whatever their task: that is how a vision-language or speech model of the same family is found."""
    from huggingface_hub import HfApi
    rows = []
    for m in HfApi().list_models(search=family, sort="downloads", limit=scan, cardData=True):
        card = getattr(m, "card_data", None)
        lic = (card.get("license") if hasattr(card, "get") else getattr(card, "license", None)) if card else None
        rows.append({"id": m.id, "downloads": getattr(m, "downloads", 0) or 0, "license": lic, "tags": list(getattr(m, "tags", []) or []), "kind": KIND.get(getattr(m, "pipeline_tag", "") or "", "text")})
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
    out += [str(d) for d in (status or {}).get("donors_tried", []) or []]        # the whole list, carried from run to run (history holds only the last run)
    for r in (status or {}).get("history", []) or []:
        m = re.search(r"models--([^/]+?)--([^/]+)", str((r or {}).get("source") or ""))
        if m:
            out.append(f"{m.group(1)}/{m.group(2)}")
    return list(dict.fromkeys(out))


def published_status(repo: str, branch: str = "sham-pro-self-train-state") -> dict | None:
    import urllib.request
    try:
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{repo}/{branch}/status.json", timeout=20) as r:
            return json.load(r)
    except Exception:            # noqa: BLE001
        return None


def search_for_seed(seed_dir: str, limit: int = 3, exclude: Iterable[str] = (), scan: int = 120) -> list[str]:
    """The kernel's entry: the seed directory holds the body's config.json."""
    with open(f"{seed_dir}/config.json", encoding="utf-8") as f:
        cfg = json.load(f)
    return discover(cfg, hub_list_models, hub_get_config, limit=limit, scan=scan, exclude=exclude)
