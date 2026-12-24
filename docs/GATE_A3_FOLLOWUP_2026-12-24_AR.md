# متابعة إضافية موثقة لبوابة Gate A3

**التاريخ:** 2026-12-24، 09:16 (UTC+03:00)  
**المستودع:** `abac332211-droid/PyChess`  
**فرع التوثيق:** `review/engineering-plan-v2`  
**HEAD المثبت قبل الإضافة:** `b996af0066f6080500a40c8ae0fe4ce22b2facdd`  
**رأس main المقروء:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار:** **Gate A3 = HOLD — لا إغلاق، ولا بدء Gate B.**

> نطاق هذه المتابعة قراءة GitHub وملفات Workflow وتحليل ساكن وقراءة سجلات CI. لم تُشغّل أي Workflow أو Benchmark أو Stockfish أو Fastchess أو مباراة. لم تُعدّل فروع العمل أو main أو إعدادات الحماية، ولم يُدمج أي PR.

## 1. تثبيت الرؤوس

| المرجع | SHA الفعلي المقروء | الحالة |
|---|---|---|
| main | `93b708047d84b58118b005876bbdef5f407c919a` | لم يتغير |
| review/engineering-plan-v2 | `b996af0066f6080500a40c8ae0fe4ce22b2facdd` | فرع التوثيق |
| PR #68 | `04f73a14d5c984581ef3e80037c4120103a7b1a5` | Open / Draft / mergeable=false |
| PR #69 | `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a` | Open / Draft |
| PR #70 | `9294329c9cf703f2001e3f49230937aea97d279e` | Open / Draft |
| PR #71 | `175d493ede9acdf05a262a20a22490910f55203a` | Open / Draft |

## 2. جرد الفروع الإحدى عشرة على SHA الفعلي

تم جلب قائمة الفروع من GitHub (92 فرعاً إجمالاً)، ثم تثبيت SHA لكل فرع مستهدف وقراءة قائمة ملفات `.github/workflows` عند ذلك الـSHA، لا عند main أو عند رأس قديم.

| الفرع | SHA | عدد ملفات Workflow |
|---|---|---:|
| benchmark/stockfish-levels | `04f73a14d5c984581ef3e80037c4120103a7b1a5` | 8 |
| feature/educational-arrows-mvp | `ff615faceba1838371b34ced52c6be6bcabbdddc` | 1 |
| feature/search-depth-8-2026-12-14 | `56ad33af0ac20b127bf6926c33337157242b691e` | 5 |
| fix/engineering-remediation | `e6f9c0e3d87876da35f809b892d47216ce836dc8` | 1 |
| fix/quiescence-benchmark-validation | `11606e5464ac072c812c59e0aa89a764c7a493ba` | 6 |
| hardening/release-acceptance-gates-2026-12-08 | `62f762df07082872f97361a0f6ea107127c4ab9e` | 2 |
| hardening/tt-uci-atomic-2026-12-08 | `bb671548debe0c51e1d450dc872378a567eee392` | 1 |
| integration/search-depth-opponent-calibration-2026-12-16 | `4a499439f19ea1f98608a6a4d014ac6f57d957e2` | 6 |
| ops/calibration-unbounded-auto-draw-2026-12-15 | `7e252cf82db0eb6bdf8ff12f79d75ca0eb2b69a4` | 4 |
| ops/opponent-level-tuning-protocol-2026-12-16 | `478bc2950940789c4524836e56d2d9888adede63` | 5 |
| research/engine-ab-baseline-2026-12-14 | `1b37cdb5c5a1214463dcb4fa4a7f0adefc451197` | 4 |

هذه أعداد الملفات في مجلد Workflows لكل رأس؛ لا تعني أن كل ملف أو كل مسار استدعاء قد اجتاز تدقيقاً كاملاً.

## 3. نتائج CI المرتبطة بالرؤوس الدقيقة

### PRs

