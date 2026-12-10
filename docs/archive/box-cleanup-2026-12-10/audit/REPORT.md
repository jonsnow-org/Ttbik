# تقرير التدقيق (المرحلة 1 — قراءة فقط) — jonsnow-org/Ttbik
تاريخ: 2026-10-27 (Europe/Istanbul) · النسخة المفحوصة: clone جديد `/workspace/audit/Ttbik` @ `c3713d18` (الفرع الافتراضي) · لم يُعدَّل أي كود ولم يُدفَع شيء ولم تُشغَّل أي workflow.
الأدلة: قراءة الكود، سجلات GitHub Actions الحية (gh run)، تشغيل محلي على CPU فقط (venv تحت /workspace/audit). لا توجد مفاتيح ModelScope/Kaggle صالحة على الصندوق ⇒ كل ما يخص الحالة الحية لـ ModelScope/Kaggle مستمد من سجلات الـ Actions فقط ومعلَّم **[غير متحقَّق مباشرةً]**.

---
## 0. أهم النتائج (للقارئ المستعجل)
1. **Nova لا تدرّب Sham.** `training/nova1/kaggle` يدرّب LoRA لـ **Qwen3.5-4B** (T4 GPU) وهو محرك Nova (llama.cpp Q4_K_M). Sham القديم يُدرَّب بمسار مختلف (`sham-*` workflows + `sham-main`). ما قلتَه "Nova تدرّب Sham القديم" **غير صحيح في الكود الحالي** (انظر §5).
2. **الصورة السوداء** في Sham الأصلي/الداخلي: (أ) أوزان صفوف الوسائط في Sham v2 على الخطوة 0 (لا يوجد dataset `sham-v2-checkpoint`)، (ب) مفكّك الصور يعطي ناتجًا ثابتًا تقريبًا عندما تكون الرموز عشوائية/متكررة، (ج) **لا أي فحص أسود/NaN** في أي مكان — اختبار الدخان يتحقق فقط من الحجم (>128 بايت) وصورة سوداء 512² تتجاوزه. (د) نقطة `generate_media` **محذوفة** من واجهة Gradio لكن الـ bot/Mini App ما زالا يستدعيانها ⇒ فشل HTTP 500.
3. **المسار الجاهز (SDXS + Piper) سليم**: أعدتُ تشغيل SDXS-512 على CPU هنا: 1 خطوة، ~1.0s (fp32) / 0.6s (bf16)، صورة غير سوداء (mean≈190, std≈51) في الدقتين. وعيّنات `nova-test/media-samples` حقيقية. أي "أسود" في المسار الجاهز ليس من النموذج بل من التوجيه/الأخطاء.
4. **الفيديو الحقيقي غير ممكن على Studio CPU الحالي بنموذج Wan2.1-1.3B**: المستودع ~26.95 GiB (والتعليق في الكود يقول 17.6 GB) والـ Studio ~8–10 GB قرص ⇒ `RuntimeError` (3.2 GiB free) في تشغيل الـ Actions 40567653275. الفيديو "الناجح" سابقًا (40563384289) كان **slideshow** مخالفًا لمتطلبك.
5. **استقلال Nova↔Sham v2 مخروق** هيكليًا في الاتجاهين (§4 B-10..B-13) + فخ `NOVA_PAUSED` (B-09) يجعل Sham هو المسار الافتراضي لو قُلبت العلامة.
6. **CI أحمر** (run 40570134986): `sham-media-cpu-tests` (2 فشل: `KeyError: 'frames'`) و`nova-media-client-tests` (1 فشل): الاختبارات قديمة بعد تغيير العقد.
7. إعدادات التفكير/الدقة **عامة لكل المحادثة** (`st.think`, `st.accuracy`) وليست لكل نموذج؛ إخفاء Sham/Sham v2 موجود (visible=false, ownerOnly) لكن لا يوجد حد استخدام مجاني لـ Nova فعليًا مناسب لـ CPU (2M توكن/أسبوع).

