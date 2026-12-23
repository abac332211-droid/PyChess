# متابعة تدقيق Gate A3 — مراجعة محتوى Workflows والنتائج الحالية

**التاريخ:** 2026-12-23 (UTC+03:00)  
**المستودع:** abac332211-droid/PyChess  
**رأس فرع المراجعة قبل التقرير:** `4ff4ffa35ba806ca310717160d6cf2dc57009e12`  
**رأس main المتحقق منه:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار المرحلي:** Gate A3 = **FAIL / HOLD**؛ لا إغلاق ولا بدء Gate B.

## 1. منهج التحقق وحدوده

- أُعيد جلب رؤوس الفروع من GitHub، ثم جلبت الأشجار recursive على SHA كل فرع مستهدف؛ كل شجرة من الأشجار الإحدى عشرة أعادت `truncated=false`.
- تمت قراءة محتويات ملفات YAML الفعلية، لا الاكتفاء بأسماء الملفات. النطاق: 11 فرعاً، 38 ظهوراً لملفات Workflow، و19 Blob SHA مميزاً (مع تكرار بعض Blobs بين الفروع). كما تمت مراجعة الأحداث `push` و`pull_request` و`workflow_dispatch`، والبحث عن `workflow_call` و`workflow_run` و`repository_dispatch`، وشروط Jobs/Steps، وأوامر القياس وأسماء Scripts ومراجع Actions.
- لم يظهر `workflow_call` أو `workflow_run` أو `repository_dispatch` في محتويات Workflows الـ19 المقروءة. هذا لا يستبعد الاستدعاء غير المباشر من Script أو Action خارجي لم يُقرأ مصدره بعد.
- لم يُشغّل أي Workflow يدوياً، ولم تُشغّل Stockfish أو Fastchess أو Benchmark أو مباراة.

## 2. مصفوفة الفروع الإحدى عشرة

الأحكام أدناه تخص رؤوس SHA المسجلة فقط. `FAIL` يعني أن معيار Gate A3 الصارم لمنع سطح التشغيل اليدوي/التلقائي غير مستوفى، وليس دليلاً على أن أمراً قد نُفذ بالفعل.

