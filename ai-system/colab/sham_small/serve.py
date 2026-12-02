"""
Sham — real HTTP serving backend. Owner spec: the current step is linking,
pushing, and testing — testing needs the model built and ready to test via a
web app or a bot.

Mirrors the exact architecture the CURRENT live Nova already uses
(see ai-system/app/main.py + ai-system/streamlit_app.py): ONE backend
that does all the real work, thin clients (a web UI, later a bot) that
only call it over HTTP — so every interface always behaves identically,
and adding a Telegram bot later needs zero changes here, just another
thin client hitting these same endpoints. Deliberately a SEPARATE
service from ai-system/app/main.py (the live, deployed production
Nova) rather than added into it — ShamSmall is a wholly different,
still-untrained model tree; nothing here should be able to affect the
live production bot in any way.

What is served (owner directive 2026-09-28): only a real trained Sham — the
checkpoint named by SHAM_SMALL_CHECKPOINT_PATH, the text tokenizer saved with
it, and the image/audio tokenizers it was trained with (found next to the
checkpoint). If any of them is missing the server refuses to start instead of
falling back to random weights. An untrained model is available for plumbing
diagnostics only, behind SHAM_DIAGNOSTIC_UNTRAINED=1 (verify_serve.py).

/generate/medical/image, /ask/image, /ask/video, and /ask/web are open endpoints
(no organization API key, no fixed medical category gate). Callers send a
free-form prompt or question; uploaded ask media is used once for one answer
and is not stored or trained on — unless the caller sends `teach` (the user's
own description of the media), which keeps that (media, description) pair as a
self-learning experience. /ask/web keeps each answered turn as an experience.
Experiences wait in self_learn.py's queue and are learned only by a guarded
COPY (held-out check, then the usual publish + merge gate): the served weights
never change. /ask/audio (sham_media_ask.py) is the sound counterpart.
"""

import base64
import io
import json
import os
import subprocess
import tempfile
from pathlib import Path

import soundfile as sf
import torch
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from audio_tokenizer import AudioTokenizer, AudioTokenizerConfig
from checkpoint import load_checkpoint
from generate import (
    build_image_understanding_prompt,
    build_video_understanding_prompt,
    extract_audio_tokens,
    extract_image_tokens,
    generate_audio,
    generate_image,
    generate_tokens,
)
from image_tokenizer import ImageTokenizer, ImageTokenizerConfig
from mel_spectrogram import mel_spectrogram_to_waveform
from model import AUDIO_VOCAB_SIZE, IMAGE_VOCAB_SIZE, MOTION_VOCAB_SIZE, ShamSmall, SpecialTokens
from motion_tokenizer import MotionTokenizer, MotionTokenizerConfig
from multimodal_media_analysis import extract_video_frames
from text_tokenizer import ShamTextTokenizer, train_text_tokenizer

_SAMPLE_RATE = 16000

app = FastAPI(title="Sham — serving backend")

# The model's own graphical desktop (sham_desktop.py): shown and touched through the model's own server, by any client that holds the desktop token.
from sham_desktop_api import router as _desktop_router
app.include_router(_desktop_router)

# Filled by load_model(): the trained model, its tokenizers, and a short
# description of which checkpoint is being served (shown by /health).
_state: dict = {}


def _load_image_tensor(raw_bytes: bytes, image_size: int) -> torch.Tensor:
    image = Image.open(io.BytesIO(raw_bytes)).convert("RGB").resize((image_size, image_size))
    tensor = torch.tensor(list(image.getdata()), dtype=torch.float32).view(image_size, image_size, 3)
    return (tensor.permute(2, 0, 1) / 127.5 - 1.0).unsqueeze(0)


def _trained_media_tokenizer(kind: str, checkpoint_path: str):
    """The image/audio tokenizer the served model was trained with: an explicit
    SHAM_{KIND}_TOKENIZER_PATH, else the one saved next to the checkpoint
    (every Sham stage publishes its tokenizers with its checkpoint)."""
    from tokenizer_select import select_pretrained_tokenizer

    explicit = os.environ.get(f"SHAM_{kind.upper()}_TOKENIZER_PATH")
    root = Path(explicit).parent if explicit else Path(checkpoint_path).parent
    picked = select_pretrained_tokenizer(kind, root)
    return picked[0].to("cpu").eval() if picked else None