---
## 1. خريطة المعمارية لكل نموذج
### 1.1 Sham (القديم، من الصفر)
- النواة: `ai-system/colab/sham_small/` — `ShamSmall` + VQ tokenizers للصور (`image_tokenizer.py`, 256px, شبكة 16×16=256 رمزًا، 8192 كودًا، ~38.9M معامل) والصوت.
- الوسائط الداخلية: `sham_studio_media.py` (`_png` @L41-46 يقصّ `decoded.clamp(-1,1)`؛ `_mp4` @L103-113 يلصق PNGs بـ ffmpeg عند 2 fps = **slideshow**؛ الافتراضي 2 إطار، الأقصى 4).
- الخدمة: `ai-system/modelscope-sham/app.py` (509 سطرًا) → Studio `novaai2026/sham-v1-server` (private, CPU). واجهات Gradio: `generate_text`, `generate_any`, `generate_media_from_panel`, `understand_media`, `ask_web`, `chat_auto`, `status`. **`generate_media` غير مسجّلة** (حُذفت في b26053f2) لكن الدالة @L350 باقية.
- العميل: `src/lib/shamStudio.ts` (`shamBases`, `shamStudioEnabled` = وجود `MODELSCOPE_API_TOKEN`)، `shamModes.ts`, `shamMediaRoutes.ts`, `shamExec.ts`, `shamAgent.ts`, `shamTools.ts`.
- التدريب: workflows `sham-*` على فرع `sham-main` + `ai-system/supervision/sham_restarter.py`/`CONTRACT.json`؛ الحالة في `origin/sham-status:STATUS.md`. تدريب مستمر، الوسائط لم تنضج.

### 1.2 Sham v2
- جسم Qwen3-1.7B (donor) + صفوف رموز الوسائط فقط قابلة للتدريب (`sham_v2_train.py`, `scripts/transplant/build_v2.py`).
- تدريب: `kaggle_notebooks/sham_v2/sham_v2_train.ipynb` (GPU، ينشر `sham-v2-checkpoint`) — **لم يُنشر بعد** ⇒ صفوف الوسائط عشوائية.
- Studio: `novaai2026/sham-v2-server` (private, free CPU) ينشر عبر `.github/workflows/deploy-modelscope-sham-v2.yml` + `scripts/transplant/stage_sham_v2_studio.py` (يضع `SHAM_TEXT_VOCAB=151936`, `SHAM_MS_MODEL=novaai2026/sham-v2`).
- مولّدان للوسائط: (1) **داخلي** (نفس Sham)، (2) **الجاهز** `sham_media_ready.py` (SDXS-512 1 خطوة/Piper عربي/Wan فيديو). أوزان الجاهز تُنسخ بـ `sham-v2-media-weights.yml` من `novaai2026/nova-media-models` إلى `novaai2026/sham-v2/media` (حد 7.2 GiB).
- التوجيه بالعميل: `shamMediaRoutes.ts` (sham_v1 / sham_v2_internal / sham_v2_ready، دون تبديل تلقائي)، `shamStudio.ts:148`.

### 1.3 Nova (محرك coder + Mini App)
- المحرك: llama.cpp Qwen3.5-4B Q4_K_M على Studio CPU (`modelscope-coder`, `modelscope-studio` فيه كود GPU خامل)، عميل/وكيل: `coderSections.ts`, `coderAgent(s).ts`, `coderProvider.ts`, `openCoderStudio.ts`.
- وسائط Nova: Studio مستقل `ai-system/modelscope-media/app.py` (SDXS fp32، Piper، WanPipeline fp32 — نفس مشكلة الحجم) + عملاء `src/lib/novaMedia.ts`, `ai-system/app/nova_media_studio.py`, `nova_media_routing.py`.
- بوت واحد (قالب `NOVA_BOT`) يستضيف Nova وSham معًا: `src/app/api/telegram/[botId]/route.ts:172-184`، منطق Sham في `novaBotLogic.ts` (1537 سطرًا).
- Mini App: `/coder-app` (`_nova` الافتراضي، `_native`, `_legacy`)؛ حالة المحادثة `st` مشتركة (`model, mode, think, accuracy, run`) عبر `coderApp.ts` (op `settings` @L112-126).
- الاشتراكات: `coderPlans.ts` (free/plus/pro, نوافذ توكن أسبوعية متدحرجة، Stars)، النماذج: `coderModels.ts` (لكل نموذج `visible`, `price_stars`, `ownerOnly`).
  - `coder` (Nova): visible=true, isDefault. `sham`, `sham_v2`: visible=false, ownerOnly=true. ⇒ **متطلب "للمالك فقط + زر إظهار للجميع" موجود تقنيًا** (`updateModel`, `parts.tsx` ~676-677) لكنه يحتاج اختبار واجهة.

