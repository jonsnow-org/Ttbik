# Lightning model deployment — Nova and Sham Pro are independent

## Nova
Run `bash hosting/lightning-nova/deploy_inside_studio.sh` inside the existing authenticated Lightning Studio. It uses the Studio's built-in SDK login, CPU only, the pinned public Qwen3.5-9B GGUF + vision file, an independent Bearer token, and port 7860. It refuses to overwrite another model process. It does not change Vercel or production routes.

The script prints two owner-only Athar bot commands:
- `/secret AI_NOVA_LIGHTNING_TOKEN <token>`
- `/secret AI_NOVA_LIGHTNING_URLS <https-port-url>`

Do not paste the token in ChatGPT. The token is also stored mode 600 in `$HOME/nova-lightning/nova.token`.

## Sham Pro
Run `bash hosting/sham-pro-lightning/deploy_inside_studio.sh` only after the exact `sham2_heads.pt` file is available. The script reads the current Kaggle Sham v2 body and its separately trained image/audio v2 tokenizers, but it refuses to start without the identity/T-LDM head. The head's recorded source is the private ModelScope repo `novaai2026/sham2-tldm-head` (international mirror `Jonjithup/sham2-tldm-head`); the audit found no Kaggle or public Hugging Face copy. It never uses the old `sham-merged-checkpoint`, never uses Sham 1 files, and never falls back to ModelScope or a different head.

## One free Studio resource constraint

The owner approved one active free Studio, `fantastic-bronze-a104f`, for both model
services. Nova uses authenticated port 7860 and Sham Pro authenticated port 7861, with
different tokens and separate asset directories. The old `nova-small-training` Studio
remains retired.

The free Studio is 4 CPU / about 16 GiB RAM. Nova's 9B GGUF and Sham Pro's 7 GiB PyTorch
body are both large. **Do not assume both servers fit in RAM simultaneously.** The
current process guards prevent either model from starting on top of the other; preserve
them until the live inventory proves otherwise. If the second service fails its available
RAM gate, leave the first process and all checkpoints untouched. No paid machine,
extra Studio, or paid storage is permitted.
