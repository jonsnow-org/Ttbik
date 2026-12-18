# الاستضافة: الانتقال من Vercel Hobby إلى Oracle خلف بوابة Cloudflare (2026-10-18)

> **الحالة (2026-10-18):** نُفّذ النقل. البوابة `ttbik-gate.jonsnowx1r.workers.dev` تخدم من Oracle (الأساسي) وVercel احتياطي؛ الويبهوكات الـ13 على البوابة؛ `site.json` يضبط الهوية؛ المهام المجدولة تعمل من GitHub (`CRONS_ON`) وأُزيلت من `vercel.json`. التحويل بين الخوادم من لوحة «🌐 الاستضافة» في بوت أثر. نشر البوابة يتم من مشروع Cloudflare Workers Builds `ttbik-gate` (Root directory `cloudflare/site-gate`).

> **تحديث 2026-12-15 (أمر المالك):** Vercel هو **الأساسي** للموقع خلف البوابة، ثم InstaBox، ثم Oracle؛ كلما سقط خادم انتقل الطلب إلى التالي (المتغير `VERCEL_FIRST: "on"` في `cloudflare/site-gate/wrangler.jsonc`). المهام المجدولة وبث الفيديو والصوت تبقى على خوادمنا. إن ردّ Vercel بـ402 أو 5xx أو لم يردّ، تتجاوزه البوابة لبعض الوقت. حذف السطر يعيد الترتيب السابق. تطبيق أثر (`athar-meta`) ومحرك بوت الوسائط (Python) لا يعملان على Vercel، فيبقيان على InstaBox ثم Oracle.

