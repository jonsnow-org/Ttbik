# Sham Pro on Lightning

This is the full Pro deployment path, not the old Sham 1 folder.

Required local files:
- `final_merged.pt` and `sham_small_tokenizer.json` from Kaggle `jonsnowjonsnow/sham-v2-checkpoint`
- `image_tokenizer.pt` from `jonsnowjonsnow/sham-image-tokenizer-v2-checkpoint`
- `audio_tokenizer.pt` from `jonsnowjonsnow/sham-audio-tokenizer-v2-checkpoint`
- `sham2_heads.pt` from the Pro head repository, containing `identity_lora` and the T-LDM heads.

The first three sources were verified in the read-only Kaggle audit. The fourth asset is private ModelScope; the Kaggle audit and public Hugging Face search did not find a mirror. The deployer fails closed until that exact file is provided. It does not substitute any Sham 1 checkpoint/head.

The application uses local-only settings:
`SHAM_LOCAL_MODEL_DIR`, `SHAM_TLDM_CKPT`, `SHAM_TLDM_LOCAL_ONLY=1`, `SHAM_TLDM=1`, `SHAM_PRO_REQUIRE_FULL=1`, `SHAM_LIGHTNING_REQUIRE_AUTH=1`.
