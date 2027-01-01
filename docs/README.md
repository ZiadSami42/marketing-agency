# مركز التوثيق التأسيسي للوكالة (Company Docs Index)

هذا المجلد هو **المصدر الوحيد للحقيقة (Single Source of Truth)** للوكالة. نُفرّق فيه بصرامة بين **الثوابت المؤكدة**، **الفرضيات القابلة للتعديل بالتجربة**، و**نتائج الاختبارات الفعلية**.

## خريطة الوثائق الحية (Living Documents)
| الوثيقة | الغرض | متى تُحدَّث؟ |
| :--- | :--- | :--- |
| [01_VISION_AND_CONSTANTS.md](file:///home/ubuntu/projects/marketing-agency/docs/01_VISION_AND_CONSTANTS.md) | الرؤية، فلسفة `Human-in-the-Loop`، الحقائق والثوابت المؤكدة، مقابل الفرضيات المفتوحة للتجربة. | عند تغيّر أصل ثابت أو إثبات/تعديل فرضية استراتيجية. |
| [02_OPERATIONAL_PIPELINE.md](file:///home/ubuntu/projects/marketing-agency/docs/02_OPERATIONAL_PIPELINE.md) | **Pipeline عمليات الشركة** (المراحل الخمس التراكمية) وهيكل الملفات والبيانات، دون افتراضات مسبقة جامدة (`Oneshot`). | عند الانتقال لمرحلة جديدة أو توسيع مسار تشغيلي. |
| [03_TOOLS_AND_MODELS_RADAR.md](file:///home/ubuntu/projects/marketing-agency/docs/03_TOOLS_AND_MODELS_RADAR.md) | رادار الأدوات ومصادر البيانات والنماذج (`Verified` / `Experimental` / `Deprecated`). | فور اختبار أي أداة أو مصدر بيانات أو نموذج جديد. |
| [04_DISCOVERY_LOG.md](file:///home/ubuntu/projects/marketing-agency/docs/04_DISCOVERY_LOG.md) | سجل التجربة والخطأ والاكتشافات الحقيقية من السوق والتشغيل التقني. | بعد كل تجربة أو دفعة جمع/تشخيص حقيقية. |
| [05_SERVICE_CATALOG_AND_LADDER.md](file:///home/ubuntu/projects/marketing-agency/docs/05_SERVICE_CATALOG_AND_LADDER.md) | تفكيك الخدمات إلى 20 مهمة ذرية، نسب الأتمتة، المجهود البشري، وسُلّم الباقات المتدرج (تمهيد المرحلة 3). | عند معايرة وقت التنفيذ الفعلي أو تسعير باقة بعد التجربة. |
| [06_AGENCY_OPERATIONS_AND_ECONOMICS.md](file:///home/ubuntu/projects/marketing-agency/docs/06_AGENCY_OPERATIONS_AND_ECONOMICS.md) | خريطة المسؤوليات الـ 24 حسب مراحل العمليات، مصفوفة تقييم المستويات (`L0–L3`)، مقارنة السيناريو القياسي بالمتكيف، أنظمة المحاسبة، والتكاليف. | عند تغيّر هيكل الفريق أو معاملات المحاسبة أو الانتقال لمرحلة نمو جديدة. |

## أكاديمية المعرفة التأسيسية (`docs/academy/`)
المرجع العلمي والعملي الموحّد للفريق (مستقل عن أي أداة):
- **[docs/academy/README.md](file:///home/ubuntu/projects/marketing-agency/docs/academy/README.md)** — فهرس الأكاديمية (7 أدلة تأسيسية: الهوية البصرية والـ Brand Kit، خوارزميات وسيكولوجية الفيديو، أنواع المحتوى البصري والحِرفة، الميديا بايينج والأقماع والتتبع، استراتيجية المحتوى والتحليل، علم كتابة الإعلانات `Copywriting`، وسيكولوجية التسعير والبيع المباشر `B2B Sales`).

## المراجع الخام (`docs/reference/`)
- [وصف مشروع سابق.md](file:///home/ubuntu/projects/marketing-agency/docs/reference/%D9%88%D8%B5%D9%81%20%D9%85%D8%B4%D8%B1%D9%88%D8%B9%20%D8%B3%D8%A7%D8%A8%D9%82.md) — التوثيق الهندسي لمحرك أتمتة الفيديو القائم (`Multi-Brand AI Video Automation Studio`).
- [Data Collection & Web Intelligence.md](file:///home/ubuntu/projects/marketing-agency/docs/reference/Data%20Collection%20%26%20Web%20Intelligence.md) — المرجع التقني لطرق جمع البيانات، طبقات الحماية، والتخفيف المشروع.
- [gemini_rate_limits.png](file:///home/ubuntu/projects/marketing-agency/docs/reference/gemini_rate_limits.png) — لقطة الحدود اليومية الفعلية لباقة Gemini المجانية.

## قواعد الحوكمة في التوثيق
1. **لا نثبّت افتراضاً كحقيقة:** أي خطوة أو أداة أو قطاع لم يُختبر عملياً يُوسم بوضوح كـ **فرضية / قيد التجربة**.
2. **التطور التراكمي:** كل مرحلة تُصمَّم تفاصيلها بناءً على ما تكشفه المرحلة السابقة في [04_DISCOVERY_LOG.md](file:///home/ubuntu/projects/marketing-agency/docs/04_DISCOVERY_LOG.md).
3. **الترسانة المعزولة:** كل مرحلة لها مجلد مستقل داخل `arsenal/` (مثل `arsenal/phase_01_intelligence/`) ولا ننشئ مجلدات لمراحل مستقبلية قبل دخولها فعلياً.
