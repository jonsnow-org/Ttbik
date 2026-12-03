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

## Staging and training order

Run these from a clean Ttbik checkout in the dedicated Studio:

1. Stage the audited Sham v2 body and image/audio tokenizer artifacts from their existing Kaggle checkpoint datasets (not ModelScope):

   ```bash
   bash hosting/sham-pro-lightning/prepare_assets.sh
   ```

2. Train the Sham Pro T-LDM/identity head locally on the Lightning CPU. The trainer reads the staged local body, keeps it frozen, applies the held-out gates, and copies a passing head into the asset directory. It does not publish to ModelScope:

   ```bash
   bash hosting/sham-pro-lightning/train_tldm_local.sh
   ```

3. Train the native motion tokenizer on real clips. This job stages its result directly into the local assets directory; its Kaggle checkpoint publication remains a resumable backup, not a serving dependency:

   ```bash
   SHAM_LIGHTNING_LOCAL_ONLY=1 SHAM_LOCAL_MODEL_DIR="$HOME/sham-pro-lightning/assets" SHAM_FACTORY_DIR="$HOME/sham-pro-lightning/training" SHAM_FETCH_ROOT="$HOME/sham-pro-lightning/training/inputs" SHAM_MOTION_HOURS=3 python -u ai-system/lightning/motion_job.py
   ```

4. Train Sham Pro's motion-token rows against the exact staged body and motion tokenizer. The held-out NLL gate must pass before `motion_rows.pt` is saved:

   ```bash
   bash hosting/sham-pro-lightning/train_motion_rows_local.sh
   ```

5. Deploy only after all seven files exist and pass the manifest/status checks:

   ```bash
   bash hosting/sham-pro-lightning/deploy_inside_studio.sh
   ```

The deploy script exposes port 7861, requires Bearer authentication, sets `SHAM_LIGHTNING_LOCAL_ONLY=1` and `SHAM_TLDM_LOCAL_ONLY=1`, and verifies identity LoRA, T-LDM head, motion tokenizer, and trained motion rows before it prints the endpoint and private token command.

## Runtime registry

Save the values printed by the deploy script in the private Athar secrets registry:

- `AI_SHAM_V2_LIGHTNING_URL`
- `AI_SHAM_V2_LIGHTNING_TOKEN`

The application route, desktop tools, media status, warm-up checks, and model availability checks use these exact Sham Pro values. They never borrow Sham 1's URL/token or Nova's service.

## Safety gates

- No ModelScope calls in local-only serving or Sham Pro T-LDM/motion-row training.
- No old `~/sham` or `~/sham_factory` directories are read by the deployment script.
- No Sham 1 checkpoint/head is substituted.
- No untrained motion rows or stale tokenizer/body fingerprint is accepted.
- No production URL is changed until the live status reports `ready` with identity, T-LDM, motion tokenizer, and trained motion rows.