| الفرع | رأس SHA | نتيجة المحتوى |
|---|---|---|
| `research/engine-ab-baseline-2026-12-14` | `1b37cdb5c5a1214463dcb4fa4a7f0adefc451197` | **FAIL (سياسة dispatch)** — Engine A/B وCalibration وEducational تحتوي `workflow_dispatch`. خطوات Fastchess وA/B وCalibration وTT/SEE مقفلة بـ`if: false` في النسخ المقروءة. |
| `feat/opponent-levels-undo-2026-12-11` | `f1c57b52310ef905b9360e4c8563ad53266a8650` | **FAIL (سياسة dispatch)** — Calibration وEducational تعرضان dispatch؛ أوامر Calibration وTT/SEE المقروءة مقفلة على مستوى الخطوة. |
| `ops/calibration-unbounded-auto-draw-2026-12-15` | `7e252cf82db0eb6bdf8ff12f79d75ca0eb2b69a4` | **FAIL (سياسة dispatch)** — Engine A/B وCalibration وEducational بها dispatch؛ خطوات القياس المعنية مقفلة. Calibration لديها Jobs منفصلة، وشروط Job لا تُعد بديلاً عن قفل الخطوة. |
| `integration/search-depth-opponent-calibration-2026-12-16` | `4a499439f19ea1f98608a6a4d014ac6f57d957e2` | **FAIL (سياسة dispatch)** — Engine A/B وCalibration وTuning وSearch Depth وEducational تحتوي أسطح dispatch؛ خطوات القياس المقروءة مقفلة بـ`if: false`. |
| `ops/opponent-level-tuning-protocol-2026-12-16` | `478bc2950940789c4524836e56d2d9888adede63` | **FAIL (سياسة dispatch)** — Tuning لديه Jobs explore/standard/confirm مع أوامر `benchmark_opponent_tuning.py` و`run_experiment`؛ خطوات التشغيل الثلاث مقفلة، لكن dispatch باقٍ. |
| `feature/search-depth-8-2026-12-14` | `56ad33af0ac20b127bf6926c33337157242b691e` | **FAIL (تنفيذ غير مقفل)** — Engine A/B Blob `bbbfefdcfb699f97c8b17503cd5c9bfaff8d2ee6` يحتوي push وdispatch، وخطوتي تنزيل Fastchess وتشغيل `benchmark_engine_ab.py` بلا `if: false`. Search Depth benchmark خطواته مقفلة، لكن push/PR/dispatch باقية. |
| `fix/quiescence-benchmark-validation` | `11606e5464ac072c812c59e0aa89a764c7a493ba` | **FAIL (سياسة dispatch)** — Quiescence وFull-search A/B خطواتهما مقفلة؛ لكن Workflow Search Depth يحتفظ push وpull_request وdispatch. ملفات القياس الأخرى المقروءة مقفلة على مستوى الخطوة. |
| `feature/educational-arrows-mvp` | `ff615faceba1838371b34ced52c6be6bcabbdddc` | **PASS محدود** — Workflow التعليمي لا يحتوي أوامر Benchmark/Stockfish/Fastchess المستهدفة؛ يشغّل اختبارات وظيفية وselftest/verify/perft وcapture MVP. لا يعني ذلك اجتياز حماية المستودع أو Gate A3 ككل. |
| `fix/engineering-remediation` | `e6f9c0e3d87876da35f809b892d47216ce836dc8` | **PASS محدود** — Workflow تعليمي/وظيفي؛ لم تظهر فيه أوامر القياس المستهدفة. |
| `hardening/tt-uci-atomic-2026-12-08` | `bb671548debe0c51e1d450dc872378a567eee392` | **PASS محدود** — Workflow تعليمي/وظيفي؛ لم تظهر فيه أوامر القياس المستهدفة. |
| `hardening/release-acceptance-gates-2026-12-08` | `62f762df07082872f97361a0f6ea107127c4ab9e` | **FAIL (سياسة dispatch)** — TT/SEE steps مقفلة بـ`if: false`، لكن `workflow_dispatch` باقٍ في Workflow التعليمي الحساس وفق اختبار PR #71. |

### نقاط تنفيذية مثبتة من YAML

1. في فرع Search Depth أعلاه، Engine A/B لا يحمل قفل الخطوة على تنزيل Fastchess أو تشغيل A/B. هذه حالة FAIL مستقلة عن مشكلة dispatch.
2. في فروع Calibration/Tuning/Search Depth الأخرى، عُثر على أوامر benchmark داخل خطوات تحمل `if: false`؛ هذا يثبت قفل الخطوات في تلك النسخ، ولا يثبت أن Workflow معطّل من إعدادات GitHub.
3. في Workflows التعليمية، TT/SEE steps مقفلة في عدة نسخ، لكن `workflow_dispatch` باقٍ. اختبار PR #71 يفرض صراحةً منع هذا الحدث في Workflow الحساس؛ لذا لا أرفع هذه النسخ إلى PASS كامل.
4. ملفات Android APK/emulator التي ظهرت في الأشجار لا تحتوي أوامر Benchmark/Stockfish/Fastchess في الخطوات التي فُحصت. تشغيلات Android تظل اختبارات تكامل مستقلة، لا مباريات قياس.

## 3. الرؤوس وطلبات السحب

