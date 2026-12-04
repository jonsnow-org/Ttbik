import { NextRequest, NextResponse } from "next/server";
import { isCronAuthorized } from "@/lib/cronAuth";
import { lastWatchReport, runModelWatch } from "@/lib/modelWatch";

/**
 * The hourly model supervision of src/lib/modelWatch.ts, readable (and runnable) from outside.
 * `?run=1` checks now; without it this returns the last tick of the always-on host. Cron-secret only:
 * the response names endpoints and statuses, so it is not public.
 */
export async function GET(req: NextRequest) {
  if (!isCronAuthorized(req)) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  if (req.nextUrl.searchParams.get("run") === "1") {
    return NextResponse.json(await runModelWatch());
  }
  const report = lastWatchReport();
  return NextResponse.json(report ?? { note: "no tick yet on this host", check: "/api/ops/models-watch?run=1" });
}
