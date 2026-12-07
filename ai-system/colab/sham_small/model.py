"""
Sham — a genuinely from-scratch, fully-owned decoder-only
transformer, ~500M parameters. Owner spec, 2026-09-14 ("نموذج صغير
خاص بنا من الصفر، كل شيء ملكي... قابل مع التدريب والتطوير للوصول
لاكثر من 7B"): unlike the current Nova (a LoRA fine-tune of Qwen2.5-VL,
an open base with its own license terms), this architecture and its
weights, once trained, belong to the owner outright — nothing here is
copied from any base model's weights or checkpoint.

Uses the same three architectural components essentially every strong
open LLM released since 2023 (Llama, Mistral, Qwen included) converged
on independently, because they measurably outperform the
2017-Transformer originals at the same parameter count — picking them
is not an unverified experiment, it is the current, well-established
standard:
  - RMSNorm instead of LayerNorm (Zhang & Sennrich, 2019) — no mean
    subtraction, fewer parameters, and empirically as stable.
  - RoPE, Rotary Position Embeddings (Su et al., 2021) — rotates
    query/key vectors by a position-dependent angle instead of adding a
    learned/sinusoidal position vector; generalizes to sequence lengths
    beyond what was seen in training noticeably better than either
    older scheme.
  - SwiGLU MLP (Shazeer, 2020) — a gated linear unit with the SiLU
    activation instead of a plain 2-layer ReLU/GELU MLP; consistently
    measured as a real quality improvement at equal parameter budget
    across the LLM literature, at the cost of a third weight matrix
    (gate/up/down instead of just up/down).
  - Grouped-Query Attention, GQA (Ainslie et al., 2023) — several query
    heads share one key/value head instead of every head having its
    own K/V projection; cuts the K/V projection size and the memory
    each generated token needs to cache, with negligible quality loss
    at this ratio (2 query heads per KV head here).

Sizing (see count_parameters() below, and
sham_small/verify_architecture.py for an independent, non-torch numpy
cross-check of the same math before this was ever run against real
torch/GPU): d_model=1280, n_layers=26, n_heads=20, n_kv_heads=10,
mlp_hidden=3328, tied input/output embeddings.

Deliberately NOT wired to any base model's weights, tokenizer files, or
config — a fresh nn.Module tree with randomly-initialized weights.
Training this from scratch (not fine-tuning) is what makes the
resulting weights genuinely the owner's own, unlike a LoRA adapter on
top of someone else's base.

Owner spec, 2026-09-14 ("نبني نماذج مصغرة وندمجها في عقل نموذجنا"):
this SAME transformer is also the image/video/audio generator, not a
separate network wearing a different name — see
sham_small/image_tokenizer.py's own docstring for the full reasoning
(the real "VQ-VAE + autoregressive transformer" split used by DALL-E
2021/VQGAN and later multimodal-token systems). The mechanism for that
is entirely in the VOCABULARY: image_tokenizer.py turns a real image
into a short sequence of discrete "visual word" ids from its own
8192-entry codebook, and those ids get a fixed OFFSET added
(TEXT_VOCAB_SIZE below) so they occupy their own reserved range in this
model's single shared vocabulary, never colliding with a real text
token id. This model then just does next-token prediction over that
combined vocabulary exactly as it already does for pure text — writing
an <IMAGE_START> special token, then a real sequence of image-token
ids, then <IMAGE_END>, is not a different code path from writing a
sentence, it is the exact same autoregressive mechanism, which is the
whole point: the actual creative/generative intelligence for every
modality lives here, once, not once per modality.

Vocabulary layout (total 43,284 entries; see the constants below):
  [0, TEXT_VOCAB_SIZE)                                              -> real text tokens
  [TEXT_VOCAB_SIZE, TEXT_VOCAB_SIZE+IMAGE_VOCAB_SIZE)                -> image_tokenizer.py's codebook ids, offset
  [TEXT_VOCAB_SIZE+IMAGE_VOCAB_SIZE, ...+AUDIO_VOCAB_SIZE)           -> audio_tokenizer.py's codebook ids, offset
  [..., + NUM_SPECIAL_TOKENS)                                        -> control tokens (see SpecialTokens below)
  [..., + MOTION_VOCAB_SIZE)                                         -> motion_tokenizer.py's flow-codebook ids, offset (video's own motion space)
Video still reuses the image codebook for its KEYFRAME (a frame IS a still
image, so spending a second codebook on it would be waste), but no longer
per frame: video_tokenizer.py now writes one keyframe image span plus a
motion span of motion_tokenizer.py's flow tokens for the delta frames —
real temporal content (each frame is decoded from the previous one through a
flow warp + learned residual), not a slideshow of independent stills. See
video_tokenizer.py and motion_tokenizer.py's own docstrings.

Expanding the vocabulary (32000 text-only -> 40208 with images ->
42256 with audio -> 43284 with video motion) is the "قليلاً" (slight) size
increase the owner explicitly approved each step, in service of correctness:
the parameter count below reflects the current build — see this file's own
__main__ block, verify_architecture.py, and
verify_multimodal_integration.py for the re-verified counts and a real
end-to-end proof across every modality.
"""