| المرجع | الرأس / الحالة الحالية | الحكم |
|---|---|---|
| `main` | `93b708047d84b58118b005876bbdef5f407c919a` | **NOT VERIFIED للإغلاق** — لم يتغير أثناء هذه المراجعة؛ تقرير المحتوى السابق يوثق خمس Workflows على هذا الرأس ذات مسارات قياس غير مقفلة. |
| PR #68 | `benchmark/stockfish-levels` — `04f73a14d5c984581ef3e80037c4120103a7b1a5`، مفتوح Draft، `mergeable=false` | **FAIL / CI غير مثبت** — ثلاث Push runs فاشلة (51281067913، 51281066264، 51281063965)، لكن استجابة Jobs لهذه التشغيلات فارغة؛ سبب الفشل **NOT VERIFIED** ولا يجوز اختلاقه. |
| PR #69 | `test/tt-pv-legal-intermediate-history-2026-12-21` — `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a`، مفتوح Draft، `mergeable=true` | **PASS لثلاثة تشغيلات PR**: 51275072763 و51275072774 و51275072853. لا يغلق هذا Gate A3 على مستوى المستودع. |
| PR #70 | `fix/release-blockers-search-explain-android` — `9294329c9cf703f2001e3f49230937aea97d279e`، مفتوح Draft، `mergeable=true` | **PASS لثلاثة تشغيلات PR**: 51275089098 و51275089150 و51275089181. لا يغلق هذا Gate A3 على مستوى المستودع. |
| PR #71 | `security/workflow-execution-hardening-2026-12-23` — `f42019f33a9a65de545441750fdc92725609ba2c`، مفتوح Draft، `mergeable=true` | **FAIL** — اختبار منع dispatch فشل على Python 3.11 و3.12؛ وAndroid instrumentation فشل في تثبيت APK. |

## 4. تشخيص CI من السجلات الفعلية

### PR #71 — فشل اختبار الحماية مثبت

- [تشغيل Educational 51280921640](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640): على Python 3.11 و3.12، اكتملت 495 وحدة اختبار، وفشل اختبار واحد هو `test_sensitive_workflows_are_not_manually_dispatchable`.
- سجل الفشل يحدد `educational-arrows-mvp.yml` ويطابق `workflow_dispatch` الموجود عند السطر 101 من `tests/test_workflow_execution_safety.py`. نص الخطأ: `Sensitive workflow must not be manually dispatchable before protected-environment approval.`
- [تشغيل Search Depth 51280921672](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672): وظائف القياس كانت **skipped** كما هو مقصود، لكن Functional tests على Python 3.11 و3.12 فشلت بالاختبار نفسه. وظائف القياس المتجاوزة ليست نجاح Benchmark.
- [تشغيل Android 51280921783](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783): بناء APK وفحص محاذاة 16 KiB ورفع APK نجحت؛ فشل instrumentation عند تثبيت APK برسالة ADB `Failure calling service package: Broken pipe (32)`. هذا هو سبب الفشل الظاهر في السجل؛ السبب الجذري الأعمق **NOT VERIFIED**.

### الفروع الإضافية

