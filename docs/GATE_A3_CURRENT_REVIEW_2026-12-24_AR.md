# تقرير متابعة Gate A3 — الحالة والأدلة المحدثة

**التاريخ:** 2026-12-24 (UTC+03:00)  
**المستودع:** abac332211-droid/PyChess  
**فرع النشر المصرح به:** review/engineering-plan-v2  
**رأس فرع المراجعة قبل هذا التقرير:** 635c1c1f95bf8e39d4069e37f8575e21e89243a2  
**رأس main عند الفحص:** 93b708047d84b58118b005876bbdef5f407c919a  
**القرار المرحلي:** Gate A3 = **FAIL / HOLD**؛ تبقى مفتوحة، ولا يبدأ Gate B.

## 1. الخلاصة التنفيذية

ظهرت أدلة جديدة تمنع الإغلاق:

1. تشغيل CI على رأس تقرير المراجعة السابق 635c1c1f95bf8e39d4069e37f8575e21e89243a2 انتهى بالفشل. فشل Python 3.11 في اختبار عزل stdout بعد إعادة تشغيل عملية UCI بسبب انتهاء مهلة انتظار uciok؛ Python 3.12 اجتاز المهمة ومجموعة الاختبارات.
2. تدقيق أشجار الفروع الإحدى عشرة على SHA كل فرع أعاد 38 ظهوراً لملفات Workflow و**21 Blob SHA مميزاً**، لا 19 كما ورد خطأً في تقرير 23 ديسمبر.
3. جميع الفروع الإحدى عشرة تحمل Workflow واحداً على الأقل يتضمن workflow_dispatch. واختبار الحماية الموجود في PR #71 يمنع هذا الحدث على مستوى جميع ملفات Workflow التي يفحصها؛ لذلك تصنيف النتيجة الإجمالية لكل فرع هو FAIL وفق السياسة والاختبار الحاليين. هذا لا يثبت أن Workflow قد شُغّل بالفعل.
4. الأهم: رأس main الحالي يتضمن ملفات Workflow ذات خطوات Benchmark غير مقفلة بـ if:false، منها Engine A/B وتنزيل Fastchess، ومعايرة الخصوم، وTuning، وSearch/Quiescence، وقياس TT/SEE التعليمي.
5. قواعد الحماية التفصيلية لم يمكن إثباتها بسبب 403؛ مؤشرات GitHub المتاحة تعرض protected=false للفروع المفحوصة، وقائمة Rulesets فارغة.

## 2. المنهج والنطاق

- جُلبت رؤوس الفروع الإحدى عشرة مباشرة، ثم جُلبت الأشجار recursive على SHA كل رأس؛ جميع الأشجار أعادت truncated=false.
- تمت قراءة محتويات YAML نفسها، بما في ذلك triggers وworkflow_dispatch وworkflow_call وworkflow_run وrepository_dispatch وشروط Job/Step if، وأوامر benchmark وStockfish/Fastchess ومراجع scripts وActions.
- إجمالي ملفات Workflow: 38 ظهوراً عبر الفروع الإحدى عشرة؛ إجمالي البصمات المميزة: 21 Blob SHA.
- لم يظهر workflow_call أو workflow_run أو repository_dispatch في ملفات YAML الـ21 المقروءة. هذا لا يثبت غياب استدعاءات غير مباشرة عبر كل Script أو Action خارجي.
- قرأت خطة docs/GATE_A3_REMEDIATION_PLAN_AR.md من فرع المراجعة؛ Blob SHA الخاص بها 407d28c39318865fda7fe7719a53c1d0dce8e70f. لم أجد الملف على main بالمسار نفسه (استجابة 404)، ولذلك لا أنسب وجود نسخة على main.
- التقرير السابق docs/GATE_A3_CURRENT_REVIEW_2026-12-23_AR.md قرئ من فرع المراجعة؛ Blob SHA: a254cceaba5ce4192717e48360df7d8da3a9b7ae. هذا التقرير يصحح عدد الـBlobs وتصنيف الفروع ويحدث CI والحالة.

## 3. مصفوفة الفروع الإحدى عشرة

الأحكام أدناه تخص SHA المحدد في العمود الثاني. كل صف FAIL بسبب وجود workflow_dispatch في واحد أو أكثر من ملفات Workflow على الفرع، وفق الاختبار الحالي في PR #71 الذي يمر على ملفات Workflow كلها. تضاف موانع التنفيذ غير المقفل حيث تنطبق.

