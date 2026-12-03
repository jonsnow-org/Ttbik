# Nova runtime — Lightning CPU deployment

> **Deployment source of truth:** `hosting/lightning-nova/`. This directory is still named `modelscope-coder` for import compatibility with the existing Telegram bot and job runner; its historical folder name is not the current hosting provider.

Nova is a standalone model and must run in a newly assigned CPU Lightning Studio, separate from Sham Pro and Nova 2. The two legacy Lightning workspaces `fantastic-bronze-a104f` and `nova-small-training` are old training projects and are not valid deployment targets.

## Current Nova service

| Item | Current contract |
|---|---|
| Model | `unsloth/Qwen3.5-9B-GGUF` — `Qwen3.5-9B-Q4_K_M.gguf` |
| Vision | Matching `mmproj-F16.gguf`, required for the full Nova vision path |
| Source | Public Hugging Face repository, pinned revision `3885219b6810b007914f3a7950a8d1b469d598a5` |
| Runtime | CPU-only llama.cpp `b11757` and Gradio 6.29.1 |
| Port | `7860`, Bearer authentication required |
| Storage | `$HOME/nova-lightning/models` on Nova's own Studio home |
| Router | `NOVA_STUDIO_URLS` or private Athar secret `AI_NOVA_LIGHTNING_URLS`; token `AI_NOVA_LIGHTNING_TOKEN` |

The local Lightning launcher sets both `CODER_MODEL_PATH` and `CODER_MMPROJ_PATH`, and sets `NOVA_LIGHTNING_REQUIRE_AUTH=1`. In this mode the app refuses to download a model or vision file from ModelScope if either local asset is missing. There is no ModelScope fallback and no smaller-model fallback.

## Deploy from the new Nova Studio

Clone a clean Ttbik checkout into the new Nova-only Studio, set these two exact Studio-name variables in its environment:

- `NOVA_LIGHTNING_STUDIO`: the new Nova Studio's name.
- `SHAM_PRO_LIGHTNING_STUDIO`: the distinct new Sham Pro Studio's name.

Then run:

```bash
bash hosting/lightning-nova/deploy_inside_studio.sh
```

The script verifies the current Studio identity, distinct model assignment, CPU tier, disk, repository origin, protected processes, pinned model and vision files, authenticated readiness, and port exposure. It refuses the old training workspaces and never deletes or replaces another model's files.

On success it prints owner-only Athar commands to store the separate Nova URL/token:

```text
/secret AI_NOVA_LIGHTNING_TOKEN <token>
/secret AI_NOVA_LIGHTNING_URLS <https-url>
```

Never paste the token into chat or commit it.

## ModelScope-era implementation notes

The old `MODELS` list and snapshot downloader remain in this Python module for compatibility with archived workflows and tests only. They are not the Nova Lightning deployment path. When `NOVA_LIGHTNING_REQUIRE_AUTH=1`, missing local body or projector paths cause a hard error before any hub import/download. Do not set `OPEN_CODER_STUDIO_URL(S)` or `MODELSCOPE_API_TOKEN` to restore Nova.

Nova 2 is a separate model with its own serving URL/token and is not a Nova fallback. Sham Pro uses `hosting/sham-pro-lightning/`, port 7861, and `AI_SHAM_V2_LIGHTNING_URL` / `AI_SHAM_V2_LIGHTNING_TOKEN`.

`combined_app.py` = design only, for an account limited to one Studio: Sham + coder in one app with `coder_` api names and 1 CPU thread for the
coder. It is **not** deployed; it would replace the Studio entry file, so the owner decides first.

Bot side: `src/lib/openCoderStudio.ts` (client), `src/lib/coderAgent.ts` (tools + the only guardrail), `src/lib/coderSections.ts` (/mode,
job/detach loop), `src/app/api/coder/continue/route.ts` (next leg of a long run).

## Bot side: permissions, loops, settings

**Two tiers** (`src/lib/coderAuth.ts`, `src/lib/coderAgent.ts` → `classifyCall` / `guardCall`):

| | runs without asking | waits for ✅/❌ |
|---|---|---|
| **owner** (`SUPER_ADMIN_TELEGRAM_ID`, `TELEGRAM_ADMIN_CHAT_ID`; token `CODER_GITHUB_TOKEN`) | everything else (settings, collaborators, releases, deploy workflows, force-push to feature branches, secrets via `github_api`) | any delete; push / merge into main or the default branch; a workflow that commits/pushes |
| **user** (only their own linked token, never the owner's) | thinking, planning, reading, searching, CI checks, test-only workflows, branches, commits/pushes to feature branches, PRs, draft releases | any delete; push/merge into main/default/protected; force-push / history rewrite; deploy/publish workflows or ones that write (the workflow file is read to decide); repo settings, secrets, collaborators; publishing a release |

Per-user linking (later, Mini App): verify the user with `verifyTelegramInitData`, run the provider's OAuth/device flow, call
`saveConnection(chatId, "github", token, login)`. Stored AES-256-GCM encrypted in `coder_connections` (key `CODER_TOKEN_KEY`).

**No pause — loop recovery instead** (`src/lib/coderStall.ts`): the same action+args 3× (`CODER_STALL_REPEAT`), the same output/error 3×,
the same reasoning text 3×, or `CODER_STALL_NO_PROGRESS` (12) steps with nothing new → a reflection + new-plan step is injected; from the
2nd loop the files being worked on are re-read and the model thinks harder (thinking on, wider sampling); from the 3rd it re-plans from
scratch. A 4th identical call is not executed again (its earlier result is returned). CI polling that still shows "in progress" is waiting,
not looping (the loop waits `CODER_CI_WAIT_MS`, 20 s). Studio hiccups are retried (5×, smaller context on a job error).
Every loop is logged in `coder_stall_log` (run id, chat hash, step, pattern, level, detail) + Vercel logs `[coder-stall]`; the owner sees
the latest with `/stalls`.

**Hard ceiling**: `CODER_HARD_MAX_STEPS` (default **400** model steps per task, minimum 50) — only against runaway compute. Reaching it ends
the task with a message and a `hard_ceiling` log row; it is not a question to the user.

Env: `OPEN_CODER_STUDIO_URL` (required), `MODELSCOPE_API_TOKEN` / `OPEN_CODER_STUDIO_TOKEN`, `CODER_GITHUB_TOKEN`, `CODER_TOKEN_KEY` (for
linked user tokens), optional `CODER_HARD_MAX_STEPS`, `CODER_STALL_REPEAT`, `CODER_STALL_NO_PROGRESS`, `CODER_CI_WAIT_MS`, `CODER_HISTORY_CHARS`,
`CODER_DEFAULT_MODE`, `CODER_SELF_URL`, `OPEN_CODER_API_PREFIX`.
