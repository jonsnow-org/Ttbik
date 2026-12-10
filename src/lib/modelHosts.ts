// One place that says which hosts may serve the owner's models (Nova, Sham Pro, Sham 1).
// Providers change (ModelScope accounts were blocked, Lightning is a manual host): a host is
// accepted by suffix, and extra suffixes are added with MODEL_HOST_SUFFIXES (comma list) without a code change.
const BUILTIN = [".lightning.ai", ".litng.ai", ".hf.space", ".trycloudflare.com", ".lhr.life", ".sprites.app", ".sslip.io"];   // ".sslip.io": the Oracle box's own public name (Sham Pro is served at /sham-pro behind the box's reverse proxy, no tunnel)

export function hostnameOf(base: string): string {
  try { return new URL(base).hostname.toLowerCase(); } catch { return ""; }
}

export function modelHostAllowed(base: string): boolean {
  const h = hostnameOf(base);
  if (!h) return false;
  // Jest fixtures use reserved `.test` names (never routable); production never accepts them.
  if (process.env.NODE_ENV === "test" && h.endsWith(".test")) return true;
  const extra = (process.env.MODEL_HOST_SUFFIXES || "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
  return [...BUILTIN, ...extra].some((s) => h.endsWith(s.startsWith(".") ? s : "." + s));
}