| الفرع | SHA الرأس الفعلي | التصنيف والدليل |
|---|---|---|
| research/engine-ab-baseline-2026-12-14 | 1b37cdb5c5a1214463dcb4fa4a7f0adefc451197 | **FAIL** — dispatch في Engine A/B وCalibration وEducational. خطوات Fastchess وCalibration المقروءة في هذه النسخ مقفلة؛ لا يساوي ذلك اجتياز سياسة dispatch. |
| feat/opponent-levels-undo-2026-12-11 | f1c57b52310ef905b9360e4c8563ad53266a8650 | **FAIL** — dispatch في Calibration وEducational؛ خطوات القياس المقروءة مقفلة على مستوى الخطوة. |
| ops/calibration-unbounded-auto-draw-2026-12-15 | 7e252cf82db0eb6bdf8ff12f79d75ca0eb2b69a4 | **FAIL** — dispatch في Engine A/B وCalibration وEducational؛ أوامر المعايرة مقفلة بـ if:false في نسخ هذا الفرع. |
| integration/search-depth-opponent-calibration-2026-12-16 | 4a499439f19ea1f98608a6a4d014ac6f57d957e2 | **FAIL** — dispatch في عدة Workflows، بما فيها Calibration وTuning وSearch Depth وEducational؛ خطوات القياس المقروءة مقفلة في نسخ هذا الفرع. |
| ops/opponent-level-tuning-protocol-2026-12-16 | 478bc2950940789c4524836e56d2d9888adede63 | **FAIL** — dispatch في Tuning وWorkflows أخرى؛ خطوات explore/manual/confirmation التي تستدعي benchmark_opponent_tuning.py مقفلة، لكن dispatch باقٍ. |
| feature/search-depth-8-2026-12-14 | 56ad33af0ac20b127bf6926c33337157242b691e | **FAIL حرج** — ملف Engine A/B، Blob bb bfefdc… (كامل: bbbfefdcfb699f97c8b17503cd5c9bfaff8d2ee6)، يحتوي push وdispatch، ولا يحمل تنزيل Fastchess ولا تشغيل benchmark_engine_ab.py قفل if:false. |
| fix/quiescence-benchmark-validation | 11606e5464ac072c812c59e0aa89a764c7a493ba | **FAIL** — Workflow Search Depth يحتوي push وpull_request وdispatch. خطوات Quiescence وFull-search في نسخة هذا الفرع مقفلة، لكن dispatch لا يزال موجوداً. |
| feature/educational-arrows-mvp | ff615faceba1838371b34ced52c6be6bcabbdddc | **FAIL وفق اختبار السياسة** — Workflow تعليمي وظيفي، ولا تظهر فيه أوامر Benchmark/Stockfish/Fastchess المستهدفة، لكنه يتضمن push وpull_request وworkflow_dispatch. |
| fix/engineering-remediation | e6f9c0e3d87876da35f809b892d47216ce836dc8 | **FAIL وفق اختبار السياسة** — Workflow تعليمي/وظيفي دون أمر Benchmark مستهدف في النسخة المقروءة، لكنه يتضمن workflow_dispatch. |
| hardening/tt-uci-atomic-2026-12-08 | bb671548debe0c51e1d450dc872378a567eee392 | **FAIL وفق اختبار السياسة** — Workflow تعليمي/وظيفي دون أمر Benchmark مستهدف في النسخة المقروءة، لكنه يتضمن workflow_dispatch. |
| hardening/release-acceptance-gates-2026-12-08 | 62f762df07082872f97361a0f6ea107127c4ab9e | **FAIL** — Educational Workflow فيه dispatch؛ خطوتا TT history وSEE مقفلتان بـ if:false، لكن سياسة منع dispatch لم تتحقق. |

**تفسير مهم:** تصنيف الفروع التعليمية الثلاثة على أنها PASS محدود في تقرير 23 ديسمبر كان غير صحيح عند تطبيق اختبار PR #71 كما هو مكتوب؛ جرى تصحيحه هنا إلى FAIL وفق معيار dispatch الحالي. يمكن أن تكون خطواتها الوظيفية سليمة وأن تكون خالية من أوامر benchmark، لكن ذلك لا يزيل فشل السياسة.

## 4. أدلة إضافية على main

رأس main بقي 93b708047d84b58118b005876bbdef5f407c919a. الشجرة غير مقتطعة وتحتوي سبعة Workflows. البصمات والمواضع التالية تثبت أن المشكلة لا تقتصر على فروع المراجعة:

