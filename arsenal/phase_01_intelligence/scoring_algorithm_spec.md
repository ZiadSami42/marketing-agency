# المواصفة الرياضية لخوارزمية اختيار المرشحين والمؤشرات (Mathematical Scoring Spec v1.0)

صُمّمت هذه المواصفة بواسطة الوكيل الرياضي المتخصص (`data-science-scorer`) ونُفّذت في [candidate_ranker.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/candidate_ranker.py) و[kpi_calculator.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/kpi_calculator.py).

---

## المرحلة A: خوارزمية فرز واختيار المرشحين (`TriageScore` — 0 إلى 100)

1. **تقليص بيز التجريبي للتقييم (`Empirical Bayes Rating Shrinkage`):**
   $$\hat{r}^{\text{EB}}_i = \frac{n_i r_i + m_v \mu_v}{n_i + m_v}$$
   يمنع تضخّم تقييم `5.0★` بمراجعتين أمام `4.7★` بـ `452` مراجعة.
2. **التشبع اللوغاريتمي لحجم الطلب (`log1p` Saturation):**
   $$Q^{\text{vol}}_i = \text{clip}_{[0,1]}\!\left(\frac{\ln(1+n_i)}{\ln(1+N_{\text{sat},v})}\right), \qquad S^{\text{maps}}_i = 0.65\,Q^{\text{vol}}_i + 0.35\,Q^{\text{rating}}_i\sqrt{Q^{\text{vol}}_i}$$
3. **معالجة البيانات المفقودة بدون ظلم (`ExpectedValue + Gated Value of Information`):**
   - القيمة الصفرية المرصودة (`0`) تُعامل كصفر فعلي، بينما `NULL` يُعوّض بمتوسط مسبق $\pi_{f,v}$ ويضيف مكافأة معلوماتية مشروطة بقوة المؤشرات المرصودة:
   $$\text{VoI}_i = 1.25 \cdot (\bar{S}^{\text{obs}}_i)^{1.5} \cdot \Sigma_i, \qquad \text{TriageScore}_i = 100 \cdot \text{clip}_{[0,1]}(\mathbb{E}[V_i] + \text{VoI}_i)$$
4. **الاختيار الطبقي المتوازن عبر القطاعات (`3-Pass Vertical-Stratified Water-Filling`):**
   يضمن تمثيل كل قطاع عالي الهامش (أسنان، جلدية/طبي، عقارات، تعليم، معارض/جيم، مطاعم) بحد أدنى وحد أقصى حتى لا يبتلع قطاع واحد شريحة الـ Top-40.

---

## المرحلة B: مؤشرات الأداء الخوارزمي والتنافسية (`kpi_calculator.py`)

- **نسبة المشاهدات للمتابعين (`views_to_followers_ratio`):** بعتبات مخصصة لكل منصة (`facebook: 0.03/0.08/0.20`, `instagram: 0.05/0.15/0.40`, `tiktok: 0.15/0.40/1.00`, `youtube: 0.08/0.25/0.60`) + حساب درجة الألم الخوارزمي $P^{\text{vfr}}$.
- **منحنى تآكل الخمول (`days_since_last_post`):** فترة سماح 3 أيام + نصف عمر 14 يوماً: $A^{\text{fresh}}(d) = e^{-\frac{\ln 2}{14}(d-3)}$.
- **مضاعف الريلز مقابل البوست الثابت (`reel_vs_static_reach_multiplier`):** بمتوسط مشذّب (10% Trimmed Mean) وتنعيم لابلاس ($\lambda_0 = 5$) لمنع القيم الشاذة.
- **فجوة الوصول أمام المنافس المحلي (`reach_gap_vs_top_competitor_pct`):** مقارنة بالمئين 90 ($P_{90}$) للقطاع داخل نفس المدينة + درجة $Z$ لوغاريتمية مقاومة للشواذ باستخدام `MAD`.
- **درجة الثقة بالبيانات (`DataCompletenessConfidence`):** تمنع ترقية عميل إلى `A_IMMEDIATE_DEMO` ما لم تصل ثقة بياناته إلى `>= 0.55`.
