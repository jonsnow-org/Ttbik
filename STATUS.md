# حالة مشروع شام — 2026-12-26 22:13 UTC

> تُحدَّث تلقائياً كل 3 ساعات من GitHub Actions. الدفاتر بأسماء مستعارة عمداً (قرار المالكة)؛ الأسماء الحقيقية في تيليجرام المالكة فقط.

## التنبيهات (ابدأ منها)
- ❌ دفتر أساسي فشل: المرحلة الأولى 1 (text_stage1) — (بلا رسالة فشل من Kaggle) الحالة الخام: <notebook> has status "KernelWorkerStatus.ERROR"
- ⚠ sham-checkpoint لم تُحدَّث منذ 18 أيام (يكتبها: شام — أول دورة تدريب نصية حقيقية)
- ⚠ sham-multimodal-checkpoint لم تُحدَّث منذ 20 أيام (يكتبها: المرحلة الثانية: إضافة الصورة والصوت)
- ⚠ sham-chat-checkpoint لم تُحدَّث منذ 28 أيام (يكتبها: مرحلة التجميع والمحادثة)
- ⚠ sham-image-tokenizer-checkpoint لم تُحدَّث منذ 28 أيام (يكتبها: مسار ترميز الصورة)
- ⚠ sham-audio-tokenizer-checkpoint لم تُحدَّث منذ 49 أيام (يكتبها: مسار ترميز الصوت)

**المُعيد التلقائي لدفاتر كاكل:** حي — المفتاح RESTARTER_LIVE=1

## المراحل
- ✅ المرحلة الأولى — تدريب النص الأساسي (GPU) — دفتر: error
- ✅ مسار ترميز الصورة (VQ-VAE) — دفتر: missing
- ✅ مسار ترميز الصوت (VQ-VAE) — دفتر: missing
- ⬜ مسار جمع وترميز الفيديو — دفتر: missing
- ⬜ المرحلة الثانية — دمج الصورة والصوت مع النص (GPU) — دفتر: missing
- ✅ المسار A — التدريب النصي المستمر (CPU) — دفتر: queued
- ⬜ المسار B — البحث الذاتي من الإنترنت (CPU) — دفتر: missing
- ✅ المرحلة الثالثة — التجميع والمحادثة (كل الوسائط + البحث + الدمج) — دفتر: missing

**الخطوة التالية المقترحة:** النص وأداتا الصورة والصوت جاهزة — حان وقت دمجها في شام (المرحلة الثانية). — افتحي دفتر «المرحلة الثانية» ← فعّلي GPU ← Save & Run All. لا حاجة لـ Add Input: يجلب تلقائياً «نتائج المرحلة الأولى 1»، «نتائج مسار ترميز الصورة 1»، «نتائج مسار ترميز الصوت 1» ويستخدم أداتي الترميز المدرّبتين بدل تدريب جديد.

## الدفاتر على Kaggle (بأسماء مستعارة)
- error | المرحلة الأولى 1 | الدور: primary | آخر تشغيل 2026-12-22 | الخطأ: (بلا رسالة فشل من Kaggle) الحالة الخام: <notebook> has status "KernelWorkerStatus.ERROR"
- queued | المسار A 1 | الدور: primary | آخر تشغيل 2026-12-26 | GPU
- (+0 دفتراً غير تابع لشام، +2 من دفاتر المهندس — مخفية)

## مصنع GitHub المجاني (آخر التشغيلات)
- Sham CI (contract + self-tests, read-only): 2026-12-26T22:16 success ، 2026-12-26T21:46 success ، 2026-12-26T20:59 success ، 2026-12-26T20:32 success
- Sham Status (supervision snapshot): 2026-12-26T22:13 in_progress
- Sham Restarter (keeps the Kaggle notebooks in a continuous cycle): 2026-12-26T22:08 success ، 2026-12-26T22:08 success ، 2026-12-26T22:01 success ، 2026-12-26T21:53 success
- Sham Collector (free CPU runner): 2026-12-26T22:01 in_progress
- Sham CPU Trainer (free CPU runner, slow and continuous): 2026-12-26T21:36 in_progress
- Sham Merge + Repair + Eval (free CPU runner): 2026-12-26T21:05 in_progress
- Sham self-update (automatic coordinator): 2026-12-26T20:47 pending

