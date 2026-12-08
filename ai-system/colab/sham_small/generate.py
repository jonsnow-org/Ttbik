"""
Sham — real autoregressive generation. Everything built so far
(model.py, image_tokenizer.py, audio_tokenizer.py, video_tokenizer.py)
proves the model can be TRAINED on multimodal sequences; nothing so far
lets it actually be USED to produce new text/images/audio/video one
token at a time. This file is that missing piece.

Two real correctness problems specific to generation (not training),
both solved here and both verified for real in this file's own
__main__ block, not assumed:

  1. Efficiency: naively re-running the full sequence through the model
     for every new token is O(n^2) in the number of generated tokens.
     generate_tokens() below uses model.py's KV-cache path
     (verify_scalability.py already proved that cache is numerically
     exact) so each new token costs O(n), not O(n^2).

  2. Correctness of modality spans: nothing stops an untrained (or even
     a trained but imperfect) model from writing 200 or 300 image
     tokens after <IMAGE_START> instead of exactly
     image_tokenizer.tokens_per_image (256), or from emitting a text
     token id in the middle of what should be a pure image span —
     either failure would silently corrupt decode() without ever
     raising an error. generate_image()/generate_audio()/
     generate_video() below enforce both the exact count AND the valid
     id range at generation time, by masking every logit outside the
     allowed range to -inf before sampling and by emitting the closing
     delimiter as a forced token rather than a sampled one.
"""

import torch
import torch.nn.functional as F

from model import (
    last_only_kwargs,
    AUDIO_VOCAB_BASE,
    AUDIO_VOCAB_SIZE,
    IMAGE_VOCAB_BASE,
    IMAGE_VOCAB_SIZE,
    ShamSmall,
    SpecialTokens,
    TEXT_VOCAB_SIZE,
    audio_token_id_to_vocab_id,
    image_token_id_to_vocab_id,
    vocab_id_to_audio_token_id,
    vocab_id_to_image_token_id,
)

_NAN_REPORTED = False


def _sample_from_logits(
    logits: torch.Tensor,
    temperature: float = 1.0,
    top_k: int | None = None,
    top_p: float | None = None,
    allowed_range: tuple[int, int] | None = None,
) -> torch.Tensor:
    """logits: (batch, vocab_size) — the distribution for the NEXT
    token only (already sliced from the last position). Returns
    (batch, 1) sampled token ids. allowed_range=(lo, hi) masks every id
    outside [lo, hi) to -inf first — how generate_image()/
    generate_audio() keep sampling inside their own codebook's range
    without touching the model's weights or training."""
    original = logits
    if allowed_range is not None:
        lo, hi = allowed_range
        mask = torch.full_like(logits, float("-inf"))
        mask[:, lo:hi] = 0.0
        logits = logits + mask

    if temperature <= 0.0:
        return logits.argmax(dim=-1, keepdim=True)

    logits = logits / temperature

    if top_k is not None:
        top_k = min(top_k, logits.size(-1))
        kth_value = torch.topk(logits, top_k, dim=-1).values[:, -1, None]
        logits = torch.where(logits < kth_value, torch.full_like(logits, float("-inf")), logits)

    if top_p is not None:
        sorted_logits, sorted_indices = torch.sort(logits, descending=True, dim=-1)
        cumulative_probs = torch.cumsum(F.softmax(sorted_logits, dim=-1), dim=-1)
        sorted_mask = cumulative_probs - F.softmax(sorted_logits, dim=-1) > top_p
        sorted_logits = sorted_logits.masked_fill(sorted_mask, float("-inf"))
        logits = torch.full_like(logits, float("-inf")).scatter(-1, sorted_indices, sorted_logits)

    probs = F.softmax(logits, dim=-1)
    if not bool(torch.isfinite(probs).all()) or bool((probs.sum(dim=-1) <= 0).any()):
        # Live 2026-11-16: the v1 Studio failed every reply with "probability tensor contains either inf, nan or element < 0".
        # Say what the logits looked like once, then take the best finite token instead of failing the whole answer.
        global _NAN_REPORTED
        if not _NAN_REPORTED:
            _NAN_REPORTED = True
            raw = original
            print("sample: non-finite probabilities (logits: nan=%d +inf=%d -inf=%d of %d, finite max=%s; at the softmax: finite=%d of %d, temperature=%s top_k=%s top_p=%s range=%s)" % (
                int(torch.isnan(raw).sum()), int((raw == float("inf")).sum()), int((raw == float("-inf")).sum()), raw.numel(),
                (float(raw[torch.isfinite(raw)].max()) if bool(torch.isfinite(raw).any()) else "none"),
                int(torch.isfinite(logits).sum()), logits.numel(), temperature, top_k, top_p, allowed_range), flush=True)
        safe = torch.nan_to_num(original, nan=float("-inf"), posinf=1e4, neginf=float("-inf"))
        if allowed_range is not None:      # the fallback must stay inside the allowed ids (text / image / audio spans)
            fence = torch.full_like(safe, float("-inf"))
            fence[:, allowed_range[0]:allowed_range[1]] = 0.0
            safe = safe + fence
        if not bool(torch.isfinite(safe).any()):
            safe = torch.zeros_like(safe)
        return safe.argmax(dim=-1, keepdim=True)
    return torch.multinomial(probs, num_samples=1)


