# تقرير إعادة فحص Gate A3 — تحديث الأدلة والقرار

**التاريخ:** 2026-12-24 (UTC+03:00)  
**المستودع:** `abac332211-droid/PyChess`  
**فرع التوثيق:** `review/engineering-plan-v2`  
**HEAD قبل التحديث:** `19811e837f8273b2bc38300713256ce78c3588a6`  
**SHA ملف التقرير قبل التحديث:** `82104a5a61f9bf5d82085b341336095f3bcbf763`  
**رأس main:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار:** **Gate A3 = HOLD — لا إغلاق، ولا بدء Gate B.**

> هذا تقرير قراءة GitHub وتحليل ساكن وقراءة CI فقط. لم تُشغّل أي Workflow أو Benchmark أو Stockfish أو Fastchess أو مباراة، ولم يتغير main أو إعدادات الحماية، ولم يُدمج أي PR.

## 1. الخلاصة التنفيذية

ظهرت نتيجة إيجابية جوهرية على PR #71: انتقل رأسه إلى `175d493ede9acdf05a262a20a22490910f55203a`، وأصبحت تشغيلات CI المقروءة على هذا الرأس ناجحة في الاختبارات الوظيفية وBrowser integration وAndroid instrumentation. كما ظهرت Workflows المباريات الثلاثة كـ`skipped`، وهو السلوك الآمن المقصود، وليس نجاح Benchmark.

لكن Gate A3 لا تزال **HOLD** للأسباب التالية:

1. `main` لم يتغير، ولا تزال خمسة Workflows حساسة نشطة وبها أوامر قياس/مباريات غير مقفلة.
2. PR #71 ما زال Draft ومفتوحاً وغير مدمج؛ نجاح CI عليه لا يغير ملفات `main`.
3. فرع `review/engineering-plan-v2` نفسه لا يزال يحتفظ بـ`workflow_dispatch` في Workflows حساسة، واختبار الحماية الموجود عليه أقدم من اختبار PR #71 ولا يتضمن اختبار منع Dispatch.
4. جميع الفروع الـ92 المعادة من GitHub تحمل `protected=false`؛ Rulesets أعادت قائمة فارغة، وقراءة تفاصيل حماية `main` أعادت 403.
5. تدقيق كل نسخ Workflow وكل مسارات الاستدعاء غير المباشرة والمصادر الخارجية عبر جميع الفروع لم يكتمل؛ لذلك لا يوجد إثبات شامل للعزل.

## 2. الرؤوس وحالة PRs

| المرجع | SHA الحالي المقروء | الحالة |
|---|---|---|
| `main` | `93b708047d84b58118b005876bbdef5f407c919a` | لم يتغير |
| `review/engineering-plan-v2` قبل هذا التقرير | `19811e837f8273b2bc38300713256ce78c3588a6` | تحديث توثيقي فقط في هذا التغيير |
| PR #68 | `04f73a14d5c984581ef3e80037c4120103a7b1a5` | مفتوح، Draft، `mergeable=false` |
| PR #69 | `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a` | مفتوح، Draft، `mergeable=true` |
| PR #70 | `9294329c9cf703f2001e3f49230937aea97d279e` | مفتوح، Draft، `mergeable=true` |
| PR #71 | `175d493ede9acdf05a262a20a22490910f55203a` | مفتوح، Draft، `mergeable=true`، غير مدمج |