from dataclasses import asdict, dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.utils.checkpoint
import os

# Owner spec, 2026-09-14: the shared vocabulary contract between this
# model and image_tokenizer.py (and, later, audio_tokenizer.py) — see
# the module docstring above for why this lives here as the single
# source of truth rather than each file guessing compatible offsets
# independently, which is exactly the kind of mismatch that would
# silently corrupt every generated image without ever raising an error.
# 32000 is the vocabulary of every Sham checkpoint trained so far. SHAM_TEXT_VOCAB=<n> (set BEFORE any Sham module is imported) makes the text range n ids wide, and the image / audio /
# special ranges above it move with it, so a model that starts from a published open model's body can keep that model's own tokenizer (Qwen3: 151936) together with Sham's media ranges.
# One process works with one text vocabulary: a checkpoint of the other size will not load into it.
TEXT_VOCAB_SIZE = int(os.environ.get("SHAM_TEXT_VOCAB") or 32000)
IMAGE_VOCAB_SIZE = 8192  # must equal image_tokenizer.ImageTokenizerConfig.num_codes
AUDIO_VOCAB_SIZE = 2048  # must equal audio_tokenizer.AudioTokenizerConfig.num_codes
NUM_SPECIAL_TOKENS = 20  # named control tokens below, plus the 2 chat turn markers sham_decoding.py defines (_base+13/+14) and headroom for later modalities
# Motion codebook (motion_tokenizer.py): the video modality's OWN discrete
# space. Deliberately APPENDED at the very end, after the special tokens,
# rather than inserted between audio and the specials: that keeps every
# existing range (text, image, audio) and every special-token id at the
# exact index it already had, so a checkpoint trained before motion existed
# still loads and still means the same thing for text/images/audio — the
# new rows are simply fresh embeddings at the end. A model built with an
# explicit older vocab_size (many small self-tests do) just has no motion
# range, which is fine because those tests never generate motion.
MOTION_VOCAB_SIZE = 1024  # must equal motion_tokenizer.MotionTokenizerConfig.num_codes
TOTAL_VOCAB_SIZE = TEXT_VOCAB_SIZE + IMAGE_VOCAB_SIZE + AUDIO_VOCAB_SIZE + NUM_SPECIAL_TOKENS + MOTION_VOCAB_SIZE


class SpecialTokens:
    """Real token ids, not placeholders — every one of these is a valid
    id in [TEXT_VOCAB_SIZE + IMAGE_VOCAB_SIZE + AUDIO_VOCAB_SIZE,
    TOTAL_VOCAB_SIZE), reserved so it can never collide with a real
    text or image token id."""

    _base = TEXT_VOCAB_SIZE + IMAGE_VOCAB_SIZE + AUDIO_VOCAB_SIZE
    BOS = _base + 0
    EOS = _base + 1
    PAD = _base + 2
    IMAGE_START = _base + 3
    IMAGE_END = _base + 4
    VIDEO_START = _base + 5  # reserved for when video (a per-frame sequence of image tokens) is wired in
    VIDEO_END = _base + 6
    AUDIO_START = _base + 7  # reserved for audio_tokenizer.py
    AUDIO_END = _base + 8
    # Owner spec, 2026-09-14: live tool use, e.g. web search, must be a
    # LEARNED action inside this same model's own generation, not a
    # hardcoded external function Python always calls for certain query
    # types the way the current Nova bot's rag.py does — that rigid,
    # bolted-on design was part of what caused Nova's own production
    # bugs (see this project's history: an irrelevant search fired for
    # a question memory already answered, because the decision to
    # search lived outside the model entirely). SEARCH_START/SEARCH_END
    # wrap a real text SEARCH QUERY the model itself chooses to write;
    # RESULT_START/RESULT_END wrap the real retrieved text handed back —
    # a different pair of delimiters so the model can tell "text I
    # generated" apart from "text a live search handed me," the same
    # way IMAGE_START/IMAGE_END already separate modalities without a
    # separate vocabulary range (a real, published pattern — this is
    # the mechanism behind tool-use/ReAct-style LLMs). See tool_use.py
    # for the actual interception loop this makes possible; the ids after
    # these (_base+13 onward) stay free for sham_decoding.py's turn
    # markers and motion_tokenizer.py's motion delimiters.
    SEARCH_START = _base + 9
    SEARCH_END = _base + 10
    RESULT_START = _base + 11
    RESULT_END = _base + 12
    # Video's motion span (motion_tokenizer.py): wraps the flow tokens of one
    # clip's delta frames, which sit after the keyframe's image span inside
    # <VIDEO_START>...<VIDEO_END>:
    #   <VIDEO_START> <IMAGE_START>[keyframe]<IMAGE_END>
    #                 <MOTION_START>[flow tokens]<MOTION_END> <VIDEO_END>
    # Placed at +15/+16: +13/+14 are sham_decoding.py's USER_TURN/SHAM_TURN.
    MOTION_START = _base + 15
    MOTION_END = _base + 16