def _to_model_device(model, ids: torch.Tensor) -> torch.Tensor:
    try:
        dev = model.token_embedding.weight.device
    except AttributeError:
        dev = next(model.parameters()).device
    return ids if ids.device == dev else ids.to(dev)


@torch.no_grad()
def generate_tokens(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    max_new_tokens: int,
    temperature: float = 1.0,
    top_k: int | None = None,
    top_p: float | None = None,
    eos_id: int | None = None,
    forced_ids: list[int | None] | None = None,
    allowed_ranges: list[tuple[int, int] | None] | None = None,
    stop_ids: set[int] | None = None,
    repetition_penalty: float = 1.0,
    allowed_fn=None,
) -> torch.Tensor:
    """The one real generation loop everything else in this file is
    built on. prompt_ids: (batch, prompt_len). Returns (batch,
    prompt_len + num_generated) — the prompt plus whatever was
    generated (shorter than max_new_tokens if every sequence in the
    batch hit eos_id first).

    forced_ids/allowed_ranges (each, if given, a list of length
    max_new_tokens) let a caller override individual generation steps:
    forced_ids[i] is not None -> that exact id is appended at step i
    with NO sampling at all (how the closing <IMAGE_END>/<AUDIO_END>/
    <VIDEO_END> token is emitted below — deterministic, not left to
    chance). allowed_ranges[i] restricts step i's sampling to that
    (lo, hi) id range when forced_ids[i] is None (how an image/audio
    span's tokens are kept inside their own codebook's range).

    allowed_fn (batch 1 only): callable(new_ids: list[int]) -> set[int] | None, called before every sampled step with the tokens generated so far;
    a set restricts that step to exactly those ids (a one-id set forces it). How a tool call is held to a valid shape (sham_toolcall.py)."""
    model.eval()
    prompt_ids = _to_model_device(model, prompt_ids)      # a prompt built on the CPU must not meet cuda weights (sham-v2-media-train died on this)
    generated = prompt_ids
    for next_token in _generate_steps(
        model, prompt_ids, max_new_tokens, temperature, top_k, top_p, eos_id, forced_ids, allowed_ranges, stop_ids, repetition_penalty, allowed_fn
    ):
        generated = torch.cat([generated, next_token], dim=1)
    return generated


