# Coder section — operations notes

## Free-compute execution policy

The task execution chain uses only compute resources that are configured as zero-cost for this public project. It must not switch to a metered provider just because an API key exists.

| Chain | Production order | Failover behavior | Cost rule |
|---|---|---|---|
| Model Studio | One owner-approved free Lightning CPU Studio, `fantastic-bronze-a104f`; Nova port 7860 and Sham Pro port 7861 | Separate bearer tokens, model pools, processes, checkpoints and health checks; the second process starts only if the live RAM gate passes | One active free CPU Studio only; no paid upgrade, no extra Studio, no ModelScope inference fallback |
| Linux task sandbox | Oracle capped runner → Light JavaScript runtime | Oracle refuses new tasks when Sham is active, memory is low, or one task box is already running; Light runs supported JS-only tasks | Oracle Always Free allocation; Light uses existing application process |
| Web search | Brave + Bing + DuckDuckGo → DuckDuckGo-lite, configured SearXNG and Wikipedia API | Failed/blocking engines cool down; backup sources are queried when primary results are inadequate | Public/free endpoints only; optional self-hosted SearXNG |

### Linux task sandbox

The Oracle runner creates one short-lived isolated Docker container per task. Production limits:
- 1 CPU core, 1 GiB RAM, no swap, 128 PIDs.
- 512 MiB /work tmpfs and 128 MiB /tmp; read-only root and no host mounts.
- One active box; 30-minute maximum lifetime.
- New work refused if SHAM_ON exists, host available memory is below 1.8 GiB (hard minimum 1.2 GiB), or the single box slot is occupied.

When Oracle cannot accept a task, the chain uses Light only. Light is QuickJS/WebAssembly in the application process: JavaScript only, 64 MB / 5 s default caps, per-task file store, no shell, npm, network or host access. It is suitable for simple scripts and text transformations, not Linux builds, npm installs, browser automation or full repository builds.

### Providers deliberately disabled

The production backend selector ignores these provider integrations even when their environment variables are present:
- Vercel Sandbox
- CodeSandbox VM forks
- GitHub Codespaces
- E2B

They use metered compute or time-/credit-limited allowances whose availability is not guaranteed for this project. The automatic runtime does not use them as backups, and the presence of a secret does not enable them. Do not add these providers to SANDBOX_BACKEND to bypass this policy.

GitHub Actions standard runners remain available for CI on this public repository. They are build/test workers, not a persistent interactive Linux sandbox and not a per-user desktop. They cannot be described as a live replacement for the Oracle task runner or the graphical desktop.

Nova and Sham Pro share the one owner-approved free Lightning CPU Studio but remain separate inference services and routes. The graphical computer remains a separate computer-only resource; it is not a model endpoint. Shell/task runners remain separate from persistent graphical sessions.

### Switches

SANDBOX_BACKEND accepts oracle, light or off. The default is oracle. Unknown and metered provider names are ignored. If Oracle is not configured, the Linux VM backend list is empty and Light is used automatically.

CODER_SANDBOX=off disables sandbox tools entirely. CODER_LIGHT=off disables the JS-only fallback. CODER_SANDBOX_TIMEOUT_MIN is capped to 30 minutes by the Oracle runner. CODER_SANDBOX_VCPUS controls the requested limit but cannot exceed the runner's hard cap.

The Mini App Settings → Coder server → Check page reports the allowed backends and shows the excluded paid/credit-based providers as disabled by policy.

## Model Studio capacity

Nova and Sham Pro no longer use the historical ModelScope Studio URLs. Current serving assignments are explicit:

- **Nova:** `NOVA_STUDIO_URLS` or private Athar secret `AI_NOVA_LIGHTNING_URLS`; token `AI_NOVA_LIGHTNING_TOKEN`; shared free Studio `fantastic-bronze-a104f`, port 7860.
- **Sham Pro / Sham v2:** `SHAM_V2_URL` or private Athar secret `AI_SHAM_V2_LIGHTNING_URL`; token `AI_SHAM_V2_LIGHTNING_TOKEN`; the same free Studio, port 7861, separate process and files.
- **Nova 2:** separate model, separate endpoint/token. It is not a Nova failover route.
- **Sham 1:** historical model identity only; it is never a fallback for Sham Pro.

The legacy workspace `nova-small-training` remains excluded. The owner explicitly approved reusing `fantastic-bronze-a104f` as the single free serving Studio. The app ignores legacy `OPEN_CODER_STUDIO_URL(S)` outside Jest tests. A missing dedicated URL/token reports the model as unavailable; it does not route to another model or provider.