## آخر أخطاء مصنع GitHub (أين فشل بالضبط)
- لا أخطاء حديثة ✅

## المجموعات (ما كُتب أم لا، ومن يكتبها)
| المجموعة | الحجم | آخر تحديث | الكاتب المعلن | الدور |
|---|---|---|---|---|
| sham-checkpoint | 2423894877 | 2026-12-08 | stage1_text | نقطة حفظ النص الأساسي (المرحلة الأولى) + مُرمِّز النص العام |
| nova-small-checkpoint | 2444237366 | 2026-09-19 | — | الاسم القديم لـ sham-checkpoint — يُقرأ احتياطاً فقط |
| sham-image-tokenizer-checkpoint | 145722541 | 2026-11-28 | image_tokenizer | مُرمِّز الصورة VQ-VAE |
| sham-audio-tokenizer-checkpoint | 35875133 | 2026-11-07 | audio_tokenizer | مُرمِّز الصوت VQ-VAE |
| sham-video-corpus | 26332462 | 2026-11-08 | video_tokenizer | فيديو مُجمَّع ومُرمَّز |
| sham-motion-tokenizer-checkpoint | — | غير موجودة | ms_studio_trainer | مُرمِّز الحركة الأصلي (MotionTokenizer) لمسار الفيديو — يرمّز الفرق بين الإطارات كرموز حركة، فلا يصبح الفيديو عرض شرائح |
| sham-multimodal-checkpoint | 581870077 | 2026-12-06 | stage2_multimodal | نقطة حفظ المرحلة الثانية (نص + صورة + صوت) |
| sham-chat-checkpoint | 581084182 | 2026-11-28 | chat_stage | نقطة حفظ مرحلة المحادثة والدمج (الخط الرئيسي للنموذج) |
| sham-cpu-track-checkpoint | 175 | 2026-09-20 | — | قديم (v1) — لا يُكتب |
| sham-one-checkpoint | 1397538043 | 2026-12-19 | sham_one | شام 1: الخط الواحد (نقطة حفظ واحدة ومحسّن واحد، وهو ما يخدمه شام 1؛ يُنشر فقط إن لم تسُؤ خسارة الامتحان الثابت) |
| sham-cpu-track-checkpoint-v2 | 4238995563 | 2026-12-09 | track_a | المسار A: تدريب نصي مستمر على CPU |
| sham-research-track-checkpoint-v2 | 4235480535 | 2026-11-15 | track_b | المسار B: بحث ذاتي من الإنترنت + تدريب CPU |
| sham-crawl-checkpoint | 794619812 | 2026-12-09 | live_trainer | المدرّب الحي على Kaggle (نموذج) |
| sham-crawl-corpus | 506617 | 2026-12-09 | live_trainer | نصوص المدرّب الحي على Kaggle |
| sham-crawl-legacy | — | غير موجودة | repair | ما نشره زاحف المهندس الأول داخل مجموعة المرحلة الثانية (يُنقل بالإصلاح) |
| sham-chat-checkpoint-incoming | — | غير موجودة | repair | ما نُشر فوق مجموعة المحادثة من دفتر آخر (يُنقل بالإصلاح) |
| sham-crawl-gh | 792173853 | 2026-12-26 | gh_cpu_trainer | مدرّب CPU على GitHub (نموذج) |
| sham-crawl-gh-corpus | 710757 | 2026-12-26 | gh_cpu_trainer | نصوص مدرّب CPU على GitHub |
| sham-crawl-ms1 | — | غير موجودة | ms_studio_trainer | مدرّب Sham على استوديو ModelScope (نموذج) |
| sham-crawl-ms1-corpus | — | غير موجودة | ms_studio_trainer | نصوص مدرّب استوديو ModelScope |
| sham-crawl-gh-collect-corpus | 785917512 | 2026-12-26 | gh_collector | الزاحف العام على GitHub (نصوص فقط) |
| sham-curated-ar-books | 176853496 | 2026-11-12 | ar_books_ingest | كتب عربية نظيفة (هنداوي، CC BY 4.0) مقسّمة وثائق للتدريب |
| sham-merged-checkpoint | 789186920 | 2026-12-26 | gh_merge_eval | ناتج الدمج والإصلاح على CPU (يُدمج في مرحلة المحادثة كمصدر) |
| sham1-donor-candidate | 611708529 | 2026-12-01 | sham_transplant_trial (compose + publish_candidate) | نقطة مرشحة للمقارنة فقط: شام 1 مع مزج صغير لطبقات مانح (تفكيك ثم قياس ثم دمج)؛ لا يقرؤها أي دفتر ولا يستبدلها الرأس الحي |
| sham-reports | 6327 | 2026-12-26 | any (عبر sham_reports.py من كل دفتر) | نسخة من تقارير الجلسات (للإشراف) |
| sham-research-track-checkpoint | — | غير موجودة | — | الاسم القديم (v1) للمسار B — يُقرأ احتياطاً فقط |
| sham-checkpoint-v2 | — | غير موجودة | — | اسم بديل يقترحه الدفتر الأول عند تعارض اسم المجموعة — ليس مجموعة قائمة |
| sham-audio-tokenizer-adult-synth | 34872718 | 2026-09-24 | — | مُرمِّز صوت (VQ) تجربة قديمة — مرشّح صوتي، تُدمج أوزانه بحسب نوعها (صوت) حين تتوافق البنية، وإلا يبقى مرشّحاً |
| sham-audio-tokenizer-adult-synth-v2 | 34872673 | 2026-09-21 | — | مُرمِّز صوت (VQ) النسخة الثانية للتجربة — مرشّح صوتي (صوت) |
| sham-video-frames-audio-tokenizers | 178421614 | 2026-09-23 | — | مُرمِّزا صورة وصوت من مسار الفيديو — مرشّحان لمساري الصورة والصوت بحسب نوع كل ملف |
| sham-orchestrator-state | — | غير موجودة | — | حالة المُنسِّق (accelerator_state.json) — ملف حالة نصي صغير، لا أوزان فيه فلا يدخل الدمج |
| sham-keeper-state | 971 | 2026-12-26 | — | حالة حارس الدفتر الشامل (accelerator_state.json) — ملف حالة نصي صغير، لا أوزان فيه فلا يدخل الدمج |
| sham-crawl-selflearn | — | غير موجودة | selflearn | نسخة متعلّمة من تجارب أسئلة الويب (تُدمج تلقائياً عبر الإصلاح والبوابة كأي مصدر sham-crawl-*) |
| sham-crawl-selflearn-corpus | — | غير موجودة | selflearn | نصوص تجارب أسئلة الويب (تدخل خط النص ومرحلة المحادثة تلقائياً) |
| sham-text-shards | 544731891 | 2026-12-26 | token_shards | نوافذ نص جاهزة التقطيع (احتياط حين تتوقف مصادر الإنترنت في جلسة التدريب) |
| sham-crawl-modal | — | غير موجودة | modal_gpu | نموذج جلسات GPU على Modal (مرشّح لبوابة الدمج) |
| sham-grown-checkpoint | 718122048 | 2026-10-11 | model_grow | أفضل نقطة حفظ بالقياس بعد التكبير (طبقات أكثر وسياق أطول، الدالة محفوظة) — يفضّلها الدمج والمدرّب الحي عند التعادل |
| sham-image-tokenizer-v2-checkpoint | 144015040 | 2026-10-15 | lightning_probe | مُرمِّز الصورة v2 (128 بكسل، 64 رمزاً، يُدرَّب على CPU في استوديو Lightning) |
| sham-image-tokenizer-hd-checkpoint | — | غير موجودة | ms_studio_trainer | مُرمِّز الصورة عالي الدقة (384 بكسل، 576 رمزاً)؛ سلالة جديدة لا تمس المُرمِّز المخدوم، يدرّبها استوديو ModelScope (وظيفة codec) |
| sham-audio-tokenizer-v2-checkpoint | 34972869 | 2026-10-15 | lightning_probe | مُرمِّز الصوت v2 (كل مقاطع كل مقطع، يُدرَّب على CPU في استوديو Lightning) |
| sham-chat-arabic-sft-checkpoint | 578092205 | 2026-12-08 | arabic_sft | نقطة دفتر SFT العربي المنفصل (تدخل الدمج كمصدر عادي عبر قاعدة sham*) |
| sham-repair-remerge-checkpoint | 3845014880 | 2026-12-08 | repair_remerge | ناتج أداة الاسترجاع والإصلاح وإعادة الدمج (تدخل الدمج كمصدر عادي عبر قاعدة sham*) |
| sham-runtime-creds | 493 | 2026-10-16 | any | مجموعة خاصة بملف اعتماد كاكل للنسخ المدفوعة بالواجهة (أسرار — لا تُرفق إلا بدفاتر خاصة؛ لا أوزان فيها) |
| sham-v2-checkpoint | 3376675939 | 2026-12-11 | sham_v2_train | نقطة حفظ سلالة شام v2 (جسم المانح المنقول + صفوف الوسائط المدرَّبة)؛ سلالة منفصلة بمُرمِّز المانح فلا تُدمج مع السلالة القديمة |
| sham-media-refined | 35091277 | 2026-11-11 | decoder_refine | مفكّ الصورة والصوت المصقول وحده (الترميز والقاموس كما هما بالضبط) — يُعتمد في الاستوديو فقط إذا طابق ترميز النموذج المدموج |
| sham-v2-candidate-checkpoint | — | غير موجودة | sham_v2_candidate_train | نقطة حفظ السلالة المرشحة لشام v2 (جسم SmolLM3-3B المنقول)؛ لا تحلّ محل المخدومة إلا عبر sham_v2_switch.py بقياس |
| sham-v2-motion-tokenizer | — | غير موجودة | sham_v2_motion_tokenizer | مُرمِّز الحركة لفيديو شام برو (motion_tokenizer.pt بجانب نقطة الحفظ في novaai2026/sham-v2)؛ يُنشر فقط إذا تغلّب على عرض الشرائح على مقاطع محجوزة |
| sham-v2-runtime-wheels | — | غير موجودة | sham_v2_runtime_wheels | عجلة llama-cpp-python المثبّتة (sha256) داخل novaai2026/sham-v2 تحت runtime_wheels/ لفك ترميز q4_k_m؛ استوديو cn لا يقرأ أصول GitHub |
| sham-v2-motion-rows | — | غير موجودة | sham_v2_motion_rows | صفوف رموز الحركة الخاصة بشام برو (motion_rows.pt بجانب نقطة الحفظ في novaai2026/sham-v2)؛ تُطبَّق عند التحميل فقط إذا طابقت نقطة الحفظ ومُرمِّز الحركة |
| Jonjithup/sham-v2 | — | غير موجودة | sham_v2_mirror_ai | نسخة شام برو على المنصة الدولية (استوديو الخدمة): مرآة من novaai2026/sham-v2، تُنسخ الملفات المتغيرة فقط ولا يُحذف شيء — الكاتب الوحيد هو سير عمل المرآة |
| Jonjithup/sham2-tldm-head | — | غير موجودة | sham_v2_mirror_ai | نسخة رأس T-LDM على المنصة الدولية: مرآة من novaai2026/sham2-tldm-head — الكاتب الوحيد هو سير عمل المرآة |
| sham-v2-motion-tokenizer-checkpoint | — | غير موجودة | sham_v2_media_train | مرمّز الحركة لشام برو (يُقرأ فقط من سير الجرد؛ كاتبه دفتر الحركة على المنصات الصينية سابقًا) |
| sham-pro-4b-tools-checkpoint | 6463146363 | 2026-12-21 | sham_pro_4b_tools_train | نقطة حفظ إضافة الأدوات الصغيرة لجسم شام برو المنشور (Qwen3-4B-Instruct-2507، طبقات منخفضة الرتبة فوق المانح المجمّد)؛ لا تخدم إلا إذا تفوقت على الجسم المنشور في الأدوات والعربية والحساب (hosting/gh-runner/lineage.py) |
| sham-one-candidate | 619028000 | 2026-12-26 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-v2-tools-train | 3376688252 | 2026-12-19 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-v2-media-train | 3902139418 | 2026-12-19 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-notebooka-bshamel | 4251380161 | 2026-12-19 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-notebook3-8 | 795182334 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-arabic-sft | 2948086720 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-ms3 | 792160056 | 2026-11-25 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-crawl-ms3-corpus | 23812631 | 2026-11-25 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-archive-nova-evolve | 62796 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-v2-candidate-tools-train | 2635701 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-lightning-corpus | 528314 | 2026-10-15 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-archive-notebook | 267194654 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-ms2-corpus | 723815 | 2026-11-13 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-archive-sham-v2-candidate-train | 528097630 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-2 | 13282954526 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-repair-remerge | 4024617423 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-pro-body-4b-q40 | 8915050980 | 2026-12-10 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-archive-sham-v2-train | 527548518 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-nb1-corpus | 6863812 | 2026-11-22 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-crawl-nb1 | 791934456 | 2026-11-22 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-pro-body-4b-q4 | 9104503654 | 2026-12-10 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-pro-body-1p7b-q4 | 4050300998 | 2026-12-10 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-pro-body-4b | 6631462229 | 2026-12-09 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-pro-body-1p7b | 2948099865 | 2026-12-09 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-agent | 1370230289 | 2026-10-01 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-crawl-lightning | 791545617 | 2026-10-15 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-crawl-xlive | 1373973598 | 2026-10-03 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-crawl-ms2 | 792605661 | 2026-11-13 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-archive-nova1-coder | 18627301 | 2026-12-12 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-publish-probe-kernel | 203 | 2026-11-28 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-agent-corpus | 65727 | 2026-10-01 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-media-image-202610111111 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610111018 | 1060576070 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-crawl-xlive-corpus | 251624 | 2026-10-03 | زاحف مكتشف تلقائياً | (نمط ديناميكي في العقد) |
| sham-media-audio-202610110940 | 393669296 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110834 | 402363586 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610111025 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610111031 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110630 | 374725918 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110650 | 379823987 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111021 | 131035980 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111154 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110711 | 379620779 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110752 | 398679047 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110610 | 377640881 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610110900 | 134992165 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110919 | 394928871 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111034 | 128313062 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110606 | 377530614 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110604 | 377708247 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111201 | 129398149 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610110611 | 136582608 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110958 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111209 | 129393589 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111606 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110813 | 404805261 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111519 | 128976330 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111527 | 129560681 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111029 | 127678650 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111557 | 129561512 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610110608 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111130 | 129692253 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111618 | 129662473 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111547 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610110712 | 134810216 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610110921 | 136080898 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-audio-202610110732 | 378321201 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111446 | 129385094 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111142 | 128936589 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111148 | 128708430 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610110836 | 136602207 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111453 | 129736346 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-v2-checkpoint-gguf | 1102202807 | 2026-12-10 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111536 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111510 | 129788524 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111215 | 128791138 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111136 | 129026168 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111123 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111117 | 128929395 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111106 | 0 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111100 | 129039677 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111056 | 128764385 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111052 | 128920140 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111044 | 129023022 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |
| sham-media-image-202610111041 | 127975318 | 2026-10-11 | يُصنَّف تلقائياً | (تُدمج بحسب نوع ملفاتها) |