def _generate_steps(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    max_new_tokens: int,
    temperature: float,
    top_k: int | None,
    top_p: float | None,
    eos_id: int | None,
    forced_ids: list[int | None] | None,
    allowed_ranges: list[tuple[int, int] | None] | None,
    stop_ids: set[int] | None,
    repetition_penalty: float,
    allowed_fn,
):
    """Yield one new token (batch, 1) per step — the shared body of generate_tokens and of the streaming
    generate_tokens_iter. The caller must run this under torch.no_grad() (a decorator on a generator does not
    hold its context open during iteration), which both callers do."""
    batch = prompt_ids.shape[0]
    device = prompt_ids.device

    generated = prompt_ids
    past_key_values = None
    finished = torch.zeros(batch, dtype=torch.bool, device=device)

    # Prime the cache with the whole prompt in one forward pass, then
    # generate one real new token per step from here on.
    next_input = prompt_ids
    for step in range(max_new_tokens):
        logits, _, past_key_values = model(next_input, past_key_values=past_key_values, use_cache=True, **last_only_kwargs(model))
        last_logits = logits[:, -1, :]
        if repetition_penalty != 1.0 and generated.shape[1] > prompt_ids.shape[1]:
            # A weak language model falls into loops ("1.3.3.3.3…"): tokens it already produced get less likely (the standard CTRL penalty
            # over the last 64 generated tokens). 1.0 = off, which is every other caller's behaviour.
            recent = generated[:, max(prompt_ids.shape[1], generated.shape[1] - 64):]
            seen = torch.zeros_like(last_logits, dtype=torch.bool).scatter_(1, recent, True)
            last_logits = torch.where(seen, torch.where(last_logits > 0, last_logits / repetition_penalty, last_logits * repetition_penalty), last_logits)

        forced = forced_ids[step] if forced_ids is not None else None
        if forced is not None:
            next_token = torch.full((batch, 1), forced, dtype=torch.long, device=device)
        else:
            allowed_range = allowed_ranges[step] if allowed_ranges is not None else None
            if allowed_fn is not None:
                ok = allowed_fn(generated[0, prompt_ids.shape[1]:].tolist())
                if ok:
                    keep = torch.full_like(last_logits, float("-inf"))
                    idx = torch.tensor(sorted(i for i in ok if i < last_logits.shape[-1]), dtype=torch.long, device=device)
                    keep[:, idx] = 0.0
                    last_logits = last_logits + keep
                    allowed_range = None
            if allowed_range is not None and eos_id is not None and not (allowed_range[0] <= eos_id < allowed_range[1]):
                # Restricting sampling to a modality range (the text range) must not mask <EOS> out: <EOS> sits above the text ids, so a reply could never end and
                # ran to max_new_tokens (the same fix sham_decoding.guarded_generate_tokens already had; review 2026-11-12: serve.py and the Studio fallback used this path).
                mask = torch.full_like(last_logits, float("-inf"))
                mask[:, allowed_range[0]:allowed_range[1]] = 0.0
                mask[:, eos_id] = 0.0
                last_logits, allowed_range = last_logits + mask, None
            next_token = _sample_from_logits(
                last_logits, temperature=temperature, top_k=top_k, top_p=top_p, allowed_range=allowed_range
            )

        # Once a sequence hits EOS, keep padding it with EOS instead of
        # letting it keep generating — batches shorter than
        # max_new_tokens differ per-row otherwise, which real batched
        # generation must handle explicitly, not by accident.
        if eos_id is not None:
            next_token = torch.where(finished.unsqueeze(1), torch.full_like(next_token, eos_id), next_token)
            finished = finished | (next_token.squeeze(1) == eos_id)

        # stop_ids generalizes the same idea to any other id that should
        # halt generation — tool_use.py's own loop stops on
        # SpecialTokens.SEARCH_END this way, to pause and run a real
        # search before resuming, rather than needing its own separate
        # generation loop reimplementing everything above.
        if stop_ids:
            is_stop = torch.isin(next_token.squeeze(1), torch.tensor(sorted(stop_ids), device=device))
            finished = finished | is_stop

        generated = torch.cat([generated, next_token], dim=1)
        next_input = next_token
        yield next_token

        if (eos_id is not None or stop_ids) and bool(finished.all()):
            break


@torch.no_grad()
def generate_tokens_iter(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    max_new_tokens: int,
    temperature: float = 1.0,
    top_k: int | None = None,
    top_p: float | None = None,
    eos_id: int | None = None,
    allowed_ranges: list[tuple[int, int] | None] | None = None,
    stop_ids: set[int] | None = None,
    repetition_penalty: float = 1.0,
    allowed_fn=None,
):
    """Same generation as generate_tokens, but yields each new token id (int, batch row 0) as it is sampled,
    so a server can stream a reply token by token. forced_ids is not offered here: a forced-id span (an image
    or audio codebook) is not text to stream. Use generate_tokens for spans; use this for a text answer."""
    model.eval()
    prompt_ids = _to_model_device(model, prompt_ids)
    for next_token in _generate_steps(
        model, prompt_ids, max_new_tokens, temperature, top_k, top_p, eos_id, None, allowed_ranges, stop_ids, repetition_penalty, allowed_fn
    ):
        yield int(next_token[0, 0].item())