def _trained_motion_tokenizer(checkpoint_path: str):
    """The motion tokenizer (motion_tokenizer.py) the served model was trained
    with: SHAM_MOTION_TOKENIZER_PATH, else motion_tokenizer.pt next to the
    checkpoint. Returns None when the checkpoint never trained one — the caller
    then serves NO_VIDEO instead of a fabricated clip."""
    explicit = os.environ.get("SHAM_MOTION_TOKENIZER_PATH")
    root = Path(explicit).parent if explicit else Path(checkpoint_path).parent
    for cand in ([Path(explicit)] if explicit else []) + sorted(root.glob("motion_tokenizer*.pt")):
        if cand.is_file():
            from motion_tokenizer import load_motion_tokenizer

            try:
                return load_motion_tokenizer(cand).to("cpu").eval()
            except Exception as exc:  # noqa: BLE001
                print(f"motion tokenizer at {cand} did not load ({type(exc).__name__}: {exc}) — native video will be reported unavailable")
                return None
    return None


def load_model(checkpoint_path: str | None = None, tokenizer_path: str | None = None) -> None:
    """Serves ONLY a real trained Sham: the checkpoint, the text tokenizer saved
    with it, and the image/audio tokenizers it was trained with. Owner directive
    (2026-09-28): no silent random fallback in the real service — if anything is
    missing the server refuses to start and says what is missing. A random
    untrained model exists only for plumbing diagnostics, and only when
    SHAM_DIAGNOSTIC_UNTRAINED=1 is set explicitly (verify_serve.py does that)."""
    diagnostic = os.environ.get("SHAM_DIAGNOSTIC_UNTRAINED") == "1"
    real = bool(checkpoint_path and Path(checkpoint_path).exists())
    if not real and not diagnostic:
        raise RuntimeError(f"لا توجد نقطة حفظ مدرّبة لشام في {checkpoint_path!r} — الخادم يعمل بنموذج مدرّب فقط.")

    step = 0
    if real:
        model, step, ckpt_extra = load_checkpoint(checkpoint_path)
        _state["source"] = f"{Path(checkpoint_path).name} — الخطوة {step:,}"
        print(f"loaded the trained checkpoint {checkpoint_path} (step {step})")
    else:
        from model import TOTAL_VOCAB_SIZE, ShamSmallConfig

        cfg = ShamSmallConfig(
            vocab_size=TOTAL_VOCAB_SIZE, d_model=64, n_layers=4, n_heads=4, n_kv_heads=2, mlp_hidden=128, max_seq_len=512
        )
        model = ShamSmall(cfg)
        _state["source"] = "تشخيص فقط: نموذج غير مدرّب (SHAM_DIAGNOSTIC_UNTRAINED=1)"
        print("DIAGNOSTIC MODE: serving an untrained model to test plumbing only")
    model.eval()

    if real and tokenizer_path and Path(tokenizer_path).exists():
        # 2026-10-14: the checkpoint says which text tokenizer it was trained with (sham_tok_id); a wrong file beside it is replaced by
        # the general tokenizer when the checkpoint is general, refused otherwise — a wrong tokenizer turns every reply into noise.
        from sham_tok_id import resolve
        tokenizer_path, tok_note = resolve(ckpt_extra if isinstance(ckpt_extra, dict) else {}, tokenizer_path)
        _state["tokenizer_check"] = tok_note
        print(f"text tokenizer check: {tok_note}")
    if tokenizer_path and Path(tokenizer_path).exists():
        text_tokenizer = ShamTextTokenizer.load(tokenizer_path)
        print(f"loaded the saved text tokenizer from {tokenizer_path} (vocab={text_tokenizer.vocab_size})")
    elif not diagnostic:
        raise RuntimeError(f"أداة تقسيم النص المحفوظة مع النقطة غير موجودة ({tokenizer_path!r}).")
    else:
        bootstrap_corpus = tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8")
        bootstrap_corpus.write("Sham plumbing diagnostic. مرحباً هذا فحص للتوصيل فقط. " * 100)
        bootstrap_corpus.close()
        text_tokenizer = train_text_tokenizer([bootstrap_corpus.name], vocab_size=800)
        Path(bootstrap_corpus.name).unlink()

    image_tokenizer = _trained_media_tokenizer("image", checkpoint_path) if real else None
    audio_tokenizer = _trained_media_tokenizer("audio", checkpoint_path) if real else None
    motion_tokenizer = _trained_motion_tokenizer(checkpoint_path) if real else None
    # A recovery with only a body checkpoint + text tokenizer may serve text only.
    # Never instantiate random image/audio tokenizers for a real trained model:
    # those decoders must match the checkpoint's learned media rows.
    text_only = os.environ.get("SHAM_ALLOW_TEXT_ONLY", "").strip() == "1"
    if (image_tokenizer is None or audio_tokenizer is None) and not diagnostic and not text_only:
        missing = [k for k, t in (("image", image_tokenizer), ("audio", audio_tokenizer)) if t is None]
        raise RuntimeError(f"أداة ترميز {'/'.join(missing)} المدرّبة غير موجودة بجانب النقطة — الخادم يعمل بأدوات شام المدرّبة فقط.")
    if image_tokenizer is None and not text_only:
        # num_codes MUST equal model.py's IMAGE_VOCAB_SIZE/AUDIO_VOCAB_SIZE — see model.py.
        image_tokenizer = ImageTokenizer(ImageTokenizerConfig(
            image_size=32, base_channels=16, channel_multipliers=(1, 2, 2, 2), code_dim=32, num_codes=IMAGE_VOCAB_SIZE)).eval()
    if audio_tokenizer is None and not text_only:
        audio_tokenizer = AudioTokenizer(AudioTokenizerConfig(
            n_mels=16, segment_frames=32, base_channels=16, channel_multipliers=(1, 2, 2, 2), code_dim=32,
            num_codes=AUDIO_VOCAB_SIZE)).eval()
    if motion_tokenizer is None and diagnostic:
        # Plumbing diagnostic only: the native video path needs SOME motion
        # tokenizer to run. A real service refuses rather than fabricate one —
        # see the /generate/video handler, which returns NO_VIDEO when it is
        # absent instead of shipping a slideshow.
        motion_tokenizer = MotionTokenizer(MotionTokenizerConfig(num_codes=MOTION_VOCAB_SIZE)).eval()

    if real and motion_tokenizer is not None:
        # Sham v2's own motion rows (sham_motion_rows.py): applied only when trained for THIS checkpoint and THIS motion tokenizer
        explicit = os.environ.get("SHAM_MOTION_TOKENIZER_PATH")
        mt_path = Path(explicit) if explicit else next(iter(sorted(Path(checkpoint_path).parent.glob("motion_tokenizer*.pt"))), None)
        try:
            import sham_motion_rows
            _state["motion_rows_status"] = sham_motion_rows.apply(model, Path(checkpoint_path).parent, mt_path)
        except Exception as exc:  # noqa: BLE001
            _state["motion_rows_status"] = {"motion_rows": f"refused: {type(exc).__name__}: {str(exc)[:120]}"}
        print(f"motion rows: {_state['motion_rows_status'].get('motion_rows')}")
    else:
        _state["motion_rows_status"] = {"motion_rows": "no motion tokenizer (video answers NO_VIDEO)"}
    _state["model"] = model
    _state["text_tokenizer"] = text_tokenizer
    _state["image_tokenizer"] = image_tokenizer
    _state["audio_tokenizer"] = audio_tokenizer
    _state["motion_tokenizer"] = motion_tokenizer
    _state["media_capabilities"] = {
        "image": image_tokenizer is not None,
        "audio": audio_tokenizer is not None,
        "video": image_tokenizer is not None and motion_tokenizer is not None,
        "text_only": bool(text_only and (image_tokenizer is None or audio_tokenizer is None)),
    }
    _state["checkpoint_path"] = checkpoint_path
    _state["tokenizer_path"] = tokenizer_path
    _state["train_step"] = step if real else 0
    if real and os.environ.get("SHAM_SERVE_CHAT", "1").strip().lower() not in ("0", "off", "false", "no"):
        # The trained checkpoints went through the chat stage: answer in the dialogue layout they were trained on, with the guarded
        # sampling — the engineer's own runtime wrap (sham_decoding.install_on_serve, what the bot notebook already calls), now also
        # when serve.py runs on its own. SHAM_SERVE_CHAT=0 keeps the plain continuation; SHAM_SERVE_SEARCH=1 lets it search on its own.
        try:
            import sys as _sys

            from sham_decoding import install_on_serve
            install_on_serve(_sys.modules[__name__], chat=True, search=os.environ.get("SHAM_SERVE_SEARCH") == "1")
            _state["chat_layout"] = True
        except Exception as exc:
            print(f"chat layout not installed ({type(exc).__name__}: {str(exc)[:120]}) — plain continuation")


