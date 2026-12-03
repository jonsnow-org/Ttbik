# Nova on Lightning AI — free CPU recovery host

This is a separate Nova runtime. It does not share a route with Sham Pro, does not use ModelScope, and does not reuse either paused Hugging Face media Space.

## Runtime

- **Separate existing Nova Studio required:** set the repository variable `NOVA_LIGHTNING_STUDIO` to the exact name of a Nova-only Studio that already exists.
- The known Studio `fantastic-bronze-a104f` in `document-intelligence-upgrade-project` is reserved for Sham Pro and is explicitly rejected by the Nova deployer.
- Teamspace: `NOVA_LIGHTNING_TEAMSPACE` (defaults to `document-intelligence-upgrade-project`).
- Machine: the selected Nova Studio must use the free CPU tier (4 CPU cores / 16 GB RAM).
- Public port: 7860, with Gradio `auth_dependency` enforcing the Nova Bearer credential
- Body: `unsloth/Qwen3.5-9B-GGUF`, `Qwen3.5-9B-Q4_K_M.gguf`
- Vision: `mmproj-F16.gguf`
- Hugging Face revision: `3885219b6810b007914f3a7950a8d1b469d598a5` (public Apache-2.0 repository)
- Model assets are stored under `$HOME/nova-lightning/models` on the Studio's persistent disk.

The model and vision file are downloaded from Hugging Face at a pinned revision. Both local paths are passed explicitly to `app.py`; this avoids importing the ModelScope downloader. No training credentials are copied to the Studio.

## Authentication

Inside the Studio, Lightning documents `lightning login` and says the Studio environment is already authenticated. The same account Studio can also be managed from a browser IDE, JupyterLab or an SSH-connected local IDE.

For GitHub Actions, use the Programmatic Login credentials shown under Lightning **Global Settings → Keys → Programmatic access / Login via CLI**:
- `LIGHTNING_API_KEY`: the current account API key.
- `LIGHTNING_USER_ID`: the matching account user ID.

The SDK rejected the key currently stored in this repository with `invalid service account key`, before any Studio operation. Replace the repository secret with the current API key shown in Global Settings; keep its matching user ID. Do not set `LIGHTNING_AUTH_TOKEN` for this deployer because it takes precedence over the configured API key in the SDK. Never print, commit, or paste credentials into chat.

Existing GitHub secret `MODELSCOPE_TOKEN` is passed as `NOVA_LIGHTNING_API_TOKEN` only for the shared Bearer authentication between the existing Vercel model client and this endpoint. The deployer does not call ModelScope with it; it is transferred transiently to the Studio and deleted after each control command.

The Studio host has no ModelScope account dependency. The public model download requires no Hugging Face token.

Never set `NOVA_LIGHTNING_STUDIO=fantastic-bronze-a104f`: that exact Studio is dedicated to Sham Pro. The workflow skips Nova provisioning while the Nova-only Studio variable is empty or points at the Sham Pro Studio. The deployer also checks the target name before invoking the SDK; it never creates a replacement Studio.

## Run and recovery

`ai-system/lightning/nova_deploy.py` resolves the existing Studio, requires it to be on CPU, and leaves Lightning's default auto-sleep policy unchanged to preserve the free tier. When the Studio is awake it exposes port 7860 and starts or checks Nova. It refuses to overwrite an active training/media process or terminate another service. The free tier may sleep after inactivity, so the endpoint is not guaranteed to remain continuously available.

Lightning's free CPU Studio restarts every four hours. The scheduled GitHub Actions keep-alive (15-minute interval) must be merged to the repository's default branch to re-start the host after that reset. The model files remain in the Studio home, which Lightning documents as persistent across sleep/restarts; we do not upload the weights to the separately billed shared Teamspace Drive. The scheduled workflow can be enabled after the first live test; scheduled GitHub workflows run from the default branch, so its checkout explicitly points to `recovery/lightning-cpu-nova`.

## Rollback

The production route will be switched with the Vercel environment variable `NOVA2_STUDIO_URLS`. Remove that variable to return to the previous configured route. No existing `OPEN_CODER_STUDIO_URL(S)`, ModelScope credentials, media routes or Sham routes are changed by this recovery host.
