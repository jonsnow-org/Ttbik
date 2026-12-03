# Sham Pro on Lightning

This is the full Sham Pro deployment path, not the old Sham 1 folder.

## Required, lineage-matched assets

- `final_merged.pt` and `sham_small_tokenizer.json` from Kaggle `jonsnowjonsnow/sham-v2-checkpoint`
- `image_tokenizer.pt` from `jonsnowjonsnow/sham-image-tokenizer-v2-checkpoint`
- `audio_tokenizer.pt` from `jonsnowjonsnow/sham-audio-tokenizer-v2-checkpoint`
- `sham2_heads.pt` from the Pro head repo, containing the Pro identity LoRA and T-LDM heads
- `motion_tokenizer.pt` and `motion_rows.pt` from the canonical Sham v2 ModelScope body lineage; the rows are valid only for the exact body checkpoint and tokenizer and are checked at load time

The read-only Kaggle audit verified the first four body/media files only up to the audio tokenizer. It did **not** verify the T-LDM head or native-video assets. The documented private sources for these are ModelScope:
- `novaai2026/sham2-tldm-head` (international mirror `Jonjithup/sham2-tldm-head`)
- `novaai2026/sham-v2` for the body-lineage motion tokenizer and rows

The public Kaggle audit returned no valid T-LDM head or native-video replacement, and public Hugging Face search found no mirror. The archived `sham-v2-motion-tokenizer-checkpoint` and old `sham-merged-checkpoint` are not valid substitutes. The deployer fails closed until all seven exact assets are present. It never substitutes Sham 1.

## Local-only runtime

The deployer uses:
- `SHAM_LOCAL_MODEL_DIR`
- `SHAM_TLDM_CKPT`
- `SHAM_TLDM_LOCAL_ONLY=1`
- `SHAM_MOTION_TOKENIZER_PATH`
- `SHAM_TLDM=1`
- `SHAM_PRO_REQUIRE_FULL=1`
- `SHAM_LIGHTNING_REQUIRE_AUTH=1`

When full-Pro mode is enabled, the application refuses to report READY unless the identity LoRA/T-LDM head loads and the native motion tokenizer plus matching trained motion rows are active. No slideshow or untrained motion fallback is accepted.

The deployment uses a separate Bearer token and port 7861. It never changes Nova, Sham 1, production routes or ModelScope settings.
