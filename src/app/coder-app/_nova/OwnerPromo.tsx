"use client";
// Owner panel → Promotion supervisor (src/lib/promoSupervisor.ts). Our projects and their links; the groups the bot is a member of (registered when the bot is added,
// DISABLED until the owner confirms the group's rules allow links); cadence / daily limit / quiet hours per group; a preview that sends nothing; the full log.
// Posts are always sent BY THE BOT inside groups it belongs to — never by the owner's personal account (Telegram Business only reaches private chats).
import { useCallback, useEffect, useState } from "react";
import { Button, Caption, Cell, Input, Section, Select, Spinner, Switch, Textarea } from "@telegram-apps/telegram-ui";

type Api = <T = any>(op: string, body?: Record<string, unknown>) => Promise<T>;
type Project = { id: number; title: string; link: string; pitch: string; enabled: boolean };
type Target = { chatId: string; title: string; username: string; type: string; status: string; allowLinks: boolean; enabled: boolean; cadenceH: number; maxPerDay: number; quietFrom: number; quietTo: number; lastPostAt: string | null; nextAt: string | null; note: string; addedBy: string; pinnedRules?: string; deletions?: number };
type Log = { at: string; chatId: string; projectId: number | null; status: string; text: string; note: string; composer: string };
type Click = { code: string; projectId: number; chatId: string; targetUrl: string; clicks: number };
type Outlet = { id: string; name: string; url: string; enabled: boolean; cadenceH: number; lastPostAt: string | null; nextAt: string | null; note: string };
type Conn = { id: string; kind: string; name: string; enabled: boolean; approval: "draft" | "auto"; label: string; target: string; cadenceH: number; lastPostAt: string | null; nextAt: string | null; note: string; linked: boolean };
type Draft = { id: string; connectorId: string; kind: string; projectId: number | null; text: string; status: string; note: string; createdAt: string };
type Data = { model: string; on: string; projects: Project[]; targets: Target[]; log: Log[]; limits: { minCadenceH: number; maxCadenceH: number; maxPerDayCap: number }; clicks?: Click[]; outlets?: Outlet[]; instructions?: string; connectors?: Conn[]; drafts?: Draft[]; kinds?: string[] };

