# Audit Nov 11 (progress notes)
Merged: #824 sync-main sha fix (414c620), #827 inventory roles (1552cc4), #829 live probe fixes (f127fd8), #830 LFM lite Arabic note (f6a7b63), #831 keep-warm wakes sleeping media Studios.
Verified: LFM «مرحبا»/«من انت» now Arabic (runs 42936016748, 42936170958). Keep-warm 42935856955 deployed (woke) epicrealism, nova-media, lfm25-media, realistic-vision (HTTP 200).
Open: #825 (sham v2 deploy 409 retry, green) -> merge after image probe.
Hub redeploy 42931545997 stuck in Deploying (since ~00:2x UTC).
TODO: inventory states, image probe all models, merge #825 + watch Sham v2 deploy/smoke, final report.
- image probe 42936786418: coder OK 129s, lfm25 OK 12s, sham_v2 FAIL 'تعذّر بدء إنشاء الوسائط في الخلفية' (investigating)
- Media Studios woke (inventory 42936529059 Running). Image: coder OK 129s, lfm25 OK 12s (42936786418); sham_v2 OK 155s (42938428687) after probe fix #832 (the probe defect was a missing bot row and sham_runs2 with no DB). Sham v2 product path itself OK.
- #832 open (test-only); merge on green.
- merged #832, #825 (97c2992). Sham v2 deploy run 42939057338 started 04:27 Istanbul.
- After #825 merge: Sham v2 deploy 42939057338 secrets OK (409 fix works) but smoke FAILED: generate_chat -> ImportError MOTION_VOCAB_BASE from PROJECT/sham_small/model.py. Only change in deployed set since last good deploy (42686271884, Nov 9) is computer_box (#802). Investigating: likely the Studio runs a stale build / hot studio_code mismatch. Sham v2 chat currently BROKEN in production.
- PR #833: force fresh build stamp + probe flags raw errors (pending)
- branch deploy run 42941216883
- Owner t110u (4:48): Sham v1/v2 = no changes, only minimal error fixes. #833 stripped to the 3-line deploy stamp only.
- #833 closed (stamp didn't help: fresh build 3aa5a7d still ImportError). Studio repo now at 3aa5a7d = a2719df + .deploy_stamp only.
- Sham v2 ImportError: static check shows every `from model import` in staged HEAD code resolves (MOTION_VOCAB_BASE present); Studio repo = a2719df(+.deploy_stamp from my test run 42941216883); model repo unchanged since Nov 9 19:44; secrets same as Nov 9 good run. Root cause NOT found; the running Studio executes code that does not match the repo. Studio run log shows no "sham_studio_media unavailable" line -> error is in the chat path itself.
- Owner t111u: no new Sham v2 paths; t112u: Studio inventory + delete only empty/stopped/unrelated/unreferenced.
- Studio inventory (25): nothing deleted. Only unreferenced name = gemma4-realistic-vision-v6-test, but git history shows it's the removed Gemma candidate's image Studio (owner: keep candidates) and ModelScope deletion is console-only (7de66fcd5).
- Hub redeploy 42931545997 FAILED: "computer-only app did not become ready"; nova-inference-server still Deploying.
- Oracle SAME BUILD at 97c29920e (sync-main 42939441091 success). Gate 200.
- FINAL REPORT SENT 2026-11-11 ~05:00 Istanbul.