IMAGE_VOCAB_BASE = TEXT_VOCAB_SIZE
AUDIO_VOCAB_BASE = TEXT_VOCAB_SIZE + IMAGE_VOCAB_SIZE
# Motion sits after the special tokens (see the MOTION_VOCAB_SIZE comment
# above), so this base is the full pre-motion vocabulary size.
MOTION_VOCAB_BASE = TEXT_VOCAB_SIZE + IMAGE_VOCAB_SIZE + AUDIO_VOCAB_SIZE + NUM_SPECIAL_TOKENS


def _offset_to_vocab_id(token_id: int | torch.Tensor, base: int) -> int | torch.Tensor:
    """Shared arithmetic behind every modality's *_token_id_to_vocab_id()
    below — kept as ONE function (rather than duplicated per modality,
    which is exactly how the tensor-range-check bug below first slipped
    in) since every modality does the identical thing: add a fixed base
    offset so its own codebook ids occupy a reserved slice of the one
    shared vocabulary."""
    return base + token_id


def _vocab_id_to_offset_token_id(
    vocab_id: int | torch.Tensor, base: int, size: int, range_name: str
) -> int | torch.Tensor:
    """Shared arithmetic behind every modality's vocab_id_to_*_token_id()
    below. A Python chained comparison (`a <= x < b`) on a multi-element
    tensor raises "ambiguous truth value" instead of checking
    element-wise — a real bug first found here for images, when a batch
    of ~256 per-image ids (never a single scalar) is exactly how real
    training/inference always calls this. Centralizing the check here
    means that fix applies to every modality, including this one for
    audio, rather than needing to be independently remembered and
    re-applied per modality."""
    if isinstance(vocab_id, torch.Tensor):
        in_range = (vocab_id >= base) & (vocab_id < base + size)
        if not torch.all(in_range):
            bad = vocab_id[~in_range]
            raise ValueError(f"vocab ids {bad.tolist()} are not in the {range_name}-token range")
    else:
        if not (base <= vocab_id < base + size):
            raise ValueError(f"vocab id {vocab_id} is not in the {range_name}-token range")
    return vocab_id - base


def image_token_id_to_vocab_id(image_token_id: int | torch.Tensor) -> int | torch.Tensor:
    """Converts an image_tokenizer.py codebook id (in [0, IMAGE_VOCAB_SIZE))
    to this model's shared vocabulary id — the offset every image token
    must go through before being placed in a sequence this model reads
    or is trained to predict. Accepts a plain int or a real tensor of any
    shape (real usage is always a batch of ~256 ids per image, never one
    id at a time)."""
    return _offset_to_vocab_id(image_token_id, IMAGE_VOCAB_BASE)


def vocab_id_to_image_token_id(vocab_id: int | torch.Tensor) -> int | torch.Tensor:
    """The inverse of image_token_id_to_vocab_id — used when reading
    this model's own generated output back out to hand to
    image_tokenizer.decode()."""
    return _vocab_id_to_offset_token_id(vocab_id, IMAGE_VOCAB_BASE, IMAGE_VOCAB_SIZE, "image")


def audio_token_id_to_vocab_id(audio_token_id: int | torch.Tensor) -> int | torch.Tensor:
    """Converts an audio_tokenizer.py codebook id (in [0, AUDIO_VOCAB_SIZE))
    to this model's shared vocabulary id — the audio counterpart to
    image_token_id_to_vocab_id() above."""
    return _offset_to_vocab_id(audio_token_id, AUDIO_VOCAB_BASE)


