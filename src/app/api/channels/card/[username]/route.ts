import { NextResponse } from "next/server";
import { cachedAudit } from "@/lib/channels/directory";
import { GRADE_LABEL, normalizeChannel } from "@/lib/channels/auditRules";

// Shareable stats card (SVG) for a channel owner's description, post or site: real post views, reach and the ☑️ badge, from the
// cached audit only (never fetches t.me), with the site's address so every card brings readers back to the report.
export const dynamic = "force-dynamic";
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
const fmt = (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString("ar-EG"));

export async function GET(_req: Request, { params }: { params: Promise<{ username: string }> }) {
  const u = normalizeChannel(decodeURIComponent((await params).username));
  const a = u ? await cachedAudit(u).catch(() => null) : null;
  const title = a ? esc(String(a.report.title || u).slice(0, 34)) : esc(u ? `@${u}` : "قناة");
  const line1 = a ? `مشاهدات المنشور ${fmt(a.report.medianViews)} · وصول ${a.report.reachPct ?? "—"}%` : "افحص القناة مجاناً على شام آي";
  const line2 = a ? `التقييم: ${GRADE_LABEL[a.report.grade]}${a.verified ? " · ☑️ موثّقة" : ""}` : "";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="480" height="140" viewBox="0 0 480 140" direction="rtl">
<rect width="480" height="140" rx="18" fill="#0f172a"/>
<text x="456" y="40" fill="#fbbf24" font-family="Tahoma, Arial, sans-serif" font-size="13" text-anchor="end">فحص قناة تيليجرام · شام آي</text>
<text x="456" y="72" fill="#ffffff" font-family="Tahoma, Arial, sans-serif" font-size="20" font-weight="bold" text-anchor="end">${title}</text>
<text x="456" y="100" fill="#cbd5e1" font-family="Tahoma, Arial, sans-serif" font-size="14" text-anchor="end">${esc(line1)}</text>
<text x="456" y="124" fill="#86efac" font-family="Tahoma, Arial, sans-serif" font-size="13" text-anchor="end">${esc(line2)}</text>
</svg>`;
  return new NextResponse(svg, { headers: { "content-type": "image/svg+xml; charset=utf-8", "cache-control": "public, max-age=3600" } });
}
