"""An open donor model read as Qalam's donor path needs it (qalam/src/qalam/donor.py): its tokens with offsets, the states around its attention and feed-forward, and its
weights. Needs `transformers`; only a donor round installs and loads it. Nothing of the donor is stored."""
from __future__ import annotations

import os

import torch

DONOR_ID = os.environ.get("QALAM_DONOR", "HuggingFaceTB/SmolLM2-135M")


class HFDonor:
    def __init__(self, donor_id: str = DONOR_ID) -> None:
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.id = donor_id
        self.tok = AutoTokenizer.from_pretrained(donor_id)
        self.model = AutoModelForCausalLM.from_pretrained(donor_id, dtype=torch.float32).train(False)
        c = self.model.config
        self.n_layers, self.heads, self.kv_heads = c.num_hidden_layers, c.num_attention_heads, c.num_key_value_heads
        self.head_dim = getattr(c, "head_dim", None) or c.hidden_size // c.num_attention_heads
        self.sd = self.model.state_dict()

    def offsets(self, text: str):
        e = self.tok(text, return_offsets_mapping=True, add_special_tokens=False)
        return list(e["input_ids"]), [tuple(o) for o in e["offset_mapping"]]

    def states(self, ids: list[int], layers: list[int]):
        seen: dict = {}
        hooks = []
        for d in set(layers):
            layer = self.model.model.layers[d]
            for name, module in (("a", layer.self_attn), ("m", layer.mlp)):
                def keep(_m, args, kwargs, out, d=d, name=name):
                    x = args[0] if args else kwargs["hidden_states"]
                    seen[(d, name)] = (x.detach()[0].float(), (out[0] if isinstance(out, tuple) else out).detach()[0].float())
                hooks.append(module.register_forward_hook(keep, with_kwargs=True))
        try:
            with torch.no_grad():
                self.model(torch.tensor([ids]))
        finally:
            for h in hooks:
                h.remove()
        return [(*seen[(d, "a")], *seen[(d, "m")]) for d in layers]

    def weights(self, layer: int) -> dict:
        p = f"model.layers.{layer}."
        names = {"q": "self_attn.q_proj", "k": "self_attn.k_proj", "v": "self_attn.v_proj", "o": "self_attn.o_proj", "gate": "mlp.gate_proj", "up": "mlp.up_proj", "down": "mlp.down_proj"}
        return {k: self.sd[p + v + ".weight"].float() for k, v in names.items()}