@app.on_event("startup")
def _startup() -> None:
    # Real forward-compatibility: once real training produces an
    # actual checkpoint, pointing this exact same deployment at it is
    # an env var change, not a code change or a redeploy of different
    # code — load_model() already knows how to load a real checkpoint
    # (see its own docstring); this is just wiring that up to the
    # outside world.
    load_model(
        checkpoint_path=os.environ.get("SHAM_SMALL_CHECKPOINT_PATH"),
        tokenizer_path=os.environ.get("SHAM_SMALL_TOKENIZER_PATH"),
    )


class TextRequest(BaseModel):
    prompt: str
    max_new_tokens: int = 40


class MediaRequest(BaseModel):
    prompt: str


class VideoRequest(BaseModel):
    prompt: str
    num_frames: int = 2


class MedicalGenerationRequest(BaseModel):
    """Free-form medical image generation: no fixed category gate."""
    prompt: str
    notes: str | None = None


@app.get("/health")
def health() -> dict:
    model: ShamSmall = _state["model"]
    from self_learn import pending, self_learn_enabled

    return {
        "status": "ok",
        "model_params": model.count_parameters(),
        "note": f"شام: {_state.get('source', '')}",
        "train_step": _state.get("train_step", 0),
        "self_learn": self_learn_enabled(),
        "self_learn_pending": pending(),
        "self_learn_last": _state.get("last_self_learn"),
    }


