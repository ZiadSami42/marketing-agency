# GAP-HUNTER OS — AI Marketing Agency Intelligence Platform

منصة استخبارات تسويقية وتشخيص فجوات بصرية وخوارزمية لوكالة تسويق حديثة تعمل بنموذج **Human-in-the-Loop** والأتمتة التدريجية.

## الواجهة التفاعلية المباشرة (GitHub Pages)
تتيح للفريق تصفح بروفايلات **222 نشاطاً حقيقياً في بنها**، معاينة الأصول البصرية المحفوظة، مقارنة كل براند مقابل **القائمة المثالية من الألف للياء (26 بنداً / 6 ركائز)**، وقراءة خطة المخرج التسويقي (الكم والكيف، رسالة الاختراق البيعي، وسكريبت الفيديو التجريبي 25 ثانية).

- **الرابط المباشر:** `https://ZiadSami42.github.io/marketing-agency-intel/`

---

## المعمارية والملفات الأساسية
- **`docs/`:** التوثيق التأسيسي الحي للشركة ([docs/README.md](docs/README.md)) — الرؤية والثوابت، Pipeline العمليات، رادار الأدوات والنماذج، وسجل الاكتشافات والتجربة والخطأ.
- **`arsenal/`:** الترسانة المعزولة حسب المراحل (`phase_01_intelligence/` و`phase_02_diagnosis/`).
- **`src/db/`:** قاعدة بيانات `SQLite WAL` قابلة للتوسع (12 جدولاً + 4 Views + سلاسل زمنية + ترحيلات `v001..v003`).
- **`src/collectors/`:** مجمّعات متعددة المصادر (`Serper Maps/Search`، `Egypt Directories`، `Website Inspector`، `Playwright Chromium`، `Apify FB/IG/Ads`، `YouTube API v3`).
- **`src/analyzers/`:**
  - `candidate_ranker.py` & `kpi_calculator.py` — خوارزمية الفرز الرياضي (`Empirical Bayes + log1p + Gated VoI + Vertical Stratification`) ومؤشرات الأداء الخوارزمي.
  - `two_stage_analyst.py` — محرك التشخيص ثنائي الوكلاء (المدقق البصري + المخرج التسويقي) مع قاطع دائرة وتدوير مفاتيح `Gemini` و`OpenRouter :free`.
- **`gui/`:** واجهة تصفح البروفايلات بالعربية (`RTL`) — تعمل بوضع مزدوج (خادم محلي مباشر `gui/server.py` أو نسخة ثابتة على GitHub Pages عبر `scripts/build_gh_pages.py`).

---

## التشغيل المحلي للفريق
```bash
# 1. نسخ ملف البيئة وإضافة المفاتيح الخاصة بك (لا يُرفع .env أبداً على GitHub)
cp .env.example .env

# 2. تهيئة قاعدة البيانات وتشغيل الواجهة المحلية المباشرة
python3 src/db/init_db.py
python3 gui/server.py --port 8787
```

لإعادة بناء النسخة الثابتة وتحديث GitHub Pages بعد تشخيص عملاء جدد:
```bash
python3 scripts/build_gh_pages.py
```