## ما في المجموعات غير الموثّقة (بحسب نوع الملفات — تُدمج وفق نظامنا بحسب نوعها)
- sham-one-candidate: 8 ملف (text 7، model 1) — مثال: candidate.pt | candidate_meta.json | checkpoints/chat_audio_ledger.json
- sham-archive-sham-v2-tools-train: 7 ملف (text 4، other 2، model 1) — مثال: code/kernel-metadata.json | code/sham-v2-tools-train.ipynb | output/for_dataset_upload/dataset-metadata.json
- sham-archive-sham-v2-media-train: 200 ملف (audio 195، text 3، other 1، model 1) — مثال: code/kernel-metadata.json | code/sham-v2-media-train.ipynb | output/audio_tokenizer.pt
- sham-archive-notebooka-bshamel: 11 ملف (text 6، model 3، other 2) — مثال: code/kernel-metadata.json | code/notebooka-bshamel.ipynb | output/checkpoints/final.pt
- sham-archive-notebook3-8: 17 ملف (text 12، model 3، other 2) — مثال: code/kernel-metadata.json | code/notebook3-8.ipynb | output/checkpoints/audio_tokenizer.pt
- sham-archive-sham-arabic-sft: 12 ملف (text 5، model 5، other 2) — مثال: code/kernel-metadata.json | code/sham-arabic-sft.ipynb | output/audio_tokenizer.pt
- sham-archive-nova-evolve: 8 ملف (text 6، other 2) — مثال: code/kernel-metadata.json | code/nova-evolve.py | output/nova-evolve.log
- sham-archive-sham-v2-candidate-tools-train: 4 ملف (text 2، other 2) — مثال: code/kernel-metadata.json | code/sham-v2-candidate-tools-train.ipynb | output/sham-v2-candidate-tools-train.log
- sham-archive-notebook: 200 ملف (audio 194، text 4، other 1، model 1) — مثال: code/kernel-metadata.json | code/notebook.ipynb | output/audio_tokenizer.pt
- sham-archive-sham-v2-candidate-train: 200 ملف (audio 195، text 3، other 1، model 1) — مثال: code/kernel-metadata.json | code/sham-v2-candidate-train.ipynb | output/audio_tokenizer.pt
- sham-archive-sham-2: 8 ملف (text 3، model 3، other 2) — مثال: code/kernel-metadata.json | code/sham-2.ipynb | output/checkpoints/final_multimodal.pt
- sham-archive-sham-repair-remerge: 18 ملف (model 10، text 6، other 2) — مثال: code/kernel-metadata.json | code/sham-repair-remerge.ipynb | output/audio_tokenizer.pt
- sham-pro-body-4b-q40: 6 ملف (model 3، text 2، other 1) — مثال: audio_tokenizer.pt | body_info.json | final_merged.pt
- sham-archive-sham-v2-train: 200 ملف (audio 195، text 3، other 1، model 1) — مثال: code/kernel-metadata.json | code/sham-v2-train.ipynb | output/audio_tokenizer.pt
- sham-pro-body-4b-q4: 6 ملف (model 3، text 2، other 1) — مثال: audio_tokenizer.pt | body_info.json | final_merged.pt
- sham-pro-body-1p7b-q4: 6 ملف (model 3، text 2، other 1) — مثال: audio_tokenizer.pt | body_info.json | final_merged.pt
- sham-pro-body-4b: 5 ملف (model 3، text 2) — مثال: audio_tokenizer.pt | body_info.json | final_merged.pt
- sham-pro-body-1p7b: 5 ملف (model 3، text 2) — مثال: audio_tokenizer.pt | body_info.json | final_merged.pt
- sham-archive-nova1-coder: 12 ملف (text 7، other 5) — مثال: code/kernel-metadata.json | code/nova1-coder.ipynb | output/data/known.0.jsonl
- sham-publish-probe-kernel: 1 ملف (text 1) — مثال: probe.txt
- sham-media-image-202610111111: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610111018: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110940: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110834: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610111025: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610111031: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110630: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110650: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610111021: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111154: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610110711: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110752: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110610: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610110900: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610110919: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610111034: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610110606: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-audio-202610110604: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610111201: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610110611: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610110958: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610111209: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111606: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610110813: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610111519: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111527: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111029: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111557: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610110608: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111130: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111618: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111547: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610110712: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610110921: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-audio-202610110732: 200 ملف (audio 200) — مثال: audio/000000.wav | audio/000001.wav | audio/000002.wav
- sham-media-image-202610111446: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111142: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111148: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610110836: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111453: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-v2-checkpoint-gguf: 2 ملف (text 1، other 1) — مثال: body_info.json | sham_body.q4_k_m.gguf
- sham-media-image-202610111536: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111510: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111215: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111136: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111123: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111117: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111106: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111100: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111056: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111052: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111044: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg
- sham-media-image-202610111041: 200 ملف (image 200) — مثال: images/000000.jpg | images/000001.jpg | images/000002.jpg