---
## 2. القائمة المرقّمة للأخطاء (الخطورة: P0 حرج / P1 عالٍ / P2 متوسط / P3 منخفض)
| # | ع | الملف:سطر | الدليل | الإصلاح المقترح |
|---|---|---|---|---|
| B-01 | P0 | `src/lib/shamStudio.ts:148` + `ai-system/modelscope-sham/app.py` (`generate_media` غير مسجلة؛ الدالة @L350) + smoke `sham_v2_media_smoke.py:129` | العميل ينادي `generate_media` للمسار الداخلي؛ الـ Studio لا يعرضه ⇒ HTTP 500 (run 40563384289: `internal/image` 500) | إمّا تسجيل `generate_media` أو توجيه الداخلي إلى `generate_media_from_panel` بوسيط backend صريح؛ تحديث smoke ليفشل فعلاً |
| B-02 | P0 | `sham_studio_media.py:41-46`, `sham_media_ready.py` (لا فحص) | لا فحص أسود/NaN/تباين؛ smoke يتحقق من الحجم فقط. مفكّك عشوائي يعطي mean≈137,std≈29 (رمادي)، رموز مكررة تعطي ناتجًا ثابتًا (تجربة محلية) | حارس جودة: رفض الصورة إن std<8 أو NaN، وإرجاع `{"type":"error","reason":"untrained_media"}` بدل PNG أسود؛ smoke يفحص std |
| B-03 | P0 | Sham v2 media rows | لا dataset `sham-v2-checkpoint`؛ التدريب لم يعمل [غير متحقَّق مباشرةً: Kaggle CLI رفض `kernels list`] | لا تُعرض مسارات الداخلي للمستخدم قبل بوابة جودة؛ تشغيل التدريب بعد إصلاح 403 |
| B-04 | P0 | `sham_media_ready.py:122-171` و`modelscope-media/app.py:104-121` | Wan2.1-1.3B-Diffusers = 26.95 GiB (التعليق يقول 17.6 GB، الحارس 20 GiB) على قرص ~8–10 GB، fp32 CPU ⇒ RuntimeError (40567653275). Studio CPU لا يستطيع | حذف Wan؛ فيديو حقيقي أصغر (انظر §3 R-05) — **مقترح غير مُختبَر** |
| B-05 | P1 | `sham_studio_media.py:103-113` | `_mp4` = لصق PNG بـ 2 fps (slideshow) | إزالة ملف slideshow نهائيًا من كل المسارات؛ لا فيديو إلا من نموذج T2V حقيقي |
| B-06 | P1 | `ci.yml` job `sham-media-cpu-tests` — `test_sham_media_ready.py:82` وأخرى | `KeyError: 'frames'` (أعدتها محليًا: errors=2) — العقد تغيّر (الفيديو يرجع بلا `frames`) | تحديث الاختبارات للعقد الجديد |
| B-07 | P1 | `ai-system/app/test_nova_media_studio.py:47` | الاختبار يتوقع `{prompts,narration,seconds:3}`؛ العميل صار يرسل `{prompt,seconds:2,seed:0}` (محليًا 1 فشل) | تحديث الاختبار؛ تأكيد أن عقد Studio الفيديو موحّد مع `app.py` |
| B-08 | P1 | `sham_media_ready.py` `make()` | يبتلع كل الاستثناءات ويرجع `{"type":"error"}`؛ العميل قد يعرضه كصورة/نص فارغ | توحيد أنواع الأخطاء (`busy/disk/untrained/timeout`) وعرض رسالة صريحة |
| B-09 | P0 | `src/app/api/telegram/[botId]/route.ts:176`, `novaPause.ts:7` (`NOVA_PAUSED=true`) | الاستخدام معكوس: `NOVA_PAUSED ? handleCoderSections : false` — لو صارت `false` يذهب **كل** شيء إلى معالج Sham. أيضًا `api/nova/me`, `pay/nova`, `nova-create-invoice` تعتبر Nova "متوقفة" ⇒ لا يمكن شراء اشتراك Nova | فصل العلامتين: `NOVA_BACKEND_PAUSED` (Render القديم) عن اختيار المسار؛ البوت يوجّه بحسب `st.model` فقط |
| B-10 | P1 | `src/lib/shamExec.ts` (imports coderWeb/coderSandbox/coderAuth/coderPlans/coderMemory/coderSchedules) | Sham يستورد وحدات Nova/coder (أدوات، خطط) — اعتماد هيكلي | استخراج طبقة مشتركة محايدة `src/lib/shared/` (auth, plans, memory) بلا ذكر نموذج |
| B-11 | P1 | `coderSections.ts` ~1177-1215 (`make_media`→Sham routes) و`shamContextFor` ~1988, `coderAgent.ts` (`delegate` role "sham") | وسائط Nova تمر عبر مسارات Sham؛ المنسّق يفوّض إلى Sham | Nova تستخدم `novaMedia.ts` حصريًا؛ حذف التفويض |
| B-12 | P1 | `openCoderStudio.ts:297-298` (sham_loop/sham_probe), `coderProvider.ts` (`shamAsModel`) | محرك Nova يعرف Sham كـ "نموذج" مزوِّد | فصل المزوّد؛ بناء سجل مزودين لكل نموذج |
| B-13 | P1 | `shamStudio.ts` `shamBases`, `shamModes.ts` | `shamModes` يرسل `[[sham ...]]` فقط لـ v2 أو `SHAM_MODES=on`؛ اللاحقة تسرّب بين النماذج عند التبديل | سياق نموذج صريح لكل طلب (لا AsyncLocalStorage عام) |
| B-14 | P1 | `coderApp.ts:112-126`, `NovaApp.tsx` ~790-860 (`g_nova`) | `think`/`accuracy` عامّان في `st`؛ لا إعدادات لكل نموذج؛ لا إعدادات سرعة/وسائط لـ v2 | `st.perModel[modelId] = {think, accuracy, speed, media}`; واجهة الإعدادات تقرأ/تكتب المفتاح للنموذج المحدّد |
| B-15 | P1 | `coderPlans.ts:26-27` | الحد المجاني 2,000,000 توكن/أسبوع + 20 مهمة + 60 دقيقة sandbox — غير واقعي على CPU (انظر §3) | حدود مقترحة في §3 |
| B-16 | P2 | `app.py` (`_hot_sync`) | يشغّل كودًا موقّعًا ساخنًا (`codesign`, `ms_worker.py`) ببيئة بلا `SHAM_TEXT_VOCAB` ⇒ احتمال عدم اتساق v2 | تمرير نفس البيئة أو تعطيل hot-sync على v2 |
| B-17 | P2 | `app.py` label→route | أي تسمية غير `"المسار البديل (أوزان محلية جاهزة)"` تُعامل "internal" بصمت | تحقق صريح من enum وإرجاع 400 |
| B-18 | P2 | `deploy-kaggle-notebook.yml` (run 39923929113) | 403 على GetKernel ⇒ التدريب الأسبوعي لـ Nova لا يدفع | إصلاح صلاحيات/اسم النواة؛ [سبب 403 غير متحقَّق] |
| B-19 | P2 | `coderFlows.test.ts:508` | فشل 1 من 702 (مسار بحث GitHub السريع) — قد يكون شبكيًا/غير حتمي [لم أحدّد السبب] | تحقيق منفصل |
| B-20 | P2 | `src/lib/novaMedia.ts` header | التعليق ما زال يقول "slideshow" | تحديث بعد إزالة slideshow |
| B-21 | P2 | `docs/` vs الكود | `ai-system/modelscope-studio/app.py` فيه كود GPU خامل — مخالف لقاعدة "لا GPU" | حذفه أو عزله |
| B-22 | P3 | PR #471 (ZeroGPU/LTX على HF) | يخالف "لا GPU" وحجر HF | عدم الدمج؛ إغلاقه بعد موافقتك |

