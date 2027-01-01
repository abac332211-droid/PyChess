# مراجعة صحة المحرك وإغلاق فجوات الاختبارات — Issue #105

**التاريخ:** 2027-01-01  
**المستودع:** `abac332211-droid/PyChess`  
**Issue:** [#105 — Close search correctness, TT/PV, UCI and Syzygy test gaps](https://github.com/abac332211-droid/PyChess/issues/105)  
**PR:** [#108 — test(engine): close Issue #105 search correctness gaps](https://github.com/abac332211-droid/PyChess/pull/108)  
**فرع العمل:** `engine/issue-105-correctness-2026-12-31`  
**أساس العمل:** `542cbe22104519ea336567433ee835001d56eb09`  
**رأس الشفرة والاختبارات الذي اختُبر:** `050db9b832c7e8b238a1a863c8af28285a9410f7`

---

## 1. القرار التنفيذي

**PASS — نطاق صحة المحرك والاختبارات على Python 3.11 و3.12.**

اكتمل تشغيل مصفوفة Engine Issue #105 على الرأس `050db9b832c7e8b238a1a863c8af28285a9410f7` بنجاح في الإصدارين. لم يُثبت خلال المراجعة عيب إنتاجي في خوارزميات البحث أو TT أو UCI أو Syzygy يستوجب تغيير شفرة المحرك؛ لذلك لم تُعدّل ملفات الإنتاج.

أُغلقت سبع فجوات اختبار مؤكدة، وأُدرجت اختبارات UCI process recovery وتكامل تاريخ النقلات عبر HTTP في مصفوفة CI المتخصصة بعد أن كانت موجودة في المستودع لكنها غير مشمولة في تلك المصفوفة.

**حالة بوابات المستودع بعد اكتمال إعادة التحقق على رأس التقرير `94a6c457dab1ffe095de4182ebfb3e133c8e34e0`:**
- Engine Issue #105 matrix: SUCCESS — [run 53100098848](https://github.com/abac332211-droid/PyChess/actions/runs/53100098848).
- Browser integration and evidence: SUCCESS — [run 53100098840](https://github.com/abac332211-droid/PyChess/actions/runs/53100098840).
- Android APK build و16 KiB native-library alignment وemulator instrumentation: SUCCESS — [run 53100098853](https://github.com/abac332211-droid/PyChess/actions/runs/53100098853).

اكتملت جميع هذه البوابات على رأس التقرير نفسه. أُلغي تشغيل Android الأسبق `53099426934` بعد تحريك رأس PR بالتزام التقرير أثناء Instrumentation؛ لم يكن إلغاءً بسبب فشل الاختبار، وأثبت التشغيل الجديد نجاح Instrumentation كاملاً. PR #108 ظل مفتوحاً وغير مدمج وقت إعداد هذا التقرير، وIssue #105 بقيت مفتوحة.

## 2. تثبيت خط الأساس والمراجع

| العنصر | الحالة المثبتة |
|---|---|
| `main` عند بدء المراجعة | `542cbe22104519ea336567433ee835001d56eb09` |
| Issue #104 | مغلق بسبب الاكتمال |
| PR #107 | مفتوح، Draft، غير مدمج؛ رأسه `5c8f762f63e8b2444cef4f83dc6dab8fa8d95edd` |
| Issue #105 | مفتوح |
| PR #108 | مفتوح، غير Draft، غير مدمج |
| فرع العمل | `engine/issue-105-correctness-2026-12-31` |
| رأس الاختبارات النهائي | `050db9b832c7e8b238a1a863c8af28285a9410f7` |

تمت مقارنة الفرع النهائي مع `main`: خمسة التزامات متقدمة، وصفر التزامات متأخرة (أربعة التزامات للاختبارات وCI، والتزام توثيقي واحد). لم تتم أي كتابة على `main`.

الخط الأساس المرجعي في Issue #104 سجّل 551 اختباراً ناجحاً على كل من Python 3.11 و3.12، مع compileall وselftest وverify وperft. مرجع تشغيل خط الأساس: [Actions run 53024669090](https://github.com/abac332211-droid/PyChess/actions/runs/53024669090).

## 3. الملفات التي فُحصت

### ملفات الإنتاج

- `pychess_engine/search.py`: Negamax/Alpha-Beta، Quiescence، null move، مفاتيح TT، استخراج PV وMultiPV.
- `pychess_engine/position.py`: make/unmake، التاريخ، التكرار، مطالبات التعادل وحدود 50/75 نقلة.
- `pychess_engine/tt.py`: حدود TT، التخزين والاسترجاع، عمق الإدخال، التصادم، provenance للنقلة.
- `pychess_engine/uci.py`: تحليل أوامر UCI، خيط البحث، الإيقاف، الاستبدال وإدارة الخيارات.
- `pychess_engine/syzygy.py`: فتح قواعد النهايات، WDL/DTZ، الإلغاء، حدود القطع وقاعدة الخمسين.
- جسر HTTP/EngineBridge في `educational_arrows/server.py`.

### الاختبارات التي راجعتها

`tests/test_tt.py`, `tests/test_tt_pv.py`, `tests/test_tt_pv_integration.py`, `tests/test_search.py`, `tests/test_quiescence_generation.py`, `tests/test_uci_concurrency.py`, `tests/test_engine_bridge.py`, `tests/test_engine_bridge_lifecycle.py`, `tests/test_engine_bridge_shutdown.py`, `tests/test_uci_process_recovery.py`, `tests/test_history_uci_integration.py`, `tests/test_syzygy.py`, وملفات الاختبار الجديدة الموضحة أدناه.

## 4. نتائج التدقيق حسب المحاور الستة

### 4.1 Transposition Table

التغطية القائمة التي راجعتها تثبت:
- التعامل مع EXACT وLOWER وUPPER وشروط Alpha/Beta.
- عدم قبول نتيجة أضحل من العمق المطلوب.
- استبدال/تحديث الإدخالات وفق العمق، والتعامل مع التصادمات في الجدول المباشر.
- فصل النقلة الصالحة لترتيب البحث عن النقلة ذات provenance موثوق لاستخراج PV.
- فصل سياق التكرار وعداد قاعدة الخمسين ضمن هوية TT، مع اختبارات تمنع إعادة استخدام نتيجة من تاريخ مختلف للوحة نفسها.

**العمر/Generation:** لا يوجد حقل age أو generation في تنفيذ TT الحالي؛ الاستبدال يعتمد على العمق. لذلك لا يوجد سلوك عمر فعلي يمكن اختباره، ولم أضف اختباراً افتراضياً لميزة غير موجودة.

لم يظهر عيب في تخزين الحدود أو استرجاعها ضمن الاختبارات والمصدر اللذين تمت مراجعتهما.

### 4.2 PV وMultiPV

التنفيذ يتحقق من قانونية نقلة PV وعمقها ومصدرها، ويوقف الاستخراج عند غياب مدخل موثوق أو ظهور وضعية مكررة. كما أن نشر MultiPV يتم كمجموعة كاملة؛ ولا تُنشر مجموعة العمق الجزئية عند الإيقاف، مع الاحتفاظ بآخر عمق مكتمل.

أُضيفت اختبارات مباشرة للدورات الجذرية والوسيطة، والإيقاف أثناء قراءة PV من TT، وحدود MultiPV الدنيا والعليا. لم يثبت عيب في منطق PV الإنتاجي.

### 4.3 Quiescence Search

المصدر يطلب كل النقلات القانونية عند الكش، ويقتصر خارج الكش على مرشحي الأخذ/الترقية، مع فحص وجود نقلة قانونية للتمييز بين الهدوء والجمود. الاختبارات القائمة تغطي استعادة الحالة بعد البحث.

أُضيف اختبار double-check للتحقق من أن جهة الدور لا تستخدم stand-pat أثناء الكش المزدوج وأنها تولد إخلاءات الملك القانونية. لم يظهر خلل في توليد الإخلاءات أو كشف الجمود ضمن التغطية المنفذة.

### 4.4 Null Move وDraw Rules

اختبارات البحث الحالية تغطي استعادة الحالة بعد Null Move، بما في ذلك مسارات الاستثناء، وحدود قاعدة 50/75 نقلة والتكرار والتعادل القابل للمطالبة أو التلقائي. كما أن مسارات التراجع تستخدم finally لضمان إعادة حالة الموضع.

لم يثبت خلل في هذه المحاور ضمن الاختبارات المنفذة، ولم يجر تعديل Null Move أو قواعد التعادل.

### 4.5 UCI والجسر البرمجي

المصدر والاختبارات القائمة يغطيان:
- المصافحة وأوامر readiness وposition/go/stop/quit وucinewgame.
- حدود الوقت والعقد والعمق وخيارات المحرك.
- إيقاف البحث قبل تغيير الموارد أو بدء بحث بديل.
- منع العامل المتقادم من نشر نتيجة تخص طلباً أحدث.
- الانتظار الآمن وإعادة جمع العملية من الجسر عند تجاوز الإيقاف التعاوني.

لا يتم قتل Python thread بالقوة؛ اختبار استرداد العملية يشغّل child process يتجاهل stop، ويتحقق من إنهاء العملية القديمة قبل بدء عملية بديلة.

كانت اختبارات `tests/test_uci_process_recovery.py` و`tests/test_history_uci_integration.py` موجودة في المستودع لكنها غير مدرجة ضمن مجموعة UCI/bridge في Workflow Issue #105؛ أُدرجت الآن لتصبح جزءاً من البوابة المخصصة.

### 4.6 Syzygy

التنفيذ يتعامل مع المسارات غير الصالحة أو المفقودة دون إسقاط القارئ العامل، ولا يصدر تقدير مات عند غياب DTZ. وتغطي الاختبارات الحالية نتائج WDL/DTZ وقاعدة الخمسين والإلغاء والملفات الحقيقية الصغيرة.

ملفات RTBW/RTBZ المرجعية المتاحة في المستودع هي قواعد صغيرة لثلاث قطع (KQvK وKPvK). لم أجد مجموعة بيانات مرجعية قابلة لإعادة التوزيع تثبت فعلياً نتائج خمس قطع؛ لذلك فإن اختبار الحد الجديد يختبر حارس عدد القطع باستخدام قارئ عدّاد، ولا يدّعي اختبار نتيجة Tablebase حقيقية لخمس قطع.

## 5. الفجوات التي أُغلقت

أضيفت سبع حالات اختبار صافية، دون تغيير شفرة الإنتاج:

| الملف | الحالات | الغرض |
|---|---:|---|
| `tests/test_issue105_pv_regressions.py` | 3 | إيقاف PV عند تكرار وضعية الجذر، وعند تكرار وضعية وسيطة، وإيقاف MultiPV أثناء استخراج PV مع الاحتفاظ بآخر عمق مكتمل |
| `tests/test_issue105_multipv_boundaries.py` | 2 | التحقق من حدود UCI MultiPV 1 و64، والحد الفعلي بعدد النقلات القانونية وعدم تكرار الخطوط |
| `tests/test_issue105_quiescence_regressions.py` | 1 | double-check: جميع الإخلاءات القانونية وعدم استعمال stand-pat |
| `tests/test_issue105_syzygy_regressions.py` | 1 | حد القطع الافتراضي: خمس قطع مقبولة وست قطع مرفوضة قبل استدعاء القارئ |

أُزيل اختبار تاريخ TT الأولي المنفرد لأنه كان مكرراً لتغطية أقوى موجودة مسبقاً في `tests/test_search.py`، والتي لا تكتفي بمقارنة مفاتيح الهوية بل تتحقق من عزل نتائج الجدول فعلياً.

## 6. تغييرات الملفات والالتزامات

يتضمن PR #108 ستة ملفات جديدة: خمسة ملفات للاختبارات وCI، وملف التقرير العربي:
- `.github/workflows/engine-issue-105.yml`
- `tests/test_issue105_multipv_boundaries.py`
- `tests/test_issue105_pv_regressions.py`
- `tests/test_issue105_quiescence_regressions.py`
- `tests/test_issue105_syzygy_regressions.py`
- `docs/reviews/2027-01-01-engine-correctness/REPORT.md`

لا يوجد تعديل على `engine.py` أو `pychess_engine/*` أو ملفات الإنتاج.

الالتزامات ذات الصلة:
- `733adaf0871d9f95ee94827c8bbfdf304102ca92`: توسيع تغطية PV/Quiescence/Syzygy وإدراج UCI recovery وhistory integration في CI.
- `050db9b832c7e8b238a1a863c8af28285a9410f7`: اختبارات حدود MultiPV 1..64.

لا اعتماديات جديدة. لم يتم تفعيل Threads > 1، ولم تُشغّل Fastchess أو SPRT أو Elo أو أي قياس قوة.

## 7. نتائج التحقق الفعلية

**تشغيل مصدر/اختبارات المحرك:** [53099422043](https://github.com/abac332211-droid/PyChess/actions/runs/53099422043) انتهى SUCCESS على Python 3.11 و3.12 عند الرأس `050db9b832c7e8b238a1a863c8af28285a9410f7`. وبعد إضافة التقرير، أعادت GitHub تشغيل مصفوفة المحرك على رأس PR `94a6c457dab1ffe095de4182ebfb3e133c8e34e0` وانتهت SUCCESS على الإصدارين في [run 53100098848](https://github.com/abac332211-droid/PyChess/actions/runs/53100098848).

| خطوة | Python 3.11 | Python 3.12 |
|---|---:|---:|
| PV + MultiPV boundary/cancellation | 5 PASS | 5 PASS |
| TT + PV + search | 81 PASS | 81 PASS |
| Quiescence + UCI + bridge + recovery/history integration | 60 PASS | 60 PASS |
| Syzygy | 23 PASS | 23 PASS |
| **مجموع المجموعات المركزة** | **169 PASS** | **169 PASS** |
| `python -m compileall -q engine.py pychess_engine educational_arrows tests tools` | PASS | PASS |
| `python -m unittest discover -v` | **558 PASS** | **558 PASS** |
| `python engine.py selftest` | **558 PASS** | **558 PASS** |
| `python engine.py verify` | PASS: 22/22 FEN، 145 Zobrist، 0 failures/skips | PASS: 22/22 FEN، 145 Zobrist، 0 failures/skips |
| `python engine.py perft` | PASS | PASS |

**تفسير العدد:** خط الأساس 551؛ أضيفت سبع حالات جديدة، فصار العدد 558. تكرار المجموعة الكاملة داخل selftest لا يضيف اختبارات مستقلة إلى العدد، بل يعيد تشغيل المجموعة نفسها.

**Browser Actions run:** [53100098840](https://github.com/abac332211-droid/PyChess/actions/runs/53100098840) — انتهى SUCCESS: Python 3.11 و3.12، وتكامل UCI/HTTP/Playwright، وإنشاء SHA-256 evidence manifest ورفع الأدلة المرتبطة بالالتزام.

**Android Actions run:** [53100098853](https://github.com/abac332211-droid/PyChess/actions/runs/53100098853) — انتهى SUCCESS: بناء APK، وفحص محاذاة 16 KiB، وحساب checksum، ورفع APK، وتشغيل Android emulator instrumentation ورفع تقاريره.

## 8. المخاطر المتبقية وحدود الإثبات

1. تاريخ التكرار يعتمد ضمن المفتاح المتدحرج على بصمة 64-bit؛ احتمال التصادم النظري لا يمكن استبعاده رياضياً من اختبارات الحالات المحددة.
2. بيانات Syzygy الفعلية المتاحة في المستودع تغطي ثلاثة قطع؛ لم تُثبت نتائج WDL/DTZ لقاعدة خمس قطع حقيقية.
3. حد Syzygy 5/6 قطع في الاختبار الجديد يثبت بوابة عدد القطع فقط باستخدام قارئ عدّاد.
4. TT لا يطبق age/generation؛ سياسة الاستبدال الحالية عمق-محورية.
5. لم تُجر اختبارات تعدد خيوط، أو Fastchess، أو SPRT، أو Elo، أو قياس أداء/قوة؛ وهي خارج نطاق هذا التكليف.
6. نجاح الاختبارات لا يمثل برهاناً على انعدام جميع العيوب غير المغطاة.

## 9. التوصية النهائية

- **صحة المحرك ضمن المحاور المختبرة:** PASS.
- **عيوب إنتاجية مؤكدة في النطاق:** صفر مثبتة؛ لم تكن هناك حاجة لتعديل المصدر.
- **فجوات الاختبار التي أُغلقت:** سبع حالات، مع توسيع Workflow لإدراج اختبارات UCI recovery وتكامل history الموجودة.
- **جاهزية مراجعة PR:** نعم، PR #108 مفتوح للمراجعة على الرأس المختبر.
- **الدمج:** لم يُنفّذ عند إعداد التقرير؛ أصبحت بوابات CI الحالية ناجحة، ويمكن متابعة قرار الدمج بعد مراجعة الرأس النهائي.
- **Issue #105:** تبقى مفتوحة إلى حين دمج PR وإجراء إغلاق مستقل.

هذه النتيجة تصف الأدلة التي نُفذت على SHA المحدد، ولا تدعي أكثر مما أثبتته الاختبارات وعمليات CI.
