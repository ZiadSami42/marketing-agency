# 04 — سجل الاكتشافات والتجربة والخطأ (Discovery & Experiment Log)

يوثّق هذا السجل كل تجربة فعلية أجريناها، وما أثبتته البيانات على أرض الواقع، والقرار الهندسي أو التجاري الناتج عنها.

---

### `EXP-001` — تصميم قاعدة البيانات وبنية الترسانة (2026-12-28)
- **التجربة:** مقارنة ملف `CSV` مسطح مقابل قاعدة `SQLite WAL` مترابطة (`9 جداول + 2 Views`).
- **النتيجة:** تم بناء [schema.sql](file:///home/ubuntu/projects/marketing-agency/src/db/schema.sql) و[repository.py](file:///home/ubuntu/projects/marketing-agency/src/db/repository.py) مع سلاسل زمنية (`snapshots` و`lead_metrics_history`) وحجر البيانات الفاسدة (`quarantine/`).
- **القرار:** اعتماد `agency_intel.db` كمستودع وحيد لجميع المراحل القادمة.

### `EXP-002` — اختبار النماذج الحية (Gemini 2-Key + OpenRouter `:free`) (2026-12-28)
- **التجربة:** استعلام حي عن كتالوج OpenRouter `:free` (ظهر 14 نموذجاً) واختبار الاتصال الحي بمفتاحي Gemini ومفتاح OpenRouter.
- **النتيجة:**
  - `gemini-3.5-flash-lite` و`particle-ai/particle-1:free` عملا بسرعة واستقرار ومخرجات JSON سليمة.
  - `nvidia/nemotron-3-ultra-550b-a55b:free` أعاد `HTTP 404`، و`gemini-2.5-flash-lite` أعاد `HTTP 404` (متقاعد للمفاتيح الجديدة)، و`gemini-4-hydrogen` تأخر حتى Timeout.
- **القرار:** تحديث [model_router.json](file:///home/ubuntu/projects/marketing-agency/config/model_router.json) بمهلة قصيرة (`20–35s`) وإزالة النماذج المعطلة من المسارات الأساسية.

### `EXP-003` — اختبار OpenStreetMap Overpass API في بنها (2026-12-28)
- **التجربة:** محاولة جمع عيادات بنها عبر OSM Overpass API.
- **النتيجة:** عاد بـ 3 مستشفيات حكومية فقط؛ القطاع التجاري الخاص في بنها شبه غائب عن OSM.
- **القرار:** عدم الاعتماد على OSM لاكتشاف القطاع الخاص، والانتقال إلى `Serper.dev` + الأدلة المصرية + `Apify` + `YouTube API`.

### `EXP-004` — أول حملة مسح متعددة المصادر في بنها (2026-12-28)
- **التجربة:** تشغيل `serper_collector.py` + `egypt_directories.py` + `website_inspector.py` + `apify_collector.py` + `youtube_collector.py` عبر 4 قطاعات (أسنان، جلدية، عقارات، تعليم) + أدلة مصرية (`Vezeeta`, `Aqarmap`, `Wuzzuf`, `YellowPages`).
- **النتيجة:**
  - جمع **77 نشاطاً حقيقياً في بنها** + **91+ لقطة خام** في 20 ثانية فقط.
  - اكتشاف عيادات ومراكز بتقييمات ضخمة (مثل 452 تقييم، 256 تقييم، 183 تقييم)؛ كثير منها يملك موقعاً بدون `Meta Pixel` أو غياباً تاماً عن `TikTok/Instagram/YouTube`.
  - نجاح `Apify` في رصد إعلان نشط فعلي لـ `Smile inn banha`.
- **الدروس المستفادة (للتوسع القادم):**
  - نحتاج توسيع وتعميق الجمع (وليس الاكتفاء بعينة صغيرة)، واختبار سحب البانرز والفيديوهات الفعلية عبر `Apify` أو `yt-dlp` أو `Playwright` حتى يكون التشخيص البصري والصوتي مبنياً على وسائط حقيقية لا نصوص ومؤشرات فقط.

### `EXP-005` — اختبار المحلل الآلي (`dossier_auditor.py`) على 7 أنشطة حقيقية (2026-12-28)
- **التجربة:** تشغيل التشخيص الآلي عبر `particle-ai/particle-1:free` على 7 أنشطة مثرّاة في بنها.
- **النتيجة:** التزم النموذج بمنع الهلوسة، واستخرج تفاصيل دقيقة من المواقع والروابط، وفرز أول فرصتين في فئة `A_IMMEDIATE_DEMO`، لكن تقييم الصوت والمونتاج ظل ناقصاً لعدم تمرير ملفات فيديو/صور فعلية بعد.
- **القرار:** إعادة هيكلة التوثيق والترسانة لتعكس طبيعة العمل التجريبية المفتوحة، والاستعداد لتوسيع وتعميق جمع البيانات الحقيقية وفق توجيهات المرحلة القادمة.

### `EXP-006` — التوسع إلى 222 نشاطاً + الوكيل الرياضي + الجمع البصري المؤتمت (2026-12-28)
- **التجربة:**
  1. تطبيق `Migration v002` (`platform_metrics_history` + `candidate_triage_scores` + توسيع `lead_metrics_history` و`media_assets`).
  2. توسيع الجمع في بنها عبر 12 استعلاماً إلى **222 نشاطاً تجارياً** عبر 7 قطاعات + فحص 23 موقعاً إلكترونياً.
  3. إنشاء وتشغيل الوكيل الرياضي (`data-science-scorer`) لتصميم خوارزمية `Empirical Bayes + log1p + Gated VoI + 3-Pass Vertical Stratification` ([candidate_ranker.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/candidate_ranker.py) و[kpi_calculator.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/kpi_calculator.py)) واختيار **أقوى 40 مرشحاً**.
  4. تشغيل [deep_visual_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/deep_visual_collector.py) على الـ Top-40 (Serper + Apify Batched FB Pages & Meta Ads).
- **الاكتشافات والعوائق التقنية (صلاحيات/قيود حقيقية):**
  1. **`META_AD_LIBRARY_TOKEN`** أعاد `HTTP 400 (code 10 / subcode 2332002)` لعدم إكمال توثيق الهوية على `facebook.com/ads/library/api`. *(تم تعويضه بنجاح عبر Apify Batched Actor).*
  2. **`GOOGLE_MAPS_DEMO_KEY`** يعمل للبيانات الأساسية فقط ويحجب `reviews` النصية و`photos` (تتطلب مفتاح Google Places API شخصي على GCP).
  3. **Playwright Chromium محلياً** تعثّر بسبب نقص مكتبة النظام `libnspr4.so` (تحتاج `sudo .venv/bin/playwright install-deps chromium`).
  4. **اكتشاف جودة بيانات مهم (بفضل WORM `data/raw/`):** عند عدم وجود إعلانات، يعيد Apify كائن stub بدون `adArchiveID` — تم تصحيح المحلّل وإعادة تنظيف القاعدة فوراً بدون استدعاء API إضافي، وتأكّد وجود إعلانات نشطة حقيقية لدى `مركز د. يوسف الشاذلي` (**8 إعلانات / 58 يوماً**) و`قدح كلينيك` (**3 إعلانات / 11 يوماً / 0% فيديو**).
- **النتيجة:** 222 نشاطاً، 351 لقطة خام، 40 مرشحاً مثرّى بالكامل، 9 بانرز وصور بروفايل محفوظة محلياً (18 ملفاً بصرياً)، وجاهزية كاملة لتعميق جمع الريلز/TikTok/Instagram ثم التحليل الشامل.

### `EXP-007` — اكتمال حملة الجمع العميق والبصري للـ Top-40 وإغلاق المرحلة 1 (2026-12-28)
- **التجربة:** تشغيل Playwright Chromium لالتقاط صور المواقع + تشغيل [deep_social_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/deep_social_collector.py) لسحب باقي صفحات فيسبوك، 898 منشوراً/ريل، 19 بروفايل إنستجرام بصورها، وحساب الفجوات الخوارزمية + اختبار فحص الفيديو بـ `yt-dlp` و`static-ffmpeg`.
- **النتائج الموثّقة:**
  - إجمالي القاعدة الآن: **222 نشاطاً**، **457 لقطة خام**، **333 قياساً زمنياً**، **61 سجلاً خوارزمياً متعدد المنصات (FB + IG)**، و**103+ ملفات بصرية محلية** (26 غلاف فيسبوك + 26 صورة بروفايل + 13 لقطة موقع Chromium + 38 صورة بوست/ريل إنستجرام + عينة فيديو محلية).
  - **اكتشافات سوقية فورية في بنها:**
    - `Dawa Group` (40.4K متابع، 47 منشوراً/30 يوم) يعاني من `VFR = 2.22%` (897 مشاهدة فقط!).
    - `مركز د. يوسف الشاذلي` (يدفع 8 إعلانات نشطة منذ 58 يوماً) لكن وصوله العضوي `261` مشاهدة (`VFR = 2.20%`) مقابل `7,272` مشاهدة (`VFR = 128%`) لمنافسه `Mas Dental`!
    - `مركز د. أحمد قدح` (217K متابع FB+IG + Meta Pixel + 3 إعلانات نشطة 0% فيديو) يعاني من خمول 19 يوماً على فيسبوك وتفاعل `ER = 0.00003` على إنستجرام.
- **العائق المالي الذي ظهر بنهاية الحملة:** استُهلك رصيد `Apify` المجاني الشهري بالكامل (`$5.56 / $5.00`) بعد سحب 28 صفحة فيسبوك + 898 بوست/ريل + 19 بروفايل إنستجرام، ولذلك توقفت خطوة TikTok عند `HTTP 403`. *(يمكن إما الاكتفاء بهذا المخزون الضخم والانتقال فوراً للمرحلة 2: التحليل والتشخيص متعدد الوسائط، أو ترقية/تبديل رصيد Apify لاحقاً لسحب TikTok).*

### `EXP-008` — إطلاق المرحلة 2: التحليل ثنائي الوكلاء (A-to-Z + المخرج التسويقي) وواجهة تصفح البروفايلات (2026-12-28)
- **التجربة:**
  1. بناء القائمة المعيارية الشاملة للصورة المثالية من الألف للياء (`26` بنداً عبر `6` ركائز في [ideal_brand_checklist.json](file:///home/ubuntu/projects/marketing-agency/arsenal/phase_02_diagnosis/ideal_brand_checklist.json)) وتطبيق `Migration v003` (`deep_diagnosis_reports` + `v_diagnosed_profiles`).
  2. توكيل الوكيل المتخصص (`phase2-analysis-architect`) لبناء وتشغيل [two_stage_analyst.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/two_stage_analyst.py) على أقوى **16 مرشحاً في بنها** (الوكيل #1: مدقق بصري وبيانات يراجع 3 صور حقيقية لكل عميل ← الوكيل #2: مخرج تسويقي يضع خطة الكم والكيف ورسالة الإقناع وسكريبت 25 ثانية).
  3. بناء واجهة الويب العربية (`RTL`) لتصفح البروفايلات وتحليل فجوات السوق الكلي في [gui/server.py](file:///home/ubuntu/projects/marketing-agency/gui/server.py) و[gui/index.html](file:///home/ubuntu/projects/marketing-agency/gui/index.html).
- **النتائج الموثّقة:**
  - نجاح **16 / 16** بروفايلاً تنفيذياً كاملاً (صفر أخطاء، متوسط جاهزية مثالية `60.5%`، نطاق من `28.8%` لـ `ابصار للعيون` حتى `83.6%` لـ `رنين - بنها`).
  - إضافة قفل متزامن (`threading.Lock`) و**قاطع دائرة (Circuit Breaker 180s)** في [model_client.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/model_client.py) لتفادي التعطّل عند حدود `429/503` في النماذج المجانية والتحويل الفوري لتدوير مفتاحي `Gemini`.
  - واجهة محلية جاهزة لتصفح كل بروفايل، تكبير الصور والأغلفة الحقيقية، فلترة بنود A-to-Z، نسخ رسائل الاختراق والسكريبتات، وتشغيل التشخيص لأي عميل من الـ 222 بضغطة زر.
