"""Build a new Sham Pro BODY from a pristine chat-tuned donor, look at it through Sham's own chat path, and publish it as a CANDIDATE Kaggle dataset (never over the served one).

Owner 2026-12-09: the served body lost quality in training («مرحبا» answered with nonsense, 17x23 wrong) while the pristine donor answers both right (scripts/transplant/body_compare.py:
Qwen3-1.7B arithmetic 5/6, greeting right; Qwen3-4B-Instruct-2507 tools 6/6). So the donor weights are replaced by Qwen3-4B-Instruct-2507, built in bfloat16 (a 4B model does not fit twice in a
16 GB runner), in Sham's own class (the donor's tokenizer, Sham's picture / sound ranges above the text rows).

  python scripts/transplant/build_body.py Qwen/Qwen3-1.7B sham-pro-body-1p7b [--no-publish]
  python scripts/transplant/build_body.py kaggle:sham-v2-checkpoint sham-v2-checkpoint-gguf --gguf=q4_k_m   (the trained lineage's llama.cpp file only)
Prints `BODY |` lines: parameters, answers of Sham's own chat path, tokens/s, peak memory, the folder's files."""
import json
import os
import resource
import shutil
import sys
import time
from pathlib import Path

os.environ["SHAM_TEXT_VOCAB"] = "151936"                       # before anything of Sham is imported
ROOT = Path(__file__).resolve().parents[2]
SHAM = ROOT / "ai-system" / "colab" / "sham_small"
sys.path.insert(0, str(SHAM))
os.chdir(SHAM)

import torch                                                   # noqa: E402

donor, dataset = sys.argv[1], sys.argv[2]
publish = "--no-publish" not in sys.argv
torch.set_num_threads(os.cpu_count() or 4)
torch.set_default_dtype(torch.bfloat16)                        # the whole model is BUILT in bf16, tensor by tensor

from checkpoint import save_checkpoint                         # noqa: E402
from sham_studio_chat import studio_generate                   # noqa: E402
from sham_tok_id import stamp                                  # noqa: E402
from sham_transplant import LazyDonor, native_model            # noqa: E402
from text_tokenizer import ShamTextTokenizer                   # noqa: E402
from huggingface_hub import snapshot_download                  # noqa: E402

t0 = time.time()
LINEAGE_STEP = None
if donor.startswith("kaggle:"):
    # Owner 2026-12-10: the trained lineage (hosting/gh-runner/lineage.py) serves when it beats the pristine donor; it must decode through llama.cpp on the Oracle box too, so its
    # llama.cpp file is built here from ITS checkpoint (same checks as a pristine body) and published alone, stamped with the lineage step it was built from (host.py lineage_gguf).
    from checkpoint import load_checkpoint                     # noqa: E402
    from sham_inputs import fetch_dataset as _fetch            # noqa: E402
    _root = Path(_fetch(donor.split(":", 1)[1]) or "/nonexistent")
    _ck = next(iter(sorted(_root.rglob("final_merged.pt"))))
    model, _step, _extra = load_checkpoint(str(_ck))
    model = model.to(torch.bfloat16)
    model.train(False)
    tok = ShamTextTokenizer.load(str(next(iter(sorted(_root.rglob("sham_small_tokenizer.json"))))))
    _hist = next(iter(sorted(_root.rglob("v2_history.json"))), None)
    LINEAGE_STEP = int((json.loads(_hist.read_text(encoding="utf-8")) or [{}])[-1].get("step") or 0) if _hist else 0
else:
    model = native_model(LazyDonor(donor), chat_format="qwen3")
    model.train(False)
    tok_json = Path(snapshot_download(donor, allow_patterns=["tokenizer.json", "tokenizer_config.json"])) / "tokenizer.json"
    tok = ShamTextTokenizer.load(str(tok_json))
n = sum(p.numel() for p in model.parameters())
print(f"BODY | {donor} | built in Sham's class in {time.time() - t0:.0f}s | {n / 1e9:.2f}B parameters | d_model {model.cfg.d_model} layers {model.cfg.n_layers}", flush=True)

PROMPTS = ["مرحبا", "كم يساوي 17 × 23؟", "ما عاصمة سوريا؟", "من أنت؟", "اشرح لي بجملتين ما هو الذكاء الاصطناعي.", "اكتب دالة بايثون تجمع رقمين."]
toks, t1 = 0, time.time()
for p in PROMPTS:
    a = studio_generate(model, tok, p, max_new_tokens=60, search_fn=None)
    toks += len(tok.encode(a))
    print(f"BODY | answer | [{p}] -> {a!r}", flush=True)
print(f"BODY | speed | {toks / (time.time() - t1):.2f} generated tokens/s on {os.cpu_count()} cores (prompt reading included) | peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.1f} GB", flush=True)

if "--measure-int8" in sys.argv:
    # What the Oracle host will do: INT8 body, 2 threads (the box has 2 cores). Measured on the donor before anything is published or served.
    sys.path.insert(0, str(ROOT / "ai-system" / "modelscope-sham"))
    import sham_tldm_serve as _q                               # noqa: E402
    t2 = time.time()
    nq = _q.quantize_body_int8(model)
    torch.set_num_threads(2)
    print(f"BODY | int8 | {nq} projections quantized in {time.time() - t2:.0f}s | peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.1f} GB", flush=True)
    for p in ("مرحبا", "كم يساوي 17 × 23؟", "ما عاصمة سوريا؟", "من أنت؟"):
        t3 = time.time()
        a = studio_generate(model, tok, p, max_new_tokens=40, search_fn=None)
        k = max(1, len(tok.encode(a)))
        print(f"BODY | int8-answer | [{p}] {k} tokens in {time.time() - t3:.1f}s = {k / (time.time() - t3):.2f} tokens/s on 2 threads -> {a[:90]!r}", flush=True)
    sys.exit(0)