A Studio runs one generation at a time. Capacity is determined by the actual new Lightning CPU Studios that have been provisioned and passed an authenticated health check; repository CI is not a serving host and does not imply that a model is online.

## Ready-made MCP servers (2026-10-24)
Connectors tab → "خوادم MCP جاهزة": one tap adds a remote Streamable-HTTP MCP server (catalog `MCP_PRESETS` in `src/lib/coderConnectors.ts`; the app sends only the preset id, the address comes from the catalog). Verified live on 2026-10-24 through our own client (`tools/list`): DeepWiki, Context7, Microsoft Learn, Cloudflare Docs, Hugging Face, Exa; GitHub MCP answers 401 without a token (token required). A custom server by URL stays under "Advanced". The agent calls them with `mcp_call` after the usual confirmation.

## ask_user
The agent can ask the user one question (`ask_user`); the task waits without a time limit and the next chat message (or terminal command) is the answer. `/stop` ends it like any task.

## Capacity: multiple users and dedicated hosts

Production Nova replicas are declared only through the Nova-specific Lightning pool (`NOVA_STUDIO_URLS` / `AI_NOVA_LIGHTNING_URLS`). Sham Pro has its own independent Lightning route and bearer token. Never place Nova and Sham Pro on the same Studio, and never add a Sham URL to Nova's pool or vice versa.

The previous ModelScope-era `STUDIOS` list and `deploy-modelscope-coder.yml` instructions are historical and are not current deployment instructions. The supported Nova recovery command runs inside the new Nova Studio:

```bash
bash hosting/lightning-nova/deploy_inside_studio.sh
```

The supported full Sham Pro pipeline runs inside its separate new Studio:

```bash
bash hosting/sham-pro-lightning/publish_full_pro.sh
```

The full Sham Pro deployment must pass all seven local asset/training/provenance stages before starting port 7861. CI passing or creating a PR is not evidence of a live model. The live service URL and token are stored in the private Athar secret registry only after the authenticated service reports ready.

## Sub-agents: `delegate` (2026-10-24)
The model can hand up to 3 independent **read-only** investigations to sub-agents (`src/lib/coderAgents.ts`). Each is an ordinary run in its own state slot `a:<parentRunId>:<i>`, on OUR Studio model (whatever model the parent uses), so it gets the same legs, hand-offs, heartbeats and orphan recovery. Rules, all enforced by the runner:
- tools: only `github_repo_info/list_files/read_file/search_code/list_branches/list_prs/list_issues`, `web_search`, `fetch_page`, `memory_search`; anything else is answered "DENIED" (no writes, no VM, no `ask_user`, no nested `delegate`);
- at most 6 steps (the last one has no tools: the report is written then); quiet (nothing reaches the chat; its task row is archived so it stays out of the history);
- the report is left in the child's own state row (`agentResult`); the parent only **polls** those rows (no shared write, no race), then receives one tool message with the reports. Parent timeout 25 min (children are stopped); `/stop` and the app's ⏹ stop the children too.
- Speed: each child step costs what any Studio step costs (CPU, ~5 tok/s, one generation at a time per Studio), so 3 children on one Studio run one after another; replicas (`STUDIOS`) run them in parallel. That is the price of free hardware.
- `CODER_AGENTS=off` removes the tool.
Runs whose server was replaced mid-task are resumed by the every-minute tick (`claimOrphanTasks`, `coderTick.ts`).

## Connectors tab (2026-10-24)
One list of services (GitHub, Google Drive, Gmail, Notion, Vercel, Supabase, Slack, Discord) and the ready-made MCP catalog under it; the custom-MCP box stays under "advanced". Each service can be linked two ways, shown in the row's own panel:
- **sign-in** (OAuth) when the owner has created the service's OAuth app (`CODER_<SERVICE>_CLIENT_ID/SECRET`), and/or
- **a personal token** the user creates in their own account (`TOKEN_LINKS` in `coderConnectors.ts`): the page to create it and the steps are shown, the token is checked with the service before it is stored (encrypted, like OAuth tokens), `connector_api` uses it (Discord with the `Bot` scheme). GitHub's token option lives here too (the old separate box is gone); GitHub's official MCP preset was removed as a duplicate.
- Google (Drive, Gmail) has no personal-token form: it shows **«setup»** to the owner only, with the redirect URI and variable names; users do not see it until sign-in is configured. There is no «soon» label anywhere.
- Op `connector_link {id, token}`; `connectors` returns per service `{status: connected|available|setup, oauth, token?, setup? (owner only)}`.