## آخر تقارير الجلسات (الأحدث أولاً)
### 2026-12-26 21:09 UTC — 🧠 تقرير جلسة شام — شام 1: الخط الواحد (sham-one)
```
🧠 تقرير جلسة شام — شام 1: الخط الواحد (sham-one)
خطوات تدريب حقيقية هذه الجلسة: 7072 (الخطوة النهائية: 142,653)
متوسط الخسارة أول 10 خطوات: 3.5552
متوسط الخسارة آخر 10 خطوات: 2.6934
(كل رقم منهما دفعة واحدة، يتأرجح بنحو ±1.5 وحده — الحَكَم هو القياس على نص لم يُدرَّب عليه أدناه)
```
### 2026-12-26 18:38 UTC — 🕸 الزاحف العام (GitHub): 40,535 وثيقة، 52.1 مليون حرف في 5.2 ساعة | crossref:256
```
🕸 الزاحف العام (GitHub): 40,535 وثيقة، 52.1 مليون حرف في 5.2 ساعة | crossref:25637 hackernews:14058 arxiv:388 github:234 ia_books:194 gutenberg:14 stackexchange:7 verified_tests:3 | نُشر إلى jonsnowjonsnow/sham-crawl-gh-collect-corpus
```
### 2026-12-26 17:44 UTC — 🤖 مدرّب CPU على GitHub: 1,496 خطوة | نُشر: jonsnowjonsnow/sham-crawl-gh | نصوص: 
```
🤖 مدرّب CPU على GitHub: 1,496 خطوة | نُشر: jonsnowjonsnow/sham-crawl-gh | نصوص: jonsnowjonsnow/sham-crawl-gh-corpus | مؤشر الحارس 0.996
```
### 2026-12-26 13:46 UTC — 🧠 تقرير جلسة شام — شام 1: الخط الواحد (sham-one)
```
🧠 تقرير جلسة شام — شام 1: الخط الواحد (sham-one)
خطوات تدريب حقيقية هذه الجلسة: 6292 (الخطوة النهائية: 135,581)
متوسط الخسارة أول 10 خطوات: 4.6132
متوسط الخسارة آخر 10 خطوات: 2.5916
(كل رقم منهما دفعة واحدة، يتأرجح بنحو ±1.5 وحده — الحَكَم هو القياس على نص لم يُدرَّب عليه أدناه)
```
### 2026-12-26 13:37 UTC — 🧩 الدمج بالكلمات
```
🧩 الدمج بالكلمات
الأساس: sham-merged-checkpoint (يكمل من ناتجه السابق) (خطوة 105,404)
الحصيلة الكلية على الرأس: النص: بلا تغيير، المحادثة: بلا تغيير، الوسائط: بلا تغيير
المقبول (0): لا شيء
المرفوض (1):
• sham-crawl-gh (ما جمعه الزاحف من الإنترنت): رُفض — ساءت النص 0.1% والمحادثة 0.2% مقابل تحسّن الوسائط 0.4% حتى في أخف نسبة
لم تدخل الدمج هذه المرة (40) ولماذا:
• sham-multimodal-checkpoint: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-chat-checkpoint: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-checkpoint: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-cpu-track-checkpoint-v2: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-checkpoint: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-agent: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-lightning: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-ms2: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-ms3: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-nb1: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-crawl-xlive: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-archive-notebook: لا يمكن دمجه كما هو — لا توجد نقطة حفظ (يبقى محفوظًا ويحتاج معالجة، لا يُهمَل)
• sham-archive-notebook3-8: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-archive-notebooka-bshamel: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-archive-nova-evolve: لا يمكن دمجه كما هو — لا توجد نقطة حفظ (يبقى محفوظًا ويحتاج معالجة، لا يُهمَل)
• sham-archive-nova1-coder: لا يمكن دمجه كما هو — لا توجد نقطة حفظ (يبقى محفوظًا ويحتاج معالجة، لا يُهمَل)
• sham-archive-sham-2: لا يمكن دمجه كما هو — ❌ معمارية مختلفة لا تُصلح (token_embedding.weight: (42256, 1280) ≠ (42256, 768)) (يبقى محفوظًا ويحتاج معالجة، لا يُهمَل)
• sham-archive-sham-arabic-sft: لم يتغير منذ آخر دمج، فلا تُعاد تجربته
• sham-archive-sham-repair-remerge: لم يتغير منذ آخر دمج، فلا تُع
```
### 2026-12-26 11:24 UTC — 🕸 الزاحف العام (GitHub): 39,257 وثيقة، 50.6 مليون حرف في 5.2 ساعة | crossref:246
```
🕸 الزاحف العام (GitHub): 39,257 وثيقة، 50.6 مليون حرف في 5.2 ساعة | crossref:24605 hackernews:13714 arxiv:444 ia_books:323 github:146 gutenberg:18 verified_tests:5 stackexchange:2 | نُشر إلى jonsnowjonsnow/sham-crawl-gh-collect-corpus
```