@app.post("/generate/text")
def generate_text_endpoint(req: TextRequest) -> dict:
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    prompt_ids = torch.tensor([tokenizer.encode(req.prompt)], dtype=torch.long)

    # Sampling stays inside [0, tokenizer.vocab_size) so every generated id
    # is decodable by the tokenizer the checkpoint was trained with.
    out = generate_tokens(
        model, prompt_ids, max_new_tokens=req.max_new_tokens,
        temperature=0.8, top_k=50, top_p=0.95, eos_id=SpecialTokens.EOS,
        allowed_ranges=[(0, tokenizer.vocab_size)] * req.max_new_tokens,
    )
    generated_ids = out[0, prompt_ids.shape[1]:].tolist()
    generated_ids = [i for i in generated_ids if i != SpecialTokens.EOS]
    text = tokenizer.decode(generated_ids)
    return {"text": text}


@app.post("/generate/image")
def generate_image_endpoint(req: MediaRequest) -> Response:
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    image_tokenizer: ImageTokenizer = _state["image_tokenizer"]

    prompt_ids = torch.tensor([tokenizer.encode(req.prompt)], dtype=torch.long)
    tokens_per_image = image_tokenizer.cfg.tokens_per_image
    sequence = generate_image(model, prompt_ids, tokens_per_image=tokens_per_image, top_k=40)
    raw_tokens = extract_image_tokens(sequence, tokens_per_image)
    grid_size = image_tokenizer.cfg.latent_grid_size
    grid = raw_tokens.view(1, grid_size, grid_size)

    with torch.no_grad():
        decoded = image_tokenizer.decode(grid)[0]  # (3, H, W) in [-1, 1]
    pixels = ((decoded.clamp(-1, 1) + 1) * 127.5).byte().permute(1, 2, 0).numpy()
    image = Image.fromarray(pixels, mode="RGB")

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(content=buffer.getvalue(), media_type="image/png")


