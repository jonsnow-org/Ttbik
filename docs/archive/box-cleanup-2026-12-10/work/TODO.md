# قائمة المتابعة / Living checklist  (آخر تحديث 07:00 توقيت إسطنبول)
**STATUS 15:55 (إسطنبول) — عاجل نوفا/الصور:** السبب: وقت التشغيل الذي يخدم الويبهوك بلا متغير NOVA_MEDIA_STUDIO_URL ⇒ `novaMediaEnabled()` خطأ ⇒ نتيجة أداة make_media «not connected here» ⇒ النموذج يكتب «الاستوديو غير متصل في هذه الجلسة» (Vercel يحمل المتغير؛ الأرجح أن Oracle لا يحمله). الإصلاح #526 (مدموج، main=1f44f1d8): رابط استوديو افتراضي مدمج، استوديو مشغول = انتظار في الدور داخل الرسالة الواحدة ثم الصورة (لا فشل)، رسائل حتمية (الوسائط متوقفة/الخادم متوقف) لا يتركها للنموذج، أسباب خطأ دقيقة. دليل حي بلا المتغير: run 40690774788 — «قم بتوليد صورة اسد» عبر المعالج الإنتاجي = صورة 379,741 بايت في 18ث بلا caption. oracle-freshness run 40691257946 = SAME BUILD على 1f44f1d8؛ Vercel نشر 1f44f1d8.

**16:15 (إسطنبول) — #527 مدموج (9917f493):** لوحة المالك: لكل نموذج (Nova، شام، شام v2) مفتاح «متاح لجميع المستخدمين / مخفي» مرتبط بفحص الوصول الحقيقي في البوت والتطبيق (modelUsableBy / ensureUsableModel) + حقل سعر النجوم مشروح؛ استُبدلت مفاتيح «مسارات الوسائط» العامة بعرض «ماذا يستخدم كل نموذج لتوليد الوسائط؟» مع صحة كل استوديو، ولكل نموذج شام محركه الخاص. Vercel success، Oracle SAME BUILD. اختبارات: modelVisibility 9، shamMediaEngine 4، jest كامل 917 ✅.
**STATUS 15:30 (إسطنبول):** مدموج حتى #525 (main = 37a0ffcb). Vercel: deployment dpl_DJdm29aK READY لنفس الـSHA؛ oracle-freshness (run 40687511307) = SAME BUILD على 37a0ffcb. #525: رسالة واحدة لكل طلب في تيليجرام (سطر «فهمت طلبك» + التقدّم خلال ثوانٍ ثم تُحرَّر نفس الرسالة إلى الإجابة الحيّة؛ الفائض فقط لإجابة نهائية طويلة؛ الوسائط منفصلة) لنوفا وشام v2 عبر `src/lib/singleMessage.ts`؛ طابور ظاهر بدل «مشغول» (ترتيب + تقدير) لشام؛ عزل المستخدمين + إخفاء الطرفية عن المجاني (اختبارات)؛ توجيه الازدحام لكل نموذج دون خلط (نوفا لا يستخدم nova-inference-server)؛ «وضع الضغط» للمالك فقط (وسائط أصغر، حدود المجاني ÷2، فائض أولاً، أقل طابور)؛ نشر استوديو الفائض يفشل سريعاً (35د) ونجح: status = phase ready, model novaai2026/sham-v2. «owners only» للصور: هلوسة من النموذج (لا مسار في الكود)؛ مسار نوفا السريع يتجاوزه. SUPER_ADMIN_TELEGRAM_ID وTELEGRAM_ADMIN_CHAT_ID موجودان في Vercel (sensitive، لا يمكن قراءة القيمة للمطابقة). clientPrep.ts موجود دون ربط: لا مسار رفع في التطبيق.

