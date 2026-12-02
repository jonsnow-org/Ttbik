# Nova on Lightning AI — free CPU recovery host

This is a separate Nova runtime. It does not share a route with Sham Pro, does not use ModelScope, and does not reuse either paused Hugging Face media Space.

## Runtime

- Existing owner Studio: `fantastic-bronze-a104f`
- Teamspace: `jonsnowx1r-lab-org/document-intelligence-upgrade-project`
- Machine: the account's free CPU tier (4 CPU cores / 16 GB RAM)
- Public port: 7860, with Gradio `auth_dependency` enforcing the Nova Bearer credential
- Body: `unsloth/Qwen3.5-9B-GGUF`, `Qwen3.5-9B-Q4_K_M.gguf`
- Vision: `mmproj-F16.gguf`
- Hugging Face revision: `3885219b6810b007914f3a7950a8d1b469d598a5` (public Apache-2.0 repository)
- Model assets are stored under `$HOME/nova-lightning/models` on the Studio's persistent disk.

The model and vision file are downloaded from Hugging Face at a pinned revision. Both local paths are passed explicitly to `app.py`; this avoids importing the ModelScope downloader. No training credentials are copied to the Studio.

## Required GitHub Actions secrets

- `LIGHTNING_API_KEY`: a current Lightning Service Account key beginning with `lit_sa_`. Legacy user UUID keys, legacy organization `sk-lit-` keys, and older session tokens are not accepted by the current SDK.
- Existing GitHub secret `MODELSCOPE_TOKEN`: passed as `NOVA_LIGHTNING_API_TOKEN` and used only as the shared Bearer credential between the existing Vercel model client and this new endpoint. The deployment script does not call ModelScope or expose this credential to the model process as a ModelScope token. It is transferred transiently to the Studio and is deleted immediately after each control command.

Do not pass `LIGHTNING_AUTH_TOKEN` alongside the service-account key: current SDK credential precedence prefers the session token and an expired token can shadow a valid key.

The Studio host has no ModelScope account dependency. The public model download requires no Hugging Face token.

## Run and recovery

`ai-system/lightning/nova_deploy.py` starts the existing Studio on CPU when stopped, disables inactivity auto-sleep, exposes port 7860 and starts or checks the server. It refuses to overwrite an active training/media process or terminate another service.

Lightning's free CPU Studio restarts every four hours. The scheduled GitHub Actions keep-alive (15-minute interval) must be merged to the repository's default branch to re-start the host after that reset. The model files remain in the Studio home, which Lightning documents as persistent across sleep/restarts; we do not upload the weights to the separately billed shared Teamspace Drive. The scheduled workflow can be enabled after the first live test; scheduled GitHub workflows run from the default branch, so its checkout explicitly points to `recovery/lightning-cpu-nova`.

## Rollback

The production route will be switched with the Vercel environment variable `NOVA2_STUDIO_URLS`. Remove that variable to return to the previous configured route. No existing `OPEN_CODER_STUDIO_URL(S)`, ModelScope credentials, media routes or Sham routes are changed by this recovery host.