export default function OwnerPromo({ ar, api, haptic }: { ar: boolean; api: Api; haptic: (k: "success" | "error") => void }) {
  const [d, setD] = useState<Data | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [np, setNp] = useState({ title: "", link: "", pitch: "" });
  const [sugg, setSugg] = useState<{ title: string; link: string; template: string }[] | null>(null);
  const [prev, setPrev] = useState<{ chatId: string; text: string; composer: string } | null>(null);
  const [model, setModel] = useState<"coder" | "sham_v2">("coder");
  const [wh, setWh] = useState({ name: "", url: "" });
  const [instr, setInstr] = useState<string | null>(null);
  const [nc, setNc] = useState({ kind: "webhook", name: "", target: "", secret: "" });
  const load = useCallback(async () => {
    try { const next = await api<Data>("promo", { model }); setD(next); setInstr(null); setErr(""); } catch (e: any) { setErr(String(e?.message || e)); }
  }, [api, model]);
  useEffect(() => { void load(); }, [load]);
  const act = async (key: string, body: Record<string, unknown>, after?: (r: any) => void) => {
    setBusy(key); setErr("");
    try { const r = await api("promo_set", { model, ...body }); haptic("success"); after?.(r); await load(); } catch (e: any) { setErr(String(e?.message || e)); haptic("error"); }
    setBusy("");
  };
  const when = (iso: string | null) => (iso ? new Intl.DateTimeFormat(ar ? "ar-SY" : "en-GB", { timeZone: "Europe/Istanbul", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).format(new Date(iso)) + " TRT" : "—");
  if (!d) return <Section>{err ? <Cell multiline before="⚠️">{err}</Cell> : <Cell before={<Spinner size="s" />}>{ar ? "جارٍ التحميل…" : "Loading…"}</Cell>}</Section>;
  const title = (id: number | null) => d.projects.find((p) => p.id === id)?.title || "—";
  const group = (id: string) => d.targets.find((t) => t.chatId === id)?.title || id;
  const hours = Array.from({ length: 24 }, (_, h) => h);
  const STATUS: Record<string, string> = ar ? { sent: "نُشر", skip: "تخطٍّ", fail: "فشل", info: "معلومة" } : { sent: "sent", skip: "skipped", fail: "failed", info: "info" };
  return (
    <>
      {err && <Section><Cell multiline before="⚠️">{err}</Cell></Section>}
      <Section header={ar ? "📣 مشرف الترويج" : "📣 Promotion supervisor"}
        footer={ar ? "لكل نموذج مشرفه الخاص (تعليماته وموصلاته وجدولته وسجله). عند التبديل إلى نوفا أو شام برو يتولى ذلك النموذج إعداداته وحده، بلا توجيه متقاطع. ينشر البوت نفسه — لا حسابك الشخصي ولا userbot — في المجموعات العامة إن كان عضواً فيها ويُسمح للأعضاء بالنشر، أو إن كان مشرفاً، وبعد تأكيدك أن قوانينها (بما فيها الرسالة المثبتة) تسمح بالروابط. المنشورات التي تخرج باسمك على الموصلات (يوتيوب، فيسبوك، إكس، جيميل، أو بوابة HTTPS) تُحفظ كمسودة حتى توافق. المفتاح مغلق افتراضياً وللمالك فقط."
          : "Each model has its own supervisor (instructions, connectors, schedule, log). Switching to Nova or Sham Pro loads that model’s settings only, with no cross-routing. The bot itself — never your personal account and never a userbot — posts in public groups where it is a member and members may post, or where it is an admin, after you confirm the rules (including the pinned message) allow links. Posts that go out in your name on linked outlets (YouTube, Facebook, X, Gmail, or an HTTPS webhook) are saved as a draft until you approve them. Default off, owner only."}>
        <Select header={ar ? "المشرف" : "Supervisor"} value={model} disabled={!!busy} onChange={(e) => setModel(e.target.value as "coder" | "sham_v2")}>
          <option value="coder">{ar ? "نوفا" : "Nova"}</option>
          <option value="sham_v2">{ar ? "شام برو" : "Sham Pro"}</option>
        </Select>
        <Select header={ar ? "الحالة" : "Status"} value={d.on} disabled={busy === "switch"} onChange={(e) => void act("switch", { what: "switch", value: e.target.value })}>
          <option value="off">{ar ? "مُطفأ" : "Off"}</option>
          <option value="owner">{ar ? "مُفعّل (للمالك فقط)" : "On (owner only)"}</option>
        </Select>
      </Section>

      <Section header={ar ? "📝 تعليمات المالك" : "📝 Owner instructions"}
        footer={ar ? "تتحكم بالنبرة والمحتوى والحدود لهذا النموذج فقط. تُمرَّر إلى صياغة المنشور واختيار المشروع، ولا تُنشر كما هي."
          : "Control tone, content and limits for this model only. They are passed to the composer and the strategist, and are never posted as-is."}>
        <Textarea value={instr ?? d.instructions ?? ""} onChange={(e) => setInstr(e.target.value)} placeholder={ar ? "مثال: نبرة هادئة، بلا وعود ربح، ولا تذكر أسعاراً غير مكتوبة هنا." : "e.g. Calm tone, no profit promises, never quote a price that is not written here."} />
        <Cell><Button size="s" mode="bezeled" loading={busy === "instr"} onClick={() => void act("instr", { what: "instructions", text: instr ?? d.instructions ?? "" })}>{ar ? "حفظ التعليمات" : "Save instructions"}</Button></Cell>
      </Section>

      <Section header={ar ? "🧩 مشاريعنا وروابطها" : "🧩 Our projects & links"}>
        {d.projects.length === 0 && <Cell multiline>{ar ? "لا مشاريع بعد. أضف بوت الوظائف والمتجر مثلًا، أو اقرأ بوتاتنا تلقائيًا." : "No projects yet. Add e.g. the jobs bot and the store, or read our bots automatically."}</Cell>}
        {d.projects.map((p) => (
          <Cell key={p.id} multiline subtitle={<span dir="ltr">{p.link}</span>} description={p.pitch || undefined}
            after={<span style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <Switch checked={p.enabled} disabled={busy === `p${p.id}`} onChange={(e) => void act(`p${p.id}`, { what: "project_update", id: p.id, enabled: e.currentTarget.checked })} />
              <Button size="s" mode="plain" disabled={busy === `pd${p.id}`} onClick={() => void act(`pd${p.id}`, { what: "project_delete", id: p.id })}>🗑</Button>
            </span>}>{p.title}</Cell>
        ))}
        <Input header={ar ? "الاسم" : "Name"} placeholder={ar ? "بوت فرص العمل" : "Jobs bot"} value={np.title} onChange={(e) => setNp({ ...np, title: e.target.value })} />
        <Input header={ar ? "الرابط" : "Link"} placeholder="@JobsBot / https://t.me/…" value={np.link} onChange={(e) => setNp({ ...np, link: e.target.value })} />
        <Textarea header={ar ? "ماذا يقدّم (يساعد في صياغة الرسائل)" : "What it offers (helps write the posts)"} value={np.pitch} onChange={(e) => setNp({ ...np, pitch: e.target.value })} />
        <Cell>
          <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Button size="s" loading={busy === "add"} disabled={!np.title || !np.link} onClick={() => void act("add", { what: "project_add", ...np }, () => setNp({ title: "", link: "", pitch: "" }))}>{ar ? "➕ إضافة" : "➕ Add"}</Button>
            <Button size="s" mode="bezeled" loading={busy === "suggest"} onClick={() => void act("suggest", { what: "suggest" }, (r) => setSugg(r.suggestions || []))}>{ar ? "🤖 اقرأ بوتاتنا" : "🤖 Read our bots"}</Button>
          </span>
        </Cell>
        {sugg && (sugg.length === 0
          ? <Cell multiline><Caption>{ar ? "لا بوتات جديدة لإضافتها." : "No new bots to add."}</Caption></Cell>
          : sugg.map((s) => <Cell key={s.link} subtitle={<span dir="ltr">{s.link} · {s.template}</span>}
              after={<Button size="s" mode="bezeled" onClick={() => void act(`s${s.link}`, { what: "project_add", title: s.title, link: s.link, pitch: "" }, () => setSugg(sugg.filter((x) => x.link !== s.link)))}>➕</Button>}>{s.title}</Cell>))}
      </Section>

      <Section header={ar ? "👥 المجموعات المستهدفة" : "👥 Target groups"}
        footer={ar ? "تظهر المجموعة هنا تلقائيًا عند إضافة البوت إليها، مُعطّلة. فعّلها فقط بعد التأكد من أن قوانينها تسمح بنشر الروابط. إن كان وصف المجموعة يمنع الروابط أو أُخرج البوت منها يُوقف النشر فيها تلقائيًا ويُبلغك."
          : "A group appears here automatically when the bot is added to it, disabled. Enable it only after checking its rules allow links. If its description forbids links or the bot is removed, posting there stops automatically and you are told."}>
        {d.targets.length === 0 && <Cell multiline>{ar ? "لا مجموعات بعد. أضف البوت إلى مجموعة عامة تسمح بالروابط (عضوًا أو مشرفًا)." : "No groups yet. Add the bot to a public group that allows links (as a member or admin)."}</Cell>}
        {d.targets.map((t) => (
          <div key={t.chatId}>
            <Cell multiline subtitle={`${t.username ? "@" + t.username + " · " : ""}${t.type} · ${t.status}${t.deletions ? (ar ? ` · حُذف ${t.deletions}` : ` · ${t.deletions} deleted`) : ""}`} description={t.pinnedRules ? (ar ? `القواعد المثبتة: ${t.pinnedRules.slice(0, 140)}` : `Pinned rules: ${t.pinnedRules.slice(0, 140)}`) : (t.note || (ar ? `آخر نشر: ${when(t.lastPostAt)} · التالي: ${when(t.nextAt)}` : `Last: ${when(t.lastPostAt)} · Next: ${when(t.nextAt)}`))}>{t.title || t.chatId}</Cell>
            <Cell Component="label" after={<Switch checked={t.allowLinks} disabled={busy === `l${t.chatId}`} onChange={(e) => void act(`l${t.chatId}`, { what: "target_update", chatId: t.chatId, allowLinks: e.currentTarget.checked, ...(e.currentTarget.checked ? {} : { enabled: false }) })} />}>{ar ? "أكّدتُ أن قوانينها تسمح بالروابط" : "I confirmed its rules allow links"}</Cell>
            <Cell Component="label" after={<Switch checked={t.enabled} disabled={!t.allowLinks || busy === `e${t.chatId}`} onChange={(e) => void act(`e${t.chatId}`, { what: "target_update", chatId: t.chatId, enabled: e.currentTarget.checked })} />}>{ar ? "النشر فيها مُفعّل" : "Posting enabled"}</Cell>
            <Select header={ar ? "كل كم ساعة" : "Every (hours)"} value={String(t.cadenceH)} onChange={(e) => void act(`c${t.chatId}`, { what: "target_update", chatId: t.chatId, cadenceH: Number(e.target.value) })}>
              {[6, 12, 24, 48, 72, 168].map((h) => <option key={h} value={h}>{h}</option>)}
            </Select>
            <Select header={ar ? "حدّ يومي" : "Daily limit"} value={String(t.maxPerDay)} onChange={(e) => void act(`m${t.chatId}`, { what: "target_update", chatId: t.chatId, maxPerDay: Number(e.target.value) })}>
              {Array.from({ length: d.limits.maxPerDayCap }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
            </Select>
            <Select header={ar ? "هدوء من (TRT)" : "Quiet from (TRT)"} value={String(t.quietFrom)} onChange={(e) => void act(`qf${t.chatId}`, { what: "target_update", chatId: t.chatId, quietFrom: Number(e.target.value) })}>
              {hours.map((h) => <option key={h} value={h}>{h}:00</option>)}
            </Select>
            <Select header={ar ? "هدوء حتى (TRT)" : "Quiet until (TRT)"} value={String(t.quietTo)} onChange={(e) => void act(`qt${t.chatId}`, { what: "target_update", chatId: t.chatId, quietTo: Number(e.target.value) })}>
              {hours.map((h) => <option key={h} value={h}>{h}:00</option>)}
            </Select>
            <Cell>
              <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <Button size="s" mode="bezeled" loading={busy === `v${t.chatId}`} onClick={() => void act(`v${t.chatId}`, { what: "verify", chatId: t.chatId }, (r) => setErr(r.ok ? "" : String(r.note || "")))}>{ar ? "🔎 تحقّق من تيليجرام" : "🔎 Check with Telegram"}</Button>
                {d.projects[0] && <Button size="s" mode="bezeled" loading={busy === `pv${t.chatId}`} onClick={() => void act(`pv${t.chatId}`, { what: "preview", chatId: t.chatId, projectId: d.projects.find((p) => p.enabled)?.id ?? d.projects[0].id }, (r) => setPrev({ chatId: t.chatId, text: r.text, composer: r.composer }))}>{ar ? "👁 معاينة (لا تُرسل)" : "👁 Preview (not sent)"}</Button>}
                {t.enabled && t.allowLinks && <Button size="s" loading={busy === `now${t.chatId}`} onClick={() => void act(`now${t.chatId}`, { what: "post_now", chatId: t.chatId, projectId: d.projects.find((p) => p.enabled)?.id })}>{ar ? "🚀 انشر الآن" : "🚀 Post now"}</Button>}
                <Button size="s" mode="plain" loading={busy === `d${t.chatId}`} onClick={() => void act(`d${t.chatId}`, { what: "target_delete", chatId: t.chatId })}>🗑</Button>
              </span>
            </Cell>
            {prev?.chatId === t.chatId && <Cell multiline subtitle={prev.composer === "nova" ? (ar ? "كتبها نوفا" : "Written by Nova") : (ar ? "قالب جاهز" : "Template")}><span style={{ whiteSpace: "pre-wrap" }}>{prev.text || (ar ? "لا نص جديد متاح" : "No fresh text")}</span></Cell>}
          </div>
        ))}
      </Section>

      <Section header={ar ? "🔗 بوابات النشر المصرّح بها" : "🔗 Authorised publishing webhooks"}
        footer={ar ? "رابط HTTPS تستلمه أداتك (Postiz أو Buffer أو غيرها). تبقى مغلقة حتى تفعّلها. موصلات سلاك وديسكورد هنا للقراءة فقط، فلا يُنشر عبرها." : "An HTTPS URL your tool (Postiz, Buffer, …) accepts. Stays off until you enable it. Slack/Discord connectors in this app are read-only, so nothing is posted through them."}>
        {(d.outlets || []).map((o) => (
          <Cell key={o.id} multiline subtitle={<span dir="ltr">{o.url}</span>} description={o.note || (ar ? `آخر نشر: ${when(o.lastPostAt)}` : `Last: ${when(o.lastPostAt)}`)}
            after={<span style={{ display: "flex", gap: 6 }}><Switch checked={o.enabled} disabled={busy === `oe${o.id}`} onChange={(e) => void act(`oe${o.id}`, { what: "outlet_update", id: o.id, enabled: e.currentTarget.checked })} /><Button size="s" mode="plain" onClick={() => void act(`od${o.id}`, { what: "outlet_delete", id: o.id })}>🗑</Button></span>}>{o.name}</Cell>
        ))}
        <Input header={ar ? "الاسم" : "Name"} value={wh.name} onChange={(e) => setWh({ ...wh, name: e.target.value })} />
        <Input header="HTTPS" placeholder="https://…" value={wh.url} onChange={(e) => setWh({ ...wh, url: e.target.value })} />
        <Cell><Button size="s" loading={busy === "wh"} disabled={!wh.url} onClick={() => void act("wh", { what: "outlet_add", ...wh }, () => setWh({ name: "", url: "" }))}>{ar ? "➕ إضافة بوابة" : "➕ Add webhook"}</Button></Cell>
      </Section>

      <Section header={ar ? "🔗 الموصلات (يوتيوب، فيسبوك، إكس، جيميل، أي موقع)" : "🔗 Connectors (YouTube, Facebook, X, Gmail, any site)"}
        footer={ar ? "اربط كل موصل من هنا. يُحفظ السر مشفّراً ولا يُعرض مرة أخرى. المنشور باسمك يُحفظ كمسودة حتى توافق (يمكنك تفعيل الإرسال التلقائي بعد الربط). لا نستخدم Slack أو Discord للنشر من هنا."
          : "Link each outlet here. The secret is stored encrypted and never shown again. A post in your name is saved as a draft until you approve it (you can opt into auto-send after linking). Slack and Discord are not used for posting here."}>
        {(d.connectors || []).length === 0 && <Cell multiline>{ar ? "لا موصلات بعد لهذا النموذج." : "No connectors for this model yet."}</Cell>}
        {(d.connectors || []).map((c) => (
          <div key={c.id}>
            <Cell multiline subtitle={`${c.kind} · ${c.linked ? (ar ? "مرتبط" : "linked") : (ar ? "بلا سر" : "no secret")}${c.label ? " · " + c.label : ""}${c.target ? " · " + c.target : ""}`} description={c.note || undefined}
              after={<span style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <Switch checked={c.enabled} disabled={!c.linked || busy === `ce${c.id}`} onChange={(e) => void act(`ce${c.id}`, { what: "connector_update", id: c.id, enabled: e.currentTarget.checked })} />
                <Button size="s" mode="plain" disabled={busy === `cd${c.id}`} onClick={() => void act(`cd${c.id}`, { what: "connector_delete", id: c.id })}>🗑</Button>
              </span>}>{c.name}</Cell>
            <Select header={ar ? "الموافقة" : "Approval"} value={c.approval} disabled={busy === `ca${c.id}`} onChange={(e) => void act(`ca${c.id}`, { what: "connector_update", id: c.id, approval: e.target.value })}>
              <option value="draft">{ar ? "مسودة ثم موافقتك (افتراضي)" : "Draft, then your approval (default)"}</option>
              <option value="auto">{ar ? "إرسال تلقائي بعد التفعيل" : "Auto-send once enabled"}</option>
            </Select>
          </div>
        ))}
        <Select header={ar ? "النوع" : "Kind"} value={nc.kind} onChange={(e) => setNc({ ...nc, kind: e.target.value })}>
          {(d.kinds || ["youtube", "facebook", "x", "gmail", "webhook"]).map((k) => <option key={k} value={k}>{({ youtube: ar ? "يوتيوب" : "YouTube", facebook: ar ? "فيسبوك" : "Facebook", x: "X", gmail: "Gmail", webhook: ar ? "بوابة HTTPS" : "HTTPS webhook" } as Record<string, string>)[k] || k}</option>)}
        </Select>
        <Input header={ar ? "الاسم" : "Name"} value={nc.name} onChange={(e) => setNc({ ...nc, name: e.target.value })} />
        <Input header={nc.kind === "gmail" ? (ar ? "البريد الوجهة" : "Destination email") : nc.kind === "facebook" ? (ar ? "معرّف الصفحة" : "Page id") : nc.kind === "webhook" ? "HTTPS" : (ar ? "الهدف (اختياري)" : "Target (optional)")} placeholder={nc.kind === "webhook" ? "https://…" : ""} value={nc.target} onChange={(e) => setNc({ ...nc, target: e.target.value })} />
        <Input header={ar ? "السر (رمز أو رمز تحديث، يُحفظ مشفّراً)" : "Secret (token or refresh token, stored encrypted)"} value={nc.secret} onChange={(e) => setNc({ ...nc, secret: e.target.value })} />
        <Cell><Button size="s" loading={busy === "nc"} disabled={nc.kind !== "webhook" && !nc.secret} onClick={() => void act("nc", { what: "connector_add", ...nc }, () => setNc({ kind: nc.kind, name: "", target: "", secret: "" }))}>{ar ? "➕ ربط الموصل" : "➕ Link connector"}</Button></Cell>
      </Section>

      <Section header={ar ? "✉️ مسودات بانتظار موافقتك" : "✉️ Drafts waiting for your approval"}
        footer={ar ? "لا يُرسل شيء باسمك حتى توافق. الرفض يحذف المسودة من قائمة الانتظار." : "Nothing goes out in your name until you approve it. Rejecting removes it from the queue."}>
        {!(d.drafts || []).length && <Cell>{ar ? "لا مسودات معلقة." : "No pending drafts."}</Cell>}
        {(d.drafts || []).map((dr) => (
          <Cell key={dr.id} multiline subtitle={`${dr.kind} · ${dr.note || ""} · ${when(dr.createdAt)}`}
            after={<span style={{ display: "flex", gap: 6 }}>
              <Button size="s" loading={busy === `da${dr.id}`} onClick={() => void act(`da${dr.id}`, { what: "draft_approve", id: dr.id })}>{ar ? "موافقة وإرسال" : "Approve & send"}</Button>
              <Button size="s" mode="plain" loading={busy === `dx${dr.id}`} onClick={() => void act(`dx${dr.id}`, { what: "draft_reject", id: dr.id })}>{ar ? "رفض" : "Reject"}</Button>
            </span>}>{dr.text.slice(0, 200)}</Cell>
        ))}
      </Section>

      <Section header={ar ? "🖱 النقرات" : "🖱 Clicks"}>
        {!(d.clicks || []).length && <Cell>{ar ? "لا نقرات بعد. كل منشور يُرسل برابط تتبّع /p/… على موقعنا." : "No clicks yet. Each post uses a /p/… tracking link on our site."}</Cell>}
        {(d.clicks || []).map((c) => <Cell key={c.code} multiline subtitle={<span dir="ltr">{c.targetUrl}</span>}>{`/p/${c.code} · ${c.clicks}`}</Cell>)}
      </Section>

      <Section header={ar ? "🧾 السجل" : "🧾 Log"}>
        {d.log.length === 0 && <Cell>{ar ? "لا شيء بعد." : "Nothing yet."}</Cell>}
        {d.log.map((l, i) => (
          <Cell key={i} multiline subtitle={`${when(l.at)} · ${group(l.chatId)}${l.projectId ? " · " + title(l.projectId) : ""}${l.composer ? " · " + l.composer : ""}`} description={l.note || undefined}>
            {`${STATUS[l.status] || l.status}${l.text ? ": " + l.text.slice(0, 160) : ""}`}
          </Cell>
        ))}
        <Cell><Button size="s" mode="bezeled" onClick={() => void load()}>{ar ? "🔄 تحديث" : "🔄 Refresh"}</Button></Cell>
      </Section>
    </>
  );
}