**STATUS 13:50 (إسطنبول):** مدموج: #519 (تبويب المحادثات يعرض المحادثة المفتوحة؛ إغلاق المهام العالقة؛ إيقاف/إيقاف الكل من الرئيسية؛ مسار نوفا السريع للصورة/الفيديو)، #520 (شام: مسار وسائط حتمي قبل النموذج + منع تسريب خطط الأدوات + فحص حي)، #521 (واجهة موحّدة: قائمة محادثات واحدة لكل النماذج + طرفية واحدة + تقسيم التقارير الطويلة)، #522 (مُؤجِر lease للمهام + docs/TERMINAL.md)، #523 (سطر تقرير صحة Oracle بوسم owner-approved بإذن المالك). **دليل حي:** run 40673747018 — «قم بتوليد صورة فرس ابيض» عبر المعالج الإنتاجي مع استوديو الكود والوسائط الحقيقيين: صورة حصان أبيض حقيقية 350,963 بايت في 20ث بلا caption. #524 قيد الدمج: استوديو الفائض لشام v2 على nova-inference-server (تحقق: غير مستخدم من نوفا/شام v1؛ يحمل نسخة شام قديمة) + توجيه عند الازدحام ولا يُستخدم إلا بعد أن يعلن status أنه sham-v2.

PR الدفعة: https://github.com/jonsnow-org/Ttbik/pull/504 (Batch 3) — **مدموج** (merge a356a602، كل فحوص CI خضراء). قائمة المتابعة: https://github.com/jonsnow-org/Ttbik/pull/505 (draft، لا تُدمج)