def vocab_id_to_audio_token_id(vocab_id: int | torch.Tensor) -> int | torch.Tensor:
    """The inverse of audio_token_id_to_vocab_id — used when reading
    this model's own generated output back out to hand to
    audio_tokenizer.decode()."""
    return _vocab_id_to_offset_token_id(vocab_id, AUDIO_VOCAB_BASE, AUDIO_VOCAB_SIZE, "audio")


def motion_token_id_to_vocab_id(motion_token_id: int | torch.Tensor) -> int | torch.Tensor:
    """Converts a motion_tokenizer.py codebook id (in [0, MOTION_VOCAB_SIZE))
    to this model's shared vocabulary id — the video modality's counterpart
    to the image/audio offset helpers above."""
    return _offset_to_vocab_id(motion_token_id, MOTION_VOCAB_BASE)


def vocab_id_to_motion_token_id(vocab_id: int | torch.Tensor) -> int | torch.Tensor:
    """The inverse of motion_token_id_to_vocab_id — used when reading this
    model's own generated motion tokens back out to hand to
    motion_tokenizer.decode_flow()/decode_frame()."""
    return _vocab_id_to_offset_token_id(vocab_id, MOTION_VOCAB_BASE, MOTION_VOCAB_SIZE, "motion")


@dataclass
class ShamSmallConfig:
    """Every field here is a free hyperparameter, not a hardcoded
    assumption baked into the code below — scaling from this ~500M
    config to a 7B one (owner spec: "قابل مع التدريب والتطوير للوصول
    لاكثر من 7B") means constructing this SAME class with bigger
    numbers (e.g. d_model=4096, n_layers=32, n_heads=32, n_kv_heads=8,
    mlp_hidden=11008 — the real Llama-7B-scale shape), not writing new
    model code. See to_dict()/from_dict() below for why the config
    travels with every saved checkpoint rather than being guessed at
    load time, and expand_model.py for growing an already-trained
    small checkpoint's weights into a larger config instead of
    discarding them and starting over."""

    vocab_size: int = TOTAL_VOCAB_SIZE
    d_model: int = 1280
    n_layers: int = 26
    n_heads: int = 20
    n_kv_heads: int = 10
    mlp_hidden: int = 3328
    max_seq_len: int = 2048
    rope_theta: float = 10000.0
    rms_norm_eps: float = 1e-5
    tie_embeddings: bool = True
    # Trades compute for memory: recomputes each layer's activations
    # during the backward pass instead of storing them, the standard
    # technique (Chen et al., 2016) for fitting a larger model/longer
    # sequence into limited VRAM (e.g. Kaggle's free 16GB GPUs) — needed
    # more, not less, as this config scales up toward 7B. Only affects
    # training (self.training) with use_cache=False; generation is
    # unaffected. Default False since the current ~500M config/dummy
    # tests don't need it, but every layer already supports it.
    use_gradient_checkpointing: bool = False
    # Maximal update parameterization (Yang & Hu, 2022) output multiplier
    # -- see mup_scaling.py's own docstring for the full reasoning. Left
    # at 1.0 (a pure no-op on logits) unless mup_scaling explicitly sets
    # it for a real width-transfer run; every existing checkpoint has no
    # such key saved, so from_dict() below fills in this exact default
    # for them automatically -- loading an old checkpoint is unaffected.
    output_mult: float = 1.0
    # Optional attention shapes, all off by default (every existing checkpoint keeps its exact meaning). They exist so that the body of a published
    # open model can be loaded into Sham's own class: its heads may be wider than d_model / n_heads (head_dim), its q/k/v may carry a bias
    # (qkv_bias), and it may normalise q and k per head before the rotary step (qk_norm). Nothing else about Sham changes.
    head_dim: int = 0               # 0 = d_model // n_heads
    qkv_bias: bool = False
    qk_norm: bool = False
    nope_layers: tuple = ()         # layer indices that use NO rotary embedding (SmolLM3's every-4th-layer NoPE); () = every layer rotates, as in every older checkpoint
    chat_format: str = ""           # "" = Sham's own dialogue layout; "qwen3" = the donor's chat template (<|im_start|> ... <|im_end|>), see sham_studio_chat.py
    adapter_rank: int = 0              # 0 preserves legacy checkpoints; positive enables low-rank adapters
    adapter_alpha: float = 16.0

    @property
    def hd(self) -> int:
        """The width of one attention head."""
        return self.head_dim or self.d_model // self.n_heads

    def __post_init__(self):
        if not self.head_dim and self.d_model % self.n_heads != 0:
            raise ValueError(f"d_model ({self.d_model}) must be divisible by n_heads ({self.n_heads})")
        if self.n_heads % self.n_kv_heads != 0:
            raise ValueError(f"n_heads ({self.n_heads}) must be divisible by n_kv_heads ({self.n_kv_heads})")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ShamSmallConfig":
        data = dict(data)
        if "nope_layers" in data:
            data["nope_layers"] = tuple(data["nope_layers"])
        return cls(**data)