روابط: [PR #68](https://github.com/abac332211-droid/PyChess/pull/68) · [PR #69](https://github.com/abac332211-droid/PyChess/pull/69) · [PR #70](https://github.com/abac332211-droid/PyChess/pull/70) · [PR #71](https://github.com/abac332211-droid/PyChess/pull/71).

## 3. CI المرتبط بالرؤوس الدقيقة

### PR #71 — تحديث جديد: CI ناجح

الرأس الحالي: `175d493ede9acdf05a262a20a22490910f55203a`.

| التشغيل | النتيجة | ما تثبته تفاصيل Jobs |
|---|---|---|
| [51503191520 — Educational](https://github.com/abac332211-droid/PyChess/actions/runs/51503191520) | success | Python 3.11 و3.12: compile، unittest، selftest، evaluation/Zobrist وperft جميعها PASS. خطوتا TT-history وSEE benchmark: skipped. |
| [51503191539 — Search/Quiescence](https://github.com/abac332211-droid/PyChess/actions/runs/51503191539) | success | Functional tests على Python 3.11 و3.12 PASS، بما فيها selftest وevaluation وperft. وظائف Quiescence وFull-search ظهرت success كـJobs، لكن خطوات القياس الفعلية كلها skipped. |
| [51503191652 — Android](https://github.com/abac332211-droid/PyChess/actions/runs/51503191652) | success | بناء Debug APK وtest APK، فحص 16 KiB، checksum، رفع APK، وAndroid emulator instrumentation وتقاريره كلها PASS. |
| [51503191532 — Engine A/B](https://github.com/abac332211-droid/PyChess/actions/runs/51503191532) | skipped | Job المباريات skipped بالكامل. |
| [51503191483 — Calibration](https://github.com/abac332211-droid/PyChess/actions/runs/51503191483) | skipped | Jobs المعايرة والمباريات skipped بالكامل. |
| [51503191524 — Tuning](https://github.com/abac332211-droid/PyChess/actions/runs/51503191524) | skipped | Jobs الاستكشاف والتأكيد skipped بالكامل. |

**حكم PR #71:** PASS على وظائف CI الوظيفية/المتصفح/Android المحددة أعلاه على SHA المذكور، مع تعطيل مسارات القياس. لا يثبت ذلك سلامة `main` ولا يغلق Gate A3. لم تُشغّل مباريات أو قياسات قوة في هذه التشغيلات؛ تم التحقق من أن خطواتها skipped.

### PR #68

على SHA `04f73a14...` توجد ثلاث Push runs فاشلة:
- [51281067913 — Engine A/B](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913)
- [51281066264 — Opponent tuning](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264)
- [51281063965 — Opponent calibration](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965)

أعادت واجهة Jobs قائمة فارغة لهذه التشغيلات؛ سبب الفشل **NOT VERIFIED**. لم يظهر تشغيل `pull_request` على SHA نفسه. لا يُحسب ذلك PASS ولا أنسب سبباً غير مثبت.

### PR #69 وPR #70

- PR #69: التشغيلات [51275072774](https://github.com/abac332211-droid/PyChess/actions/runs/51275072774)، [51275072763](https://github.com/abac332211-droid/PyChess/actions/runs/51275072763)، [51275072853](https://github.com/abac332211-droid/PyChess/actions/runs/51275072853) — جميعها success على SHA PR #69 فقط.
- PR #70: التشغيلات [51275089098](https://github.com/abac332211-droid/PyChess/actions/runs/51275089098)، [51275089150](https://github.com/abac332211-droid/PyChess/actions/runs/51275089150)، [51275089181](https://github.com/abac332211-droid/PyChess/actions/runs/51275089181) — جميعها success على SHA PR #70 فقط.

لا تحول هذه النجاحات المحدودة إلى إثبات لسلامة كل المستودع أو حماية كل الفروع.

### فرع التوثيق

التشغيل [51501683956](https://github.com/abac332211-droid/PyChess/actions/runs/51501683956) مرتبط برأس فرع المراجعة `19811e837f8273b2bc38300713256ce78c3588a6`، وانتهى success؛ وظيفتا EngineBridge lifecycle على Python 3.11 و3.12 نجحتا. هذا Workflow وظيفي محدود، ولا يشغّل اختبار الحماية الشامل ولا يغطي Workflows الأخرى.

## 4. أدلة Workflows على main

شجرة `main` غير مقتطعة وتحتوي سبعة ملفات Workflow. استعلام GitHub يعرض الخمسة الحساسة التالية بحالة `active`:

| الملف | SHA للـBlob على main | الدليل الساكن |
|---|---|---|
| `.github/workflows/engine-ab-benchmark.yml` | `bbbfefdcfb699f97c8b17503cd5c9bfaff8d2ee6` | Push وworkflow_dispatch؛ تنزيل Fastchess وخطوة `tools/benchmark_engine_ab.py` بلا `if: false`. |
| `.github/workflows/opponent-strength-calibration.yml` | `70079f9cc24e773ae7f4dae811b8e3cadc17c7a1` | Push وworkflow_dispatch؛ استدعاءات `benchmark_opponent_strength.py` ومصفوفة المعايرة غير مقفلة افتراضياً. |
| `.github/workflows/opponent-strength-tuning.yml` | `6e7f8c58eaaeb0f412ab037fde61fef6a96fe8aa` | Push وworkflow_dispatch؛ Jobs الاستكشاف والتأكيد تستدعي `benchmark_opponent_tuning.py` دون قفل افتراضي. |
| `.github/workflows/search-depth-benchmark.yml` | `cdb43a3ec49ed9b8ada258b29a7670f22a465504` | Push وpull_request وworkflow_dispatch؛ خطوات Quiescence generation وmicrobenchmark وFull-search A/B غير مقفلة. |
| `.github/workflows/educational-arrows-mvp.yml` | `734c55df62c4a54c0423ddea93423444a727840d` | workflow_dispatch؛ يشغّل `benchmark_tt_history.py` و`benchmark_see_ordering.py` فعلياً في نسخة main. |

الملفان الآخران هما Android وTT-01 post-merge validation؛ لم يظهر في محتواهما المقروء مسار Stockfish/Fastchess أو مباريات معايرة الخصوم.

روابط YAML المثبتة على SHA main: [Engine A/B](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/engine-ab-benchmark.yml) · [Calibration](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-calibration.yml) · [Tuning](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-tuning.yml) · [Search Depth](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/search-depth-benchmark.yml) · [Educational](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/educational-arrows-mvp.yml).

**هذا مانع مباشر:** PR #71 يعالج نسخ Workflows على فرعه، لكنه لم يُدمج، ولا تزال النسخ غير الآمنة على `main` قابلة للوصول وفق triggers وشروط Jobs/Steps المقروءة. لا يعني ذلك أن أي Workflow قد شُغّل أثناء هذا الفحص.

## 5. PR #71: ما تغير وما لم يتغير

الـDiff الحالي يثبت أن PR #71:
- أزال `workflow_dispatch` من Workflow التعليمي في فرعه.
- جعل Workflows Engine A/B وCalibration وTuning موجهة إلى pull_request، مع تعطيل Jobs الحساسة بـ`if: false` وتعطيل خطوات التنزيل/التشغيل ذات الصلة.
- قفل خطوات TT-history وSEE وQuiescence وFull-search.
- أضاف اختبار سياسة يمنع `workflow_dispatch` في Workflows المصنفة حساسة.
- احتفظ بالاختبارات الوظيفية وBrowser integration وAndroid instrumentation، وقد نجحت على الرأس الحالي.

لكن فرع `review/engineering-plan-v2` لا يحمل حتى الآن نسخة اختبار السياسة نفسها: الملف `tests/test_workflow_execution_safety.py` على فرع المراجعة (Blob `648fa1bf665267fe0d28a80c67e3437101ae72b6`) لا يتضمن اختبار منع Dispatch، كما أن نسخ Workflows الحساسة في فرع المراجعة ما زالت تحتوي `workflow_dispatch` مع أقفال `if: false`. لذلك توجد فجوة بين سياسة PR #71 والسياسة التي يحرسها فرع المراجعة. يجب حسمها ومزامنتها بأدلة، لا اعتبار نجاح PR #71 دليلاً على اجتياز فرع المراجعة.

## 6. الفروع والحماية والصلاحيات

- طلب GitHub `GET /branches?per_page=100&page=1` أعاد **92 فرعاً**؛ 0 منها `protected=true` و92 `protected=false`، بما فيها `main`.
- `GET /rulesets?includes_parents=true` أعاد `[]`.
- `GET /branches/main/protection` أعاد **403 Resource not accessible by integration**. إذن تفاصيل Required Reviews/Status Checks ومنع force-push/deletion وbypass غير متاحة، ولا يصح الادعاء بأنها غير موجودة على مستوى المؤسسة.
- صلاحية حساب مالك المستودع المقروءة عبر collaborator endpoint هي `admin`، لكن ذلك لا يمنح اتصال GitHub المستخدم هنا صلاحية قراءة إعدادات الحماية؛ استجابة 403 هي الدليل الفعلي على حد الوصول.
- لا توجد أدلة إدارية مقروءة كافية على Environments وRequired Reviewers وbypass actors.

**الحكم:** مؤشرات الحماية على مستوى الفروع غير مطمئنة وغير كافية للإغلاق؛ التفاصيل الإدارية **NOT VERIFIED**.

## 7. مسارات الاستدعاء غير المباشرة وسلامة المصدر

المسارات المعروفة من قراءة الملفات:
- `benchmark_engine_ab.py` يبني أوامر Fastchess ويستخدم subprocess.
- `benchmark_opponent_strength.py` ينفذ معايرة/مباريات محرك.
- `benchmark_opponent_tuning.py` يستدعي `run_calibration` ويعرّف `run_experiment`.
- سكربتات Quiescence وFull-search وTT وSEE تنفذ قياسات محلية؛ وجودها في Workflow لا يساوي تنفيذها في CI إذا كانت الخطوة skipped/مقفلة.
- `capture_mvp.py` مسار UCI/HTTP/Playwright للأدلة الوظيفية، وليس مسار مباريات قوة Stockfish/Fastchess.
- سكربت Android instrumentation مسار تثبيت واختبار Android، وليس Benchmark شطرنج.

جرد سابق لأشجار 92 فرعاً لم يعثر على `action.yml` أو `action.yaml` محلياً، لكنه لا يثبت سلامة Actions الخارجية. ما زال فحص جميع محتويات YAML الفريدة على كل الفروع، وحل كل مراجع Actions الخارجية إلى SHA ثابت، وتتبع كل Script/Shell/Action خارجي وكل استدعاء غير مباشر **INCOMPLETE / NOT VERIFIED**. لا أستنتج غياب كل المسارات غير المباشرة من عدم ظهور `workflow_call` أو `workflow_run` في عينة الملفات المقروءة.

## 8. المقارنة بالخطة المرجعية

تمت قراءة `docs/GATE_A3_REMEDIATION_PLAN_AR.md` (Blob `407d28c39318865fda7fe7719a53c1d0dce8e70f`). وتطلب الخطة صراحةً:
- CI كاملاً على SHA الرأس الحالي، لا على رأس سابق.
- تأمين جميع الفروع وWorkflows ومسارات التنفيذ، بما فيها الاستدعاءات غير المباشرة.
- عدم اعتبار الخطوات المتجاوزة نجاح Benchmark.
- إثبات Branch Protection/Rulesets/Environments وbypass، وإلا تبقى النتيجة NOT VERIFIED.
- عدم تعديل main مباشرة أو دمج PR ضمن هذا التفويض، وعدم تشغيل Stockfish/Fastchess/Benchmark.

النتيجة الحالية تحقق تقدماً مهماً في CI على PR #71، لكنها لا تحقق معايير إغلاق المستودع. وبناء عليه لا يوجد أساس لقبول Gate A3 أو بدء Gate B.

## 9. إجراءات الإغلاق المحددة

1. **main:** معالجة Workflows الخمسة غير الآمنة عبر PR أمني مستقل ومراجَع، دون تعديل مباشر على main ودون تشغيل القياسات.
2. **PR #71:** مراجعة مستقلة للـDiff، وتأكيد أن كل Job/Step حساس مقفل وأن سياسة Dispatch لا تسمح بسطح تشغيل غير مقصود؛ إبقاؤه Draft حتى اكتمال المراجعة.
3. **فرع المراجعة:** توحيد اختبار الحماية ونسخ Workflows مع سياسة PR #71؛ حسم إزالة Dispatch من Workflows الحساسة أو توثيق استثناء ضيق ومبرر مع ضوابط مكافئة.
4. **PR #68:** تفسير فشل Push runs الثلاثة من مصدر GitHub قابل للقراءة؛ لا يُعاد تشغيلها ضمن هذا التفويض ولا تُحسب ناجحة.
5. **الفروع الـ92:** إكمال مصفوفة Blob SHA ومراجعة كل نسخة Workflow فريدة، ثم تتبع Scripts وActions الخارجية وسلاسل الاستدعاء حتى نهاية مسار التنفيذ.
6. **الحماية الإدارية:** توفير قراءة إدارية فعلية لإعدادات Branch Protection/Rulesets/Environments/bypass، وتوثيق النطاق والاستثناءات.
7. **إعادة التقييم:** فحص جميع الرؤوس وCI من جديد بعد التغييرات على SHA دقيق؛ لا PASS بلا اكتمال جميع الأدلة المطلوبة.

## 10. سجل حدود التنفيذ

- لم يتغير `main` أو أي فرع عمل.
- لم يُدمج أي من PRs #68–#71.
- لم تُعدّل Branch Protection أو Rulesets أو Environments أو صلاحيات.
- لم يُطلق أي Workflow ولم يُجرَ rerun لأي Job.
- لم يُشغّل Stockfish أو Fastchess أو Benchmark أو مباريات أو قياس قوة.
- التغيير الوحيد في هذا الإجراء هو تحديث هذا التقرير على `review/engineering-plan-v2` باستخدام SHA الملف الحالي، دون Force Push.

**القرار النهائي لهذه الجولة: Gate A3 = HOLD. لا إغلاق ولا Gate B حتى استيفاء كل الإجراءات والأدلة أعلاه.**