نتائج الفحوص الآلية: `tsc --noEmit` = 0 أخطاء (بعد `prisma generate`)؛ jest (`jest.media.config.js`): 79/80 مجموعة نجحت، 700/702 اختبار (1 فشل B-19، 1 skipped)؛ Python: `sham_studio_media` self-test OK؛ `test_media_backend_selection` 7/7؛ `test_nova_media_routing` 3/3؛ فشل B-06/B-07. الـ CI على main أحمر (40570134986).

---
## 3. فجوات مقابل المتطلبات
| المتطلب | الحالة | الفجوة |
|---|---|---|
| لا GPU / CPU فقط على ModelScope | الخدمة CPU ✔ | التدريب كله على Kaggle **T4 GPU** (nova1، sham_v2) — يحتاج قرارك: التدريب ليس على ModelScope لكنه GPU. كود GPU خامل (B-21)، PR #471 (B-22) |
| Sham v2 ينفّذ المهام بدقة | ⚠ | النص يمر عبر Qwen3-1.7B (جيد نسبيًا)، لكن تبديل `_hot_sync`/vocab (B-16) وغياب إعدادات خاصة (B-14) |
| صور بلا أسود/فشل | ⚠ | الجاهز يعمل (SDXS) لكن توجيه/حذف endpoint يكسره (B-01)؛ لا بوابة جودة (B-02) |
| فيديو حقيقي | ✘ | Wan لا يعمل؛ الباقي slideshow (B-04/05) |
| Nova لا تعتمد على Sham v2 والعكس | ✘ | B-10..B-13 |
| إعدادات تفكير/توليد لكل نموذج | ✘ | B-14 |
| Sham/Sham v2 للمالك فقط + زر إظهار | ✔ تقنيًا | يحتاج اختبار واجهة؛ `modelReady` يخفيهما أيضًا لو لا Studio |
| Nova للجميع + حد مجاني + ترقية | ⚠ | `NOVA_PAUSED` يمنع شراء Nova (B-09)؛ حد مجاني غير واقعي (B-15) |
| الموصلات تعمل عند تبديل النموذج | ❓ [غير متحقَّق] | الموصلات (`coderConnectors`) مستقلة نظريًا عن النموذج، لكن لم أُجرِ اختبار تبديل؛ سياق AsyncLocalStorage (B-13) خطر |
| تدريب Sham وSham v2 معًا | ✘ | `sham-*` يدرّب Sham فقط؛ `sham_v2_train` يدرّب صفوف الوسائط فقط؛ لا يوجد مسار موحّد |
| دفاتر تدريب Nova | ✔ موجودة | تدرّب Qwen3.5-4B فقط (ليس Sham) |