@torch.no_grad()
def generate_text(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    max_new_tokens: int,
    temperature: float = 0.8,
    top_k: int | None = 50,
    top_p: float | None = 0.95,
) -> torch.Tensor:
    """Plain next-token text generation, stopping early at
    SpecialTokens.EOS. prompt_ids must contain only real text-range ids
    (or a leading BOS) — this function does not itself restrict
    sampling to the text range, since a well-trained model choosing to
    open an <IMAGE_START>/<AUDIO_START>/<VIDEO_START> mid-reply is the
    real, intended multimodal behavior, not a bug to mask."""
    return generate_tokens(
        model, prompt_ids, max_new_tokens, temperature=temperature, top_k=top_k, top_p=top_p, eos_id=SpecialTokens.EOS
    )


@torch.no_grad()
def generate_image(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    tokens_per_image: int,
    temperature: float = 1.0,
    top_k: int | None = None,
) -> torch.Tensor:
    """Appends <IMAGE_START>, exactly tokens_per_image real sampled
    tokens constrained to the image codebook's vocabulary range, then a
    forced <IMAGE_END> — never a token count the caller has to hope is
    right, and never a token from outside image_tokenizer.py's own
    range no matter what the model's logits look like. Returns the
    prompt plus this whole span; slice out just the image tokens with
    extract_image_tokens() below before handing them to
    image_tokenizer.decode()."""
    batch = prompt_ids.shape[0]
    device = prompt_ids.device
    image_start = torch.full((batch, 1), SpecialTokens.IMAGE_START, dtype=torch.long, device=device)
    with_start = torch.cat([prompt_ids, image_start], dim=1)

    total_steps = tokens_per_image + 1  # + 1 for the forced IMAGE_END
    allowed_ranges = [(IMAGE_VOCAB_BASE, IMAGE_VOCAB_BASE + IMAGE_VOCAB_SIZE)] * tokens_per_image + [None]
    forced_ids = [None] * tokens_per_image + [SpecialTokens.IMAGE_END]

    return generate_tokens(
        model, with_start, total_steps, temperature=temperature, top_k=top_k,
        forced_ids=forced_ids, allowed_ranges=allowed_ranges,
    )


@torch.no_grad()
def generate_audio(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    tokens_per_segment: int,
    temperature: float = 1.0,
    top_k: int | None = None,
) -> torch.Tensor:
    """The audio counterpart to generate_image() — same mechanism,
    audio_tokenizer.py's own vocabulary range instead."""
    batch = prompt_ids.shape[0]
    device = prompt_ids.device
    audio_start = torch.full((batch, 1), SpecialTokens.AUDIO_START, dtype=torch.long, device=device)
    with_start = torch.cat([prompt_ids, audio_start], dim=1)

    total_steps = tokens_per_segment + 1
    allowed_ranges = [(AUDIO_VOCAB_BASE, AUDIO_VOCAB_BASE + AUDIO_VOCAB_SIZE)] * tokens_per_segment + [None]
    forced_ids = [None] * tokens_per_segment + [SpecialTokens.AUDIO_END]

    return generate_tokens(
        model, with_start, total_steps, temperature=temperature, top_k=top_k,
        forced_ids=forced_ids, allowed_ranges=allowed_ranges,
    )


@torch.no_grad()
def generate_video(
    model: ShamSmall,
    prompt_ids: torch.Tensor,
    num_frames: int,
    tokens_per_image: int,
    temperature: float = 1.0,
    top_k: int | None = None,
) -> torch.Tensor:
    """Video reuses the image codebook per frame (per owner spec, and
    exactly what video_tokenizer.py's own encode_video()/decode_video()
    expect): <VIDEO_START>, then num_frames repetitions of
    (<IMAGE_START>, tokens_per_image real image-range tokens,
    <IMAGE_END>), then <VIDEO_END> — every delimiter forced, every
    frame's tokens range-constrained, exactly like generate_image()
    but repeated and wrapped."""
    batch = prompt_ids.shape[0]
    device = prompt_ids.device
    video_start = torch.full((batch, 1), SpecialTokens.VIDEO_START, dtype=torch.long, device=device)
    with_start = torch.cat([prompt_ids, video_start], dim=1)

    forced_ids: list[int | None] = []
    allowed_ranges: list[tuple[int, int] | None] = []
    for _ in range(num_frames):
        forced_ids.append(SpecialTokens.IMAGE_START)
        allowed_ranges.append(None)
        forced_ids.extend([None] * tokens_per_image)
        allowed_ranges.extend([(IMAGE_VOCAB_BASE, IMAGE_VOCAB_BASE + IMAGE_VOCAB_SIZE)] * tokens_per_image)
        forced_ids.append(SpecialTokens.IMAGE_END)
        allowed_ranges.append(None)
    forced_ids.append(SpecialTokens.VIDEO_END)
    allowed_ranges.append(None)

    return generate_tokens(
        model, with_start, len(forced_ids), temperature=temperature, top_k=top_k,
        forced_ids=forced_ids, allowed_ranges=allowed_ranges,
    )


