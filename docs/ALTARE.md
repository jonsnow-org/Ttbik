# خادم Altare (شام آي) — ما يعمل عليه وكيف يُعاد بناؤه

> كُتب 2026-12-27 بعد توقف الخادم الأول وضياع الحساب الذي أنشأه. حدّث هذا الملف مع كل تغيير على Altare.

## ما كان يعمل عليه
- **نسخة كاملة من الموقع (Next.js)** باسم `ttbik-fallback` على `https://ttbik-fallback.go.altare.global`، متصلة بقاعدة البيانات نفسها (تحقق PR #2100: `/api/health?deep=1` يعيد `db:true`).
- هو **أول خوادمنا** في `EXTRA_ORIGINS` في `cloudflare/site-gate/wrangler.jsonc` (قبل InstaBox ثم Lightning). الصفحات تذهب إلى Vercel أولًا، أما **المهام المجدولة** (`/api/cron/*`, `/api/media-cleanup`) وبث الوسائط فتذهب إلى خوادمنا، أي إليه أولًا.
- المهام التي تمرّ عبره: site-crons، hosting-gate-sync، referral-sync، znbt-guard، znbt-index، channel-post، coins-channel-post، zenobia-watch، athar-stars، athar-mints. أما `auto-money` فيعمل على Vercel أيضًا.
- لم يكن عليه أثر ولا محرك بوت الوسائط (يبقيان على InstaBox).

## ما حدث (2026-12-26)
- توقف التطبيق على Altare بين 17:30 و20:20 UTC. صفحة Altare: «The server behind this domain is stopped or isn't listening on its port».
- الحساب أنشأه بوت آخر ببريد مؤقت، فلا يملك المالك بريده ولا كلمة مروره. مهمة الإيقاظ (خارج المستودع) لا تعيد تطبيقًا متوقفًا.
- البوابة كانت ترسل كل مهمة إلى خادم واحد، ففشلت كلها. أصلح ذلك PR #2255: قبل إرسال المهمة تسأل البوابة `/api/health` في كل خادم من خوادمنا وترسلها إلى أول من يجيب، ولا تعيدها أبدًا.

## قواعد الحساب الجديد
- يملكه المالك نفسه (دخول Google)، لا بريد مؤقت. لا شيء مدفوع: الخطة المجانية (4 GB، 125% CPU، 15 GB، تطبيق واحد) تشترط ربط هاتف بتطبيق Altare.
- الاسم في الأسماء الجديدة «شام آي» لا jonsnow.

## إعادة البناء (بدون كرون)
1. App Hosting من GitHub: الفرع `claude/free-services-marketplace-h6rwk2`، النشر تلقائي مع كل دفع (البناء الفاشل لا يغيّر النسخة العاملة).
2. مسار الصحة `/api/health` في Deployments → Settings → Health، والمنفذ من `PORT` على `0.0.0.0`.
3. الإعدادات السرية تُنقل مرة واحدة من الموقع نفسه (مثل `/api/ops/host-env` لـ Lightning) ولا تمر بالسجلات ولا بالمستودع ولا بشخص. لا تُرسل عبارة المحفظة الساخنة.
4. حدّث العنوان في `EXTRA_ORIGINS` بعد أن يعيد `/api/health?deep=1` القيمة `db:true`.
5. إن توقف مرة أخرى فالبوابة تنقل المهام إلى InstaBox تلقائيًا، ويبقى إعادة تشغيله من لوحة Altare.
