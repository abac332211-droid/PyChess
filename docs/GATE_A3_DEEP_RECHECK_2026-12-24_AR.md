# إعادة تدقيق عميقة — Gate A3
**التاريخ:** 2026-12-24 (Asia/Aden, UTC+03:00)
**المستودع:** abac332211-droid/PyChess
**فرع التوثيق:** review/engineering-plan-v2
**رأس فرع التوثيق قبل الإضافة:** 828725e67a732a6442653d7c3ba4b2c1b33d2b1c
**رأس main أثناء الفحص:** 93b708047d84b58118b005876bbdef5f407c919a

## 1. خلاصة القرار

**Gate A3 = FAIL / HOLD.** لا تُغلق البوابة ولا تبدأ Gate B. أُعيد التحقق من PRs والفروع وملفات Workflow وسجلات الفشل. أبرز الموانع الحالية: بقاء مسارات Benchmark يدوية/تلقائية في main، بقاء workflow_dispatch في Workflow حساس على رأس PR #71، وفشل الاختبارات الوظيفية في PR #71 على Python 3.11 و3.12، وفشل Android instrumentation عند تثبيت التطبيق.

لم يتم تعديل main أو أي فرع عمل، ولم يُدمج أي PR، ولم تتغير الحماية، ولم يُشغّل Workflow يدوياً أو Stockfish أو Fastchess أو Benchmark أو مباراة.

## 2. رؤوس الفروع وحالة الفروع المستهدفة

تمت مطابقة أسماء الفروع القديمة الواردة في التدقيق السابق مع أسمائها الحالية المؤرخة. الفروع الأحد عشر موجودة؛ حالات 404 السابقة كانت بسبب اختلاف الاسم، لا دليلاً على حذفها. أظهر حقل GitHub protected=false لكل فرع من الفروع التالية:

| الفرع الحالي | رأس الفرع | Workflow مفحوص | نتيجة trigger |
|---|---|---|---|
| research/engine-ab-baseline-2026-12-14 | 1b37cdb5c5a1214463dcb4fa4a7f0adefc451197 | engine-ab-benchmark.yml | workflow_dispatch موجود |
| feat/opponent-levels-undo-2026-12-11 | f1c57b52310ef905b9360e4c8563ad53266a8650 | opponent-strength-calibration.yml | workflow_dispatch موجود |
| ops/calibration-unbounded-auto-draw-2026-12-15 | 7e252cf82db0eb6bdf8ff12f79d75ca0eb2b69a4 | opponent-strength-calibration.yml | workflow_dispatch موجود |
| integration/search-depth-opponent-calibration-2026-12-16 | 4a499439f19ea1f98608a6a4d014ac6f57d957e2 | opponent-strength-calibration.yml | workflow_dispatch موجود |
| ops/opponent-level-tuning-protocol-2026-12-16 | 478bc2950940789c4524836e56d2d9888adede63 | opponent-strength-tuning.yml | workflow_dispatch موجود |
| feature/search-depth-8-2026-12-14 | 56ad33af0ac20b127bf6926c33337157242b691e | search-depth-benchmark.yml | workflow_dispatch موجود |
| fix/quiescence-benchmark-validation | 11606e5464ac072c812c59e0aa89a764c7a493ba | search-depth-benchmark.yml | workflow_dispatch موجود |
| feature/educational-arrows-mvp | ff615faceba1838371b34ced52c6be6bcabbdddc | educational-arrows-mvp.yml | workflow_dispatch موجود |
| fix/engineering-remediation | e6f9c0e3d87876da35f809b892d47216ce836dc8 | educational-arrows-mvp.yml | workflow_dispatch موجود |
| hardening/tt-uci-atomic-2026-12-08 | bb671548debe0c51e1d450dc872378a567eee392 | educational-arrows-mvp.yml | workflow_dispatch موجود |
| hardening/release-acceptance-gates-2026-12-08 | 62f762df07082872f97361a0f6ea107127c4ab9e | educational-arrows-mvp.yml | workflow_dispatch موجود |

**حدود النتيجة:** إثبات workflow_dispatch في الملفات المذكورة لا يثبت أنه تم تشغيلها. أوامر benchmark صريحة ظهرت في ملفات engine-ab / calibration / tuning / search-depth وعلى فرع release-acceptance؛ أما الملفات التعليمية في ثلاثة من الفروع المذكورة فلم يظهر فيها نمط benchmark الذي بحثت عنه في الفحص النصي المحدد. يظل حسم المشغّل وفق سياسة البوابة مطلوباً، ولا يجوز تعميم وجود أوامر قياس على كل فرع دون فحص كل وظيفة وسياقها.

## 3. main — مسارات Benchmark ما زالت غير مؤمّنة

