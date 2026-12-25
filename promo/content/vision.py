"""Does this clip show what the scene says? A local CLIP model (openai/clip-vit-base-patch32, read anonymously once and cached)
scores each candidate's thumbnail against the scene's footage description, so a cat never illustrates cuneiform writing.
Free and offline after the first download. Without torch/transformers every candidate keeps its search order (score None)."""
from __future__ import annotations

import io
import urllib.request
from typing import Any

_model: Any = None
MODEL = "openai/clip-vit-base-patch32"
# cosine similarity of an image with "a photo of <query>": unrelated pictures score about 0.15-0.20, a fitting one 0.25 and more
THRESHOLD = 0.235


def _load() -> Any:
    global _model
    if _model is None:
        try:
            import torch  # noqa: F401
            from transformers import CLIPModel, CLIPProcessor  # type: ignore
            _model = (CLIPModel.from_pretrained(MODEL).eval(), CLIPProcessor.from_pretrained(MODEL))
        except Exception as e:  # noqa: BLE001
            print(f"vision check unavailable: {str(e)[:100]}")
            _model = False
    return _model


def scores(thumbs: list[str], text: str) -> list[float | None]:
    """One score per thumbnail URL (None where it could not be read)."""
    m = _load()
    if not m:
        return [None] * len(thumbs)
    import torch
    from PIL import Image
    model, proc = m
    imgs, idx = [], []
    for i, u in enumerate(thumbs):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "ShamAI-content/1.0"}), timeout=30) as r:
                imgs.append(Image.open(io.BytesIO(r.read())).convert("RGB"))
                idx.append(i)
        except Exception:  # noqa: BLE001
            continue
    out: list[float | None] = [None] * len(thumbs)
    if not imgs:
        return out
    def emb(x: Any) -> Any:  # newer transformers return an output object holding the projected embedding
        return x if hasattr(x, "norm") else (getattr(x, "image_embeds", None) or getattr(x, "text_embeds", None) or x.pooler_output)

    try:
        with torch.no_grad():
            inp = proc(text=[f"a photo of {text}"], images=imgs, return_tensors="pt", padding=True)
            out_all = model(**inp)
            im, tx = out_all.image_embeds, out_all.text_embeds
            im = im / im.norm(dim=-1, keepdim=True)
            tx = tx / tx.norm(dim=-1, keepdim=True)
            sims = (im @ tx.T).squeeze(-1).tolist()
    except Exception as e:  # noqa: BLE001 - the check is a filter, never a reason to fail the video
        print(f"vision check failed: {str(e)[:100]}")
        return out
    for i, sv in zip(idx, sims):
        out[i] = round(float(sv), 3)
    return out