### Nova: حد مجاني وتسعير مقترحان (اقتراح — الأرقام تقديرات تحتاج قياس tok/s فعلي)
- واقع الطاقة: Studio واحد 2 vCPU ≈ 5 tok/s (تقدير غير مقيس) ⇒ ~432k توكن/يوم ≈ 3M/أسبوع عند استخدام 100%. الحد الحالي 2M/أسبوع لمستخدم مجاني واحد يستهلك ثلثي Studio كامل.
- **مجاني (Free)**: tokens 120,000/أسبوع (سقف يومي 30,000)، tasks 8، steps 250، sandbox 15 دقيقة، research 3، schedules 1، طابور مع `busy` عادلة (طلب متزامن واحد لكل مستخدم).
- **Plus (250⭐/30 يومًا — السعر الحالي)**: tokens 600,000/أسبوع، tasks 40، steps 1,500، sandbox 120 د، research 20، schedules 5.
- **Pro (750⭐/30 يومًا — السعر الحالي)**: tokens 1,500,000/أسبوع، tasks 120، steps 5,000، sandbox 400 د، research 60، schedules 15، أولوية في الطابور.
- المبدأ: تقنين السعة لا استرداد التكلفة (ميزانية $0). تحديد عدد المقاعد المدفوعة لكل Studio (~3 Pro أو ~5 Plus) وإضافة Studios مجانية عند الحاجة. الحقل `price_stars` لكل نموذج جاهز لتسعير Sham/Sham v2 لاحقًا.
- يتطلب أولًا إصلاح B-09 لأن شراء Nova معطّل برمجيًا الآن.

