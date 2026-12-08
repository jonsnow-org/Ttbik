// The owner panel's GitHub reads WITHOUT a personal token (2026-12-08). PANEL_GITHUB_TOKEN is a fine-grained token that expires (the stored one on 2026-12-08 17:07 UTC), and when it does every
// training / census / monitor view in the panel goes empty. A GitHub Actions workflow (.github/workflows/panel-feed.yml, scripts/panel_feed.py) now publishes what the panel reads (the last runs of
// the watched workflows and the status lines of their logs) to the public branch `panel-data` with the run's own GITHUB_TOKEN, which never expires. This file answers the three GitHub API shapes the
// panel uses from that feed, so coderPanel.ts and trainingCensus.ts keep their parsers unchanged: a token still works first when it is set and valid.
const REPO = "jonsnow-org/Ttbik";
type F = typeof fetch;
export type Feed = { at: string; runs: Record<string, { id: number; created_at: string; status: string; conclusion: string | null; event?: string; html_url?: string }[]>; logs: Record<string, string> };

let cached: { at: number; feed: Feed | null } | null = null;

export async function readFeed(f: F = fetch, now = Date.now()): Promise<Feed | null> {
  if (cached && now - cached.at < 120_000) return cached.feed;
  const r = await f(`https://raw.githubusercontent.com/${REPO}/panel-data/feed.json`, { cache: "no-store", signal: AbortSignal.timeout(10000) }).catch(() => null);
  const j = r?.ok ? ((await r.json().catch(() => null)) as Feed | null) : null;
  const feed = j && typeof j === "object" && j.runs && j.logs ? j : null;
  cached = { at: now, feed };
  return feed;
}
export const resetFeedCache = () => { cached = null; };

const json = (v: unknown) => new Response(JSON.stringify(v), { status: 200, headers: { "Content-Type": "application/json" } });

/** The answer the feed gives to one of the panel's GitHub API reads, or null when it has none. */
export async function feedAnswer(f: F, path: string): Promise<Response | null> {
  const feed = await readFeed(f);
  if (!feed) return null;
  let m = path.match(/^\/actions\/workflows\/([^/?]+)\/runs\?(.*)$/);
  if (m) {
    const key = /status=success/.test(m[2]) ? `${m[1]}?success` : m[1];
    const list = feed.runs[key];
    if (!list) return null;
    const per = Number((m[2].match(/per_page=(\d+)/) || [])[1]) || 5;
    return json({ workflow_runs: list.slice(0, per) });
  }
  m = path.match(/^\/actions\/runs\/(\d+)\/jobs/);
  if (m) return feed.logs[m[1]] !== undefined ? json({ jobs: [{ id: Number(m[1]) }] }) : null;
  m = path.match(/^\/actions\/jobs\/(\d+)\/logs/);
  if (m) return feed.logs[m[1]] !== undefined ? new Response(feed.logs[m[1]], { status: 200 }) : null;
  return null;
}

/** GitHub with the token when there is one and it works, else the feed. */
export async function ghRead(f: F, path: string, token: string, init: RequestInit = {}): Promise<Response> {
  if (token) {
    const r = await f(`https://api.github.com/repos/${REPO}${path}`, { ...init, headers: { Accept: "application/vnd.github+json", "User-Agent": "coder-panel", Authorization: `Bearer ${token}`, ...(init.headers || {}) }, signal: AbortSignal.timeout(15000) }).catch(() => null);
    if (r && r.ok) return r;
    const fb = await feedAnswer(f, path);
    return fb || r || new Response("", { status: 503 });
  }
  return (await feedAnswer(f, path)) || new Response("", { status: 404 });
}