### Agents v2 (workers, 2026-10-24)
- One run starts up to **5 agents** at once (`AGENT_MAX`); each **worker** agent may start **2 read-only helpers** (`SUB_AGENT_MAX`); helpers start nothing (`AGENT_MAX_DEPTH` = 2). Roles: `reader` (read-only), `worker` (all tools, 12 steps), `tester` (one per call), `sham` (owner only, an evaluation tool: it does not train Sham).
- A worker has the parent's tools and the parent's permission settings. Every consequential call goes through the same `evaluateCall` as the main assistant's, so delete / merge / main-branch writes / settings / connected-service writes **ask the user** (a Telegram message "🤖 وكيل «…» يطلب إذنك" with ✅ / ❌ / ✅ for the rest, and the same card in the Mini App). A worker cannot ask free questions (`ask_user`).
- New permission categories `edit` (write files, create branches / PRs / issues / comments) and `merge` (merge ANY PR) are opt-in: they ask only when the user's rule says "ask". Agents have no settings of their own: they use the parent's rules (and what the user allowed for the task) exactly.
- The helpers an agent starts (depth 2, max 2, read-only) run PRESET jobs: the agent gives `helper` + `arg` and the server writes the instruction from a template (`HELPERS` in `coderAgents.ts`): repo_scout, repo_reader, code_finder, web_researcher, page_reader, verifier, issue_digest, and runner (the only one with a VM, one per call, never writes to GitHub). An unknown job falls back to a free read-only task.
- The model server runs one generation per Studio (`-np 1`), so the real parallelism is the number of Studios; more agents than Studios queue.
- With 2+ Studios a research report is written in parallel: one section per Studio from the same sources (`coderParallel.ts`, `CODER_PARALLEL_REPORT=off` disables); a conversation goes back to the Studio that holds its prompt cache.
- Agent reports are never cut: an agent writes as much as its job needs and the parent receives every report exactly as written (`composeResults` only organises them). Only when ALL reports together would not fit the model's context (`CODER_AGENT_REPORTS_HARD`, default 60,000 characters) does the system condense the longest ones with the model (`fitReports`), keeping every name / number and NOT DONE, and marks them; a failed condensing leaves the report as it was.
- One context size for everything (`coderContext.ts`): the Studios run llama.cpp with `-c 65536` (default in `app.py`; measured peak memory on the 8 GB box: 32k 5.07 GB, 64k 6.07 GB, 96k 7.06 GB, 128k 8.06 GB, so 64k is the safe maximum). The bot learns the size from each Studio's status (`ctx`, the smallest wins) and derives the history window, the segment checkpoint and the agent-reports limit from it; `CODER_CTX_TOKENS` forces a value. A longer context costs reading time: the first read of a long history is ~40 tokens/s, then the Studio's prompt cache makes later steps cheap.

## Quick lane and slow first read (2026-10-25)
The Studios read a prompt at ~30-45 tokens/s and write ~4 tokens/s (2 CPU threads), so the first step of a long conversation is silent for minutes.
- **Quick lane** (`frontAck` in `coderSections.ts`): when a new task starts, a second tiny call (system line + the request only, max 70 tokens) goes to a Studio no conversation used in the last 15 minutes (`fresh` in `coderCall`), and its one-line reaction is sent as `🤖 …` (Telegram) or a terminal event. It never answers the task, is dropped if the real answer already started, and is skipped with a single Studio. `CODER_FRONT_ACK=0` turns it off.
- **Reading progress**: the Studio streams llama.cpp `prompt_progress`; the task card shows «النموذج يقرأ المهمة… %», and any progress counts as life for the stall watchdog. Before the first progress, a long prompt gets `promptEst / 25 tok/s × 1.3 + 60 s` (max 20 min) instead of 3 minutes.
- **Repeated requests** (the same user text re-sent with no answer between) are read once (`collapseRepeats`).
- The `🧠 إرسال الخطوة` task event now shows the split of the prompt (instructions + conversation).
- **History window is capped at 24,000 characters** (`HISTORY_CAP_CHARS`, `CODER_HISTORY_CHARS` overrides) and is no longer raised with the 64k context. The raise to 64k had doubled it to 80,000 characters (~25k tokens ≈ 10+ minutes of silent reading on a cold Studio, and the same again at every shift of the window). The 64k context stays free for long tool results, agent reports and segments.
- **Quiet work** (memory extraction, thread titles) now runs only on a Studio no conversation used in the last 15 minutes (`fresh`), so it never evicts a conversation's prompt cache or queues ahead of a user's request.
- **The start of the prompt never changes** (measured with `nova-live-probe.yml cache=1`: same start + 2 new messages = 4 s, 23 tokens read; ONE changed line in the system message = the whole 3.4k-token prompt read again, 77 s). The system message is now the same text every time (no date, no notes, no memories); those ride on the task's own request message as a `ctx` field stamped once per task (`ctxStamped`). A new message therefore reads only itself when the conversation's Studio still holds its cache, and a request goes back to that Studio when it has at most one job ahead.
- **Engineer review (2026-10-25) follow-ups**: the Studio's worker no longer sits on a cancelled / abandoned job while the model is loading or in error (it re-checks every 2 s); a Studio whose model server is in `error` makes the bot resend the step to another Studio at once (max 2 times) instead of waiting out the 3-minute stall limit. Known and accepted: the job queue lives in the Studio process memory (a restart loses a running generation; the bot's orphan sweeper re-sends the step), one generation at a time per Studio, ~4 tokens/s on the free 2-vCPU box.

