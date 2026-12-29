# مشاريع الوكالة التقنية (`projects/`)

يضم هذا المجلد جميع الأنظمة والتطبيقات البرمجية التي تبنيها الوكالة تدريجياً لخدمة مراحل الـ Pipeline (كل مشروع معزول بمجلده الخاص `src/` و`config/` و`data/` ويقرأ مفاتيح `.env` من جذر المستودع).

| المشروع | المسار | المرحلة | الحالة | الوصف |
| :--- | :--- | :---: | :---: | :--- |
| **Market Intelligence & Diagnosis** | [market-intelligence/](market-intelligence/README.md) | Phases 1–2 | `Active` | جمع البيانات متعدد المصادر، الفرز الرياضي (`Empirical Bayes + VoI`)، التشخيص ثنائي الوكلاء مقابل قائمة A-to-Z، وواجهة تصفح البروفايلات (`RTL v2.0`). |
| **Video Automation Studio** | *(موثّق حالياً في `docs/reference/وصف مشروع سابق.md`)* | Phase 3 | `Planned Integration` | محرك إنتاج الريلز بالعامية المصرية (`Remotion 4` + `Fish Audio S3` + `EBU R128` + `Premiere XML`) المقرر دمجه وتطويره بقوالب `Cavalry/Affinity`. |
| **Landing Pages & Funnel Kits** | *(يُضاف عند دخول المرحلة 3)* | Phase 3 | `Planned` | قوالب صفحات هبوط سريعة للحجز المباشر مع `Meta Pixel + GA4` لعملاء باقة التأسيس. |
