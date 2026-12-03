# Sham Pro + Nova on the one free Lightning Studio

Everything here runs **inside** the already-running Lightning Studio. It needs no API key and no
GitHub Actions runner: the Studio's own `lightning login` session is the credential.

That is the access route. Lightning revoked every account key on 2026-10-16 and its keys page now
offers only an interactive login, so a CI job cannot authenticate. A script that runs in the Studio's
terminal can.

## What is deployed where

| Model | Port | Assets | Route |
|---|---|---|---|
| Nova | 7860 | pinned `Qwen3.5-9B-Q4_K_M` + `mmproj-F16` | `AI_NOVA_LIGHTNING_TOKEN` / `AI_NOVA_LIGHTNING_URLS` |
| Sham Pro | 7861 | `final_merged.pt` + tokenizer + both media codecs | `AI_SHAM_V2_LIGHTNING_TOKEN` / `AI_SHAM_V2_LIGHTNING_URL` |

They share only the free Studio `fantastic-bronze-a104f` (4 vCPU / 16 GB). Ports, tokens, processes,
asset directories and logs are separate and neither launcher stops the other.

Sham 1 is **not** here. It stays on the Chinese ModelScope Studio (`novaai2026/sham-v1-server`) and its
own route in `src/lib/shamStudio.ts` (`SHAM_V1_URL` / `SHAM_V1_TOKEN`).

## Order of work in the Studio

```bash
cd ~/Ttbik && git pull            # or clone the repository once
bash hosting/lightning-one-studio/cleanup_leftovers.sh          # dry run: prints what would go
bash hosting/lightning-one-studio/cleanup_leftovers.sh --yes    # delete the training-notebook debris
bash hosting/lightning-one-studio/publish_both.sh
```

`publish_both.sh` starts Nova first (the smaller model), then Sham Pro behind its live memory gate.
If there is not enough RAM for the second body it says so and leaves the first one serving; it never
kills a process.

`publish_both.sh --core-only` skips Nova and only starts Sham Pro.

## Sham Pro "core" vs "full"

The full seven-gate path is `hosting/sham-pro-lightning/publish_full_pro.sh` and still requires the
identity/T-LDM head and the trained motion rows. Those are trained assets, not deployment steps, and
they are what has kept Sham Pro dark.

`start_sham_pro_core.sh` starts the same app from the four canonical assets that exist
(`final_merged.pt`, `sham_small_tokenizer.json`, `image_tokenizer.pt`, `audio_tokenizer.pt`) with
`SHAM_PRO_REQUIRE_FULL` unset. The service reports `identity_lora` / `tldm` / `motion_rows` honestly in
its status, so the app can show what is unavailable instead of pretending. Once the head and motion
rows exist, run the full pipeline and the strict gates apply again.

## The two Studios

The free plan allows one **active** free CPU Studio. The second Studio cannot be deleted through the
API — only from the Lightning panel (Settings → Studios → Delete). Leaving it asleep is enough: it
does not use the one-active slot, and nothing here starts it. `cleanup_leftovers.sh` never touches a
Studio; it only removes notebook and checkpoint debris inside the home directory of the Studio you
are currently in.
