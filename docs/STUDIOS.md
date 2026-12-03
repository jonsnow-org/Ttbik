# Studios: model inference, media and the dedicated computer hub

| Service | Studio(s) | Env / router | Purpose |
|---|---|---|---|
| **Nova** | Owner-approved shared free Lightning CPU Studio `fantastic-bronze-a104f` | `NOVA_STUDIO_URLS` / `AI_NOVA_LIGHTNING_URLS`; token `AI_NOVA_LIGHTNING_TOKEN` | Pinned Qwen3.5-9B GGUF + matching vision projector; authenticated port 7860. Separate identity and token. |
| **Sham Pro (Sham v2)** | Same owner-approved shared free Lightning CPU Studio `fantastic-bronze-a104f`; separate service on port 7861 | `SHAM_V2_URL` / `AI_SHAM_V2_LIGHTNING_URL`; token `AI_SHAM_V2_LIGHTNING_TOKEN` | Full body, paired image/audio codecs, identity LoRA + T-LDM, native motion codec + trained motion rows; seven gates before serving. Separate identity and token. |
| Sham 1 (legacy) | Chinese ModelScope Studio `novaai2026/sham-v1-server` | `SHAM_V1_URL` / `SHAM_V1_TOKEN` (also accepts `SHAM_V1_LIGHTNING_URLS` for its own Lightning host) | Serves Sham 1 only, from the Chinese platform while the international one stays blocked. Never a fallback for Sham Pro or Nova, and never routed to the Nova inference Studio. |
| Legacy Lightning Studio | `nova-small-training` | None | Old training workspace; excluded from serving. The owner explicitly approved reusing `fantastic-bronze-a104f` as the single shared free CPU host, after read-only inventory and safe cleanup. |
| Legacy Sham v2 overflow | Previous ModelScope `sham-v2-overflow-server` | Deprecated `SHAM_V2_OVERFLOW_URL` | Not used as a primary or silent fallback for the new Sham Pro Lightning service. |
| Legacy Sham v2 video | Previous ModelScope `sham-v2-video-server` | Deprecated `SHAM_V2_VIDEO_URL` | Not used by the new Sham Pro service; native video is gated by its own matched motion assets. |
| Nova media | Separate media Studio | `NOVA_MEDIA_STUDIO_URL` | Image, Arabic speech and real video; separate from Nova's chat/code host. |
| Candidate media | Each candidate's `*-media` Studio | Candidate-specific media router | Candidate-owned image/audio/video weights. |
| Nova 35B trial (international account Jonjithup, 16 GB) | `coder-inference-server-16` | ModelScope AI trial endpoint | Experiment only, outside the Nova and Sham Pro serving pools. |
| ModelScope Notebook | GPU A10 23 GB / CPU 8c 32 GB | No serving route | Burst compute only; not a live inference endpoint. |
| **Nova 2** | `coder-inference-server-16` on the international account | `NOVA2_STUDIO_URLS` and its own token | Independent model, thread, memory and credentials; no fallback to Nova. |
| **Computer hub** | `nova-inference-server` (private 16 GB RAM) | `COMPUTER_STUDIO_URL` → `browserStudioFor()` | Computer-only execution host; no model or media weights. |
## Computer isolation

The private 16 GB \`nova-inference-server\` Studio is reserved exclusively as the computer-only execution host. The 8 GB \`juggernaut-ragnarok-image-test\` is a separate image-model experiment and is not used by the computer. The MiniCPM-o 4.5 candidate remains in \`sham-donor-minicpmo45-test\`; candidate inference and media Studios do not host graphical desktops.

Nova AI and explicitly assigned models use the shared computer host, but **not a shared workspace**. Each API call carries the verified \`user:model\` session key. Nova 2 is excluded from this host and requires its own `NOVA2_COMPUTER_STUDIO_URL`. The Studio creates a separate persistent home, unprivileged UID, browser context/cookie store and desktop session for that key. The 16 GB hub allows up to five independent graphical desktop slots when the runtime reports more than 12 GB total memory, subject to the live free-memory admission gate; up to six isolated shell jobs are admitted globally, with a per-session job cap.

- Shell/files/jobs use \`computer_box.py\` under \`/mnt/workspace/computer\`.
- Chromium stores each session under \`/mnt/workspace/browser\`.
- Xvfb/Openbox uses the same private computer home and UID.
- Terminal processes use a clean environment, unprivileged UID, \`no_new_privs\`, bounded processes/output, an 8 GB per-session disk quota and a memory watcher. Provider tokens are not passed to shell processes.
- The deployment removes only the retired MiniCPM cache path \`/mnt/workspace/donor-bakeoff/minicpmo45-big/model_cache\`; it preserves \`/mnt/workspace/computer\` and \`/mnt/workspace/browser\`.

## Model isolation

Nova, Sham v1, Sham v2 and all three candidate inference/media paths remain separate. The computer hub is a shared *execution host*, not a model endpoint: it does not perform inference or generate media. One model's user+model session cannot read another session's files, jobs or browser state. Media generation remains on the selected model's separate media Studio.

## Tests

The deployment verifies private visibility and 16 GB hardware before changing the reserved Studio, stops its prior runtime, and waits for the computer-only app revision. It then tests Bash, persistent file read/write, a background job, a real X11 screenshot, and Bash while the desktop is running. Chromium is tested separately after bootstrap; if its bootstrap cannot complete, that status is reported as unverified rather than treating the browser test as passed.

## Difficulty routing (fast / strong model)
`src/lib/coderTier.ts`: when `OPEN_CODER_FAST_STUDIOS` (comma list of Studio addresses) names Nova Studios that run a fast model, greetings and short plain questions go to those Studios and code, agent, planning, pictures and every tool step go to the others. Unset = no change. A request is never refused because of its tier (if no Studio of the tier is available, all are used). Tests: `coderTier.test.ts`. Only a model family with two kinds of Studio can use it. Since 2026-11-04 Nova has none (replica 4 is back on Qwen3.5-4B).


## One-free-Studio deployment mode (owner-approved 2026-12-03)

The Free plan permits one active free CPU Studio while other Studios may remain asleep.
Nova and Sham Pro therefore share the one approved host `fantastic-bronze-a104f`, but
remain separate services: Nova on authenticated port 7860 and Sham Pro on authenticated
port 7861, with distinct bearer tokens, storage directories, processes, weights and app
routes. `nova-small-training` remains forbidden.

The default free host has 4 CPU cores and 16 GB RAM. The two processes are not assumed to
fit simultaneously: each launch checks live processes and available RAM first. A second
service may start only if its live memory gate passes; otherwise the first is left
untouched and the second is reported as resource-blocked. No process is killed
automatically. No paid machine or paid storage is allowed.