## Parallel independent reads (engineer review, 2026-10-25)
Up to 4 consecutive read-only GitHub calls from one model step (read file / list files / search code / branches / PRs / issues) run together
(`PAR_READ` in `coderSections.ts`), each one still passing the role check, the repeat guard and the permission policy; writes and anything that needs
confirmation stay sequential. Off with `CODER_PARALLEL_TOOLS=off`. Not adopted from the review, on purpose: a pre-planner / staged "adaptive engine"
(the owner's rule: the request goes to the model at once, no stages), a repo index and composite tools (separate, measured work first), speculative decoding
(no spare RAM/CPU on 2 vCPU).

## Composite reads and the speculative-decoding switch (2026-10-25)
- `github_repo_scan` (facts + top-level folders/files + README start + main manifest) and `github_read_files` (up to 4 files) answer in one model step what took 4-6; their inner GitHub calls run together. Both are also allowed for sub-agents and in the parallel-read batch.
- `CODER_SPEC` (Studio env, empty = off): extra llama-server flags for speculative decoding, e.g. `--spec-type ngram-simple` (no draft model, no extra RAM). If the server does not come up with them, the supervisor restarts it without them by itself. Not enabled anywhere: run `nova-flag-check` to see which spec flags build b11757 accepts, then measure on ONE Studio before enabling.
- Not built, on purpose: a pre-task planner/stage (a changed tool list at task start would also break the prewarmed prefix), a persistent repo index (measure `github_repo_scan` first).

## Sham rule (owner's standing goal, restated 2026-10-25)
When Sham's training is finished it must meet NO limit of any kind (speed, agents, generation, tools). Sham was built from scratch to avoid the mistakes of other models and is
meant to be advanced despite its small size. So: every invention, tool or smart method added to Nova is also added to Sham, adapted to Sham's structure; and every ceiling
that exists only because today's Sham is small must be a SETTING, never a constant.
- Limits found (2026-10-25) and now settings (defaults = today's behaviour): Studio answer cap 200 tokens (`SHAM_MAX_NEW_TOKENS`, in `modelscope-sham/app.py`), prompt window 384 tokens
  (`SHAM_MAX_PROMPT_TOKENS`, `sham_studio_chat.py`), Telegram reply 80 tokens (`SHAM_REPLY_TOKENS`), inside Nova's engine: history turns/chars, sources, prompt size
  (`SHAM_HISTORY_TURNS`, `SHAM_TURN_CHARS`, `SHAM_SOURCES_CHARS`, `SHAM_PROMPT_CHARS`, `SHAM_LIM` in `coderProvider.ts`). `SHAM_LIMITS=open` lifts all of them at once, no code change.
- Still real limits, not settings: the model's own `max_seq_len` (2048 in the config; prompt + answer must fit), the 60 s Telegram webhook of the one-step path (long Sham work goes through
  `sham_loop`, Nova's engine, which has no such ceiling), and Sham has no OpenAI-style tool calling inside the engine (the engine does the searching, retrying, long tasks for it).
  When a trained Sham learns the call format, switch the engine's Sham path from "bare words" to tool schemas (`shamAsModel` in `coderProvider.ts`) — nothing else needs to change.

## Sham gets Nova's tools (2026-10-25)
Nova's tool families (GitHub read/write/PR/CI/workflows, `github_repo_scan`/`github_read_files`, the private VM / terminal `sandbox_clone/exec/wait/read_file/write_file`, `web_search/fetch_page/deep_research`,
memory, schedules, `delegate` sub-agents, `ask_user`, `connector_api`, `mcp_list_tools/mcp_call` = every connected service such as Vercel / Supabase / Cloudflare) all live in Nova's engine, not in the model.
Sham reaches them through the engine as TEXT (`src/lib/shamTools.ts`), because its vocabulary is fixed and it has no JSON tool calling:
the engine shows the LOADED tools (Nova's groups, short list) and the call format; Sham writes `<tool_call>{"name": "...", "arguments": {...}}</tool_call>`; the engine runs it with the same permissions,
sandbox and stall guard as a Nova call and shows the result next turn. Switch: `SHAM_TOOLS=on` (or `SHAM_LIMITS=open`); `SHAM_TOOLS=off` always wins; off by default so an untrained Sham is not shown a format it cannot follow.
Teaching it: `ai-system/colab/sham_small/sham_tools_data.py` builds examples (calls learned, results masked, answers learned) from Nova lessons of ANY kind plus a synthetic catalog covering every family;
`SHAM_TOOLS_MIX` (default 0) is the share in a training mix — the training pipeline has not been wired to it yet.
Compared with Claude's own toolset (the session that builds this): terminal = `sandbox_exec`; file read/write = `sandbox_read_file/write_file`; search = `github_search_code` + `grep` in the VM; web = `web_search/fetch_page`;
sub-agents = `delegate`; MCP services = `mcp_call`/`connector_api`. Gaps: an exact-replace file EDIT tool (Nova rewrites whole files), a dedicated glob tool (use `ls`/`find` in the VM), image viewing.

## A Studio queue that does not move (2026-10-25, measured on a live task)
A task waited 3+ minutes at "queued behind 1" on its home Studio while the other four were idle (status probe: Studio 1 queue 2, the rest 0), then the step was sent again. Now, when the job sits in a queue
(`queue_pos > 0`, nothing read yet) and does not move for `CODER_QUEUE_MOVE_MS` (default 25 s), it is cancelled and sent to an idle Studio (`avoidHome`, up to 3 times per step); the home mapping follows the new Studio.
Also seen in that task: deeper thinking was ON (step 1 on a 1.2k-token prompt took ~2 min); the read-progress % moves in coarse jumps (it stayed at 59% for 40+ s on a 3.7k-token prompt).
Over the last 24 h: 19 runs, 98 step sends, only 3 runs with a resend — a double read is not the normal path.

## Thinking stays ON in all three modes (owner, 2026-10-25)
The goal is that fast / balanced / precise all work with deeper thinking; "turn thinking off" is not the answer. The accuracy mode now sets how long a thought may be (`thinkCapFor` in `coderSections.ts`,
sent as `think="1:<chars>"`, read by the Studio's `_think_flag`): fast 500 chars, balanced 1200 (the default, sent as plain "1" so an older Studio still thinks), precise 3000;
`CODER_THINK_CAP_FAST/BALANCED/PRECISE` override. A Studio that is not redeployed yet treats "1:500"/"1:3000" as thinking OFF (it only reads the plain "1"), so fast and precise take effect after the next Studio deploy.
Sampling temperature and the accuracy prompt line were already per mode. Measured on balanced (live task 2026-10-25): ~30-50 s of thought per step.

## No automatic mode picking (owner, 2026-10-25)
The mode (fast / balanced / precise) is the user's choice. A keyword-based "simple request -> fast" switch was built and REMOVED the same day: the owner does not want code deciding for the model.

## Where 13 minutes went on a live task (2026-10-25, "analyse the Nova project"), and what changed
Measured from the task log: step 1 ~1 min (thinking), step 2 ~1.5 min, a file read grew the context, the Studio then had to read ~7.7k real tokens from zero (3 min), then ~4 min WRITING A SUMMARY for the next segment
(a model call whose only output was a summary), plus 429 "Request limit exceeded" bursts from the hub and two worker cut-offs caused by our own pushes (Oracle swaps the containers).
- The segment summary is now written by the harness (`fallbackSummary`, no model call); the model's own: `CODER_SEGMENT_MODEL_SUMMARY=on`.
- `github_repo_scan` / `github_read_files` return less per call (files 3000 chars, README 2000, manifests 1200; `CODER_READ_FILES_CHARS`): one big read costs minutes of prefill on CPU, and Arabic is ~2.4x more tokens than the char estimate.
- A 429 is retried after at least 10 s (it used to be hit again within 1-2 s).
- The Telegram progress card is live (`refreshCard`): tool steps plus the model's state (reading %, thinking, writing, queue) and the time of the last update, edited in place every ~5 s (`CODER_CARD_REFRESH_MS`). Ordinary chat opens no card (owner 2026-11-05): the model's own reply is the first thing in the chat. A real task — code / agent work, media, or a chat that needs a live external fact (`requiresProgressCard`) — still opens the ONE message within seconds, then edits it into the live answer.
Still true: a ~10k-token context read from zero is ~4-5 min on these 2 vCPU Studios; the only real fix is to keep the prefix stable on the same Studio (done) and the context small.

## Tool audit and additions (2026-10-25)
Compared with the tools the building session itself uses (shell, read / write / exact-replace edit, grep / glob, web, sub-agents, GitHub incl. CI logs / PR conversation / commits, MCP services), Nova lacked: an exact-replace edit
(it rewrote whole files), file search in the VM, CI failure logs, a PR's conversation, commit history, and compare. Added: `sandbox_edit_file`, `sandbox_search` (VM; group `computer`), `github_ci_logs`, `github_pr_info`, `github_commits`,
`github_compare` (read-only: also allowed for sub-agents and in the parallel-read batch), `github_edit_file` (a commit; same permission policy as `github_write_files`). Still not there, on purpose or for later: a generic HTTP request tool
(needs an SSRF-safe design; `connector_api` / `mcp_call` cover linked services), image viewing, a notebook tool. The tool list changed, so each Studio reads the first prompt once from zero after this ships.
How the model decides how long to think (checked in code and training): (historical) Nova was the base Qwen3.5-4B, now deleted; the one Nova is Qwen3.6-35B-A3B; the thought length is the base model's own, the harness only caps it per mode (500 / 1200 / 3000 chars)
and the Studio re-asks without thinking if a thought ends empty. Nova 1's data has 12% reasoning traces (OpenCodeReasoning) but no examples that teach "short question -> answer without a long thought"; adding such examples to the training mix is the way to make the MODEL decide it.

## General tools, not only code (2026-10-25)
`http_request` (any public HTTP API; same address guard as `fetch_page`; a write asks first), `send_file` (a file the task made in the VM goes to the user's chat as a document; main chat only, 45 MB) join the earlier additions.
Documents / spreadsheets / archives are made in the VM with its own Python (pip) and sent with `send_file`. The task log now says, once per Studio job, how many tokens the Studio really read and how many came from its cache
("📊 الاستوديو N: يقرأ X رمزاً جديداً من Y"), the evidence for or against "it reads everything again".

## Agents and the new tools (2026-10-25)
Readers: + CI failure logs, PR conversation, commits, compare, `deep_research`, `web_fetch`, `http_request` (GET / HEAD only, enforced in `agentToolAllowed` with the call's arguments). Testers: + `sandbox_search`.
Workers already take every tool the parent has (new ones included; `send_file` stays main-chat only). New preset helper jobs a worker can start: `ci_doctor`, `pr_reviewer`, `change_digest`, `api_reader`.
`http_request` is the general HTTP tool (public hosts only; a write asks the user first); the owner will design its fuller behaviour later.

## Time awareness (2026-10-25)
A live "analyse the project" task ran 38 minutes / 11 steps (each step 2-4 min on the 4B CPU model: thinking, then ~19k real tokens of context, two 429s) before the owner stopped it; the model never decided to stop reading.
From step 6 or the 8th minute on, the tool result carries one line (`progressNote`): step number, minutes spent, and "if what you have read is enough, write the answer now". Information only, the model decides;
it is stored with the tool result so the cached prompt prefix stays identical. `CODER_TIME_NOTE=off` removes it.

## Can the Studio model see pictures? Measured 2026-10-25 (`nova-vision-probe.yml`)
Yes, with the model's vision file (`mmproj-F16.gguf`, 672 MB, on ModelScope as well as Hugging Face) passed to llama-server (`--mmproj`). On 2 pinned cores: one 448x448 picture = 38 s (228 prompt tokens at 6.6 tok/s, answer at 5.8 tok/s);
it named the red square, the blue circle and the black text, but read the small text wrongly ("NOVA 09" for "NOVA 2026"). Memory: the server was 6.8 GB with the vision file at ctx 65536 (+~170 MB while a picture is read); a Studio has 7.88 GB, so vision must not be added to every Studio at 64k.

## Sham as an agent uses tools (2026-10-25)
The agent role "sham" no longer stays a raw, tool-less answer once the bridge is on (`SHAM_TOOLS=on` or `SHAM_LIMITS=open`; `SHAM_TOOLS=off` always wins): it then runs through `sham_loop` with the worker's tools and permission settings
(more than one step), and, like a worker, can `send_file` to the user. With the bridge off (an untrained Sham cannot follow the call format) it is the raw answer as before.

## Pictures, video frames and media made by Sham (2026-10-25)
Measured first (`nova-vision-probe.yml`): the Studio model can read pictures with its vision file (mmproj, 672 MB) at ~38 s per 448 px picture on 2 cores; small text is misread. Built, OFF until a Studio is named in `ai-system/modelscope-coder/VISION_STUDIOS`:
- Studio (`app.py`): a Studio listed there gets a `vision.on` file at deploy, loads the vision file and says `vision: true` in its status; if it does not start, or dies while vision is on (memory), the next start is without it. Check its `mem_available_gb` after the first deploy (`nova-studio-probe.yml`);
  if it is tight, set `CODER_VISION_CTX` lower on that Studio.
- Bot: a request that contains a picture goes only to a Studio that says `vision` (none: it says so, never guesses). A Telegram photo (caption = the question) is shrunk to `CODER_IMAGE_MAX_PX` (512) and shown to the model once; after its answer the picture becomes a note.
- Tools (group `media`): `view_image` (URL or VM file), `view_video` (a few frames taken with ffmpeg in the VM; install it first if missing), `make_media` (Sham makes a picture / sound / video and it is sent to the chat; owner only). Main chat and workers.
- Not built: understanding SOUND (the model repo has no audio file; it needs a separate speech model). A picture sent while a task is already running is not queued as a picture.

## The task's read bank + `recall` (2026-10-25; the "episodic bank" of Sham's Palmyra memory, adapted)
Sham's memory plan (SessionKV on disk, EpisodicBank, FactKNN, text memory) was written for a model with a 1-2k window. Nova's window is 65k; its limit is read speed (35-44 tok/s on CPU). What carries over:
`coder_task_bank` (`coderBank.ts`): every read result (files, scans, CI logs, pages, search results) is kept in full, per task, outside the conversation (newest 60, 16k chars each). The model gets pieces back with the
`recall(query)` tool (memory group) instead of reading the same file again; segment messages remind it. Plain lexical ranking over ~1000-char pieces. Not carried over: FactKNN (needs logits, which llama-server does not expose),
the user text memory (Nova already has `coder_memories`, thread and segment summaries).

## Conversation state on disk (SessionKV of Sham's memory plan, for llama.cpp) — measured, then built (2026-10-25)
`nova-slot-probe.yml` (this model, 2 cores): a 1.7k-token conversation = a 267 MB state file; save 0.09 s, restore 0.08 s; a NEW server process that restored it read only the 21 new tokens of the follow-up (2.4 s) instead of 84 s from zero.
Built in `app.py` (`CODER_SLOTS=off` removes it): after a job with >= 1500 prompt tokens the conversation's state is saved (`--slot-save-path _slots`; key = hash of the conversation's start: system + first user message, so the bot needs no change);
when another conversation or a restart has taken the slot, the next job of that conversation restores its file first. Newest 3 kept (`CODER_SLOT_KEEP`), a state over 1500 MB is dropped (`CODER_SLOT_MAX_MB`). Limits, honestly: per Studio (the file is on that Studio's disk), so it fixes
restarts and "another conversation took the slot", not a move to a different Studio; the size for a 10k-token context was not measured (267 MB at 1.7k may be mostly a fixed part of this hybrid model, or it may grow).
Studio 5 reads pictures since the last deploy (status: `vision: true`, 1.96 GB memory free vs 2.6 GB on the others).

## Speed: one fixed start for every prompt (2026-10-25)

Why a simple request took 10 min 38 s (task log of 2026-10-25): the Studio read ~8,650 tokens at step 1 and ~10,170 tokens from zero at step 2 (the request had been sent to another Studio after a hub 429). Reading, not writing, is the cost: 31 tokens/s at 10k tokens on the 2 free vCPU.

Measured on the Studio's own llama.cpp flags (GitHub runner pinned to 2 cores; `nova-tune.yml`, job `prefix` / `fit`):

| | result |
|---|---|
| same long start, other question | 516 new tokens read of 10,452 (27 s instead of 342 s) |
| Nova's real system text + ALL tools (9,063 tokens), then a NEW conversation | read 24 new tokens, 6 s; the cache survives other conversations |
| the earlier way (small list, a group added with load_tools mid-task) | 6,138 tokens read from cache 0 (the start changed) |

So since this change every step carries ONE fixed tool list (ask_user, delegate, then all groups in a fixed order; `coderToolsFor`), no `load_tools`. `CODER_TOOL_GROUPS=lazy` brings the earlier way back, `=off` sends `coderTools()`. A 429 on a NEW call neither cools the Studio nor fails over to a cold one (`coderCall`). `prewarmChat` reads the shared start (system + tools) even when the conversation is too long to read ahead, and the self-hosted server runs it for the owner's chat a minute after every start (`instrumentation-node.ts`, `CODER_BOOT_WARM=0` turns it off). The first read of the start still costs minutes ONCE per Studio start.

Tried and rejected (all measured, same 2 cores, `nova-tune.yml`): speculative decoding (n-gram 6.0→4.3 tok/s, 0.8B draft 1.4-3.1, the model's own MTP head 6.1→4.7 although 76% of drafts were accepted), flash attention (+3%), q8 KV cache (worse), micro-batch size (no effect), other models (Granite 4 H Tiny: faster writing but reads 10k tokens no faster, Arabic 1.4 chars/token against 3.4 and 7.8 GB peak; Qwen3.5-2B reads 2.3x faster but tools 5/6 code 5/6; Qwen2.5-Coder-3B tools 1/6), quantisations (IQ4_XS = same 6/6 6/6; IQ3_XXS 5/6 and 4/6). Compacting the tool texts saves only ~6% (the schema structure is the weight), so it is off (`CODER_TOOLS_COMPACT=on`).

Live proof on the five Studios (`nova-base-warm.yml`, 2026-10-25, real system text + 61-tool list, 9,102 tokens): the first read of the start took 246–262 s per Studio (once), then a NEW conversation read 18 new tokens of 9,107 (from cache 9,089) in 3–11 s on every Studio. The cache only helps when the start is byte-identical: a different tool list (e.g. with the three connector tools) reads everything again, because the Studio keeps its checkpoints at the ends of earlier prompts. Run `nova-base-warm` again after a Studio restart; the newest llama.cpp release (b11887) reads and writes at the same speed as the pinned b11757 (38.5 vs 38.0 and 7.7 vs 7.8 tok/s), so the pin stays.

## The hub's 429 is a burst limit (2026-10-26)

`nova-ratelimit-probe.yml` (status calls to a Studio): one call at a time, even 4 per second for 6 s, was never refused; 6 at once → 1 refused, 10 at once → 5 refused, 10-20 at once over the five Studios → all refused. A call is two requests (submit + result stream) and the bot asked all five Studios for their status in parallel at every step, plus the poll: a burst, exactly when a step starts. Now: every request to a Studio goes through one gate (`CODER_HUB_CONCURRENCY`, default 3 at a time, `hubSlot` in `openCoderStudio.ts`), a 429 is asked again after 1.5 / 3.5 / 7 s inside the call's own time budget, and the conversation's own Studio is asked first (when it is ready and free the other four are not asked). Saved conversation states are restored by the Studio only on a fresh server (`CODER_SLOT_RESTORE=always` = the earlier way).


## Nova performance: repository audit and capacity-aware agents (2026-10-29)

- `github_repo_audit` is a read-only first-pass project map in one tool step. It gets repository facts and the tree together, then reads up to eight selected excerpts (README, one manifest, config/CI, app/server entry points, schema, tests, and a source fallback) concurrently. It deliberately does not claim to have read every line; use `github_read_files` for known groups of up to four files and targeted line windows for complete follow-up.
- Agent fan-out is now capacity-aware: the tool is only offered when at least two Nova Studio URLs are configured. A root run starts no more than the configured number of Studio-backed agents (up to five); a worker can start at most one read-only helper, so it does not add a second queued job behind its siblings. If an old conversation returns a stale `delegate` call with only one Studio, the runner refuses to start children and directs the model to composite and parallel reads instead.
- The long-task limit is not just the model's response generation: on a free CPU Studio, a cold context prefill can take minutes (the recorded 2026-10-25 analysis showed about 4–5 minutes for ~10k uncached tokens). Keep the prompt's first bytes and tool schema stable, favor composite reads, don't ask for deep thinking on every action step, and don't start more model workers than there are inference replicas. Actual cause for any individual slow run should be confirmed from its task events: prompt size, cache/prefill progress, model phase, queue position, first-response time, 429s, repeated calls and tool latencies.


### Shared free Lightning capacity

The owner-approved shared host is `fantastic-bronze-a104f`. It exposes Nova on port
7860 and Sham Pro on port 7861 with independent weights, storage, bearer tokens, and
application routes. `nova-small-training` stays retired. The free host is 4 CPU / 16 GB
RAM; the two processes are **not assumed** to fit simultaneously. The live process and
memory gates must approve the second runtime before it starts. No runtime may kill or
replace another model or trainer to make room. If the memory gate fails, the second
model remains unavailable until the first has been safely stopped by an explicitly
approved model-switch procedure. No paid CPU, GPU, or storage is allowed.