out = Path("/tmp/sham_pro_body")
shutil.rmtree(out, ignore_errors=True)
out.mkdir(parents=True)
GGUF = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--gguf=")), "")
if GGUF:
    # Owner 2026-12-10: the Oracle box decodes the body through llama.cpp (app.py SHAM_BODY_GGUF). The file is written HERE from this same Sham-class body (sham_gguf.write_gguf),
    # quantised, and must agree with the PyTorch body (agreement_verdict, 6 prompts) before it ships next to final_merged.pt; the box never builds one.
    import sham_gguf                                           # noqa: E402
    shutil.rmtree(Path.home() / ".cache" / "huggingface" / "hub", ignore_errors=True)     # the donor's files are no longer read: room for the f16 file
    t4 = time.time()
    gpath = out / f"sham_body.{GGUF}.gguf"
    first = Path("/tmp/sham_body.f16.gguf")
    sham_gguf.write_gguf(model, first, "f16")
    sham_gguf.quantize_gguf(first, gpath, GGUF)
    first.unlink()
    fm = sham_gguf.LlamaCppModel(gpath, n_ctx=2048, threads=os.cpu_count() or 4)
    g = torch.Generator().manual_seed(0)
    pairs = []
    for _ in range(6):
        ids = torch.randint(4, 30000, (1, 32), generator=g)
        with torch.no_grad():
            pairs.append((model(ids)[0][0, -1].float(), fm(ids)[0][0, -1].float()))
    ok, agree, why = sham_gguf.agreement_verdict(GGUF, pairs)
    print(f"BODY | gguf | {gpath.name} {gpath.stat().st_size >> 20} MiB in {time.time() - t4:.0f}s | agrees with PyTorch on {agree}/6 ({why}) | {'OK' if ok else 'REFUSED'}", flush=True)
    fm.llm.close()
    del fm
    if not ok:
        gpath.unlink()
    else:
        for th in (2, os.cpu_count() or 4):
            fm2 = sham_gguf.LlamaCppModel(gpath, n_ctx=4096, threads=th, reuse_prefix=True)
            sham_gguf._FAST[(id(model), "prebuilt")] = fm2
            for p in ("مرحبا", "كم يساوي 17 × 23؟", "من أنت؟"):
                t3 = time.time()
                a = studio_generate(model, tok, p, max_new_tokens=40, search_fn=None)
                k = max(1, len(tok.encode(a)))
                print(f"BODY | gguf-answer {th} threads | [{p}] {k} tokens in {time.time() - t3:.1f}s -> {a[:90]!r}", flush=True)
            fm2.llm.close()
        sham_gguf._FAST.clear()
if LINEAGE_STEP is not None:
    # only the llama.cpp file and its stamp: the checkpoint itself stays in the lineage dataset the notebooks write
    if not any(out.glob("sham_body*.gguf")):
        print("BODY | lineage gguf refused or not built: nothing published", flush=True)
        sys.exit(1)
    (out / "body_info.json").write_text(json.dumps({"source": donor.split(":", 1)[1], "lineage_step": LINEAGE_STEP, "gguf": next(f.name for f in out.glob("sham_body*.gguf"))}))
    print("BODY | folder | " + ", ".join(f"{p.name} {p.stat().st_size / 1e6:.0f}MB" for p in sorted(out.iterdir())), flush=True)
    if publish:
        from sham_inputs import publish_dataset                # noqa: E402
        print(f"BODY | published | {publish_dataset(out, dataset, f'llama.cpp file of {donor} at step {LINEAGE_STEP}')}", flush=True)
    sys.exit(0)
tok.save(str(out / "sham_small_tokenizer.json"))
save_checkpoint(out / "final_merged.pt", model, 0, extra={"native_tokenizer": True, "donor": donor, **stamp(tok)})
del model
import gc
gc.collect()
from sham_inputs import fetch_dataset                          # noqa: E402
for ds, names in (("sham-image-tokenizer-v2-checkpoint", ("image_tokenizer.pt",)), ("sham-audio-tokenizer-v2-checkpoint", ("audio_tokenizer.pt",)), ("sham-motion-tokenizer-checkpoint", ("motion_tokenizer.pt",))):
    root = fetch_dataset(ds)
    for name in names:
        src = next(iter(sorted(Path(root).rglob(name))), None) if root else None
        if src:
            shutil.copy2(src, out / name)
        else:
            print(f"BODY | warning | {name} not found in {ds}", flush=True)
(out / "body_info.json").write_text(json.dumps({"donor": donor, "parameters": n, "dtype": "bfloat16", "d_model": 0, "gguf": next((f.name for f in out.glob("sham_body*.gguf")), "")}))
print("BODY | folder | " + ", ".join(f"{p.name} {p.stat().st_size / 1e6:.0f}MB" for p in sorted(out.iterdir())), flush=True)
# the folder must load exactly as the host will load it
import serve                                                   # noqa: E402
serve.load_model(checkpoint_path=str(out / "final_merged.pt"), tokenizer_path=str(out / "sham_small_tokenizer.json"))
print(f"BODY | loaded like the host | {serve._state.get('source')} | tokenizer check {serve._state.get('tokenizer_check')}", flush=True)
if publish:
    from sham_inputs import publish_dataset                    # noqa: E402
    slug = publish_dataset(out, dataset, f"{donor} body in Sham's class (bf16), candidate")
    print(f"BODY | published | {slug}", flush=True)
