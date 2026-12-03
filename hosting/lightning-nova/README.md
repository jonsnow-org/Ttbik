# Nova on Lightning AI — separate CPU host

Nova is an independent model service. It never shares its endpoint, bearer token, process, workspace, or runtime assets with Sham Pro, Sham 1, or Nova 2.

## New Lightning workspaces are mandatory

Create or identify two **new, already-existing CPU Studios** in the Lightning account:

- `NOVA_LIGHTNING_STUDIO`: Nova only.
- `SHAM_PRO_LIGHTNING_STUDIO`: Sham Pro only.

The names must be different. Neither may point to either retired workspace:

- `fantastic-bronze-a104f`
- `nova-small-training`

These two old workspaces are legacy training projects and are not deployment targets. This repository will neither delete them nor reuse their contents.

Each model requires its own CPU Studio (4 vCPU / about 16 GB RAM). Do not colocate both full models on one 15–16 GB machine. No deployment workflow creates or upgrades a Studio automatically.

## Nova runtime

- Public port: 7860 with mandatory Bearer authentication.
- Body: `unsloth/Qwen3.5-9B-GGUF`, `Qwen3.5-9B-Q4_K_M.gguf`.
- Vision: matching `mmproj-F16.gguf`.
- ModelScope CN source: `42ailab/Qwen3.5-9B-GGUF`, with both files pinned by SHA-256.
- Model cache: `$HOME/nova-lightning/models` on the Nova Studio's persistent home.
- The two public files are downloaded directly from ModelScope CN with SHA-256 verification.

From a clean Ttbik checkout on the new Nova Studio, run:

```bash
bash hosting/lightning-nova/deploy_inside_studio.sh
```

The script uses the Studio's own authenticated Lightning SDK session. It checks CPU, disk, authentication, vision-file integrity and protected processes; it never kills a running process or overwrites another model. It prints the owner-only Athar commands after a successful live status check:

- `/secret AI_NOVA_LIGHTNING_TOKEN <token>`
- `/secret AI_NOVA_LIGHTNING_URLS <https-port-url>`

Do not paste the token into chat or commit it.

## External GitHub Actions path

The external recovery workflow is manual-dispatch only and remains guarded. It requires all of the following:

- `NOVA_LIGHTNING_STUDIO` and `SHAM_PRO_LIGHTNING_STUDIO` repository variables, naming two different new Studios.
- `NOVA_LIGHTNING_CI_AUTH_READY=1` only after the Lightning Programmatic Login pair is verified.
- GitHub secrets `LIGHTNING_USER_ID`, `LIGHTNING_API_KEY`, and the separate `NOVA_LIGHTNING_API_TOKEN`.

The workflow does not use `MODELSCOPE_TOKEN` for Nova authentication. It does not run a 15-minute keep-alive schedule and does not target either legacy Studio.

## Application routing

After Nova reports `phase=ready` with the exact Qwen model and vision enabled, save its printed URL and bearer token in the private Athar secrets registry. The app reads:

- `AI_NOVA_LIGHTNING_TOKEN`
- `AI_NOVA_LIGHTNING_URLS`

Nova 2 continues to use its own independent `NOVA2_STUDIO_URLS` route and token. Sham Pro uses its own service, URL and token.

## Availability and recovery

The free CPU Studio may sleep or restart. Keep the default sleep policy; do not purchase a larger machine or shared storage as part of this workflow. A model is considered restored only after its authenticated health check and bot/app smoke tests pass.