## 1) لماذا ننتقل
صفحة الاستخدام العادل في فيرسيل ([Fair Use Guidelines](https://vercel.com/docs/limits/fair-use-guidelines)، محدّثة 2026-09-14): خطة Hobby «للاستخدام الشخصي غير التجاري فقط»، والتجاري يشمل معالجة دفعات الزوار وتضمين الإعلانات والإعلان عن بيع خدمة (التبرعات ليست تجارية). عندنا إعلانات ودفعات وترقيات. وتعليق المشروع يوقف **كل ويبهوكات البوتات** دفعة واحدة. فتصميم النقل هدفه: أن لا يكون في فيرسيل شيء حرِج، وأن يكون الرجوع إليه ضغطة زر.

## 2) المقارنة والقرار (بلا أي تكلفة)
| الخيار | ما تقوله مصادره | الحكم |
|---|---|---|
| **Render المجاني** | الوثائق: «لا تستخدمه في تطبيقات الإنتاج»؛ ينام بعد 15 دقيقة (والإيقاظ نحو دقيقة)؛ 750 ساعة شهرياً ثم يُعلَّق؛ لا قرص دائم؛ Postgres المجاني ينتهي بعد 30 يوماً ([Render](https://render.com/docs/free)) | مرفوض للإنتاج |
| **Netlify المجاني** | 300 رصيد: نحو 1.5 مليون طلب أو 15 GB، ولم تنصّ الصفحة هل التجاري مسموح ولا ماذا يحدث عند النفاد ولا هل تعمل مهام الخلفية لتطبيق Next كامل ([Netlify](https://www.netlify.com/pricing/)) | غير مؤكد وسقف صغير: لا |
| **Oracle Always Free + بوابة Cloudflare** | Oracle جاهز عندنا (Caddy، حاوية الموقع، وكيل التحديث والنسخ الاحتياطي). Cloudflare Workers المجاني: 100 ألف طلب يومياً للحساب، و10ms معالج لكل طلب ([Cloudflare](https://developers.cloudflare.com/workers/platform/limits/)) | **المختار** |

ما لم أستطع تأكيده من المصدر: نص شروط Oracle وCloudflare حول الاستخدام التجاري للخطة المجانية (لم تُظهره الصفحات التي وصلت إليها). لم أجد فيهما حظراً كحظر فيرسيل، لكن **اقرأ الشروط بنفسك مرة** قبل الاعتماد. الخطر الذي تذكره Oracle صراحة: الجهاز الخامل أسبوعاً (أقل من 20% معالج وشبكة وذاكرة) قد يُسترد، وجهازنا مشغول.

## 3) البنية
```
تيليجرام / المتصفح / التطبيقات المصغرة / مهام GitHub المجدولة
                      │
          https://ttbik-gate.jonsnowx1r.workers.dev     ← عنوان واحد دائم (Cloudflare Worker: cloudflare/site-gate)
                 │ تلقائي: Oracle أولاً، وVercel إن لم يرد Oracle
        ┌────────┴─────────┐
   Oracle (الأساسي)     Vercel (الاحتياطي)
   Caddy → حاوية site    ttbik.vercel.app
        └────────┬─────────┘
       قاعدة البيانات نفسها (DATABASE_URL)
```
- كل شيء يشير إلى عنوان البوابة، فتبديل الخادم **لا يعني إعادة تسجيل ويبهوكات**.
- **لا أسرار في Cloudflare.** البوابة لا تحمل مفتاحاً ولا توكن بوت. أمر التحويل يصدر من **بوت أثر (لوحة المالك)** فينشئ في قاعدتنا رمزاً لمرة واحدة عمره دقيقتان، ثم يطلب من البوابة تطبيقه، فتسأل البوابة الخادمين (`/api/ops/gate-verify`) هل الرمز صحيح وماذا يسمح به، فيُستهلك. لا أحد غيرنا يستطيع إنشاء رمز.
- **تحويل تلقائي** حين يفشل Oracle (انقطاع الاتصال أو 502/503/504). خطأ تطبيقي 500 لا يُعاد إرساله، والكتابة التي انتهت مهلتها لا تُكرَّر. عند الفشل ترسل البوابة للخادم الاحتياطي ترويسة `x-gate-failover` فيرسل هو تنبيهاً إلى مالك بوت أثر (مرة كل 15 دقيقة).
- التثبيت على خادم («Oracle فقط» أو «Vercel فقط») يعود إلى «تلقائي» بعد 12 ساعة وحده.
- البث الصوتي والمرئي لا يمر بالبوابة (تحويل 307 إلى الخادم النشط)؛ ملفات `/_next/static` تُخزَّن على حافة Cloudflare.
- **هوية الموقع في ملف واحد:** `deploy/hosting/site.json` (`engineUrl` و`canonicalUrl`). يقرؤه بناء Vercel وبناء Oracle ومهام GitHub، فالخادمان متطابقان دائماً، والانتقال إيداع وليس تعديل لوحة. فارغ = لا تغيير.

## 3-ب) لوحة «🌐 الاستضافة» في بوت أثر (لوحة المالك)
تظهر في قائمة الأدمن (أو `/hosting`). تعرض حالة البوابة والوضع وصحة Oracle وVercel، وأزرارها: **تلقائي / Oracle فقط / Vercel فقط** · **نقل الويبهوكات إلى البوابة** (عرض ثم تنفيذ بزر ثانٍ) · **نقل الإعدادات إلى Oracle** (نافذة 15 دقيقة، مرة واحدة) · **تحديث الحالة**.

## 4) ما ينتقل وما يبقى (نقطة تحتاج قرارك لاحقاً)
- **ينتقل الآن:** البوتات (الويبهوكات)، التطبيقات المصغرة (التعارف، الوسائط، زنوبيا، أثر)، واجهات الدفع، المنصة، المهام المجدولة.
- **الموقع العام (المقالات والأدوات والإعلانات) مرتبط بعنوانه** `ttbik.vercel.app` (محركات البحث، ومفاتيح Adsterra/Monetag). لن يتغير شيء فيه تلقائياً: متغير جديد `NEXT_PUBLIC_CANONICAL_URL=https://ttbik.vercel.app` يُبقي الروابط القانونية وخرائط الموقع كما هي حتى بعد أن يصبح `NEXT_PUBLIC_SITE_URL` عنوان البوابة. أي أنه **يبقى على فيرسيل ويبقى فيه خطر المخالفة** (لكنه لم يعد يحمل البوتات). نقله يعني تغيير عنوانه وإعادة بناء ترتيب البحث واعتماد الإعلانات من جديد: قرار منفصل بعد أن يستقر نقل المحرك.
- **الإعلانات داخل التطبيقات المصغرة:** أضِف عنوان البوابة موقعاً جديداً في لوحتي Adsterra وMonetag (مجاناً) وإلا قد لا تعرض إعلاناً.

## 5) حدود يجب مراقبتها
- **سقف 100 ألف طلب يومياً** لحساب Cloudflare المجاني (الصفحة + الملفات + الويبهوكات كلها طلبات). الملفات الثابتة يخزنها المتصفح مدة طويلة فلا تتكرر لنفس المستخدم. راقب «Workers & Pages → ttbik-gate → Metrics»: إن تجاوزت 70 ألفاً يومياً فالحل المجاني الوحيد تقليل الطلبات (نقل ملفات ثابتة إلى `media-stream`-نمط، أو تحويل مسارات ثقيلة) وهو عمل أنجزه عندئذ. عند تجاوز السقف يردّ Cloudflare بخطأ 1027 (والرجوع الفوري: ضع الويبهوكات على أحد العنوانين المباشرين بأداة `rewebhook`، القسم 7).
- ذاكرة Oracle: 12GB، منها محرك الوسائط (حتى 4GB) وأثر ومشغّل شام والموقع (حتى 4GB). قِس بـ `free -h` بعد تشغيل الموقع.

## 6) خطوات النقل (آلية، وضغطتان منك في اللوحة فقط)
**ما أنجزته بنفسي:** البوابة وإنشاء مساحة KV (`ttbik-gate`) وربطها في `wrangler.jsonc`؛ اللوحة؛ `/api/health`؛ نقل الإعدادات؛ تشغيل الموقع على Oracle بعلم `agent/SITE_ON`؛ المهام المجدولة على GitHub؛ ودمج الفرعين وتوحيدهما. نُشر كل ذلك وهو يعمل على Vercel الآن (تحققت: `/api/health?deep=1` يعيد `db:true`، و`env-sync` يردّ 403 خارج النافذة).

**ما لم أستطع تنفيذه (حدّ صلاحياتي):** نشر البوابة نفسها على Cloudflare. لا أملك رمز نشر؛ جرّبت أن يُنشر مع تشغيل Workers Builds الخاص بـ`athar-meta` (خطوة `cloudflare/site-gate/deploy.sh` غير الحرجة التي تترك سجلاً في D1 باسم `ttbik-diag`) فلم يظهر Worker جديد. الحل بنموذج واحد في Cloudflare (كما نُشر `athar-meta`): Workers & Pages ← Create ← **Import a repository** ← `Ttbik` ← اسم المشروع `ttbik-gate`، **Root directory** = `cloudflare/site-gate`، الفرع `main`، أمر النشر الافتراضي `npx wrangler deploy` ← Save and Deploy. يقرأ `wrangler.jsonc` فيربط KV والمتغيرات وحده ويتحدّث عند كل دمج، ولا أسرار. بعدها يمكن حذف الخطوة غير الحرجة من `cloudflare/athar-front/wrangler.jsonc`.

| # | المرحلة | من يفعل | الأثر على المستخدمين |
|---|---|---|---|
| 0 | دمج الأكواد (المنصة، الاستضافة) وتوحيد `main` والفرع الافتراضي | أنا | لا شيء |
| 1 | تُنشر البوابة وتعمل «تلقائي»؛ Oracle ما زال بلا موقع فيُخدم الجميع من Vercel (يرى Caddy أن الموقع غير مشغَّل فيردّ 502 فتحوّل البوابة) | تلقائي | لا شيء |
| 2 | وكيل Oracle يرى `SITE_ON` ويعلن «ينتظر الإعدادات» | تلقائي | لا شيء |
| 3 | **ضغطة 1:** «📥 نقل الإعدادات إلى Oracle». Oracle يطلبها خلال دقيقتين فقط في النافذة، ومن عنوانه فقط، وبسرّ يملكه (`FEED_SECRET`)، فينسخ إلى `.env`، ثم يبني الموقع (نحو 10 دقائق) ويرسل لك «الموقع يعمل على Oracle» | تلقائي بعد الضغطة | لا شيء |
| 4 | أتحقق خارجياً: `/api/health?deep=1` على Oracle، ثم أُجرّب عبر البوابة | أنا | لا شيء |
| 5 | **ضغطة 2:** «🔗 نقل الويبهوكات إلى البوابة» (تعرض عدد البوتات ثم تنفّذ) | أنت | البوتات تعمل عبر البوابة |
| 6 | إيداع «التحويل»: `site.json` (`engineUrl`=البوابة، `canonicalUrl`=فيرسيل) + `CRONS_ON` + إزالة `crons` من `vercel.json`؛ يعيد بناء الخادمين | أنا | المهام المجدولة تعمل من GitHub على الخادم النشط |
| 7 | مراقبة أسبوع: لوحة الاستضافة، تنبيهات تيليجرام، مقاييس Cloudflare | أنا | |

ترتيب الأمان: لا ويبهوك ينتقل قبل أن يثبت Oracle صحته، ولا هوية تتغير قبل أن تنتقل الويبهوكات، ولا مهام مجدولة تنتقل قبل أن تُزال من فيرسيل.

**نقل الإعدادات: لماذا بضغطة؟** الإعدادات فيها أسرار (قاعدة البيانات، المحافظ، التوكنات). لا يصح أن تُصدَّر بلا موافقتك في لحظة بعينها، فالنافذة تُفتح بضغطتك فقط، وتُغلق بعد أول نجاح، ولا يردّ الموقع بها إلا لعنوان Oracle ومع `FEED_SECRET`. لا تُطبع القيم في أي سجل.

## 7) الرجوع والطوارئ
- **تحذير من Oracle أو عطل:** اللوحة ← «☁️ Vercel فقط». (ثوانٍ.) وإن كان Oracle ساقطاً فالبوابة تحوّل وحدها وتنبّهك.
- **تحذير من فيرسيل:** اللوحة ← «🖥 Oracle فقط»، ثم أوقف النشر هناك. (لاحظ: إن كانت الويبهوكات على البوابة وOracle هو المخدِّم، فاللوحة نفسها تعمل منه.)
- **البوابة نفسها لا تردّ أو تجاوزت السقف:** من داخل خادم يعمل `POST /api/admin/hosting/rewebhook` بـ`base` = `https://ttbik.vercel.app` (أو `https://89-168-89-15.sslip.io`) يعيد كل البوتات إلى عنوان مباشر خلال دقيقة، ثم `engineUrl` فارغ في `site.json`.
- **الرجوع الكامل:** `rewebhook` إلى فيرسيل، `engineUrl` و`canonicalUrl` فارغان، احذف `CRONS_ON` وأعد `"crons"` إلى `vercel.json`، واحذف `SITE_ON`.

## 8) مخاطر معروفة
| الخطر | التخفيف |
|---|---|
| البوابة نقطة مرور واحدة | عنواناها الخلفيان يعملان مباشرة؛ `rewebhook` يعيد التوجيه؛ كلاودفلير نفسه موثوق جداً |
| حد 100 ألف طلب | مراقبة + تخزين الملفات الثابتة على الحافة + تحويل البث |
| بناءان مختلفان (أسماء ملفات `_next/static`) | البوابة تسأل الخادم الآخر عند 404 لملف ثابت؛ وسنُبقي الفرعين متطابقين |
| ذاكرة Oracle | بناء الموقع معزول، ويُقاس بعد التشغيل |
| `NEXT_PUBLIC_*` تُخبز وقت البناء | أي تغيير لها يتطلب إعادة بناء الخادمين |
| نسيان متغير بيئة على Oracle | `check-env.sh` و`env-audit.mjs` |

## 9) Branch and deployment source of truth (updated 2026-11-09)

Oracle is the primary site behind the Cloudflare gate. The code source and deployment mirror have distinct roles:

- `claude/free-services-marketplace-h6rwk2` is the protected default branch and the **canonical code source**. PRs for normal product work target this branch.
- `main` is an automatically maintained deployment mirror. The Oracle updater and the Cloudflare `site-gate` Workers Build follow `main`.
- The InstaBox backup follows the production branch directly (2026-12-17, `deploy/instabox/updater.sh`), every 5 minutes and right after each boot/wake. The mirror job no longer waits on an Oracle that does not answer: 3 misses in a row are a warning, not a failure.
- Vercel follows the default branch as a standby when that service is available. It is not the primary, and its deployment status does not determine whether Oracle is current.

After CI succeeds on the default branch, `.github/workflows/sync-main.yml` fast-forwards `main` to the exact same SHA, verifies branch parity, and waits for Oracle to report that SHA plus a healthy site build. There is no routine manual sync PR in either direction.

The mirror is strict: if `main` contains commits not present in the default branch, the workflow fails without changing either ref. Recover by reviewing those main-only commits and opening a PR from `main` into `claude/free-services-marketplace-h6rwk2`; after that PR passes CI, the mirror workflow can restore exact equality. Never force-push either deployment ref or create an automatic one-sided merge commit to conceal a mismatch.

For each release, verify these separately:
1. The protected default branch contains the reviewed feature commit.
2. `main` and the default branch compare as `identical`.
3. The sync workflow confirms Oracle is serving the mirrored commit with a healthy site build.


## Database connections (2026-11-07)
`src/lib/dbUrl.ts` reshapes `DATABASE_URL` at runtime: a Supabase **session-mode** pooler URL (`*.pooler.supabase.com`, port 5432) is used on the **transaction-mode** port 6543 with `pgbouncer=true`, one connection per instance. Reason: in session mode every warm serverless instance, Oracle container and script keeps one of only 15 sessions, so `EMAXCONNSESSION` (2026-10-18, 2026-11-03) happened with no customers at all. Nothing to change in Vercel/Oracle settings. To go back, set `PRISMA_SESSION_MODE=1`. Migrations and `pg_dump`/`psql` on Oracle (`deploy/oracle/agent/common.sh`) keep their own direct/session URLs.

## Adding secrets from the bot (2026-11-08)
When Vercel is down the settings feed (`/api/ops/env-sync`) cannot move new secrets to Oracle, and nobody has to log in to the server: the owner sends, in the **Athar bot** (owner chat only), `/secret AI_GITHUB_TOKEN <value>` and `/secret AI_REPO jonsnow-org/Ttbik` (`/secret` alone lists the stored names; `/secret NAME delete` removes one). The bot deletes the message carrying the value at once, answers without it, and stores it AES-256-GCM encrypted in the shared table `hosted_secrets` (key: `CODER_TOKEN_KEY`, else `CRON_SECRET`, from each server's own environment). Every server reads it through `getSecret()` in `src/lib/hostedSecrets.ts` (an environment variable of the same name wins), so no restart is needed. Only names `AI_*` are accepted; add a secret to the code path by reading it with `getSecret("AI_...")`. The «🔐 الأسرار» button of the hosting panel shows the stored names and these commands.