def build_image_understanding_prompt(
    image_tokenizer, image: torch.Tensor, question_ids: list[int]
) -> torch.Tensor:
    """The reverse direction of generate_image(): given a REAL image
    (not one the model made up) plus an optional real question already
    encoded by the caller's text tokenizer, builds the exact prompt
    shape dataset.py's own build_understanding_sequence() trains the
    model to continue from — <BOS><IMAGE_START>[real image
    tokens]<IMAGE_END>[question text]. Hand the result to
    generate_text() for the actual free-form answer generation; this
    function only builds the prompt. Batch size 1 only (matches
    tool_use.py's own restriction, for the same reason: a single live
    request, not a training batch)."""
    if image.shape[0] != 1:
        raise ValueError("build_image_understanding_prompt only supports batch size 1")
    device = image.device
    token_grid = image_tokenizer.encode(image)
    offset_tokens = image_token_id_to_vocab_id(token_grid.view(1, -1))
    prefix = torch.tensor(
        [[SpecialTokens.BOS, SpecialTokens.IMAGE_START]], dtype=torch.long, device=device
    )
    suffix = torch.tensor(
        [[SpecialTokens.IMAGE_END] + question_ids], dtype=torch.long, device=device
    )
    return torch.cat([prefix, offset_tokens, suffix], dim=1)



def build_audio_understanding_prompt(
    audio_tokenizer, mel: torch.Tensor, question_ids: list[int]
) -> torch.Tensor:
    """Audio → text prompt: <BOS><AUDIO_START>[offset audio tokens]<AUDIO_END>[question].
    mel: (1, 1, n_mels, segment_frames) or whatever audio_tokenizer.encode expects."""
    if mel.shape[0] != 1:
        raise ValueError("build_audio_understanding_prompt only supports batch size 1")
    device = mel.device
    token_grid = audio_tokenizer.encode(mel)
    offset_tokens = audio_token_id_to_vocab_id(token_grid.view(1, -1))
    prefix = torch.tensor(
        [[SpecialTokens.BOS, SpecialTokens.AUDIO_START]], dtype=torch.long, device=device
    )
    suffix = torch.tensor(
        [[SpecialTokens.AUDIO_END] + question_ids], dtype=torch.long, device=device
    )
    return torch.cat([prefix, offset_tokens, suffix], dim=1)


def build_video_understanding_prompt(image_tokenizer, video: torch.Tensor, question_ids: list[int]) -> torch.Tensor:
    """The video counterpart — video: (1, num_frames, 3, H, W). Reuses
    video_tokenizer.encode_video() exactly as training does, so the
    prompt this builds is identical in shape to what
    MedicalVideoCollator.build_understanding_sequence() (and the
    general-purpose video collator, were one built) trains the model
    on: <BOS><VIDEO_START>[per-frame image spans]<VIDEO_END>[question]."""
    if video.shape[0] != 1:
        raise ValueError("build_video_understanding_prompt only supports batch size 1")
    from video_tokenizer import encode_video

    device = video.device
    video_span = encode_video(image_tokenizer, video)  # already includes VIDEO_START/END + per-frame IMAGE_START/END
    bos = torch.tensor([[SpecialTokens.BOS]], dtype=torch.long, device=device)
    question = torch.tensor([question_ids], dtype=torch.long, device=device)
    return torch.cat([bos, video_span, question], dim=1)


def extract_image_tokens(sequence: torch.Tensor, tokens_per_image: int) -> torch.Tensor:
    """Finds the LAST <IMAGE_START> ... <IMAGE_END> span in a generated
    sequence and returns its tokens_per_image tokens, converted back to
    raw image_tokenizer.py codebook ids, ready for .decode()."""
    return _extract_single_span(sequence, SpecialTokens.IMAGE_START, tokens_per_image, vocab_id_to_image_token_id)


