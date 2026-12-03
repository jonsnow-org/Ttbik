# Sham Pro on Lightning AI

This is the **Sham v2 / Sham Pro** deployment path. It is not Sham 1, not Nova, and not Nova 2.
All serving and T-LDM/motion-row training in this directory run **local-only on the dedicated Lightning Studio**. ModelScope is not an inference, checkpoint, or publication fallback.

## Required Studio

Use a dedicated Lightning CPU Studio for Sham Pro. Do not colocate the full Sham Pro server with Nova's 9B server on the same 15 GiB CPU machine. The scripts refuse to start a second model server or terminate an existing training process.

The local asset directory defaults to `~/sham-pro-lightning/assets`. It must contain:

- `final_merged.pt` — Sham v2 body, not the old Sham 1 checkpoint
- `sham_small_tokenizer.json`
- `image_tokenizer.pt`
- `audio_tokenizer.pt`
- `sham2_heads.pt` — trained T-LDM + identity LoRA head
- `motion_tokenizer.pt` — trained motion codec
- `motion_rows.pt` — gated rows fingerprinted for this exact body and motion tokenizer

## One-command, resumable provisioning

Use the dedicated Sham Pro Lightning Studio (not Nova's Studio), from a clean Ttbik checkout. The orchestrator stages the audited v2 body, trains the identity/T-LDM head, trains the native motion tokenizer on real clips, trains motion rows for that exact body/tokenizer, and deploys only after every gate passes:

```bash
bash hosting/sham-pro-lightning/publish_full_pro.sh
```

The command is safe to rerun after Lightning's periodic Studio recycle. It reuses staged body/tokenizers and a gated T-LDM head, resumes an interrupted motion-codec checkpoint from `~/sham-pro-lightning/training`, and skips motion rows only when their held-out gate and stored motion-tokenizer SHA still match the current codec. If the codec changes, stale rows are removed and retrained. It never reads `~/sham` or `~/sham_factory`.

The pipeline requires Kaggle credentials configured privately in the Studio because the audited body and image/audio tokenizers are staged from the existing Kaggle checkpoint datasets, and real Kinetics video clips are used for motion training. No Kaggle or ModelScope secret is printed. All serving assets, logs, ledgers, training checkpoints and local artifacts stay under `~/sham-pro-lightning/`.

The local video codec must beat the copy-previous-frame slideshow baseline. Motion rows must beat both their untrained held-out NLL and the unigram baseline and carry the exact current motion-tokenizer SHA. The deployer verifies all seven assets, identity LoRA, T-LDM and native-video readiness before it exposes port 7861.

If a stage fails, the script stops there and leaves its files/logs intact. After correcting the reported prerequisite, run the same command again; do not start another model process beside an active one.

## Runtime registry

Save the values printed by the deploy script in the private Athar secrets registry:

- `AI_SHAM_V2_LIGHTNING_URL`
- `AI_SHAM_V2_LIGHTNING_TOKEN`

The application route, desktop tools, media status, warm-up checks, and model availability checks use these exact Sham Pro values. They never borrow Sham 1's URL/token or Nova's service.

## Safety gates

- No ModelScope calls in local-only serving or Sham Pro T-LDM/motion-codec/motion-row training.
- No old `~/sham` or `~/sham_factory` directories are read by the deployment script.
- No Sham 1 checkpoint/head is substituted.
- No untrained motion rows or stale tokenizer/body fingerprint is accepted.
- No production URL is changed until the live status reports `ready` with identity, T-LDM, motion tokenizer, and trained motion rows.
