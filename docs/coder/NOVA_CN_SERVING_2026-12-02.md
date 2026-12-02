# نوفا تُخدَّم مؤقتًا من منصة الصين (cn) — قرار المالك 2026-12-02 (صريح وقابل للإرجاع)

**السبب:** حساب ModelScope الدولي (Jonjithup) يردّ HTTP 403 «Your account has been blacklisted due to suspicious activities» على كل استدعاء (تشغيلا الفحص 46871564237 و46870786022). لم نحاول تجاوز الحظر ولا استعمال أي حساب آخر؛ بُلِّغ المالك بمسودة الاستئناف إلى contact@modelscope.cn.

**القرار:** أن تستمر نوفا فورًا من استوديو الـ16GB الفارغ على cn: `novaai2026/nova-inference-server` (حاسوب cn القديم، فارغ منذ 2026-11-22، وسمح المالك بتجربة نوفا عليه في 2026-12-01). هذا ليس تحويلًا صامتًا: المصدر مسمّى في الكود (`NOVA_SERVING_SOURCE`) وفي `MODEL_OVERRIDES` وهنا.

**الجسم نفسه:** Qwen3.5-9B Q4_K_M (`unsloth/Qwen3.5-9B-GGUF`) بنفس قالب المحادثة `nova-chat-template.jinja` ونفس إعدادات llama-server (`-ub 64 -b 64`، ctx 32768، عتبة حفظ الحالة 300).

**ما لا يعمل هناك الآن:** رأس T-LDM (مستودع الرأس وقارئ MiniLM على المنصة الدولية)؛ نوفا تجيب بجسمها. وحاسوب نوفا المركزي (`sham-trainer-2` على الدولية) متأثر بالحظر نفسه.

**الإرجاع:** بعد رفع الحظر: `NOVA_SERVING_SOURCE=ai` (متغير بيئة الموقع) فيعود المسار إلى `coder-inference-server-16`. لا حاجة لتغيير كود.

**المسارات:** النشر: `deploy-modelscope-coder.yml` بـ`site=cn studio=nova-inference-server` (dispatch فقط). الفحص: `nova-base-warm studios=cn16`، `nova-task-live studio_site=cn`.