class RMSNorm(nn.Module):
    def __init__(self, d_model: int, eps: float):
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(d_model))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # Owner-report-proof numerical detail: compute the norm in
        # float32 even if x is float16/bfloat16 (common on Kaggle's
        # free GPUs with mixed precision) — squaring/mean-ing in half
        # precision is a well-documented source of real NaN losses in
        # transformer training, not a hypothetical concern.
        dtype = x.dtype
        x = x.float()
        variance = x.pow(2).mean(dim=-1, keepdim=True)
        x = x * torch.rsqrt(variance + self.eps)
        return (x.to(dtype)) * self.weight


def precompute_rope(head_dim: int, max_seq_len: int, theta: float, device=None, dtype=None):
    inv_freq = 1.0 / (theta ** (torch.arange(0, head_dim, 2, device=device, dtype=torch.float32) / head_dim))
    positions = torch.arange(max_seq_len, device=device, dtype=torch.float32)
    freqs = torch.outer(positions, inv_freq)  # (max_seq_len, head_dim/2)
    cos = torch.cos(freqs)
    sin = torch.sin(freqs)
    if dtype is not None:
        cos, sin = cos.to(dtype), sin.to(dtype)
    return cos, sin  # each (max_seq_len, head_dim/2)


def apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    # x: (batch, n_heads, seq_len, head_dim). Splits the head dimension
    # into even/odd pairs (the standard "rotate_half" formulation) and
    # rotates each pair by the position-dependent angle.
    x1, x2 = x[..., 0::2], x[..., 1::2]
    cos = cos[None, None, : x.shape[2], :]
    sin = sin[None, None, : x.shape[2], :]
    rotated_1 = x1 * cos - x2 * sin
    rotated_2 = x1 * sin + x2 * cos
    out = torch.empty_like(x)
    out[..., 0::2] = rotated_1
    out[..., 1::2] = rotated_2
    return out


class AdapterLinear(nn.Module):
    """Frozen donor projection plus a small trainable low-rank residual."""
    def __init__(self, base: nn.Linear, rank: int, alpha: float = 16.0):
        super().__init__()
        self.base = base
        self.rank = max(1, int(rank))
        self.adapter_down = nn.Parameter(torch.empty(self.rank, base.in_features, device=base.weight.device, dtype=base.weight.dtype))
        self.adapter_up = nn.Parameter(torch.zeros(base.out_features, self.rank, device=base.weight.device, dtype=base.weight.dtype))
        self.scale = float(alpha) / self.rank
        nn.init.kaiming_uniform_(self.adapter_down, a=5 ** 0.5)

    @property
    def weight(self):
        return self.base.weight

    @property
    def bias(self):
        return self.base.bias

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.base(x) + F.linear(F.linear(x, self.adapter_down), self.adapter_up) * self.scale


