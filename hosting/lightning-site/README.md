# The site as a backup on the Lightning Studio

Owner 2026-12-16: Lightning is one more backup path for our sites, not a move. Owner 2026-12-18: yes to moving the site's settings there.

- Order in the gate (cloudflare/site-gate): Vercel, then InstaBox, then the other backups, Lightning last (`REGISTRY_ORIGINS lightning=lightning-site`).
- `site.sh` runs every ~45 s from `hosting/oracle/run.sh ensure` on the Studio while `ON` exists. It:
  1. takes the site's settings once from `POST /api/ops/host-env` (the Studio's Sham Pro host token, one delivery, closes 2026-12-25; the hot wallet phrase is never sent) into `~/models/site/site.json` (chmod 600);
  2. builds the site in one of two folders (slot a / slot b) and runs it from that same folder (Next links its standalone output to the build by absolute path) when there is none, or every 6 hours when the code moved on (only with 4.5 GB free, nice 19);
  3. keeps `node server.js` on 127.0.0.1:3000 and a cloudflared quick tunnel up;
  4. writes `model-endpoints/lightning-site.json` (`ready` only when /api/health answers locally and through the tunnel).
- Sham Pro stays the Studio's main job: the site is the first process the kernel stops if memory runs out.
- To stop: delete `ON`. To give the settings again (a new Studio): delete the `host_env_taken_lightning` row in `hosting_flags`, with the owner's yes.

## The media bot's engine (media.sh, on while `MEDIA_ON` exists)
- Built from `media-bot/` with Docker on the Studio, run with `MEDIA_ENGINE_ROLE=lightning`: it never registers at the front door and never moves Telegram's webhook.
- The site's front door (`src/lib/mediaFrontDoor.ts`) tries the primary, then the backup, then this engine, read from `model-endpoints/lightning-media.json` (ready, under 10 minutes old, a trycloudflare address only).
- Settings: `BOT_TOKEN`, `FEED_SECRET`, `NOVA_CREDENTIAL_KEY`, `OWNER_ID` from the site's settings file. Not on Lightning: the archive channel and YouTube cookies (those stay on InstaBox), so YouTube downloads may fail on this copy.

## Athar, view-only (athar.sh, on while `ATHAR_ON` exists)
- Owner 2026-12-18 left the choice to us. Athar's purchase records and settings live on InstaBox only, so the Lightning copy is **view-only**: built with `NEXT_PUBLIC_ATHAR_READ_ONLY=1`, it opens no wallet payment (`athar/web/components/ui.tsx` useSend) and its API refuses every write (`athar/web/middleware.ts`). It has no admin path and no upload key, and an empty data folder of its own.
- athar-meta tries it last, after InstaBox and Oracle (`ATHAR_REGISTRY_ORIGINS lightning-athar`, address from `model-endpoints/lightning-athar.json`, ready and under 10 minutes old).
- The legal takedown list (`hidden.json`) lives on InstaBox; none exists today. If one is added there, copy it here too.
