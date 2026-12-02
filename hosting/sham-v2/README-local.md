# Sham v2 local CPU recovery mode

This is a separate, opt-in host path for the Kaggle checkpoint. It does not modify the existing ModelScope Studio deployment or the Nova route.

## What is recoverable now

Kaggle's read-only inventory confirmed these files in `jonsnowjonsnow/sham-v2-checkpoint`:

- `final_merged.pt` — 7,009,863,471 bytes.
- `sham_small_tokenizer.json` — 11,422,654 bytes.
- `v2_history.json` — records CPU training at step 112 using Qwen/Qwen3-1.7B.

The older `sham-merged-checkpoint` (658 MB) is a different Sham lineage and is not a substitute for the v2 body.

An optional `sham2_heads.pt` or `head_and_adapters.pt` can be placed in the same directory. Those files carry the distinct Sham Pro identity LoRA/T-LDM heads. Those heads have not yet been found in an accessible backup. Until restored, this host serves the recovered v2 body only, reports the missing head, disables T-LDM, and never falls back to Sham v1.

The accessible Kaggle dataset does not contain the image/audio tokenizers. This local recovery therefore uses explicit **text-only** mode: ordinary Qwen3 chat and text/tool calls can run, while image, audio and video endpoints return a clear unavailable result. It does not create random tokenizers or claim that media or the full Pro feature set has been restored.

## Restore the body directly from Kaggle

Use a persistent drive/directory with at least 7.5 GB free. Put these values in the host's private secret store (never in Git):

- `KAGGLE_USERNAME=jonsnowjonsnow`
- `KAGGLE_API_TOKEN` — current Kaggle API token.
- `SHAM_LOCAL_MODEL_DIR` — destination directory, e.g. `$HOME/persistent/model`.

Then run:

```bash
python hosting/sham-v2/restore_kaggle_checkpoint.py
```

The restore helper uses Kaggle's Bearer API, downloads one file at a time, verifies the expected uncompressed size and SHA-256, and writes a manifest. If Kaggle returns its auto-compressed single-file ZIP variant, the helper reads the ZIP directory and streams the requested member through HTTP byte ranges; it does not keep a second 7 GB archive on local disk. An unsupported range response or unexpected archive layout is refused instead of producing a partial checkpoint.

## Start in a persistent CPU Studio

Install a CPU build of PyTorch and the local requirements:

```bash
pip install --index-url https://download.pytorch.org/whl/cpu torch
grep -v '^torch$' hosting/sham-v2/requirements.local.txt | pip install -r /dev/stdin
```

Set `SHAM_LOCAL_API_TOKEN` in the Studio's secret/environment settings to a random secret of at least 32 characters. Then run:

```bash
SHAM_LOCAL_DATA_DIR="$HOME/persistent" bash hosting/sham-v2/run-local.sh
```

The script stages the same Sham v2 Gradio app and starts it with `SHAM_LOCAL_MODEL_DIR` and `SHAM_ALLOW_TEXT_ONLY=1`. In this mode the model downloader returns the local directory before importing either ModelScope package. The Gradio API rejects requests without the matching `Authorization: Bearer ...` header. The local secret is distinct from all ModelScope and Nova credentials. The knowledge bank is disabled, and the GGUF build is off until free disk/RAM have been measured.

## Container

Build with `hosting/sham-v2/build-local.sh`, then run with a persistent volume mounted at `/data`. Keep the recovered model at `/data/model`. Store `SHAM_LOCAL_API_TOKEN` in a private env file such as `/etc/sham-v2-local.env` (mode 600) and pass it at runtime:

```bash
docker run -d --name sham-v2-local --restart unless-stopped \
  --env-file /etc/sham-v2-local.env \
  -p 7860:7860 -v /path/to/persistent-data:/data \
  --memory 15g --cpus 2 sham-v2:local-cpu
```

No ModelScope credential is required or read by this mode. The same local Bearer secret must also be configured as `SHAM_LOCAL_STUDIO_TOKEN` in the web app's server environment before an endpoint is added to `SHAM_V2_URL`. Do not route to this host before its health/status endpoint and an authenticated chat smoke test pass.

## Current limitations

The separate candidate checkpoint, image/audio media tokenizers, motion-tokenizer dataset and Sham Pro head have not yet been verified as accessible. Do not enable the T-LDM head path until the real head file is restored and its shapes pass the existing loader validation. This is a recovery package and has not yet been deployed to a live host.