@app.post("/generate/audio")
def generate_audio_endpoint(req: MediaRequest) -> Response:
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    audio_tokenizer: AudioTokenizer = _state["audio_tokenizer"]

    prompt_ids = torch.tensor([tokenizer.encode(req.prompt)], dtype=torch.long)
    tokens_per_segment = audio_tokenizer.cfg.tokens_per_segment
    sequence = generate_audio(model, prompt_ids, tokens_per_segment=tokens_per_segment, top_k=40)
    raw_tokens = extract_audio_tokens(sequence, tokens_per_segment)
    grid = raw_tokens.view(1, audio_tokenizer.cfg.latent_mel_bins, audio_tokenizer.cfg.latent_time_steps)

    with torch.no_grad():
        mel = audio_tokenizer.decode(grid)[0]  # (1, n_mels, segment_frames) in [-1, 1]
    waveform = mel_spectrogram_to_waveform(mel, _SAMPLE_RATE, n_fft=256, hop_length=64, griffin_lim_iters=16)

    buffer = io.BytesIO()
    sf.write(buffer, waveform.numpy(), _SAMPLE_RATE, format="WAV")
    return Response(content=buffer.getvalue(), media_type="audio/wav")


@app.post("/generate/video")
def generate_video_endpoint(req: VideoRequest) -> Response:
    """The model's OWN video, through the motion path (motion_tokenizer.py):
    one keyframe image span plus a motion span, decoded frame by frame so the
    clip really moves. Long clips use sliding-window passes. When the served
    checkpoint has no motion tokenizer this returns 503 with an honest message
    rather than a slideshow."""
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    image_tokenizer: ImageTokenizer = _state["image_tokenizer"]
    motion_tokenizer = _state.get("motion_tokenizer")
    if motion_tokenizer is None:
        return Response(
            content=json.dumps({"detail": "native-video-unavailable: no motion tokenizer beside the served checkpoint"}),
            status_code=503, media_type="application/json")

    from sham_decoding import media_prompts
    from sham_studio_media import _video_result
    cond, uncond = media_prompts("image", tokenizer.encode(req.prompt)[:200], tokenizer, chat=True)
    with torch.no_grad():
        result = _video_result(model, image_tokenizer, motion_tokenizer, cond, uncond, req.num_frames)
    return Response(content=base64.b64decode(result["b64"]), media_type="video/mp4")


@app.post("/generate/medical/image")
def generate_medical_image_endpoint(req: MedicalGenerationRequest) -> Response:
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    image_tokenizer: ImageTokenizer = _state["image_tokenizer"]

    prompt_text = req.prompt
    if req.notes:
        prompt_text = f"{prompt_text} {req.notes}"

    prompt_ids = torch.tensor([tokenizer.encode(prompt_text)], dtype=torch.long)
    tokens_per_image = image_tokenizer.cfg.tokens_per_image
    sequence = generate_image(model, prompt_ids, tokens_per_image=tokens_per_image, top_k=40)
    raw_tokens = extract_image_tokens(sequence, tokens_per_image)
    grid = raw_tokens.view(1, image_tokenizer.cfg.latent_grid_size, image_tokenizer.cfg.latent_grid_size)

    with torch.no_grad():
        decoded = image_tokenizer.decode(grid)[0]
    pixels = ((decoded.clamp(-1, 1) + 1) * 127.5).byte().permute(1, 2, 0).numpy()
    image = Image.fromarray(pixels, mode="RGB")

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(content=buffer.getvalue(), media_type="image/png")


@app.post("/ask/image")
async def ask_image_endpoint(
    file: UploadFile = File(...),
    question: str = Form(...),
    teach: str | None = Form(None),
) -> dict:
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    image_tokenizer: ImageTokenizer = _state["image_tokenizer"]

    raw_bytes = await file.read()
    image_tensor = _load_image_tensor(raw_bytes, image_tokenizer.cfg.image_size)
    question_ids = tokenizer.encode(question)
    prompt = build_image_understanding_prompt(image_tokenizer, image_tensor, question_ids)

    max_new_tokens = 60
    # Same real, stated caveat as /generate/text: constrain sampling to
    # this bootstrap tokenizer's own real vocab range until the actual
    # production tokenizer is trained (see that endpoint's own comment).
    out = generate_tokens(
        model, prompt, max_new_tokens=max_new_tokens,
        temperature=0.8, top_k=50, top_p=0.95, eos_id=SpecialTokens.EOS,
        allowed_ranges=[(0, tokenizer.vocab_size)] * max_new_tokens,
    )
    answer_ids = [i for i in out[0, prompt.shape[1]:].tolist() if i != SpecialTokens.EOS]
    answer = tokenizer.decode(answer_ids)

    return {"answer": answer, **_keep_media("image", raw_bytes, teach)}