رأس main الحالي لم يتغير عن 93b708047d84b58118b005876bbdef5f407c919a. وقراءة الملفات مباشرة من main أكدت:

- engine-ab-benchmark.yml: يحتوي push وworkflow_dispatch، وتنزيل Fastchess، وأمر tools/benchmark_engine_ab.py.
- opponent-strength-calibration.yml: يحتوي push وworkflow_dispatch وأوامر tools/benchmark_opponent_strength.py.
- opponent-strength-tuning.yml: يحتوي push وworkflow_dispatch واستدعاءات tools/benchmark_opponent_tuning.py وrun_experiment.
- search-depth-benchmark.yml: يحتوي push وpull_request وworkflow_dispatch، وأوامر Quiescence وFull-search benchmark.
- educational-arrows-mvp.yml: يحتوي push وpull_request وworkflow_dispatch وأمري TT-history وSEE benchmark.

هذه نتائج فحص ساكن للملفات الحالية في main. وجود الأوامر والمشغلات مثبت؛ لم يتم إطلاقها في هذه المهمة. لم تُظهر استعلامات تشغيل push وpull_request للرأس 93b7080 سجلات مرتبطة به في النتائج المسترجعة؛ لذلك لا أستنتج من ذلك غياب كل أنواع التشغيل الممكنة.

## 4. PR #71 — سبب فشل الاختبارات محدد

PR #71 ما زال مفتوحاً وDraft، والرأس الحالي الذي أعاده GitHub هو f42019f33a9a65de545441750fdc92725609ba2c. لا يوجد دمج.

### 4.1 Python 3.11 و3.12

التشغيل 51280921640 فشل في وظيفتي Validate Python 3.11 وValidate Python 3.12. سجل كل وظيفة يبين أن مجموعة الاختبارات وصلت إلى 495 اختباراً، ثم فشل الاختبار:
tests.test_workflow_execution_safety.WorkflowExecutionSafetyTests.test_sensitive_workflows_are_not_manually_dispatchable

الدليل المباشر: الاختبار عثر على workflow_dispatch في .github/workflows/educational-arrows-mvp.yml. الملف على رأس PR #71 ما زال يحتوي المشغّل عند السطر 20. لذلك فشل PR #71 هنا محدد ومثبت، وليس مجرد وصف عام لفشل CI.

روابط:
- https://github.com/abac332211-droid/PyChess/actions/runs/51280921640
- https://github.com/abac332211-droid/PyChess/blob/f42019f33a9a65de545441750fdc92725609ba2c/.github/workflows/educational-arrows-mvp.yml
- https://github.com/abac332211-droid/PyChess/blob/f42019f33a9a65de545441750fdc92725609ba2c/tests/test_workflow_execution_safety.py

### 4.2 تفسير وظائف Search/Quiescence

في التشغيل 51280921672، انتهت بعض وظائف Search/Quiescence بنتيجة success، لكن سجلات الوظائف تثبت أن خطوات تنفيذ القياس الفعلية كانت skipped بسبب if: false. نجاح الوظيفة هنا يعني أن خطوات التجهيز والتلخيص/رفع الملفات نجحت؛ لا يعني تنفيذ Benchmark أو نجاح قياس أداء. كما فشلت وظيفتا الاختبارات الوظيفية Python 3.11 و3.12 في التشغيل نفسه.

الرابط: https://github.com/abac332211-droid/PyChess/actions/runs/51280921672

### 4.3 Android

التشغيل 51280921783 فشل عند خطوة Run instrumentation test on Android emulator. السجل يبين حالات adb device offline، ثم:
adb: failed to install app/build/outputs/apk/debug/app-debug.apk: cmd: Failure calling service package: Broken pipe (32)

إذن موضع الفشل المباشر هو اتصال ADB/خدمة تثبيت الحزمة في المحاكي. السبب الجذري الأعمق NOT VERIFIED؛ ولا يصح نسبته إلى التطبيق أو إلى المحاكي وحده دون أدلة إضافية.

الرابط: https://github.com/abac332211-droid/PyChess/actions/runs/51280921783

### 4.4 تقييم المعالجة في PR #71

تعديلات PR #71 تقفل بخطوات if: false بعض أوامر Fastchess وBenchmark في ملفات engine-ab وcalibration وtuning وsearch-depth، كما أزيلت بعض triggers من ملفات Workflow. لكن educational-arrows-mvp.yml ما زال يحتوي workflow_dispatch، مع أن اختبار الأمان يصنفه حساساً بسبب إشارات benchmark في الملف. هذا يفسر الفشل المثبت ويعني أن المعالجة غير مكتملة. كما أن PR غير مدمج، فلا يغير حالة main.

## 5. PRs #68–#70 والتحقق من السجلات

