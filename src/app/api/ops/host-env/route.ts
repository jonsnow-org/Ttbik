import { NextRequest, NextResponse } from "next/server";
import { HOST_ENV_CLOSES, HOST_ENV_NEVER, claimHostEnv, exportEnv, sameSecret } from "@/lib/hostingOps";
import { derivedToken } from "@/lib/modelEndpoints";

// Owner 2026-12-18 ("بالنسبة للاعدادات السرية للموقع واثر والبوت نعم قم بنقلها"): the Lightning Studio runs the site as one more backup behind the gate
// (hosting/lightning-site). It gets the site's settings here, ONCE, straight from the site over HTTPS: nothing passes through logs, the repository or a person.
// Three locks: the Studio's own host token (derived from CRON_SECRET; only the Studio and the site hold it), one delivery only (hosting_flags row), and a closing date.
// Never sent: the hot wallet's recovery phrase. A backup that serves pages does not need it, and it stays on the primary.
export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const deny = () => NextResponse.json({ ok: false }, { status: 403, headers: { "Cache-Control": "no-store" } });
  if (Date.now() > HOST_ENV_CLOSES) return deny();
  if (String(req.headers.get("x-host-model") || "").trim() !== "shampro") return deny();
  const want = derivedToken("shampro");
  const bearer = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "").trim();
  if (!want || !sameSecret(bearer, want)) return deny();
  if (!(await claimHostEnv("lightning").catch(() => false))) return deny();
  const env = Object.fromEntries(Object.entries(exportEnv()).filter(([k]) => !HOST_ENV_NEVER.includes(k)));
  console.log(`[host-env] exported ${Object.keys(env).length} variables to the Lightning Studio`);
  return NextResponse.json({ ok: true, env }, { headers: { "Cache-Control": "no-store" } });
}
