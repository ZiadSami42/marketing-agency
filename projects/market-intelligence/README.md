# Market Intelligence & Brand Diagnosis (`projects/market-intelligence/`)

المشروع التقني الأول في مستودع الوكالة: منظومة جمع استخبارات السوق، الفرز الرياضي للمرشحين، التشخيص ثنائي الوكلاء مقابل قائمة الصورة المثالية (A-to-Z)، وواجهة تصفح البروفايلات التفاعلية.

## الهيكل الداخلي
- `config/model_router.json` — توجيه النماذج المجانية (تدوير مفتاحي `Gemini` + كتالوج `OpenRouter :free`).
- `src/db/` — قاعدة بيانات `SQLite WAL` (12 جدولاً + 4 Views + ترحيلات `v001..v003`).
- `src/collectors/` — مجمّعات متعددة المصادر (`Serper Maps/Search`، الأدلة المصرية، فاحص المواقع، `Playwright Chromium`، `Apify FB/IG/Ads`، `YouTube API v3`).
- `src/analyzers/` — الفرز الرياضي (`candidate_ranker.py`)، حاسبة المؤشرات (`kpi_calculator.py`)، والمحلل ثنائي الوكلاء (`two_stage_analyst.py`).
- `gui/` — خادم محلي (`server.py v2.0`) وواجهة عربية (`index.html`) تعمل محلياً وعلى GitHub Pages.
- `scripts/build_gh_pages.py` — مُصدّر النسخة الثابتة لـ GitHub Pages.

## أوامر التشغيل السريعة (من داخل `projects/market-intelligence/`)
```bash
# تهيئة/فحص قاعدة البيانات
python3 src/db/init_db.py

# تشغيل الفرز الرياضي لأقوى 40 مرشحاً
python3 src/analyzers/candidate_ranker.py --top-k 40

# تشغيل التشخيص ثنائي الوكلاء على عميل محدد أو دفعة
python3 src/analyzers/two_stage_analyst.py --lead-id BNH-MED-029
python3 src/analyzers/two_stage_analyst.py --batch-richest 10 --workers 2

# تشغيل الواجهة المحلية المباشرة
python3 gui/server.py --port 8787

# بناء النسخة الثابتة لـ GitHub Pages
python3 scripts/build_gh_pages.py
```