- **PR #69:** تشغيلات Python/Browser وSearch Depth وAndroid على SHA الحالي انتهت جميعها بنجاح: [51275072774](https://github.com/abac332211-droid/PyChess/actions/runs/51275072774)، [51275072763](https://github.com/abac332211-droid/PyChess/actions/runs/51275072763)، [51275072853](https://github.com/abac332211-droid/PyChess/actions/runs/51275072853). PASS لاختبارات هذه التشغيلات فقط.
- **PR #70:** تشغيلات Search Depth وEducational وAndroid انتهت بنجاح: [51275089098](https://github.com/abac332211-droid/PyChess/actions/runs/51275089098)، [51275089150](https://github.com/abac332211-droid/PyChess/actions/runs/51275089150)، [51275089181](https://github.com/abac332211-droid/PyChess/actions/runs/51275089181). PASS لاختبارات هذه التشغيلات فقط.
- **PR #71:** اختبارات Python وBrowser وAndroid انتهت بنجاح على SHA `175d493e...`. سجل Python يثبت تنفيذ 498 اختباراً على كل من 3.11 و3.12، بما فيها اختبارات `test_workflow_execution_safety`. كما أن تشغيلات Engine A/B والمعايرة وضبط القوة ظهرت `skipped`: [51503191532](https://github.com/abac332211-droid/PyChess/actions/runs/51503191532)، [51503191520](https://github.com/abac332211-droid/PyChess/actions/runs/51503191520)، [51503191652](https://github.com/abac332211-droid/PyChess/actions/runs/51503191652). هذه اختبارات وظيفية ناجحة ومسارات مباريات متجاوزة، وليست نتائج Benchmark.
- **PR #68:** ظهرت ثلاثة Push runs بنتيجة failure: [51281067913](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913)، [51281066264](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264)، [51281063965](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965). استعلام Jobs أعاد `total_count=0` لكل تشغيل، ولم تتوفر سجلات Jobs. لذلك السبب **NOT VERIFIED**؛ لا أنسب الفشل إلى YAML أو Trigger أو أي سبب آخر دون سجل.

### الفروع الإضافية

| الفرع | تشغيلات CI التي عُثر عليها على SHA الحالي | الحكم |
|---|---|---|
| benchmark/stockfish-levels | ثلاثة Push runs فاشلة بلا Jobs قابلة للقراءة | FAIL للتشغيل؛ السبب NOT VERIFIED |
| feature/educational-arrows-mvp | Push وPull Request ناجحان | PASS للتشغيلات |
| feature/search-depth-8 | Android وEducational ناجحان؛ Search Depth فشل عند رفع Artifact | PASS جزئي؛ سبب الفشل موثق أدناه |
| fix/engineering-remediation | Educational Push ناجح | PASS للتشغيل |
| fix/quiescence-benchmark-validation | Functional وPerft ناجحان؛ خطوات القياس متجاوزة | PASS وظيفي؛ Benchmark غير منفذ |
| hardening/release-acceptance-gates | Educational Push ناجح | PASS للتشغيل |
| hardening/tt-uci-atomic | Educational Push وPull Request ناجحان | PASS للتشغيلات |
| integration/search-depth-opponent-calibration | لم تُعثر على Push أو Pull Request runs | NOT VERIFIED |
| ops/calibration-unbounded-auto-draw | لم تُعثر على Push أو Pull Request runs | NOT VERIFIED |
| ops/opponent-level-tuning-protocol | لم تُعثر على Push أو Pull Request runs | NOT VERIFIED |
| research/engine-ab-baseline | Educational Push ناجح | PASS للتشغيل |

