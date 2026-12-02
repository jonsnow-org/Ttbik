# Sham v2 local CPU recovery mode

This is a separate, opt-in host path for the Kaggle checkpoint. It does not modify the existing ModelScope Studio deployment or the Nova route.

## Required recovered files

Place these exact files in a persistent directory named `model`:

- `final_merged.pt` — the 7,009,863,471-byte Sham v2 checkpoint from Kaggle dataset `jonsnowjonsnow/sham-v2-checkpoint`.
- `sham_small_tokenizer.json` — the matching tokenizer from the same dataset.

The 658 MB `sham-merged-checkpoint` is the older Sham lineage and is not a substitute for the v2 body.

An optional `sham2_heads.pt` or `head_and_adapters.pt` can be placed in the same directory. Those files carry the distinct Sham Pro identity LoRA/T-LDM heads. The body-only server explicitly reports when they are absent; it does not pretend that ordinary v2 chat is the complete Pro feature set and it never falls back to Sham v1.

## Start directly in a persistent CPU Studio

Install the dependencies from `requirements.local.txt` in the Studio environment, then run:

```bash
SHAM_LOCAL_DATA_DIR="$HOME/persistent" bash hosting/sham-v2/run-local.sh
```

The directory `$HOME/persistent/model` must contain the two required files. Set `SHAM_LOCAL_API_TOKEN` in the Studio's secret/environment settings to a random value of at least 32 characters. Keep that value private. The script stages the same Sham v2 Gradio app and starts it with `SHAM_LOCAL_MODEL_DIR`. In this mode the model downloader returns the local directory before importing either ModelScope package. The Gradio API rejects requests without the matching `Authorization: Bearer ...` header. The knowledge bank is disabled, and the GGUF build is off by default until free disk/RAM have been measured.

## Container

Build with `hosting/sham-v2/build-local.sh`, then run with a persistent volume mounted at `/data`. Keep the recovered model at `/data/model`.

```bash
docker run -d --name sham-v2-local --restart unless-stopped \
  -p 7860:7860 -v /path/to/persistent-data:/data \
  --memory 15g --cpus 2 sham-v2:local-cpu
```

No ModelScope credential is required or read by this mode. The local Bearer secret is separate from ModelScope and must also be configured as `SHAM_LOCAL_STUDIO_TOKEN` in the web app's server environment before the endpoint can be added to `SHAM_V2_URL`.

## Current recovery evidence

The Kaggle read-only audit confirmed the main checkpoint and tokenizer. The checkpoint history reports step 112, CPU, Qwen/Qwen3-1.7B and the tool-evaluation improvement recorded in the main recovery report. The separate candidate checkpoint, motion-tokenizer dataset and Sham Pro head have not yet been verified as accessible. Do not enable the T-LDM head path until the real head file has been restored and its shapes pass the existing loader validation.