class Attention(nn.Module):
    def __init__(self, cfg: ShamSmallConfig, layer_idx: int = -1):
        super().__init__()
        self.use_rope = layer_idx not in tuple(cfg.nope_layers)
        self.n_heads = cfg.n_heads
        self.n_kv_heads = cfg.n_kv_heads
        self.head_dim = cfg.hd
        self.n_rep = cfg.n_heads // cfg.n_kv_heads  # query heads sharing each KV head

        self.q_proj = nn.Linear(cfg.d_model, cfg.n_heads * self.head_dim, bias=cfg.qkv_bias)
        self.k_proj = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=cfg.qkv_bias)
        self.v_proj = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=cfg.qkv_bias)
        self.o_proj = nn.Linear(cfg.n_heads * self.head_dim, cfg.d_model, bias=False)
        self.q_norm = RMSNorm(self.head_dim, cfg.rms_norm_eps) if cfg.qk_norm else None
        self.k_norm = RMSNorm(self.head_dim, cfg.rms_norm_eps) if cfg.qk_norm else None

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
        use_cache: bool = False,
    ):
        batch, seq_len, _ = x.shape

        q = self.q_proj(x).view(batch, seq_len, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.k_proj(x).view(batch, seq_len, self.n_kv_heads, self.head_dim).transpose(1, 2)
        v = self.v_proj(x).view(batch, seq_len, self.n_kv_heads, self.head_dim).transpose(1, 2)

        # RoPE angles depend on absolute position, not position-within-
        # this-call — during cached incremental generation, x holds only
        # the newest token(s), so the angles must start where the cached
        # keys left off, not restart at 0 (that would rotate the new
        # token as if it were position 0 again, corrupting every
        # attention score against the real earlier positions).
        if self.q_norm is not None:
            q, k = self.q_norm(q), self.k_norm(k)
        offset = past_kv[0].shape[2] if past_kv is not None else 0
        cos_pos = cos[offset : offset + seq_len]
        sin_pos = sin[offset : offset + seq_len]
        if self.use_rope:
            q = apply_rope(q, cos_pos, sin_pos)
            k = apply_rope(k, cos_pos, sin_pos)

        # Cache stores the compact n_kv_heads tensors (pre-GQA-expansion)
        # so a growing cache costs n_kv_heads worth of memory per token,
        # not n_heads worth — the same real saving GQA already gives the
        # live forward pass, extended to the cache.
        if past_kv is not None:
            past_k, past_v = past_kv
            k = torch.cat([past_k, k], dim=2)
            v = torch.cat([past_v, v], dim=2)
        new_kv = (k, v) if use_cache else None

        # Repeat each KV head n_rep times so it lines up with the query
        # heads that share it (GQA) — a real memory/compute saving over
        # full multi-head attention lives in k_proj/v_proj being smaller
        # above; this repeat is only needed for the matmul shapes here.
        if self.n_rep > 1:
            k = k.repeat_interleave(self.n_rep, dim=1)
            v = v.repeat_interleave(self.n_rep, dim=1)

        if past_kv is None:
            # No cache: query and key/value sequences are the same real
            # positions (0..seq_len-1), so SDPA's built-in causal mask is
            # exactly right, and is the well-tested, already-verified
            # path every training run uses — untouched here.
            out = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        else:
            # Cached incremental decoding: query positions are
            # offset..offset+seq_len-1 but key/value positions are
            # 0..offset+seq_len-1 (the whole history) — a real, checked
            # bug lived here: is_causal=True assumes the query block
            # aligns with the START of the key sequence, not wherever it
            # actually falls, so a single new token with 2 cached keys
            # was masking out its OWN current key/value entirely,
            # attending only to the past and never to itself. Verified
            # directly (see verify_scalability.py's verify_kv_cache())
            # rather than assumed, since it produced no error, just a
            # silently wrong answer. Building the real per-position mask
            # instead handles both single-token decode and any future
            # multi-token continuation on top of an existing cache.
            total_kv_len = k.shape[2]
            q_positions = torch.arange(offset, offset + seq_len, device=x.device)
            k_positions = torch.arange(0, total_kv_len, device=x.device)
            causal_mask = k_positions[None, :] <= q_positions[:, None]  # (seq_len, total_kv_len), True = attend
            out = F.scaled_dot_product_attention(q, k, v, attn_mask=causal_mask)
        out = out.transpose(1, 2).contiguous().view(batch, seq_len, self.n_heads * self.head_dim)
        return self.o_proj(out), new_kv


class SwiGLU(nn.Module):
    def __init__(self, cfg: ShamSmallConfig):
        super().__init__()
        self.gate_proj = nn.Linear(cfg.d_model, cfg.mlp_hidden, bias=False)
        self.up_proj = nn.Linear(cfg.d_model, cfg.mlp_hidden, bias=False)
        self.down_proj = nn.Linear(cfg.mlp_hidden, cfg.d_model, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.down_proj(F.silu(self.gate_proj(x)) * self.up_proj(x))


class TransformerBlock(nn.Module):
    def __init__(self, cfg: ShamSmallConfig, layer_idx: int = -1):
        super().__init__()
        self.input_norm = RMSNorm(cfg.d_model, cfg.rms_norm_eps)
        self.attention = Attention(cfg, layer_idx)
        self.post_attention_norm = RMSNorm(cfg.d_model, cfg.rms_norm_eps)
        self.mlp = SwiGLU(cfg)

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
        use_cache: bool = False,
    ):
        # Pre-norm residual stream (norm -> sublayer -> add), the same
        # arrangement every modern decoder-only LLM uses — measurably
        # more stable to train than the original post-norm Transformer,
        # especially at this depth (26 layers) without extra tricks.
        attn_out, new_kv = self.attention(self.input_norm(x), cos, sin, past_kv=past_kv, use_cache=use_cache)
        x = x + attn_out
        x = x + self.mlp(self.post_attention_norm(x))
        return x, new_kv


class ShamSmall(nn.Module):
    def __init__(self, cfg: ShamSmallConfig):
        super().__init__()
        self.cfg = cfg
        self.token_embedding = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.layers = nn.ModuleList(TransformerBlock(cfg, i) for i in range(cfg.n_layers))
        if cfg.adapter_rank > 0:
            self.enable_adapters(cfg.adapter_rank, cfg.adapter_alpha)
        self.final_norm = RMSNorm(cfg.d_model, cfg.rms_norm_eps)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        if cfg.tie_embeddings:
            # Owner-value note: tying saves cfg.vocab_size * cfg.d_model
            # real parameters (~41M at this config) with no measured
            # quality cost in the literature at this scale — the input
            # embedding table and the output projection are the exact
            # same weight matrix, used in two different directions.
            self.lm_head.weight = self.token_embedding.weight

        head_dim = cfg.hd
        cos, sin = precompute_rope(head_dim, cfg.max_seq_len, cfg.rope_theta)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)

        self.apply(self._init_weights)

    def enable_adapters(self, rank: int = 8, alpha: float = 16.0) -> int:
        """Wrap attention and MLP projections; never re-wrap an adapter checkpoint."""
        rank = int(rank)
        if rank <= 0:
            return 0
        existing = [module for module in self.modules() if isinstance(module, AdapterLinear)]
        if existing:
            ranks = {module.rank for module in existing}
            if len(ranks) != 1:
                raise ValueError("checkpoint contains inconsistent adapter ranks")
            self.cfg.adapter_rank = ranks.pop()
            self.cfg.adapter_alpha = float(existing[0].scale * existing[0].rank)
            return 0
        count = 0
        for layer in self.layers:
            for parent in (layer.attention, layer.mlp):
                for name in ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"):
                    base = getattr(parent, name, None)
                    if isinstance(base, nn.Linear):
                        setattr(parent, name, AdapterLinear(base, rank, alpha))
                        count += 1
        self.cfg.adapter_rank = rank
        self.cfg.adapter_alpha = float(alpha)
        return count

    def _init_weights(self, module: nn.Module) -> None:
        # Standard GPT-style initialization (normal, std=0.02) — the
        # same starting point Llama/GPT-2/GPT-NeoX all publish; this is
        # what actually gets iterated on during real pretraining, so it
        # only needs to be a reasonable, well-tested starting point, not
        # a final answer.
        if isinstance(module, nn.Linear):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
        elif isinstance(module, nn.Embedding):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)

    def forward(
        self,
        input_ids: torch.Tensor,
        labels: torch.Tensor | None = None,
        past_key_values: list[tuple[torch.Tensor, torch.Tensor]] | None = None,
        use_cache: bool = False,
        last_only: bool = False,
    ):
        """Backward-compatible on purpose: every existing caller (this
        file's own tests, verify_multimodal_integration.py, etc.) uses
        the plain `logits, loss = model(ids, labels=...)` 2-tuple form
        and keeps working unchanged, since use_cache defaults to False.
        use_cache=True (what generate.py needs for real autoregressive
        generation, one token at a time, without recomputing every past
        token's attention on every step) returns a 3-tuple instead,
        adding the per-layer (key, value) cache as the third element."""
        batch, seq_len = input_ids.shape
        offset = past_key_values[0][0].shape[2] if past_key_values is not None else 0
        if offset + seq_len > self.cfg.max_seq_len:
            raise ValueError(
                f"position {offset + seq_len} exceeds max_seq_len {self.cfg.max_seq_len} "
                f"(call resize_max_seq_len() first if this model needs a longer context)"
            )

        x = self.token_embedding(input_ids)
        cos = self.rope_cos.to(x.device)
        sin = self.rope_sin.to(x.device)

        new_caches = [] if use_cache else None
        use_checkpointing = self.cfg.use_gradient_checkpointing and self.training and not use_cache
        for i, layer in enumerate(self.layers):
            past_kv = past_key_values[i] if past_key_values is not None else None
            if use_checkpointing:
                # Gradient checkpointing recomputes this layer during the
                # backward pass instead of keeping its activations, so it
                # is meaningless (and disabled above) when use_cache is
                # set — generation doesn't do backward passes at all.
                x, layer_cache = torch.utils.checkpoint.checkpoint(
                    layer, x, cos, sin, past_kv, use_cache, use_reentrant=False
                )
            else:
                x, layer_cache = layer(x, cos, sin, past_kv=past_kv, use_cache=use_cache)
            if use_cache:
                new_caches.append(layer_cache)

        x = self.final_norm(x)
        # output_mult defaults to 1.0 (no-op) -- see mup_scaling.py for
        # why this needs to be a multiplier on the LOGITS themselves
        # rather than a scaled weight matrix, specifically because
        # tie_embeddings shares this same matrix with the input
        # embedding, which must NOT be scaled the same way.
        if last_only:
            # Generation reads only the LAST position's logits. The head over every prompt position cost T x d x vocab FLOPs and T x vocab x 4 bytes (Qwen's 151,936-token
            # vocabulary: ~0.6 GB and ~0.6 TFLOP per 1,000 prompt tokens), which made long agent prompts slow and pushed the Oracle host over its memory cap (2026-12-07).
            x = x[:, -1:, :]
        logits = self.lm_head(x) * self.cfg.output_mult

        loss = None
        if labels is not None:
            # Standard next-token shift: logits at position i predict
            # the token at position i+1.
            shift_logits = logits[:, :-1, :].contiguous()
            shift_labels = labels[:, 1:].contiguous()
            loss = F.cross_entropy(
                shift_logits.view(-1, shift_logits.size(-1)),
                shift_labels.view(-1),
                ignore_index=-100,
            )

        if use_cache:
            return logits, loss, new_caches
        return logits, loss

    def resize_max_seq_len(self, new_max_seq_len: int) -> None:
        """Extends this model's usable context length with NO change to
        any learned weight — the real, practical payoff of RoPE having
        no learned position parameters (unlike absolute/learned
        position embeddings, which would need new rows trained from
        scratch to extend). Real production models do still need some
        fine-tuning at the new length for the best quality at long
        range, but this makes the mechanical extension itself free and
        immediate, exactly the kind of "grows with more resources
        later" property the owner asked this architecture to have."""
        self.cfg.max_seq_len = new_max_seq_len
        head_dim = self.cfg.hd
        cos, sin = precompute_rope(head_dim, new_max_seq_len, self.cfg.rope_theta)
        device = self.rope_cos.device
        self.register_buffer("rope_cos", cos.to(device), persistent=False)
        self.register_buffer("rope_sin", sin.to(device), persistent=False)

    def count_parameters(self, exclude_tied_duplicate: bool = True) -> int:
        if exclude_tied_duplicate and self.cfg.tie_embeddings:
            seen = set()
            total = 0
            for p in self.parameters():
                if id(p) in seen:
                    continue
                seen.add(id(p))
                total += p.numel()
            return total
        return sum(p.numel() for p in self.parameters())