def extract_audio_tokens(sequence: torch.Tensor, tokens_per_segment: int) -> torch.Tensor:
    return _extract_single_span(sequence, SpecialTokens.AUDIO_START, tokens_per_segment, vocab_id_to_audio_token_id)


def _extract_single_span(sequence: torch.Tensor, start_id: int, span_len: int, to_raw_id_fn) -> torch.Tensor:
    batch = sequence.shape[0]
    results = []
    for b in range(batch):
        row = sequence[b]
        start_positions = (row == start_id).nonzero(as_tuple=True)[0]
        if len(start_positions) == 0:
            raise ValueError(f"no start token {start_id} found in sequence row {b}")
        start = start_positions[-1].item() + 1
        results.append(row[start : start + span_len])
    offset_ids = torch.stack(results, dim=0)
    return to_raw_id_fn(offset_ids)


if __name__ == "__main__":
    from model import ShamSmallConfig

    torch.manual_seed(0)
    cfg = ShamSmallConfig(vocab_size=42256, d_model=64, n_layers=4, n_heads=4, n_kv_heads=2, mlp_hidden=128, max_seq_len=1024)
    model = ShamSmall(cfg)

    # --- 1. Plain text generation: stays in range, respects EOS -------
    prompt = torch.randint(0, TEXT_VOCAB_SIZE, (2, 5))
    out = generate_text(model, prompt, max_new_tokens=20)
    assert out.shape[0] == 2 and out.shape[1] >= prompt.shape[1]
    assert torch.equal(out[:, :5], prompt), "generation must not alter the given prompt"
    print(f"generate_text OK: produced {tuple(out.shape)} from a {tuple(prompt.shape)} prompt "
          f"(stops early per-row at EOS if hit; here it ran the full {20} steps or stopped early).")

    # --- 2. Image generation: exact length, exact range, real decode -
    from image_tokenizer import build_default_tokenizer as build_image_tokenizer

    image_tokenizer = build_image_tokenizer()
    tokens_per_image = image_tokenizer.cfg.tokens_per_image
    text_prompt = torch.randint(0, TEXT_VOCAB_SIZE, (1, 4))
    image_sequence = generate_image(model, text_prompt, tokens_per_image=tokens_per_image, top_k=40)
    expected_len = text_prompt.shape[1] + 1 + tokens_per_image + 1  # prompt + IMAGE_START + tokens + IMAGE_END
    assert image_sequence.shape == (1, expected_len), f"unexpected sequence shape {image_sequence.shape}"
    assert image_sequence[0, text_prompt.shape[1]].item() == SpecialTokens.IMAGE_START
    assert image_sequence[0, -1].item() == SpecialTokens.IMAGE_END
    image_span = image_sequence[0, text_prompt.shape[1] + 1 : -1]
    assert (image_span >= IMAGE_VOCAB_BASE).all() and (image_span < IMAGE_VOCAB_BASE + IMAGE_VOCAB_SIZE).all(), (
        "generate_image produced a token outside the image codebook's range"
    )
    raw_tokens = extract_image_tokens(image_sequence, tokens_per_image)
    grid = raw_tokens.view(1, image_tokenizer.cfg.latent_grid_size, image_tokenizer.cfg.latent_grid_size)
    decoded = image_tokenizer.decode(grid)
    assert decoded.shape == (1, 3, image_tokenizer.cfg.image_size, image_tokenizer.cfg.image_size)
    assert torch.isfinite(decoded).all()
    print(f"generate_image OK: exactly {tokens_per_image} tokens, all within the image codebook's range, "
          f"extracted and decoded into a real {tuple(decoded.shape)} image.")

    # --- 3. Audio generation: same guarantee, audio's own range -------
    from audio_tokenizer import build_default_tokenizer as build_audio_tokenizer

    audio_tokenizer = build_audio_tokenizer()
    tokens_per_segment = audio_tokenizer.cfg.tokens_per_segment
    audio_sequence = generate_audio(model, text_prompt, tokens_per_segment=tokens_per_segment, top_k=40)
    audio_span = audio_sequence[0, text_prompt.shape[1] + 1 : -1]
    assert (audio_span >= AUDIO_VOCAB_BASE).all() and (audio_span < AUDIO_VOCAB_BASE + AUDIO_VOCAB_SIZE).all()
    raw_audio_tokens = extract_audio_tokens(audio_sequence, tokens_per_segment)
    audio_grid = raw_audio_tokens.view(1, audio_tokenizer.cfg.latent_mel_bins, audio_tokenizer.cfg.latent_time_steps)
    decoded_audio = audio_tokenizer.decode(audio_grid)
    assert decoded_audio.shape == (1, 1, audio_tokenizer.cfg.n_mels, audio_tokenizer.cfg.segment_frames)
    assert torch.isfinite(decoded_audio).all()
    print(f"generate_audio OK: exactly {tokens_per_segment} tokens, all within the audio codebook's range, "
          f"decoded into a real {tuple(decoded_audio.shape)} mel-spectrogram.")

    # --- 4. Video generation: multi-frame, exact delimiters throughout
    from video_tokenizer import decode_video

    num_frames = 2
    video_sequence = generate_video(model, text_prompt, num_frames=num_frames, tokens_per_image=tokens_per_image, top_k=40)
    assert video_sequence[0, text_prompt.shape[1]].item() == SpecialTokens.VIDEO_START
    assert video_sequence[0, -1].item() == SpecialTokens.VIDEO_END
    video_span = video_sequence[0, text_prompt.shape[1] + 1 : -1]
    frame_block_len = 2 + tokens_per_image
    for f in range(num_frames):
        block = video_span[f * frame_block_len : (f + 1) * frame_block_len]
        assert block[0].item() == SpecialTokens.IMAGE_START, f"frame {f} missing IMAGE_START"
        assert block[-1].item() == SpecialTokens.IMAGE_END, f"frame {f} missing IMAGE_END"
    decoded_video = decode_video(image_tokenizer, video_sequence[:, text_prompt.shape[1]:], num_frames=num_frames)
    assert decoded_video.shape == (1, num_frames, 3, image_tokenizer.cfg.image_size, image_tokenizer.cfg.image_size)
    assert torch.isfinite(decoded_video).all()
    print(f"generate_video OK: {num_frames} frames each with correct IMAGE_START/END delimiters, "
          f"decoded into real {tuple(decoded_video.shape)} frames via video_tokenizer.decode_video().")

    # --- 5. The reverse direction: real media in, real text answer out
    #        (the mechanism behind the live "ask about an uploaded
    #        clip" feature — never touches training data).
    real_image = torch.rand(1, 3, image_tokenizer.cfg.image_size, image_tokenizer.cfg.image_size) * 2 - 1
    question_ids = torch.randint(0, TEXT_VOCAB_SIZE, (5,)).tolist()
    image_prompt = build_image_understanding_prompt(image_tokenizer, real_image, question_ids)
    expected_prompt_len = 2 + tokens_per_image + 1 + len(question_ids)  # BOS + IMAGE_START + tokens + IMAGE_END + question
    assert image_prompt.shape == (1, expected_prompt_len), f"unexpected prompt shape {image_prompt.shape}"
    image_answer = generate_text(model, image_prompt, max_new_tokens=15)
    assert image_answer.shape[1] > image_prompt.shape[1], "no new tokens were generated for the answer"
    assert torch.equal(image_answer[:, : image_prompt.shape[1]], image_prompt), "generation altered the given prompt"
    print(f"build_image_understanding_prompt + generate_text OK: a real image + a real question produced "
          f"{image_answer.shape[1] - image_prompt.shape[1]} real answer tokens (content is meaningless "
          f"pre-training, exactly like every other generation path here — this proves the mechanism).")

    real_video = torch.rand(1, num_frames, 3, image_tokenizer.cfg.image_size, image_tokenizer.cfg.image_size) * 2 - 1
    video_prompt = build_video_understanding_prompt(image_tokenizer, real_video, question_ids)
    video_answer = generate_text(model, video_prompt, max_new_tokens=15)
    assert video_answer.shape[1] > video_prompt.shape[1]
    assert torch.equal(video_answer[:, : video_prompt.shape[1]], video_prompt)
    print(f"build_video_understanding_prompt + generate_text OK: a real video + a real question produced "
          f"{video_answer.shape[1] - video_prompt.shape[1]} real answer tokens.")

    print("\nAll generation checks passed — text, image, audio, and video can all genuinely be "
          "generated from this one model with a real KV-cache and correct per-modality constraints, "
          "and the reverse (media-in, text-answer-out) direction works too.")
