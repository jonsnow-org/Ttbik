# Nova on Lightning AI — new isolated CPU host

Nova is an independent model service. It never shares its endpoint, bearer token, process, workspace, or runtime assets with Sham Pro, Sham 1, or Nova 2.

## New Studio assignment

Create or identify two **new, already-existing CPU Studios** in the Lightning account and set their exact names in the Studio environment:

- `NOVA_LIGHTNING_STUDIO`: Nova only.
- `SHAM_PRO_LIGHTNING_STUDIO`: Sham Pro only.

The names must be different. Neither may point to either retired workspace: `fantastic-bronze-a104f` or `nova-small-training`. Those are old training projects and are not deployment targets. The code neither deletes nor reuses them.

Each full model requires its own CPU Studio. Do not colocate both full models on one 15–16 GB machine. The deployment scripts validate the current Studio name and CPU tier before downloading or training.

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

The script uses the Studio's own authenticated Lightning SDK session. It checks the exact new Studio, CPU tier, disk, authentication, vision-file integrity and protected processes; it never kills a running process or overwrites another model. After the authenticated live status test passes, it prints the owner-only Athar commands:

- `/secret AI_NOVA_LIGHTNING_TOKEN <token>`
- `/secret AI_NOVA_LIGHTNING_URLS <https-port-url>`

Do not paste the token into chat or commit it.

## GitHub Actions and runtime routing

The external recovery workflow is manual-dispatch only and requires two distinct non-legacy Studio variables, the verified Lightning Programmatic Login pair, and a separate `NOVA_LIGHTNING_API_TOKEN` secret. It does not use `MODELSCOPE_TOKEN` for Nova authentication, does not run a 15-minute keep-alive schedule, and does not target either legacy Studio.

After Nova reports the exact Qwen model with vision enabled, save its URL and bearer token in the private Athar secrets registry. The app reads `AI_NOVA_LIGHTNING_TOKEN` and `AI_NOVA_LIGHTNING_URLS`. Nova 2 continues using its own independent `NOVA2_STUDIO_URLS` route and token. Sham Pro uses its separate service, URL and token.

The free CPU Studio may sleep or restart. Keep the default sleep policy; do not purchase a larger machine or shared storage. A model is restored only after its authenticated health check and bot/app smoke tests pass.