def build_default_model() -> ShamSmall:
    """The owner's actual ~500M target configuration, now including the
    shared text+image+audio (video reuses the image codebook per-frame)
    vocabulary — see this module's own docstring for how these exact
    numbers were reached (515.5M parameters with the expanded
    vocabulary, verified both here with real torch below and
    independently in sham_small/verify_architecture.py without needing
    torch/GPU)."""
    cfg = ShamSmallConfig(
        vocab_size=TOTAL_VOCAB_SIZE,
        d_model=1280,
        n_layers=26,
        n_heads=20,
        n_kv_heads=10,
        mlp_hidden=3328,
        max_seq_len=2048,
    )
    return ShamSmall(cfg)


if __name__ == "__main__":
    model = build_default_model()
    n_params = model.count_parameters()
    print(f"ShamSmall parameter count: {n_params:,} ({n_params / 1e6:.1f}M)")

    batch, seq_len = 2, 16
    dummy_input = torch.randint(0, model.cfg.vocab_size, (batch, seq_len))
    dummy_labels = torch.randint(0, model.cfg.vocab_size, (batch, seq_len))
    logits, loss = model(dummy_input, labels=dummy_labels)
    assert logits.shape == (batch, seq_len, model.cfg.vocab_size), f"unexpected logits shape {logits.shape}"
    assert loss is not None and torch.isfinite(loss), f"loss is not a finite scalar: {loss}"
    print(f"forward pass OK: logits shape={tuple(logits.shape)}, loss={loss.item():.4f}")


def last_only_kwargs(model) -> dict:
    """{"last_only": True} for a ShamSmall (its forward can skip the vocabulary head on all but the last position); {} for any other object with the same call (GGUF wrapper...)."""
    return {"last_only": True} if isinstance(model, ShamSmall) else {}