## Done (منجز)
| # | المتطلب | الدليل |
|---|---|---|
| 1 | Nova smoke test الفاشل: السبب الجذري + إصلاح + إزالة «slideshow» | السبب: الاختبار يعمل على نفس الـpush مع الاستوديو القديم (404 على speech) ويفحص الحجم فقط. الحل: `nova_media_probe.py` + 18 اختبار وحدة في CI (`nova-media-client-tests` أخضر) — #504 |
| 2 | فحص محتوى حقيقي: صورة غير سوداء (std)، صوت غير صامت، فيديو إطارات>1 وحركة | محلياً على الكود المدموج (CPU): صورة 512² std 41.9؛ كلام 4.25ث peak 1.0؛ فيديو AnimateDiff 8 إطارات motion 4.01 std 73.8 (probe_local.log). على الاستوديو المنشور: صورة std 41.9 ✔ وكلام 4.08ث ✔ (run 40606588053) |
| 3 | خطأ حقيقي وُجد وأُصلح: الـprobe كان يتجاهل أول `data: null` (heartbeat) في SSE فيعلق على الفيديو | commit "probe: skip SSE heartbeats…" + اختبارين |
| 4 | Sham v2 smoke: `No module named numpy` | خطوة pip install في `deploy-modelscope-sham-v2.yml` |
| 5 | SSRF لبحث الويب: العناوين العامة تمر؛ ثغرة IPv4-mapped (hex) مُصلحة | اختبارات `coderWeb.test.ts`؛ 198.18.0.1 من موزّع الصندوق محجوب صحيحاً (RFC2544) |
| 6 | أولوية طابور Pro/المالك حقيقية | `PriorityQueue` + 6 اختبارات في CI + `queuePriority` + اختبارات TS |
| 7 | دمج #381 و#384 (حل التعارضات مع الإبقاء على الطرفين) | داخل #504 |
| 8 | #376 نُقلت أجزاؤه المفيدة: مهلة شاملة واحدة، لا محاولات متسلسلة، موصلا Calendar/GitLab + زر اختبار + تجميع | داخل #504 + اختبارات shamStudio / coderBillingConnectors |
| 9 | #374: لا استطلاع متداخل، تطبيع الأخطاء، موافقة/رفض متجاوبة | داخل #504 |
| 10 | نوفا للجميع بحصة يومية: مجاني 3 صور/3 فيديو، Plus 20/8، Pro 60/20 (صوت 10/40/120)، المالك بلا حد، رسالة عربية مع الترقية، إعادة التصفير منتصف الليل (إسطنبول)، العدّ بعد النجاح المفحوص فقط | `coderMedia.ts` + `coderMediaQuota.test.ts` (10 اختبارات): المجاني 3 ثم الرابع مرفوض برسالة الترقية، المالك 6، شام يبقى للمالك فقط، البرومبت لا يقول owners-only. لا يوجد بوابة مالك في الكود؛ السبب كان استنتاج النموذج من البرومبت |
| 12 | دمج #504 | merge commit a356a602 في claude/free-services-marketplace-h6rwk2؛ build/check/guard/nova-media-client-tests/sham-media-cpu-tests ✅؛ tsc نظيف؛ jest 95 suites / 837 passed |
| 13 | فيديو Nova المنشور (2 CPU): إطارات>1 + حركة | run 40610890288 ✅: READY engine=AnimateDiff-Lightning؛ صورة std 41.9؛ كلام 4.08ث؛ فيديو 8 إطارات motion 2.31 frame_std 78.1 (84ث). فشل 40610358578 كان غياب ffmpeg على الـrunner → imageio-ffmpeg |
| 14 | #471 أُغلق بتعليق توضيحي (فيديو خارجي ممنوع) | https://github.com/jonsnow-org/Ttbik/pull/471 |
| 15 | #376 و#374 أُغلقا كـsuperseded بتعليق؛ #381/#384 مدموجان | تعليقات على الـPRs |
| 16 | سبب فشل فيديو Sham v2 المنشور وإصلاحه: قرص الاستوديو 3.2 GiB < 6 GiB | PR #506 مدموج (46f8c400): مسار lean fp16 = 2.9 GiB؛ اختبارات 15 OK؛ تشغيل حقيقي محلي: 8 إطارات motion 31.4 |
| 17 | Nova المنشور بعد الدمج (run 40612875328 ✅) | image std 41.9؛ speech 4.06ث؛ video 8 إطارات motion 2.31 |
| 18 | **سبب البوت الحي القديم (صورة سوداء/«للمالكين فقط»)**: بوابة Cloudflare تمرّر البوت والتطبيق المصغر إلى **Oracle أولاً** وOracle يتبع `main` المتأخر 162 commit، بينما Vercel (الاحتياطي) يتبع الفرع الإنتاجي | أدلة: x-gate-origin: oracle؛ رسالة أداة مخزنة «made by Sham…» (نص قديم)؛ بصمة صفحة coder-app Oracle `page-4cefd…` ≠ Vercel `page-218eb…`؛ تشغيلات 04:23 ما زالت «Owners». الإصلاح: PR #509 (دمج main في الفرع، main صار = 734f37ef) + `sync-main.yml` (بعد كل CI أخضر يُقدَّم main تلقائياً: FF أو merge) + `oracle-freshness.yml` (مقارنة كل ساعتين). Vercel: النشر READY على 734f37ef |
| 20 | #510 مدموج (9f7b1760): freshness بمقارنة نصوص البناء + probe بمدخل prompt/seed. اختبار حي على استوديو Nova المنشور بمطالبة الأسد: image 512x512 std 64.6 mean 86.8 (غير أسود)، كلام 4.16ث، فيديو 8 إطارات motion 2.31 | run 40620178551 ✅ |
| 21 | #511 (ModelScope أولاً لأوزان الفيديو) و#512/#513/#514 (فحص وسائط Sham v2، قارئ سجل الاستوديو): صورة Sham v2 الحية std 44.1، كلام 4.38ث (run 40626495713) | الفيديو أسقط الاستوديو → #515 |
| 19 | اسم أداة make_media في السجل «بنوفا» + اختبار: لا caption ولا «by Sham» | #509، coderMediaQuota 11 اختباراً |
| 11 | مرحلتا 1-2 ودفعتا 1-2 (#502/#503 مدموجتان): قوائم المحادثات، إعدادات الذاكرة، CI معزول، Nova e2e، فصل شام/شام v2/نوفا، إعدادات لكل نموذج، مفاتيح المالك | PRs #486–#503 |

## Not done yet (لم يكتمل بعد)
| # | البند | الحالة / السبب |
|---|---|---|
| F | #237 (base main، يتعارض، أقدم من فرعنا، edge-tts ممنوع) | تُترك مفتوحة — في قائمة المراجعة |
| G | #184 | لا يُمس أبداً |
| H | إعادة تسمية البوت «SHAM AI» في BotFather | إجراء يدوي من المالك (لا صلاحية لنا) |
| I | ESLint | **منجز** في #529 (2410db09): `npm run lint` = eslint 9 + eslint.config.mjs (flat)، 0 أخطاء و156 تحذيراً (قواعد React-Compiler/روابط/img كتحذير عمداً). لم يُضف إلى CI بعد |

| K | Oracle التقط البناء الجديد: **تم** — run 40620181117 «SAME BUILD» (432 نصاً = 432، فرق 0) على 9f7b1760؛ بقيت رسالة حقيقية من المالك على البوت الحي (لا يمكن إرسالها من الصندوق) | المراقبة في قاعدة البيانات: label «صنع وسائط بنوفا» |
| L | فيديو Sham v2 الحقيقي (بعد 3 جذور: قرص، HF غير متاح، RAM/502) | **منجز**: #511+#515+#516؛ استوديو sham-v2-video-server: 8 إطارات motion 2.31 (run 40628894315) |
| M | سطر واحد في deploy/oracle/agent/common.sh موجود في main فقط (تقرير صحة Oracle) ضاع بالدمج لأن الملف محمي | يحتاج وسم owner-approved من المالك |
| N | توزيع الاستوديوهات | **منجز كتوصية + تنفيذ**: استوديو فيديو Sham v2 جديد (10 استوديوهات)؛ docs/STUDIOS.md؛ nova-inference-server القديم مرشّح للإيقاف بقرار المالك |

## Review list (PRs غير مدموجة)
- #471 (أُغلق بتعليق، ليس في القائمة المفتوحة): فيديو عبر HF Space خارجي ممنوع.
- #237 Promo videos: per-episode brand and CTA — base: main — 25 ملفاً، تعارض، الفرع العامل يحوي نسخاً أحدث (دمجه يُرجع episodes.json/Promo.tsx/README) + edge-tts ممنوع. تُترك.
- #184 Promo supervision (draft) — لا يُمس.
- #381/#384 مدموجان؛ #376/#374 أُغلقا superseded.
(القائمة الكاملة: /workspace/work/openprs.tsv)

## 2026-10-28 16:25 (توقيت إسطنبول) — #529 مدموج (2410db09)
منجز ومدموج (CI أخضر): سياسة تفكير صريحة adaptive/always/never حسب المرحلة (plan/act) لكل النماذج، «تلقائي» + إجبار الوضع من المالك، تحية خفيفة بلا أدوات، أوامر قصيرة ("عدّل") تحتفظ بكل الأدوات، واجهة اختيار السياسة، docs/MODES.md (قياسات وقت+جودة)، صور Sham v2 بجانب 640 وخطوة واحدة (SDXS نموذج خطوة واحدة: 2-3 خطوات ضجيج)، سقف رموز Sham v2 400/320 (يحتاج إعادة نشر الاستوديو — workflow النشر انطلق مع الدمج)، اختبار عزل الاستوديوهات studioIsolation + مرشحات v1/v2 في shamBases + docs/STUDIOS.md، ESLint.
غير منته (بلا تغيير في الكود):
1. سؤال المالك «مولّد الرموز الداخلي لشام v2»: قُرئ المسار فقط (sham_studio_media.make_media عبر generate_media_from_panel بالتسمية «شام الداخلي»؛ الفيديو منه مرفوض NO_VIDEO عمداً؛ الصورة/الصوت = رموز النموذج + مفكك image/audio tokenizer داخل final_merged.pt من مستودع ModelScope الخاص novaai2026/sham-v2). لم يُشغَّل محلياً لأن الأوزان خاصة والصندوق بلا MODELSCOPE_TOKEN. الخطوة التالية: workflow للقراءة فقط بسر MODELSCOPE_TOKEN يحمّل الأوزان ويشغّل make_media(image/audio) على CPU ويمرّر media_quality.check_*؛ المتوقع (الكود نفسه يقول «still training: the quality gate usually refuses») رفض الجودة للصورة والصوت وفيديو غير مدعوم.
2. التحقق الحي بعد النشر: تأكيد Oracle/Vercel على 2410db09 (oracle-freshness) وأن Studio v2 يخدم سقف الرموز الجديد.
3. دقة صور Sham v2: الحقل prof.image في modes.ts للتوثيق فقط (غير موصول بالاستوديو)؛ الفعلي عبر SHAM_IMAGE_SIDE=640 في sham_media_ready.py.
4. ESLint في CI: لم يُضف خطوة بعد.

## 2026-10-28 16:30 — بطاقة التقدم الواحدة + وكلاء/أدوات شام v2
| # | البند | الحالة / الدليل |
|---|---|---|
| 22 | بطاقة تقدّم واحدة من أحداث حقيقية (`src/lib/agentCard.ts`): تاريخ+وقت إسطنبول، سطر فهم يكتبه النموذج نفسه (نداء صغير مهلته ~3ث، تفكير مُطفأ، سطر محايد «استلمت طلبك» عند التأخر، ويُحرَّر لاحقاً إن وصل)، ثم خطوات بوقت دقيق ومدة: مراحل (التفكير/الكتابة/الطابور/قراءة المهمة %/الإرسال) وأدوات (قراءة ملف repo:path، تعديل ملف، تشغيل أمر، بحث، توليد صورة) | **مدموج #528 (b83b8386) و#531 (1dd3eab4)**؛ CI أخضر؛ Vercel نشر b83b8386 success؛ Oracle freshness SAME BUILD (434=434)؛ اختبارات agentCard (23) + shamAgentTools (12) |
| 23 | دليل حي (run 40693357344، استوديوهات Nova الحقيقية): مراحل حقيقية ظهرت (في الطابور 1 → جاري قراءة المهمة 42% → في انتظار أول مخرجات) ببطاقة واحدة؛ **عيب حقيقي وُجد وأُصلح (#531)**: سطر الفهم عاد بالإنجليزية لطلب عربي وبعد ~10ث → الآن يُطلب بالعربية ويُرفض (سطر محايد) إن لم يكن بلغة المستخدم | |
| 24 | شام v2: أحداث think/tool_start/tool_end/queue تغذّي البطاقة؛ أداة `delegate` (≤3 وكلاء قراءة فقط بالتوازي، مفروض في الكود) + `github_prs` + `github_ci`؛ **عيب حقيقي**: قائمة الأدوات كانت تُقصّ عند 2400 حرف فلا يرى النموذج make_media/ask_user مع الموصلات؛ وتلميحات الصيغة تذكر أدوات غير محمّلة للوكيل | مدموج في #528 |

### غير مكتمل (الحالة الدقيقة)
- حلقة Nova الكاملة بالاستوديو الحي في CI تسقط بعد الدفعة الأولى (`continuation handoff not accepted` لأن /api/coder/continue غير موجود في الاختبار) — يحتاج محاكاة المسار في اختبار حي أو تشغيل على خادم حقيقي؛ المراحل الحية أُثبتت فقط.
- شام v2 حي: انتهى بـ ask_user بعد قراءة الملف (النموذج 1.7B)؛ سطر الفهم/الخطوات حية لم تُلتقط كاملة بسبب قصّ السجل (head -300) → أُصلح السجل في #531، شغّلوا workflow «Agent card live check» (push على أي فرع/dispatch) لالتقاط الدليل.
- جرد الفجوات المتبقية: شام v2 بلا view_image/send_file/http_request/recall؛ Nova بلا أداة خطة/TODO صريحة؛ تحرير الملفات الحي في sandbox غير مُجرَّب حياً (لا خدمة sandbox في CI). «جاري الكتابة» لشام v2 غير متاحة لأن الاستوديو لا يبثّ (لا اختلاق).

## 2026-10-28 16:45 (إسطنبول) — مراحل القائمة
- (0) **منجز/مدموج**: #533 (docs/HANDOFF.md + قسم «ملاحظة تسليم» أعلى README/AGENTS/CLAUDE، بوسم owner-approved).
- (1) **منجز**: oracle-freshness run 40697947256 = SAME BUILD (450=450) على main=daf1444f.
- (2) **مدموج #534**: اختبار agent-card الحي يجيب تسليم `/api/coder/continue` داخل العملية (`drive` بنفس البوت الوهمي)؛ حُذف push trigger القديم feat/agent-card-2.
- (3) **قيد التشغيل**: agent-card-live run 40698288512 (على فرع #534 قبل الدمج) — راجع نتيجته ثم أعد التشغيل من main.
- (6) lint في CI **مدموج #532** (job موازٍ، 0 أخطاء). حكم المولّد الداخلي: run 40696228873 (workflow #530، غير مدموج بعد، PR #530 مفتوح) ما زال يعمل (تنزيل الأوزان طويل؛ المهلة 45د). عند انتهائه اقرأ artifact `sham-v2-internal` (result.json) ثم ادمج #530 إن كان CI أخضر.
- (4) أدوات Sham v2 الناقصة (view_image, send_file, http_request, recall) + أداة plan/TODO لـ Nova: **لم يبدأ**. (5) تحقق sandbox/fast lane بالبطاقة الجديدة: **لم يبدأ**.
- مراجعة الفروع القديمة (~30) وdocs/BRANCH-CLEANUP.md: **لم يبدأ**.

## 2026-10-28 17:00 — فروع قديمة
- #535 مدموج: docs/BRANCH-CLEANUP.md (أسماء + آخر SHA). **حُذف 47 فرعاً بعيداً** كل commits فيها موجودة أصلاً في فرع الإنتاج (batch/*, batch2-old-prs, chore/quarantine-huggingface-media, feat/{admin-media-visibility,agent-card-2,agent-card-audit,sham-v2-overflow,single-message,terminal-lease,unified-shell}, fix/*). استرجاع: `git push origin <sha>:refs/heads/<name>`.
- لم يُلمس: كل claude/* (Athar/Zenobia/promo/platform…) وgrok/* وnova-*/sham-* و#184 وfeat/arabic-shift-calendar وfeat/json-workbench-tool (مشاريع أخرى). 141 فرعاً فيها commits ليست في فرع الإنتاج (كثير منها squash-merged ويحتاج فحص diff المحتوى فرعاً فرعاً): **لم تُراجع بعد**؛ بعيدة العدد (280 فرعاً بعيداً، لا ~30).
- ما زال يعمل: run 40696228873 (حكم المولّد الداخلي، PR #530) وrun 40698288512 (agent-card-live).

## 2026-10-28 ~17:15 Istanbul
- MERGED #537 (video intent), #538 (media toggle removed + no Auto switch + defaults adaptive/balanced + plan requests think), #536 (Sham v2 http_request/recall/send_file + Nova plan tool). oracle-freshness: SAME BUILD after #538/#536.
- Live video check (run 40700720114, exact phrase "قم بتوليد فديو ارنب يلعب في الحديقة"): intent=video, mp4 delivered (47 KB, 110 s), no text excuse.
- Internal generator (run 40696228873): FAILS - checkpoint is step 0; image/audio tokenizers produce ids outside text range; video not supported. #530 left OPEN/unmerged (its old CI check failed, not re-run).
- Pending: re-run agent-card-live from production branch; stage 5 live sandbox edit; stage (d) remaining branches review.