- **Engine A/B:** Blob bbbfefdcfb699f97c8b17503cd5c9bfaff8d2ee6، وهو نفسه الموجود في فرع Search Depth. يحتوي push وworkflow_dispatch؛ خطوتا تنزيل Fastchess وتشغيل benchmark_engine_ab.py بلا if:false. [YAML على main](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/engine-ab-benchmark.yml#L1-L130).
- **Calibration:** Blob 70079f9cc24e773ae7f4dae811b8e3cadc17c7a1؛ يحتوي push وworkflow_dispatch، مع استدعاءات benchmark_opponent_strength.py في خطوات فعلية لا تحمل if:false. توجد شروط على مستوى Job، لكنها ليست إيقافاً افتراضياً للخطوات نفسها. [YAML على main](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-calibration.yml#L1-L130).
- **Tuning:** Blob 6e7f8c58eaaeb0f412ab037fde61fef6a96fe8aa؛ يحتوي push وworkflow_dispatch، ويستدعي benchmark_opponent_tuning.py في Jobs الاستكشاف والتأكيد، دون قفل افتراضي للخطوة. [YAML على main](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-tuning.yml#L1-L155).
- **Search/Quiescence:** Blob cdb43a3ec49ed9b8ada258b29a7670f22a465504؛ يحتوي push وpull_request وworkflow_dispatch. خطوات quiescence-microbenchmark وquiescence-generation A/B وfull-search benchmark لا تحمل قفل if:false. [YAML على main](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/search-depth-benchmark.yml#L80-L225).
- **Educational:** Blob 734c55df62c4a54c0423ddea93423444a727840d؛ يحتوي workflow_dispatch، ويشغّل benchmark_tt_history.py، كما يشغّل benchmark_see_ordering.py على Python 3.12 بشرط matrix.python-version، لا بشرط منع. [YAML على main](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/educational-arrows-mvp.yml#L70-L105).
- Android Workflow وTT-01 post-merge Workflow لا يظهران أوامر Benchmark/Stockfish/Fastchess في الخطوات التي قرئت. وجود workflow_dispatch في بعض Workflows غير الحساسة يبقى مخالفة للاختبار الشامل الحالي إذا طُبق دون استثناء.

هذا تحليل ساكن لمحتويات الملفات وشروطها؛ لا يعني أن أي تشغيل Benchmark وقع في هذه المراجعة.

## 5. Scripts وActions التي تمت مراجعتها

تم فتح مصادر السكربتات المرجعية دون تشغيلها. أهمها:

| المرجع | SHA الملف المقروء | ملاحظة |
|---|---|---|
| tools/benchmark_engine_ab.py | 8e5b2a801d456f9908ebc240179dec26af00600c | يبني أوامر Fastchess ويستخدم subprocess لتشغيل التجارب؛ مصدره قرئ على SHA فرع Search Depth. |
| tools/benchmark_opponent_strength.py | 49699f0630fc1b612d1f3e29c855b44f4cc7af68 | سكربت معايرة/مباريات محرك؛ لم يُشغّل. |
| tools/benchmark_opponent_tuning.py | 3549094d1e5605f8aab555052d5a53fdadc8578e | يعتمد على run_calibration وrun_experiment؛ لم يُشغّل. |
| tools/benchmark_search_depth.py | 35b7ac2191328d54a392cb2e53a326cd3b6b0a6d | جلسات UCI محلية وقياس عمق البحث؛ لم يُشغّل. |
| tools/benchmark_quiescence_ab.py | 0b55d9efabed6a99266386ac817b8f10bd4ae038 | قياس Quiescence؛ لم يُشغّل. |
| tools/benchmark_quiescence_full_search_ab.py | 69f6e0103a909ce0d7b5388fbb92f557bef8388f | A/B لبحث كامل؛ لم يُشغّل. |
| tools/benchmark_tt_history.py | 2d0239d100c4e37870d23eeac2cd0a732cc4c9e0 | قياس TT history؛ لم يُشغّل. |
| tools/benchmark_see_ordering.py | a5a84dc319225095c2d5a99b16946a7179c55f54 | قياس SEE؛ لم يُشغّل. |
| .github/scripts/run-android-instrumentation.sh | 2ce0082e5719bc521b19c44c75e1cc5b66f6c930 | يثبت APK ويشغّل AndroidJUnitRunner؛ ليس Benchmark شطرنج. |

تتضمن Workflows مراجع Actions الخارجية، ومنها actions/checkout@v4 وactions/setup-python@v5 وactions/setup-java@v4 وandroid-actions/setup-android@v3 وgradle/actions/setup-gradle@v4 وreactivecircus/android-emulator-runner@v2 وactions/upload-artifact@v4. تمت مراجعة أسماء المراجع في YAML، لا مصادر Actions الخارجية أو كل نسخها المحلولة؛ تثبيتها على commit SHA والتحقق من مصدرها **NOT VERIFIED**. كما أن تتبع جميع Composite Actions وكل المسارات غير المباشرة في بقية المستودع **NOT VERIFIED**.

## 6. PRs ونتائج CI

### PR #68
- مفتوح، Draft، غير قابل للدمج بحسب metadata المتاحة (mergeable=false).
- الرأس: 04f73a14d5c984581ef3e80037c4120103a7b1a5.
- ثلاث Push runs فاشلة على هذا الرأس: [51281067913](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913)، [51281066264](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264)، [51281063965](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965).
- لم يظهر تشغيل pull_request على SHA الرأس في استعلام الحدث. استجابة Jobs للتشغيلات الفاشلة فارغة؛ الأسباب **NOT VERIFIED**، ولا أنسب إليها سبباً.

### PR #69
- مفتوح، Draft؛ mergeable=true.
- الرأس: 6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a.
- ثلاث تشغيلات PR ناجحة: [51275072763](https://github.com/abac332211-droid/PyChess/actions/runs/51275072763)، [51275072774](https://github.com/abac332211-droid/PyChess/actions/runs/51275072774)، [51275072853](https://github.com/abac332211-droid/PyChess/actions/runs/51275072853).
- **PASS لهذه التشغيلات المحددة فقط**؛ لا تغلق Gate A3 على مستوى المستودع.

### PR #70
- مفتوح، Draft؛ mergeable=true.
- الرأس: 9294329c9cf703f2001e3f49230937aea97d279e.
- ثلاث تشغيلات PR ناجحة: [51275089098](https://github.com/abac332211-droid/PyChess/actions/runs/51275089098)، [51275089150](https://github.com/abac332211-droid/PyChess/actions/runs/51275089150)، [51275089181](https://github.com/abac332211-droid/PyChess/actions/runs/51275089181).
- **PASS لهذه التشغيلات المحددة فقط**؛ لا تغلق Gate A3 على مستوى المستودع.

### PR #71
- مفتوح، Draft؛ mergeable=true.
- الرأس: f42019f33a9a65de545441750fdc92725609ba2c.
- تشغيلات PR الثلاثة فاشلة: [51280921640](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640)، [51280921672](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672)، [51280921783](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783).
- سجل 51280921640 يثبت فشل test_sensitive_workflows_are_not_manually_dispatchable على Python 3.11 و3.12، ويحدد educational-arrows-mvp.yml ووجود workflow_dispatch. هذا سبب الفشل الذي يثبته السجل.
- سجل 51280921672 يثبت فشل الاختبار نفسه في Functional tests؛ وظائف القياس كانت skipped، ولا تُحتسب على أنها Benchmark ناجح.
- سجل 51280921783 يثبت نجاح بناء APK وفحص المحاذاة ورفع الحزمة، ثم فشل تثبيت/تشغيل Instrumentation برسالة ADB: Failure calling service package: Broken pipe (32). السبب الجذري الأعمق **NOT VERIFIED**.
- توجد كذلك ثلاثة Push runs فاشلة على فرع PR #71: 51280910033 و51280908353 و51280906173؛ لم تُرجع واجهة Jobs تفاصيل قابلة للقراءة، لذا الأسباب **NOT VERIFIED**.

### CI لفرع المراجعة
- الرأس الذي اختبره التشغيل الأحدث: 635c1c1f95bf8e39d4069e37f8575e21e89243a2.
- [التشغيل 51428545794](https://github.com/abac332211-droid/PyChess/actions/runs/51428545794) انتهى بالفشل.
- Job Python 3.11 فشل في Run EngineBridge lifecycle tests عند الاختبار test_old_stdout_queue_is_isolated_after_process_restart. يوضح السجل أن الاختبار وصل إلى _ensure_started، ثم انتهت مهلة انتظار UCI output برسالة TimeoutError: Timed out waiting for the UCI engine عند انتظار uciok. سجل التنفيذ يحدد tests/test_engine_bridge_lifecycle.py:422 وeducational_arrows/server.py:558 و:395-397. اكتمل 34 اختباراً مع error واحد.
- Job Python 3.12 اجتاز EngineBridge lifecycle وshutdown وHTTP/SIGTERM وUCI concurrency/process recovery ومجموعة الاختبارات الكاملة.
- **الحكم الإجمالي FAIL** لأن مصفوفة CI على الرأس نفسه تضم وظيفة فاشلة. السبب الجذري وراء تأخر uciok غير مثبت؛ الوصف أعلاه هو العرض الظاهر فقط.

## 7. حماية الفروع

- أظهرت قائمة GitHub أن main والفروع الإحدى عشرة المستهدفة تحمل protected=false.
- استعلام Rulesets أعاد قائمة فارغة.
- استعلام تفاصيل حماية main أعاد 403 Resource not accessible by integration.
- **الحكم:** مؤشر الحماية المتاح FAIL/ABSENT على مستوى protected flag وRulesets؛ تفاصيل إعدادات المنظمة/المؤسسة وEnvironments وصلاحيات bypass **NOT VERIFIED** بسبب حدود الوصول. لا أستنتج غياب قواعد خارج نطاق الاستعلامات المتاحة.

## 8. المقارنة بالخطة والقرار

تؤكد خطة Gate A3 المرجعية أن الإغلاق يتطلب CI مكتملاً على SHA الرأس الحالي، وتأمين كل Workflows ومسارات الاستدعاء، وفحص الفروع، وإثبات إعدادات الحماية. لا تحقق الأدلة الحالية تلك الشروط. كما أن نجاح PR #69 و#70 في تشغيلات محددة لا يعالج موانع main أو PR #71 أو بقية الفروع.

**القرار المرحلي: Gate A3 = FAIL / HOLD. تبقى مفتوحة. Gate B لا تبدأ.**

الموانع المثبتة أو غير المحسومة:
1. خطوات Benchmark غير مقفلة على main في Engine A/B وCalibration وTuning وSearch/Quiescence وEducational.
2. Workflow Engine A/B الموجود على main وعلى فرع Search Depth يحتوي تنزيل Fastchess وتشغيل benchmark_engine_ab.py بلا قفل if:false.
3. workflow_dispatch موجود في جميع الفروع الإحدى عشرة التي شملها هذا التدقيق، واختبار PR #71 الحالي يرفض وجوده في ملفات Workflow.
4. PR #71 يفشل اختبار حماية dispatch، كما يفشل Android instrumentation؛ وPR #68 لديه ثلاث Push runs فاشلة مع أسباب غير متاحة.
5. CI لفرع المراجعة يفشل على Python 3.11 على SHA الرأس الحالي.
6. تفاصيل الحماية الإدارية وEnvironments وbypass غير متاحة، رغم مؤشرات protected=false وقائمة Rulesets الفارغة.
7. تتبع كل Composite Actions والمصادر الخارجية والاستدعاءات غير المباشرة، وتدقيق جميع الفروع خارج المجموعة الإحدى عشرة، ما زال NOT VERIFIED.

## 9. الإجراءات الموصى بها

1. إيقاف/إزالة مسارات التنفيذ غير المقفلة على main عبر PR مستقل لاحقاً، دون تعديل مباشر على main، ودون تشغيل Benchmark.
2. حسم سياسة dispatch: إما إزالة الحدث من كل Workflow خاضع للاختبار أو تعديل الاختبار بموافقة هندسية موثقة إذا كان الاستثناء مطلوباً؛ لا تخفيف الاختبار لمجرد تمرير CI.
3. فحص سبب مهلة UCI على Python 3.11 باستخدام السجل واختبارات معزولة غير Benchmark، دون افتراض أن السبب هو race قبل إثباته.
4. استرجاع سجلات Jobs الخاصة بـPR #68 وPush runs الثلاثة لـPR #71، ثم تصنيف الأسباب عند توفر الأدلة.
5. استكمال تدقيق Composite Actions والمصادر الخارجية وكل الفروع النشطة، ثم إثبات Branch Protection وEnvironments وbypass من صلاحية قراءة إدارية.
6. عدم إغلاق Gate A3 قبل اكتمال جميع معايير الخطة على الرؤوس الحالية.

## 10. حدود التنفيذ

هذا التقرير ناتج عن قراءة GitHub وتحليل ساكن وتوثيق فقط. لم يتم تعديل main أو أي فرع عمل، ولم تُعدّل إعدادات الحماية، ولم يُدمج أي PR، ولم يُطلق Workflow يدوياً، ولم يتم تشغيل Stockfish أو Fastchess أو أي Benchmark أو مباراة. تحديث التوثيق يقتصر على فرع review/engineering-plan-v2. فُحصت Workflows على هذا الفرع قبل النشر؛ حدث push الوحيد المطابق لفرع المراجعة هو engine-bridge-lifecycle للاختبارات الوظيفية، وليس Workflow Benchmark.