R-05 (فيديو حقيقي، **غير مُختبَر**): بدائل أصغر: AnimateDiff-Lightning على SD1.5 (~3 GB، 4–8 خطوات، 256px) أو Wan بتكميم/GGUF؛ يجب قياس القرص والـ RAM على Studio قبل الاعتماد. لا ZeroGPU.

---
## 4. فحص الاعتماد المتبادل (Nova ↔ Sham v2)
- Sham → Nova: `shamExec.ts` يستورد coderWeb/Sandbox/Auth/Plans/Memory/Schedules (B-10).
- Nova → Sham: `coderSections.ts` (make_media→Sham، `shamContextFor`)، `coderAgent.ts` (delegate "sham")، `openCoderStudio.ts` (sham_loop/probe)، `coderProvider.ts` (`shamAsModel`) (B-11/12).
- بوت واحد ومعالجان في نفس المسار (B-09).
- على جانب الـ Studios: Nova media Studio (`nova-media-server`) ≠ Sham v2 Studio ✔؛ لكن `sham-v2-media-weights.yml` ينسخ أوزان Nova (`novaai2026/nova-media-models`) إلى sham-v2 — **اعتماد بيانات** (مقبول كنسخة، ويجب ألا يكون ربطًا حيًّا).

## 5. دفاتر التدريب
| الدفتر | يدرّب | GPU | ملاحظات |
|---|---|---|---|
| `training/nova1/kaggle/nova1_kaggle.ipynb` | LoRA على Qwen3.5-4B (Nova فقط) | T4 | `deploy-kaggle-notebook.yml` أسبوعي، فشل 403 (B-18) |
| `kaggle_notebooks/sham_v2/sham_v2_train.ipynb` | صفوف الوسائط فقط من Qwen3-1.7B | GPU مفعّل | لا ناتج منشور |
| `sham-*` workflows (`sham-main`) | Sham القديم من الصفر | [حسب workflows] | حالة STATUS.md؛ لا يدرّب v2 |
⇒ **لا يوجد دفتر يدرّب Sham وSham v2 معًا**، وNova لا تدرّب Sham.

---
## 6. خطة الإصلاح المرتبة (كل بند PR صغير)
1. **PR-1 (CI أخضر)**: B-06, B-07, B-20, B-19 (تحقيق) — يعيد القاعدة الموثوقة.
2. **PR-2 (بوابة جودة الوسائط)**: B-02, B-08, B-17 + تقوية smoke (فحص std/NaN).
3. **PR-3 (إصلاح التوجيه)**: B-01 (إعادة endpoint/توجيه) بحيث لا 500.
4. **PR-4 (فصل علامة التوقف)**: B-09 — شرط لتفعيل Nova العامة والشراء.
5. **PR-5 (فصل الاعتماد)**: B-10..B-13 (طبقة shared، مزوّدو نماذج، سياق صريح).
6. **PR-6 (إعدادات لكل نموذج)**: B-14 (state + `coderApp` + `NovaApp`).
7. **PR-7 (حدود وتسعير Nova)**: B-15 حسب §3 بعد قياس tok/s.
8. **PR-8 (إزالة slideshow وWan)**: B-04, B-05, B-21 + اختيار نموذج فيديو CPU حقيقي بعد اختبار على Studio.
9. **PR-9 (تدريب)**: B-18، تشغيل `sham-v2-checkpoint`، قرار GPU/Kaggle، مسار موحّد لـ Sham+v2 إن رغبت.
10. **PR-10 (نظافة)**: B-16, B-22.

## 7. غير المتحقَّق
- حالة Studios الحية على ModelScope (لا توكن على الصندوق)؛ حالة Kaggle المباشرة (CLI رفض `kernels list`)؛ سبب 403؛ سبب فشل `coderFlows`؛ اختبار تبديل الموصلات؛ سرعة tok/s لـ Nova؛ جدوى بدائل الفيديو؛ محتوى المخرجات الحقيقي لمفكّك Sham المدرَّب (لا checkpoint على الصندوق — اختباراتي عشوائية-الوزن).
- آثار محلية: `/workspace/audit/{venv,models/sdxs,samples,jest.log,tsc.log}`؛ تم تثبيت node_modules داخل النسخة المنسوخة فقط.
