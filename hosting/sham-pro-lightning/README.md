# Sham Pro on Lightning AI

This directory is the **Sham v2 / Sham Pro** deployment path. It is not Sham 1, not Nova, and not Nova 2. The full service shares the owner-approved free Studio `fantastic-bronze-a104f` with Nova but remains a separate service on port 7861, with its own assets, process, bearer token and application route.

The workflow does not read or delete legacy folders until the read-only inventory classifies them. The old `nova-small-training` Studio remains forbidden. The owner approved reusing `fantastic-bronze-a104f`; only the exact obsolete files confirmed by inventory may be removed. ModelScope CN is the source of approved Sham Pro assets; Sham 1 assets are never substituted.

## Required clean workspace

Use the one owner-approved free CPU Studio `fantastic-bronze-a104f`. The shared-mode deployment pins both model identities to that exact existing Studio; it does not create another Studio:

- `SHAM_PRO_LIGHTNING_STUDIO`: the current Sham Pro Studio name.
- `NOVA_LIGHTNING_STUDIO` and `SHAM_PRO_LIGHTNING_STUDIO`: both are set to `fantastic-bronze-a104f` only when shared mode is explicitly enabled.

Every launch command verifies its actual Studio identity against the fixed shared-mode allowlist and refuses every other legacy target. Do not reuse any retired training workspace. The local assets and resumable work area are:

- `~/sham-pro-lightning/assets`
- `~/sham-pro-lightning/training`

Nova and Sham Pro use the same free Studio but separate ports (7860 and 7861), processes, files and tokens. Do not start the second full model until the live memory gate confirms capacity; neither launcher may kill the other process.

## Full resumable pipeline

From a clean Ttbik checkout in the new Sham Pro Studio, configure Kaggle credentials privately only when the canonical v2 body must be staged, then run:

```bash
bash hosting/sham-pro-lightning/publish_full_pro.sh
```

The orchestrator executes seven ordered stages and can resume them after Lightning's CPU Studio recycle:

1. Stage the audited Sham v2 body (`final_merged.pt`) and matching text tokenizer.
2. Resume or train Sham Pro's own full-size v2 image and audio tokenizers on real media. It requires nonzero training progress and rejects small or missing files.
3. Run the frozen-body media stage using the exact local v2 body and matching image/audio codecs. It publishes the updated body only after held-out text, tools, and all four image/audio cross-modal link gates pass. It writes `media_stage_report.json` with SHA-256 fingerprints for the final body and both codecs.
4. Train/resume the Sham Pro identity LoRA + T-LDM head against that exact gated body. The head's body fingerprint must match the media report.
5. Train/resume a native motion tokenizer on real clips. It must beat the copy-previous-frame slideshow baseline.
6. Train/resume motion rows tied to the exact body and current motion tokenizer. The held-out NLL gate and tokenizer fingerprint must pass.
7. Verify all seven assets, provenance, identity/T-LDM state and native-video readiness; only then launch the authenticated service on port 7861.

The seven serving assets are `final_merged.pt`, `sham_small_tokenizer.json`, `image_tokenizer.pt`, `audio_tokenizer.pt`, `sham2_heads.pt`, `motion_tokenizer.pt`, and `motion_rows.pt`. Missing or stale assets block deployment. No Sham 1 checkpoint, media codec, model endpoint, or token is used as a fallback.

Each stage writes checkpoints and progress under the dedicated `~/sham-pro-lightning/` workspace. Re-running the same command is the recovery path; do not launch a second trainer or delete its checkpoints.

## Runtime registry

After the authenticated port 7861 status reports `ready`, identity LoRA + T-LDM active, native motion tokenizer ready and trained motion rows accepted, the script prints these owner-only Athar commands:

- `/secret AI_SHAM_V2_LIGHTNING_TOKEN <token>`
- `/secret AI_SHAM_V2_LIGHTNING_URL <https-port-url>`

Store these values in the private Athar secret registry. Never paste the token into chat or commit it.

The application route, desktop tools, media status, warm-up checks and model availability checks use these separate Sham Pro values. Sham 1's URL/token and Nova's URL/token remain independent.

## Resource gates

The pipeline uses CPU only and requires x86_64, at least four CPU cores, 10 GiB available RAM and 20 GiB free disk before training. It shares the one free active Studio with Nova on a separate port. The two model processes are not assumed to fit simultaneously; the live memory gate decides, and no running process is killed to make room. Keep the default four-hour recycle behavior and resume checkpoints. Do not buy compute or storage.

A successful GitHub CI run is not a model deployment. Sham Pro is restored only after all gates pass, the live authenticated status is healthy, and the mini-app/bot smoke tests succeed.


## External, free CPU orchestration

The guarded workflow `.github/workflows/lightning-sham-pro-cpu.yml` controls only the
already-existing Studio named by `SHAM_PRO_LIGHTNING_STUDIO`. It uses the Lightning
Programmatic Login pair from GitHub secrets and transfers `MODELSCOPE_TOKEN` through
a mode-0600 temporary file which is deleted inside the Studio before provisioning
starts. All model downloads, training, and serving remain on the user's Lightning
CPU Studio; the GitHub runner is only a control plane.

Required repository variables:
- `NOVA_LIGHTNING_STUDIO` and `SHAM_PRO_LIGHTNING_STUDIO`: distinct, new Studio names.
- `SHAM_PRO_LIGHTNING_CI_AUTH_READY=1`: set only after the Lightning API key pair is known to be valid.

Required repository secrets:
- `LIGHTNING_USER_ID`
- `LIGHTNING_API_KEY`
- `MODELSCOPE_TOKEN`

The workflow never creates a Studio, never selects a GPU or paid machine, and rejects
both retired workspaces. It leaves any existing Studio processes untouched. The
pipeline log and generated bearer token stay inside the private Studio home; the
token is not printed to public GitHub Actions logs.