def _keep_media(kind: str, raw_bytes: bytes, teach: str | None, num_frames: int = 2) -> dict:
    """Optional: the user's own description of what they sent becomes a learning experience (sham_media_ask.keep_experience)."""
    if not (teach or "").strip():
        return {"queued": False}
    try:
        from sham_media_ask import keep_experience, media_ids
        ids = media_ids(kind, raw_bytes, _state["image_tokenizer"], _state["audio_tokenizer"], num_frames)
        return keep_experience(kind, ids, teach, _state)
    except Exception as exc:          # learning is optional: the answer above is never lost because of it
        return {"queued": False, "reason": f"{type(exc).__name__}: {str(exc)[:120]}"}


@app.post("/ask/video")
async def ask_video_endpoint(
    file: UploadFile = File(...),
    question: str = Form(...),
    num_frames: int = Form(2),
    teach: str | None = Form(None),
) -> dict:
    model: ShamSmall = _state["model"]
    tokenizer: ShamTextTokenizer = _state["text_tokenizer"]
    image_tokenizer: ImageTokenizer = _state["image_tokenizer"]

    raw_bytes = await file.read()
    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = Path(tmpdir) / "upload.mp4"
        video_path.write_bytes(raw_bytes)
        # Frames only — this endpoint never uses the audio track, and
        # requiring one would reject a real, valid silent video for no
        # reason (a real case caught by testing with an actual silent
        # clip, not a hypothetical). Reuses the exact real ffmpeg
        # extraction already built and verified in
        # multimodal_media_analysis.py.
        frame_paths = extract_video_frames(str(video_path), tmpdir, num_frames=num_frames)
        frames = [
            _load_image_tensor(Path(p).read_bytes(), image_tokenizer.cfg.image_size)[0]
            for p in frame_paths
        ]
        video_tensor = torch.stack(frames, dim=0).unsqueeze(0)  # (1, num_frames, 3, H, W)

    question_ids = tokenizer.encode(question)
    prompt = build_video_understanding_prompt(image_tokenizer, video_tensor, question_ids)

    max_new_tokens = 60
    out = generate_tokens(
        model, prompt, max_new_tokens=max_new_tokens,
        temperature=0.8, top_k=50, top_p=0.95, eos_id=SpecialTokens.EOS,
        allowed_ranges=[(0, tokenizer.vocab_size)] * max_new_tokens,
    )
    answer_ids = [i for i in out[0, prompt.shape[1]:].tolist() if i != SpecialTokens.EOS]
    answer = tokenizer.decode(answer_ids)

    return {"answer": answer, **_keep_media("video", raw_bytes, teach, num_frames)}


@app.post("/ask/audio")
async def ask_audio_endpoint(
    file: UploadFile = File(...),
    question: str = Form(""),
    teach: str | None = Form(None),
) -> dict:
    """Sound → text (speech, music, any format sham_media_load reads); optional `teach` keeps the pair as an experience."""
    from sham_media_ask import understand

    raw_bytes = await file.read()
    res = understand(_state["model"], _state["text_tokenizer"], _state["image_tokenizer"], _state["audio_tokenizer"],
                     "audio", raw_bytes, question, teach=teach, state=_state)
    if res.get("type") != "text":
        return {"answer": "", "queued": False, "reason": res.get("text", "")}
    return {k: v for k, v in res.items() if k not in ("type", "text")}


# Self-learn live web ask (POST /ask/web) — see ask_web_api.py / self_learn.py
from ask_web_api import register_ask_web

register_ask_web(app, _state)

if __name__ == "__main__":
    # sham-ci: entrypoint — this starts the real HTTP service (needs uvicorn, a
    # Studio-only dependency), it is not a self-test. The PR checker skips it;
    # verify_serve.py is the real end-to-end check.
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
