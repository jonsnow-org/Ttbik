# Lightning model deployment — Nova and Sham Pro are independent

## Nova
Run `bash hosting/lightning-nova/deploy_inside_studio.sh` inside the existing authenticated Lightning Studio. It uses the Studio's built-in SDK login, CPU only, the pinned public Qwen3.5-9B GGUF + vision file, an independent Bearer token, and port 7860. It refuses to overwrite another model process. It does not change Vercel or production routes.

The script prints two owner-only Athar bot commands:
- `/secret AI_NOVA_LIGHTNING_TOKEN <token>`
- `/secret AI_NOVA_LIGHTNING_URLS <https-port-url>`

Do not paste the token in ChatGPT. The token is also stored mode 600 in `$HOME/nova-lightning/nova.token`.

## Sham Pro
Run `bash hosting/sham-pro-lightning/deploy_inside_studio.sh` only after the exact `sham2_heads.pt` file is available. The script reads the current Kaggle Sham v2 body and its separately trained image/audio v2 tokenizers, but it refuses to start without the identity/T-LDM head. The head's recorded source is the private ModelScope repo `novaai2026/sham2-tldm-head` (international mirror `Jonjithup/sham2-tldm-head`); the audit found no Kaggle or public Hugging Face copy. It never uses the old `sham-merged-checkpoint`, never uses Sham 1 files, and never falls back to ModelScope or a different head.

## Resource constraint
The current Lightning Studio is 4 CPU / about 15 GiB RAM. Nova's 9B GGUF and Sham Pro's 7 GiB PyTorch body are large. Both scripts refuse to stop another service or training process; do not assume both full models can remain resident simultaneously on this one CPU Studio. Expose one server at a time unless separate Lightning compute is assigned.