- [Search Depth على فرع feature/search-depth-8 — 51277576469](https://github.com/abac332211-droid/PyChess/actions/runs/51277576469): فشل Workflow على الرأس `56ad33a...`. لا أستنتج السبب من حالة run وحدها.
- [Educational على الفرع نفسه — 51277576544](https://github.com/abac332211-droid/PyChess/actions/runs/51277576544): PASS.
- [Search Depth على fix/quiescence — 51277654984](https://github.com/abac332211-droid/PyChess/actions/runs/51277654984): PASS كـWorkflow؛ خطوات benchmark ظلت مقفلة/متجاوزة.
- [Educational على research/engine-ab — 51277516983](https://github.com/abac332211-droid/PyChess/actions/runs/51277516983): PASS كتشغيل وظيفي، وليس إثباتاً لسلامة جميع Workflows على الفرع.

### فرع المراجعة

- الرأس الحالي عند إعادة الفحص: `4ff4ffa35ba806ca310717160d6cf2dc57009e12`.
- [تشغيل CI 51428053422](https://github.com/abac332211-droid/PyChess/actions/runs/51428053422) مرتبط بهذا الرأس، وما زال **in_progress** عند وقت الفحص. اجتازت خطوات EngineBridge lifecycle وshutdown وHTTP/SIGTERM وUCI concurrency/process recovery؛ لكن complete test suite لم يكتمل. لذلك **NOT VERIFIED**، وليس PASS.
- نجاح [51414300255](https://github.com/abac332211-droid/PyChess/actions/runs/51414300255) على الرأس السابق `422f837...` لا يثبت الرأس الحالي `4ff4ffa...`.

## 5. حماية الفروع

- قائمة GitHub للـ91 فرعاً تُظهر `protected=false`، بما فيها الفروع الإحدى عشرة أعلاه و`main`.
- استعلام Rulesets أعاد قائمة فارغة.
- قراءة `/branches/main/protection` أعادت 403 `Resource not accessible by integration`.
- النتيجة: مؤشر حماية GitHub الظاهر **FAIL/ABSENT** بالنسبة إلى حماية الفرع التقليدية، بينما التفاصيل الإدارية/المؤسسية، وبيئات الحماية، وصلاحيات bypass، ونطاق المنظمة **NOT VERIFIED**. لا أستنتج غياب قواعد خارج النطاق الذي أمكن قراءته.

## 6. القرار المرحلي مقارنة بالخطة المرجعية

تتفق الأدلة الحالية مع قاعدة الخطة `docs/GATE_A3_REMEDIATION_PLAN_AR.md`: لا PASS بلا CI مكتمل على SHA الرأس الحالي، ولا إغلاق قبل تدقيق جميع الفروع ومسارات التنفيذ وإثبات الحماية.

**القرار: Gate A3 = FAIL / HOLD. Gate B لا تبدأ.**

الموانع المستقلة:
1. Workflow Engine A/B غير مقفل على فرع Search Depth؛ push/dispatch قد يبلغان خطوة تنزيل Fastchess وتشغيل benchmark.
2. عدة Workflows حساسة تبقي `workflow_dispatch` رغم قفل خطوات benchmark، وهو ما يخالف اختبار السياسة الحالي.
3. PR #71 يفشل اختبار الحماية على Python 3.11 و3.12، كما أن Android instrumentation فشل.
4. PR #68 لديه ثلاث Push runs فاشلة بلا Jobs تشخيصية في الاستجابة؛ السبب غير مثبت.
5. CI على رأس فرع المراجعة الحالي لم يكتمل.
6. حماية الفروع التقليدية غير مفعلة بحسب مؤشرات الفروع، والتفاصيل الإدارية الأوسع غير متاحة.
7. لم يكتمل تتبع محتوى كل Scripts وComposite Actions والإصدارات الخارجية والاستدعاءات غير المباشرة، كما أن هذا الفحص لا يغطي كل الفروع الـ91.

## 7. الخطوات التالية الموصى بها

1. معالجة Engine A/B غير المقفل في `feature/search-depth-8-2026-12-14` على فرع عمل مصرح به، مع إبقاء benchmark محظوراً.
2. حسم سياسة `workflow_dispatch` للملفات الحساسة وإصلاح التعارض في Workflow التعليمي دون تخفيف اختبار الحماية لمجرد تمرير CI.
3. انتظار اكتمال CI على `4ff4ffa...` وتوثيق كل Job على الرأس نفسه.
4. طلب سجلات/تشخيصات PR #68 من تشغيلاته الفاشلة قبل نسبة السبب.
5. استكمال تتبع Scripts وComposite Actions وأي استدعاءات خارجية/غير مباشرة، ثم توسيع فحص المحتوى إلى بقية الفروع.
6. الحصول على أدلة إدارية موثوقة عن Branch Protection وEnvironments وbypass.

## 8. حدود التنفيذ

هذا التحديث قراءة وتحليل ساكن وتوثيق فقط. لم أعدّل `main` أو فروع العمل، ولم أغير إعدادات الحماية، ولم أدمج PR، ولم أعد تشغيل CI أو أطلق Workflow يدوياً، ولم أشغّل Stockfish أو Fastchess أو أي Benchmark أو مباراة.