حالة PRs وفق إعادة القراءة الحالية:
- PR #68: open / Draft / mergeable=false، الرأس 04f73a14d5c984581ef3e80037c4120103a7b1a5. ما زالت تشغيلات Push الثلاثة 51281067913 و51281066264 و51281063965 فاشلة. استعلام Jobs أعاد قائمة فارغة لكل تشغيل؛ أسباب الفشل NOT VERIFIED. وصف PR يذكر Benchmark Stockfish، ولم يتم تشغيله هنا.
- PR #69: open / Draft / mergeable=true، الرأس 6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a. تشغيلات PR الثلاثة 51275072774 و51275072763 و51275072853 ناجحة؛ PASS لتلك التشغيلات والرأس فقط.
- PR #70: open / Draft / mergeable=true، الرأس 9294329c9cf703f2001e3f49230937aea97d279e. تشغيلات PR الثلاثة 51275089098 و51275089150 و51275089181 ناجحة؛ PASS لتلك التشغيلات والرأس فقط.

PR #71: open / Draft / mergeable=true عند القراءة، لكن حالات mergeable لا تعني اجتياز بوابة الأمان ولا تعالج فشل CI.

## 6. تشغيل EngineBridge الناجح وحدوده

التشغيل 51497566154 نجح في Python 3.11 و3.12 على SHA المختبر 75fcb92c6c8d7bdf27b044d979d25e7023a85e4d. هذا SHA هو parent لتحديث التوثيق السابق على review/engineering-plan-v2، وليس SHA رأس main الحالي، ولا يمثل إثبات اجتياز شامل لكل Workflows أو كل الفروع. النتيجة PASS لذلك الـWorkflow وهذا الـSHA فقط.

الرابط: https://github.com/abac332211-droid/PyChess/actions/runs/51497566154

## 7. التصنيف والقرارات المتبقية

| البند | التصنيف | الدليل/القيد |
|---|---|---|
| main: ملفات Benchmark والمشغلات | FAIL | أوامر ومسارات تشغيل موجودة في الملفات الخمسة المفحوصة |
| PR #71: منع workflow_dispatch في educational-arrows | FAIL | فشل اختبار صريح في Python 3.11 و3.12 |
| PR #71: اختبارات Python الوظيفية | FAIL | 495 اختباراً مع فشل اختبار سياسة Workflow واحد |
| PR #71: Android instrumentation | FAIL | تثبيت APK فشل مع ADB Broken pipe؛ السبب الجذري NOT VERIFIED |
| PR #71: تنفيذ Benchmark في الوظائف ذات if:false | NOT RUN / SKIPPED | سجلات الوظائف تظهر خطوات القياس skipped |
| PR #68: أسباب Push failures | NOT VERIFIED | وظائف السجلات لم تُرجع Jobs |
| فروع العمل الإحدى عشرة: protected | FAIL / ABSENT | protected=false في بيانات الفروع المسترجعة |
| قواعد الحماية الإدارية الدقيقة وEnvironments وbypass | NOT VERIFIED | صلاحيات القراءة المتاحة لا تكفي لإثبات الإعدادات كاملة |
| Composite Actions والمصادر الخارجية والاستدعاءات غير المباشرة | NOT VERIFIED | لم يكتمل التدقيق الشامل لها |
| Gate A3 | FAIL / HOLD | لا تتحقق شروط الإغلاق |

## 8. الخطوة الهندسية التالية

1. إصلاح سياسة Workflow على فرع PR مستقل: حسم workflow_dispatch في educational-arrows-mvp.yml، ثم إعادة مراجعة كل triggers وخطوات التنفيذ الحساسة على الرأس النهائي.
2. عدم اعتبار if: false في بعض الخطوات حلاً شاملاً إذا بقي Workflow قابلاً للتشغيل عبر trigger آخر أو بقيت خطوات حساسة غير مشمولة.
3. مراجعة Android diagnostics/artifacts للتمييز بين عطل المحاكي وعطل تثبيت التطبيق؛ لا تغيّر منطق التطبيق قبل دليل.
4. استرجاع سجلات Jobs/Actions المتاحة لـPR #68 وتحديد أسباب الفشل، أو إبقاؤها NOT VERIFIED.
5. إثبات Branch Protection وRulesets وEnvironments وصلاحيات bypass بأذونات قراءة مناسبة.
6. استكمال تدقيق Composite Actions والمراجع الخارجية والفروع النشطة، ثم إعادة CI على رؤوس PR النهائية فقط.

لا دمج ولا تعديل main ولا تشغيل Benchmarks ضمن هذا التقرير. يبقى Gate A3 مفتوحاً، ولا تبدأ Gate B حتى تتحقق جميع معايير الإغلاق بالأدلة.