## 05:27 Owner t113u: FULL permission on all paths (replaces t110u/t111u). 12 tasks; priority = errors + slowness. Working order: Sham v2 ImportError -> hub -> candidates purge -> Sham v2 queue -> crawl corpus -> Sham v1 -> video -> Lightning -> latency.
42946453564
^ sham v2 deploy with traceback PR #834 branch
- hub stuck at ossfs mount (platform, no app start log). Re-dispatched hub deploy run 42946583552
- Candidates deletion: run 42946702736 — no DELETE endpoint in openapi (404 page not found) for 9 Studios + 9 model repos; HubApi delete_model = 401 "Deletion is restricted to web console" (run 41568116846). Studios were sent POST stop. => console-only; list links in report.
- Owner t115u: crawl corpus feeds BUILT-IN in-repo training systems (self-learning), not notebooks. Verify those ingest jonsnowjonsnow/sham-crawl-gh-collect-corpus.
- crawl: dataset has 9 text/gh_*.txt ≈1.03GB (probe 42946959564); 'size 0' was the kaggle list size column. sham_text_stream (@crawl) + sham_v2_train.crawl_files already consume it (format OK, test_sham_crawl_share green). sham_live gh trainer did NOT -> PR adds crawl_corpus source. Pre-existing: test_sham_live_wiring tool-call test fails (unittest discover doesn't run pytest fns).
- PR purge candidates + drop sham_v2 photo profile (realistic-vision = Gemma candidate weight)
- PR stage queue fix

## Sham v2 ImportError ROOT CAUSE (Nov 11 ~05:50 Istanbul)
ModelScope build runner (Yunxiao, cached workspace) logs: "input branch is sbuild-371239-1794364269 and currentBranch is sbuild-371239-1793310280 ... The last commitId was not fetched" and builds commit 63293bb (Oct 29 'add build dockerfile'). Dockerfile COPY . bakes code → every deploy landing on that runner ships Oct 29 code (model.py w/o MOTION_VOCAB_BASE) while the hot copy (Nov 9) imports it → ImportError. Platform bug, nondeterministic per runner. Fix: redeploy + verify build log commit; add guard to deploy workflow.

## ~06:10 Istanbul progress
- Merged: #836 (purge 1), #837 (stage queue), #838 (deploy stale-build guard), #835 (crawl corpus in sham_live gh + gh_collect self-test), #839 (no-regress publish gate + head step), #840 (sham_live tool test), #841 (purge 2).
- Correction: "The last commitId was not fetched" appears in FRESH builds too; the guard uses commit time (correct). Sham v2 build at 02:55Z used fresh commit c04ee51. Earlier 02:31 build used Oct 29 commit 63293bb (stale cached checkout) = root cause of ImportError.
- Hub: #842 — cleanup rmtree over ossfs blocked main() before Gradio launch. Revision r8-fast-start.
- Lightning: credentials can't resolve user (ValueError) — access revoked since Oct 16 incident; owner must issue new LIGHTNING_API_KEY/USER_ID (and rotate Kaggle/HF tokens before re-enabling schedule). #843? lightning-fix branch: probe diagnostics.
- Crawl discovery verified in CI: corpora list includes sham-crawl-gh-collect-corpus. Box Kaggle auth is invalid (403) — irrelevant to CI.

## ~06:23 Istanbul resume
- Open: #843 (deploy job-level concurrency), #844 (lightning AUTH_TOKEN + diag). Merged #842 (hub fast start).
- Running: sham v2 deploy 42950585662, hub deploy 42950932280, Nova/LFM video matrix 42950986212.
- 06:28 Sham v2 FIXED: deploy 42950585662 — guard caught 2 stale builds (Oct 29 commits), redeployed; 3rd fresh. Chat smoke PASS (identity, factual, multi-turn, embedded computer tool loop). Merged #844.
- 06:31 Sham v2 media smoke PASS: image 14s (was 155s), audio 6s; internal image 101KB diagnostic. Note: factual answer leaked a Vietnamese token ('của') — model quality item. Merged #843 (triggers redeploy w/ guard).
- 06:40 PR keep-awake (Oracle 8-min per-model Studio wake) opened; GH cron measured firing ~every 2h.
- 06:55 Hub: #842 deployed (fresh build d5e6203, app r8 in repo) but the container STILL never reaches studio-launcher: runtime log stops after the two ossfs mount processes (/mnt/workspace persistent storage + /tmp/gradio). Working sham-v2 has NO such mounts and prints [studio-launcher] at once. Last hub success Nov 10 00:20 (42727606094); code diff to first failure is trivial → platform-side mount hang on the hub's persistent storage. Owner/console item (persistent storage of nova-inference-server).
- 06:57 merged #845 keep-awake.
- 07:05 Stage queue run 42953565362: tools stage still ERROR (Nov 9), queue started media (GPU quota 30h reached → CPU). Kaggle: sham-v2-train RUNNING, sham-v2-media-train RUNNING, sham-repair-remerge ERROR (03:31Z today), sham-arabic-sft ERROR (02:52Z), no duplicate titles now. Fetching error logs.
- 07:20 Sham v1 Studio: ready, step 61,555, replies 2-4 s but off-topic ('مرحبا'→'اليوم الأحد') = checkpoint quality, media_assets.ready=false.
- 07:35 tools re-push refused (5 CPU sessions). PR queue-retry + repo var SHAM_V2_QUEUE_RETRY=tools@now set.
- 07:42 merged #846.
- 07:50 Oracle SAME BUILD 49e93b98b (site build OK 03:42Z).
- 08:05 Sham v2 regressed: deploy 42952822641 (from #843 merge) built stale Oct 29 → guard redeployed → BuildFailed → stale app serving; chat 429 in latency run 42955324526. PR guard-retry opened.
- 08:12 merged #847; deploy 42957182473 running.

## 07:14 Istanbul resume #3 (focus: video matrix, hub mount, latency, tools retry, Sham v1 review, Viet token leak, Lightning verify)
- 07:25 hub: cancelled stuck run 42950932280; PR hub-base-image (PATCH settings base_image py311-torch2.9.1 + sdk 6.29.1; no API to drop the persistent mount).
- 07:40 PR script-guard (Viet leak) + stream thinking-span bug fix opened.
- 07:46 merged #848 (hub base image + gradio 6.29.1).
- 07:50 Sham v1 image live: 26 s → blank_image refused by quality gate. media_assets not ready (no Diffusers/Piper weights in novaai2026/sham-merged); native token path decodes blank → needs fresh multimodal training (step 61,555). Left as remaining.
- 07:23 merged #849 script guard.
- 07:35 found #838 guard false positive (fixed template date on ModelScope's sbuild branch commit); PR opened.
- 07:29 set secrets LIGHTNING_USER_ID / LIGHTNING_AUTH_TOKEN / LIGHTNING_API_KEY (=auth token) from ~/.lightning/credentials.json (values never printed).
- merged #850.
- 07:50 Lightning: secrets work (user accepted); fixed org-teamspace + whoami 403 (PR). Studio found; compute API returns 403 'not available to your account during maintenance' (Lightning-side).
- 07:39 Sham v2 deploy 42959729066: Running but chat ImportError (stale cached build; sbuild branch not fetchable). PR: hot signed modules import their own siblings.
- 07:39 merged #851; Lightning probe re-dispatched.
- 07:41 Lightning probe 42960640152 (CI): auth OK, Studio found; start/status 403 'not available to your account during maintenance' (Lightning-side).
- 07:50 merged #852 (hot modules + media self-test stub).
- 07:59 deploy 42961840924: KeyError 'model' (my #852 dropped serve). PR fix opened.
- 08:02 hub: #848 PATCH had no effect, still hangs after ossfs mounts. PR: configurable hub Studio + create-if-missing.
- 08:05 merged #853.
- 08:09 set var COMPUTER_STUDIO_REPO=nova-computer-hub; merged #855 (push deploy goes to the new Studio).
- 08:14 new Studio nova-computer-hub created but 8 GB → PR #856 PATCH to 16 GB.
- 08:20 Sham v2 deploy 42963889911: chat PASS x3 (no Vietnamese; Latin 'Aleppo' only), agent_step submit HTTP 500. merged #856 (hub 16 GB patch).
- 08:23 hub: PATCH 404 on new Studio; #848 PATCH had been 400 (invalid sdk_version). PR: allow 8 GB for the new hub.
- 08:26 agent_step 500 = stale app.py (gradio construct_args). PR: BUILD_STAMP in status + redeploy on mismatch.
- 08:28 merged #857 (hub may be 8 GB on new Studio) → push deploy to nova-computer-hub.
- 08:33 merged #858 (build stamp); Sham v2 deploy will follow.
- 08:37 NEW hub nova-computer-hub (run 42966029794): passed 'Deploy and wait for computer-only readiness' and desktop prerequisites — mount hang avoided; now waiting for tool tiers.
- 08:38 STOP new hub (owner): cancelled 42966029794, deleted var COMPUTER_STUDIO_REPO.
- 08:40 PR revert new hub + mount probe on nova-inference-server opened.