تشغيل Search Depth على فرع `feature/search-depth-8` هو [51277576469](https://github.com/abac332211-droid/PyChess/actions/runs/51277576469). سجل Job يثبت نجاح 16 اختباراً، وأن خطوة Benchmark الفعلية وخطوة الملخص تم تخطيهما، ثم فشلت خطوة رفع Artifact لأن `artifacts/search-depth-benchmark.json` لم يكن موجوداً. إذن سبب الفشل المثبت هو غياب ملف Artifact عند الرفع؛ لا دليل على فشل الاختبارات الوظيفية أو على تنفيذ Benchmark.

تشغيل `fix/quiescence-benchmark-validation` رقم [51277654984](https://github.com/abac332211-droid/PyChess/actions/runs/51277654984) يثبت نجاح الاختبارات الوظيفية، وأن خطوات Quiescence وFull Search benchmark الفعلية كانت `skipped`. لا تُحتسب هذه الخطوات كنجاح قياس.

## 4. نتائج التحليل الساكن للـWorkflows

### 4.1 main — FAIL

رأس main الحالي يحتوي على مسارات تشغيل حساسة غير مقفلة:

1. `.github/workflows/engine-ab-benchmark.yml`، Blob `bbbfefdc...`: Push وworkflow_dispatch، تنزيل Fastchess وتشغيل `tools/benchmark_engine_ab.py` ضمن Job القياس.
2. `.github/workflows/opponent-strength-calibration.yml`، Blob `70079f9c...`: Push وworkflow_dispatch؛ توجد شروط Job مرتبطة بفروع المعايرة، وخطوات تشغيل `tools/benchmark_opponent_strength.py` غير مقفلة في نسخة main.
3. `.github/workflows/opponent-strength-tuning.yml`، Blob `6e7f8c58...`: Push وworkflow_dispatch؛ مسارات الاستكشاف والتأكيد تستدعي `tools/benchmark_opponent_tuning.py`.
4. `.github/workflows/search-depth-benchmark.yml`، Blob `cdb43a3e...`: Push وPull Request وworkflow_dispatch؛ Jobs قياس Quiescence وFull Search تحتوي أوامر Benchmark غير مقفلة.
5. `.github/workflows/educational-arrows-mvp.yml`، Blob `734c55df...`: Push وPull Request وworkflow_dispatch؛ يشغّل `tools/benchmark_tt_history.py` و`tools/benchmark_see_ordering.py` في خطوات التحقق.

وجود هذه المسارات على main يمنع اعتبار عزل PR #71 دليلاً على تأمين المستودع. نجاح CI على PR لا يغير ملفات main.

### 4.2 الفروع الأحد عشر — FAIL / PASS جزئي / NOT VERIFIED

- على `feature/search-depth-8-2026-12-14`، ملف Engine A/B يستخدم Blob `bbbfefdc...` نفسه الموجود على main: Push وworkflow_dispatch موجودان، وأوامر تنزيل Fastchess وBenchmark ليست محمية بـ`if: false`. هذه نتيجة **FAIL** مباشرة على الرأس الفعلي للفرع.
- على `benchmark/stockfish-levels`، ملف Engine A/B Blob `de87a93f...` يحتوي على قفل لخطوات تنزيل Fastchess وتشغيل المباريات، لكن Push run حصل فعلاً ثم انتهى بفشل مع عدم وجود Jobs قابلة للقراءة. لا أعتبر ذلك إثباتاً لاكتمال الحماية؛ الحالة **NOT VERIFIED** إلى أن تتوفر تفاصيل تشغيل قابلة للفحص.
- نسخ Engine A/B وCalibration وTuning على بعض فروع البحث/المعايرة تحتوي على `workflow_dispatch` مع قفل بعض الخطوات أو Jobs. هذا تقدم جزئي، لكنه لا يحقق شرط إزالة سطح Dispatch الحساس أو إثبات ضوابط مكافئة على كل رأس.
- نسخ Search Depth على بعض الفروع ما زالت تعرض `workflow_dispatch`؛ وفي نسخ أخرى تظهر أوامر القياس مقفلة. وجود القفل في Blob واحد لا يثبت أن النسخ الأخرى متطابقة.
- نسخ Educational على بعض الفروع ما زالت تعرض `workflow_dispatch`. وفي نسخ أخرى ظهرت خطوات TT/SEE benchmark مقفلة. لا أعمم نتيجة نسخة على بقية الفروع.

### 4.3 workflow_call / workflow_run / Composite Actions / Scripts

اختبار PR #71 `test_no_unreviewed_reusable_workflow_or_event_dispatch_surface` نجح على رأس PR #71، كما نجحت اختبارات منع Dispatch الحسّاس وفحص Helpers المحددة. لكن الاختبار نُفّذ على شجرة PR #71 فقط، ولا يثبت خلو كل نسخة Workflow على الفروع الأحد عشر من سلاسل استدعاء أو Actions أو Scripts غير مباشرة.

لذلك تدقيق `workflow_call` و`workflow_run` و`repository_dispatch` وجميع المراجع الخارجية وComposite Actions وتتبع كل Script حتى نهاية مسار التنفيذ عبر الفروع الأحد عشر: **NOT VERIFIED** حتى اكتمال مصفوفة التتبع لكل Blob SHA.

## 5. الحماية الإدارية

- جميع الفروع الـ92 في قائمة GitHub التي تمت قراءتها ظهرت بخاصية `protected=false`.
- قراءة Rulesets أعادت قائمة فارغة.
- قراءة `branches/main/protection` أعادت HTTP 403: `Resource not accessible by integration`.

هذه أدلة كافية لعدم منح PASS للحماية. لكنها لا تكشف تفاصيل Required Reviewers أو Environment approvals أو bypass؛ تظل تلك الإعدادات **NOT VERIFIED**، ولا أستنتج غيابها من 403.

## 6. مصفوفة القرار

| المعيار | النتيجة |
|---|---|
| PR #69 و#70 CI على الرؤوس الحالية | PASS للاختبارات التي اكتملت |
| PR #71 الاختبارات الوظيفية واختبار Workflow Safety | PASS على SHA المحدد |
| PR #71 منع تشغيل Jobs الحساسة | PASS على SHA المحدد؛ Jobs ظهرت skipped |
| PR #68 CI والسبب الجذري للفشل | NOT VERIFIED |
| main — منع تشغيل Benchmark والمباريات | FAIL |
| الفروع الأحد عشر — جميع نسخ Workflow | FAIL بسبب وجود مسار نشط مثبت، وبقية النسخ تحتاج إكمال التتبع |
| workflow_call / workflow_run / المراجع غير المباشرة عبر كل الفروع | NOT VERIFIED |
| Branch Protection / Rulesets / Environments / bypass | NOT VERIFIED |
| اكتمال معايير إغلاق Gate A3 | FAIL / NOT VERIFIED |

## 7. القرار والإجراءات التالية

**القرار النهائي: Gate A3 تبقى HOLD. لا إغلاق ولا بدء Gate B.**

أولوية الاستكمال:
1. تأمين Workflows الخمسة في main عبر PR أمني مستقل ومراجع، لا بتعديل مباشر على main.
2. معالجة نسخة Engine A/B النشطة على `feature/search-depth-8` ضمن مسار مراجعة مستقل، مع عدم تشغيلها.
3. توحيد سياسة Dispatch وقيود Job/Step على جميع نسخ Workflow في الفروع الأحد عشر، مع حفظ الاختبارات الوظيفية وMockUCI.
4. استكمال التتبع من Workflow إلى كل Action وScript ومستدعى فرعي على Blob SHA محدد.
5. الحصول على دليل إداري قابل للقراءة لإعدادات Branch Protection وRulesets وEnvironments وbypass.
6. إعادة فحص CI على الرؤوس الدقيقة بعد أي تغيير؛ لا يُمنح PASS للخطوات المتجاوزة باعتبارها اختبارات Benchmark.

## 8. حدود التنفيذ

- لم يتغير main أو أي فرع عمل.
- لم يُدمج أي من PRs #68–#71.
- لم تُغيّر Branch Protection أو Rulesets أو Environments أو صلاحيات bypass.
- لم يُطلق أي Workflow أو يُعاد تشغيل أي Job.
- لم يُشغّل Stockfish أو Fastchess أو Benchmark أو مباراة.
- الإضافة الحالية تقرير توثيقي مستقل على `review/engineering-plan-v2` فقط.

**الخلاصة الحاكمة: نجاح اختبارات PR #71 تقدم مهم، لكنه لا يعالج مسارات main ولا يثبت حماية الفروع الإحدى عشرة أو الضوابط الإدارية. Gate A3 تظل مفتوحة.**
