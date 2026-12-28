# 03 — رادار الأدوات ومصادر البيانات والنماذج (Tools & Models Radar)

هذا السجل حيّ ومتغيّر: كل أداة أو مصدر بيانات أو نموذج ذكاء اصطناعي يُصنّف حسب **نتائج الاختبار الفعلي** وليس الافتراض النظري.

---

## 1. مصادر البيانات وأدوات الجمع (Data Sources & Collectors)

| الأداة / المصدر | الحالة | ما أثبته الاختبار الفعلي / القيود | الكود المرتبط |
| :--- | :--- | :--- | :--- |
| **`Serper.dev` (Google Maps + Search)** | `Verified` | **ممتاز:** 2,500 طلب مجاني؛ يجلب أنشطة بنها الخاصة بتقييماتها وهواتفها ويكشف روابط السوشيال والأدلة المصرية بدقة وسرعة. | [serper_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/serper_collector.py) |
| **الأدلة المصرية (`Vezeeta` / `Aqarmap` / `Wuzzuf` / `YellowPages`)** | `Verified` (عبر Serper) / `Experimental` (كشط عميق) | يعطي إشارات أسعار الكشف/العقارات وإعلانات التوظيف. الكشط المباشر العميق لصفحاتها عبر Playwright ما زال قيد التقييم. | [egypt_directories.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/egypt_directories.py) |
| **فاحص المواقع المهذّب (`Fetch Worker`)** | `Verified` | يحترم `robots.txt`، يكشف `Meta Pixel / GA4 / GTM` والسرعة وروابط السوشيال دون مكتبات خارجية. | [website_inspector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/website_inspector.py) |
| **`Apify` (Meta Ads / FB / IG / TikTok)** | `Verified` *(استُهلك الرصيد المجاني للشهر: \$5.56 / \$5)* | جلب بنجاح 28 صفحة فيسبوك + 26 غلافاً + 898 منشوراً/ريل + 19 بروفايل إنستجرام + 20 إعلاناً. توقفت خطوة TikTok عند `HTTP 403` لبلوغ الحد المجاني الشهري. | [apify_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/apify_collector.py) + [deep_social_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/deep_social_collector.py) |
| **`YouTube Data API v3`** | `Verified` | رسمي ومجاني (10,000 وحدة/يوم). اختُبر حيّاً وجلب فيديوهات وThumbnails لعيادات بنها. | [youtube_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/youtube_collector.py) |
| **أدوات `.venv` المحلية (`playwright` Chromium + `yt-dlp` + `static-ffmpeg` + `httpx` + `trafilatura`)** | `Verified` | مثبّتة ومعزولة عبر `uv` وتم تفعيل مكتبات Chromium (`install-deps`). التقطت 13/14 موقعاً إلكترونياً تلقائياً وجاهزة لتحليل عينات الفيديو (`ffprobe` + Scene Pacing). | [deep_visual_collector.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/deep_visual_collector.py) |
| **`OpenStreetMap Overpass API`** | `Low-Yield` (للقطاع الخاص في بنها) | نجح تقنياً لكنه أعاد مستشفيات حكومية فقط في بنها لأن الأنشطة الخاصة لا تسجل نفسها فيه. يُحتفظ به كاحتياطي عام فقط. | [tier1_ingest.py](file:///home/ubuntu/projects/marketing-agency/src/collectors/tier1_ingest.py) |

---

## 2. نماذج الذكاء الاصطناعي (`config/model_router.json`)

لدينا مجمعان منفصلان تماماً يُدار توجيههما عبر [model_client.py](file:///home/ubuntu/projects/marketing-agency/src/analyzers/model_client.py):

### أ) مجمع Gemini API (تدوير مفتاحين: `GEMINI_API_KEY` + `GEMINI_API_KEY_2`)
| النموذج | الحصة اليومية (مفتاحان) | الحالة | الدور المقترح |
| :--- | :--- | :--- | :--- |
| `gemini-3.5-flash-lite` | 1,000 RPD | `Verified` | تطبيع JSON سريع، تحليل نصوص وصور، مهام يومية مستقرة. |
| `gemini-decision-2` / `decision-1` | 20K + 20K RPD | `Candidate` | فلترة وتصنيف كميات ضخمة من الأنشطة والصور. |
| `gemma-4-31b-it` / `26b-it` | 28.8K + 28.8K RPD | `Candidate` | تنظيف واستخراج كميات كبيرة من النصوص والتعليقات. |
| `gemini-transcribe-1` | 600 RPD | `Candidate` | تفريغ صوت ريلز وإعلانات العملاء والمنافسين. |
| `gemini-embedding-2` | 2,000 RPD | `Candidate` | فهرسة دلالية ومنع تكرار وتجميع الفجوات. |
| `gemini-helium` / `4-hydrogen` | 40 + 40 RPD | `Unstable/Scarce` | لوحظ `503` و`Timeout` في الاختبار الحي؛ يُستخدم كاحتياطي فقط. |
| `gemini-2.5-flash-lite` / `Map Grounding` / `Gemini 3 Search Grounding` | `0/0` أو `404` | `Deprecated / Blocked` | محظور استدعاؤها في [model_router.json](file:///home/ubuntu/projects/marketing-agency/config/model_router.json). |

### ب) مجمع OpenRouter API (`OPENROUTER_API_KEY` — 1,000 RPD عبر `:free`)
| النموذج | السياق / الوسائط | الحالة | الدور المقترح |
| :--- | :--- | :--- | :--- |
| `particle-ai/particle-1:free` | 1M / نص + صور | `Verified` | **سريع وموثوق جداً** في التحليل والتشخيص بمخرجات JSON مهيكلة. |
| `nvidia/nemotron-3.5-super-vl:free` | 1M / نص + صور + فيديو | `Experimental` | مرشح رئيسي لتحليل الفيديوهات والبانرز والـ Grid. |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 256K / نص + صوت + صورة + فيديو | `Experimental` | مرشح واعد للاستماع لصوت الريلز ومشاهدتها معاً. |
| `z-ai/glm-5.3:free` / `prime-intellect/intellect-4:free` | 1M / نص + JSON | `Experimental` | احتياطي قوي (قد يواجه `429` مؤقتاً وقت الذروة). |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | 1M / نص | `Broken Upstream` | أعاد `HTTP 404` من المزود الخلفي؛ مُزال من المسار الأساسي. |

---

## 3. أدوات الإنتاج الإبداعي (قيد التخطيط والاختبار للمراحل القادمة)
- **محرك الفيديو المحلي (`Remotion 4` + `Premiere XML` + `Fish Audio S3`):** أصل قائم يحتاج تطوير طبقة التصميم والموشن.
- **`Affinity MCP` و`Cavalry MCP` و`Canva Pro`:** أدوات مقترحة لرفع سقف الجودة البصرية والحركية — ستُختبر عملياً في المرحلة 3 بناءً على الفجوات الحقيقية.
