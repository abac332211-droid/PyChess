# إعادة تدقيق Gate A3 — الأدلة والحالة المحدثة
**التاريخ:** 2026-12-24 (Asia/Aden, UTC+03:00)  
**المستودع:** `abac332211-droid/PyChess`  
**فرع التقرير:** `review/engineering-plan-v2`  
**HEAD قبل هذا التحديث:** `2a967d6f44d34841b4da2cc3db7e24d2060be8a2`  
**SHA ملف التقرير قبل التحديث:** `e01bbb1e83df985a889f663ace9e4a305375ead5`  
**رأس main أثناء الفحص:** `93b708047d84b58118b005876bbdef5f407c919a`

## 1. القرار التنفيذي

**Gate A3 = FAIL / HOLD. لا تُغلق البوابة ولا تبدأ Gate B.**

الموانع المثبتة لا تزال قائمة:
1. خمسة Workflows حساسة في `main` تحتوي مسارات Push أو Dispatch وأوامر Benchmark/معايرة/مباريات غير مقفلة.
2. بيانات GitHub تُظهر `protected=false` لكل الفروع الـ92 المسترجعة، و`main` يعيد `protection.enabled=false` مع تعطيل enforcement لفحوص الحالة.
3. PR #71 يفشل في اختبار سياسة التشغيل اليدوي على Python 3.11 و3.12، ويفشل Android instrumentation.
4. سياسة الاختبار على PR #71 أشد من اختبار الحماية الموجود حالياً على فرع المراجعة؛ هذا التباين غير محسوم.
5. اكتمل جرد أشجار Git للفروع الـ92، لكن فحص المحتوى لكل نسخة YAML فريدة وكل سلسلة استدعاء خارجية/غير مباشرة لم يكتمل بعد.

لا يوجد دليل يبرر إغلاق Gate A3. نجاح تشغيل واحد على فرع المراجعة لا يعالج مخاطر `main` أو الحماية أو النواقص الأخرى.

## 2. الرؤوس وحالة PRs

| المرجع | HEAD | الحالة عند إعادة القراءة |
|---|---|---|
| `main` | `93b708047d84b58118b005876bbdef5f407c919a` | لم يتغير أثناء الفحص؛ `protected=false` |
| `review/engineering-plan-v2` | `2a967d6f44d34841b4da2cc3db7e24d2060be8a2` | التزام التوثيق الأخير أضاف هذا التقرير فقط؛ ملفّات Workflow ترجع إلى حالة الأب `828725e67a732a6442653d7c3ba4b2c1b33d2b1c` |
| PR #68 | `04f73a14d5c984581ef3e80037c4120103a7b1a5` | مفتوح، Draft، `mergeable=false`، `dirty` |
| PR #69 | `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a` | مفتوح، Draft، `mergeable=true`، `clean` |
| PR #70 | `9294329c9cf703f2001e3f49230937aea97d279e` | مفتوح، Draft، `mergeable=true`، `clean` |
| PR #71 | `f42019f33a9a65de545441750fdc92725609ba2c` | مفتوح، Draft، `mergeable=true`، `unstable`؛ غير مدمج |

روابط PRs: [#68](https://github.com/abac332211-droid/PyChess/pull/68) · [#69](https://github.com/abac332211-droid/PyChess/pull/69) · [#70](https://github.com/abac332211-droid/PyChess/pull/70) · [#71](https://github.com/abac332211-droid/PyChess/pull/71)

## 3. CI المرتبط بالرؤوس المحددة

| الرأس | التشغيلات المقروءة | النتيجة الدقيقة |
|---|---|---|
| PR #68 `04f73a1` | Push: `51281067913`, `51281066264`, `51281063965` | الثلاثة Failure؛ استعلام Jobs أعاد قائمة فارغة لكل تشغيل. السبب الجذري **NOT VERIFIED**. لا توجد تشغيلات `pull_request` معادة لهذا الرأس. |
| PR #69 `6fb1ae5` | PR: `51275072774`, `51275072763`, `51275072853` | الثلاثة Success على هذا الرأس فقط. |
| PR #70 `9294329` | PR: `51275089098`, `51275089150`, `51275089181` | الثلاثة Success على هذا الرأس فقط. |
| PR #71 `f42019f` | PR: `51280921640`, `51280921672`, `51280921783` | الثلاثة Failure. كما توجد ثلاثة Push runs فاشلة `51280910033`, `51280906173`, `51280908353`؛ قوائم Jobs التي أعيدت لها فارغة، لذلك الأسباب غير مثبتة. |
| رأس المراجعة الأب `828725e` | Push: `51498150199` | EngineBridge lifecycle نجح على SHA الأب في Python 3.11 و3.12؛ هذا PASS لذلك الـWorkflow والرأس فقط، وليس للرأس التوثيقي الأحدث. |
| رأس المراجعة الحالي `2a967d6f44d34841b4da2cc3db7e24d2060be8a2` | Push: `51499186650` | ظهر كـ`in_progress` عند الفحص. لا يُسجل PASS قبل اكتماله. |

روابط التشغيلات: [#68 Engine A/B](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913) · [#68 Calibration](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965) · [#69 Educational](https://github.com/abac332211-droid/PyChess/actions/runs/51275072774) · [#69 Search](https://github.com/abac332211-droid/PyChess/actions/runs/51275072763) · [#69 Android](https://github.com/abac332211-droid/PyChess/actions/runs/51275072853) · [#70 Search](https://github.com/abac332211-droid/PyChess/actions/runs/51275089098) · [#71 Educational](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640) · [#71 Search](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672) · [#71 Android](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783) · [EngineBridge على SHA الأب](https://github.com/abac332211-droid/PyChess/actions/runs/51498150199) · [EngineBridge على الرأس الحالي](https://github.com/abac332211-droid/PyChess/actions/runs/51499186650)

### 3.1 ما تثبته سجلات PR #69 و#70

النجاح هنا لا يعني نجاح Benchmarks:
- في Educational، خطوتا TT-history وSEE كانتا `skipped`.
- في Search/Quiescence، تشغيلات Quiescence generation وQuiescence microbenchmark وFull-search A/B كانت خطوات القياس الفعلية فيها `skipped`. خطوات compile والتلخيص ورفع artifacts لا تمثل قياس قوة/أداء ناجحاً.
- Android validation في PR #69 و#70 انتهت بنجاح على رأسيهما المحددين.
- لا يجوز استخدام هذه التشغيلات كدليل أن أي مباراة أو قياس قوة قد نُفذ بنجاح.

### 3.2 سبب فشل PR #71

**Python 3.11 و3.12:** سجل `51280921640` يثبت أن مجموعة الاختبارات وصلت إلى 495 اختباراً وفشل اختبار واحد:
`test_sensitive_workflows_are_not_manually_dispatchable`.

الملف المخالف هو `.github/workflows/educational-arrows-mvp.yml` لوجود `workflow_dispatch` في ملف يتضمن أنماطاً حساسة وفق `RISK_PATTERNS`. الاختبار يرفض هذا الحدث حتى عندما تكون بعض خطوات Benchmark نفسها مقفلة. سجل Search run `51280921672` يثبت فشل الاختبار نفسه ضمن Functional tests؛ وخطوات القياس في ذلك التشغيل كانت `skipped`.

**Android:** سجل `51280921783` يثبت نجاح بناء APK وفحص محاذاة 16 KiB ورفع الحزمة، ثم فشل خطوة instrumentation. ظهرت حالات `adb device offline` ثم فشل تثبيت الحزمة برسالة:
`Failure calling service package: Broken pipe (32)`.
موضع الفشل المباشر مثبت؛ السبب الجذري الأعمق **NOT VERIFIED** ولا يُنسب للتطبيق أو للمحاكي دون دليل إضافي.

## 4. Workflows على main — موانع تنفيذ مباشرة

الشجرة على `main` تحتوي 7 ملفات Workflow، وحالة GitHub لكل واحد منها في إعدادات Actions المعروضة هي `active`:

- `android-apk.yml`
- `educational-arrows-mvp.yml`
- `engine-ab-benchmark.yml`
- `opponent-strength-calibration.yml`
- `opponent-strength-tuning.yml`
- `search-depth-benchmark.yml`
- `tt01-postmerge-validation.yml`

خمسة ملفات من هذه السبعة تحمل مسارات قياس حساسة:

| Workflow على main | الأحداث/المدخلات المقروءة | الأمر أو المسار الحساس | القفل في نسخة main |
|---|---|---|---|
| `engine-ab-benchmark.yml` | `push` و`workflow_dispatch` | تنزيل Fastchess ثم `tools/benchmark_engine_ab.py` لتشغيل بطولات A/B | لا يظهر `if: false` على التنزيل أو خطوة المباريات |
| `opponent-strength-calibration.yml` | `push` و`workflow_dispatch` | `tools/benchmark_opponent_strength.py` ومصفوفة معايرة/مباريات | أوامر المعايرة غير مقفلة في هذه النسخة؛ شروط Jobs تقيد فروعاً بعينها لكنها ليست قفلاً افتراضياً |
| `opponent-strength-tuning.yml` | `push` و`workflow_dispatch` | `tools/benchmark_opponent_tuning.py` و`run_experiment` | Jobs وخطوات التجربة/التأكيد غير مقفلة في نسخة main |
| `search-depth-benchmark.yml` | `push` و`pull_request` و`workflow_dispatch` | Quiescence microbenchmark وGeneration A/B وFull-search A/B | خطوات القياس غير مقفلة في نسخة main |
| `educational-arrows-mvp.yml` | `push` و`pull_request` و`workflow_dispatch` | `tools/benchmark_tt_history.py` و`tools/benchmark_see_ordering.py` | الخطوتان فعالتان في نسخة main؛ SEE مشروط بإصدار Python لا بتعطيله |

هذه ملفات فعّالة في مستودع GitHub؛ وجود trigger/أمر في YAML يثبت قابلية المسار وفق الملف، لكنه لا يثبت أن قياساً بعينه نُفذ. لم أشغّلها. Workflow Android و`tt01-postmerge-validation.yml` لم يُظهرا في النسخ المقروءة استدعاءات Stockfish/Fastchess أو مباريات معايرة الخصوم.

روابط الملفات على SHA main: [Engine A/B](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/engine-ab-benchmark.yml) · [Calibration](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-calibration.yml) · [Tuning](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-tuning.yml) · [Search](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/search-depth-benchmark.yml) · [Educational](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/educational-arrows-mvp.yml)

## 5. Workflows على review/engineering-plan-v2

على رأس المصدر `828725e` (وهو الأب المباشر لالتزام التوثيق الحالي) تظهر 8 ملفات Workflow:

| Workflow | المشغلات | أوامر القياس في النص | وضع الإغلاق في النسخة المقروءة |
|---|---|---|---|
| `android-apk.yml` | بناء/تحقق Android | لا يظهر Stockfish/Fastchess أو معايرة قوة | مسار بناء/Instrumentation |
| `educational-arrows-mvp.yml` | Push وPR و`workflow_dispatch` | TT-history وSEE | خطوتا Benchmark تحملان `if: false`؛ الاختبارات الوظيفية وBrowser evidence تبقى فعالة |
| `engine-ab-benchmark.yml` | `workflow_dispatch` | Fastchess وA/B match | Job القياس والتنزيل والتشغيل مقفلة بـ`if: false`؛ اختبار harness يبقى فعالاً |
| `engine-bridge-lifecycle.yml` | Push إلى فرع المراجعة | اختبارات lifecycle/UCI/HTTP | لا يظهر تشغيل Stockfish/Fastchess/Benchmark قوة |
| `opponent-strength-calibration.yml` | `workflow_dispatch` | `benchmark_opponent_strength.py` | Jobs وخطوات المباريات مقفلة بـ`if: false` |
| `opponent-strength-tuning.yml` | `workflow_dispatch` | `benchmark_opponent_tuning.py` و`run_experiment` | Jobs وخطوات التجربة والتأكيد مقفلة بـ`if: false` |
| `search-depth-benchmark.yml` | Push وPR و`workflow_dispatch` | Quiescence وFull-search | Jobs القياس وخطوات التنفيذ مقفلة بـ`if: false`؛ Functional job يبقى فعالاً |
| `tt01-postmerge-validation.yml` | Push لفرع محدد آخر | اختبارات تحقق وظيفية | لا يظهر Stockfish/Fastchess أو معايرة خصوم |

**المشكلة المتبقية في فرع المراجعة:** وجود `workflow_dispatch` ما زال قائماً في الملفات الحساسة الخمسة، حتى مع أقفال `if: false`. اختبار الأمان الحالي على فرع المراجعة (`648fa1bf665267fe0d28a80c67e3437101ae72b6`) يفحص قفل الخطوات الحساسة، ويمنع `workflow_call` و`workflow_run` و`repository_dispatch` والاستدعاءات غير المراجعة؛ لكنه لا يحتوي اختبار `test_sensitive_workflows_are_not_manually_dispatchable`.

في المقابل، اختبار PR #71 (`5461a39fade059e6c71881ff6d698d7f7560ca16)) يتضمن:
- `test_sensitive_workflows_are_not_manually_dispatchable`: يرفض `workflow_dispatch` داخل أي Workflow يحتوي أنماطاً حساسة حتى إن كانت خطوة القياس مقفلة.
- `test_real_match_workflows_do_not_run_from_push`: يمنع Push في Workflows المباريات وفق تعريف الاختبار.

إذن نجاح مجموعة الاختبارات على فرع المراجعة الأب لا يثبت سياسة منع Dispatch؛ الاختباران أعلاه غير موجودين في نسخة الاختبار المقروءة على ذلك الفرع. هذا اختلاف سياسة حقيقي، ويجب حسمه صراحةً، لا حذف الاختبار الأشد لمجرد الحصول على CI أخضر.

## 6. جرد الفروع وملفات Workflow والاستدعاءات

### 6.1 ما اكتمل على مستوى الأشجار

- أعادت قائمة GitHub **92 فرعاً** في الصفحة الأولى، وكانت الصفحة الثانية فارغة.
- جُلبت شجرة Git recursive لكل رأس من الفروع الـ92؛ جميع الاستجابات أعادت `truncated=false`.
- استُخرجت مسارات `.github/workflows/` من كل شجرة؛ هذا جرد وجود/غياب ونسخ الملفات على الرؤوس، وليس وحده تدقيقاً لمحتوى كل نسخة.
- لم يظهر ملف محلي باسم `action.yml` أو `action.yaml` في الأشجار الـ92؛ لذلك لم يُعثر على تعريف Composite Action محلي بهذه الأسماء في هذه اللقطات.

### 6.2 ما لم يكتمل على مستوى المحتوى

لا أصف تدقيق محتوى جميع Workflows على الفروع الـ92 بأنه مكتمل. تقرير التدقيق السابق فحص محتوى 38 ظهوراً عبر 11 فرعاً، تمثل 21 Blob SHA مميزاً. أُضيف في هذه الجولة فحص مباشر لنسخ main وreview وPR #68 وبعض Workflows الخاصة، لكن بقيت نسخ YAML أخرى على رؤوس فروع مختلفة تحتاج مراجعة محتوى مستقلة.

كذلك:
- عدم وجود `action.yml/yaml` محلي لا يفحص كود Actions خارجية منشورة في مستودعات أخرى.
- مراجع Actions الخارجية التي ظهرت في YAML تستخدم وسوماً مثل `actions/checkout@v4` و`actions/setup-python@v5` و`actions/upload-artifact@v4`؛ لم تُقرأ كل مصادرها الخارجية أو تُثبت على SHA غير قابل للتغيير.
- لم يظهر `workflow_call` أو `workflow_run` أو `repository_dispatch` في مجموعة الـ21 Blob التي وثقها التقرير السابق، كما تمنعها اختبارات فرع المراجعة الحالية؛ لكن هذا لا يثبت غيابها عن كل ملف YAML في كل الفروع الـ92.
- تتبع كل Script / shell / Action خارجي وصولاً إلى كل أمر غير مباشر **NOT VERIFIED / INCOMPLETE**.

### 6.3 ملفات خاصة ظهرت في فروع أخرى

| الفرع/الملف | ما تثبته القراءة الساكنة | الحكم |
|---|---|---|
| PR #68: `stockfish-level-benchmark.yml` | Trigger هو `pull_request` مع paths؛ لا يظهر `workflow_dispatch`. تنزيل Stockfish 19 وخطوة paired cross-play كلاهما `if: false`. وصف PR الذي يتحدث عن تشغيل يدوي لا يطابق trigger YAML المقروء. | خطوات Stockfish والمباراة مقفلة في هذه النسخة؛ يلزم توحيد الوصف والتعريف |
| `engine-strength-pilot.yml` | `workflow_dispatch` موجود؛ تنزيل Fastchess وخطوة pilot كلاهما `if: false`. | قفل خطوات فقط؛ Dispatch surface قائم |
| `calibration-rerun-2026-12-15.yml` | لا تظهر أحداث محددة بعد `on:`؛ خطوة calibration تحمل `if: false`. | لا يظهر trigger معرف في الملف المقروء؛ يظل سياق التفعيل الإداري غير مفحوص |
| `opponent-strength-confirmation.yml` | لا يظهر trigger معرف بعد `on:`؛ خطوة `run_experiment` داخل `if: false`. | قفل خطوة فقط |
| `opponent-level-2-refinement.yml` و`opponent-level-2-final-confirmation.yml` | أحداث PR معرفة؛ خطوات المعايرة/المباراة الحساسة مقفلة بـ`if: false`. | يجب إبقاء القفل ومراجعة شروط Jobs/PR |
| `tt01-base-vs-candidate.yml` | `workflow_dispatch` وصلاحية `contents: write`; خطوات القياس و`git push origin` مقفلة بـ`if: false`، لكن Job النشر ما زال موجوداً. | لا يوجد دليل تشغيل للقياس؛ صلاحية الكتابة أعلى من اللازم وتحتاج مراجعة مستقلة |
| `tt01-ab-benchmark-v2.yml` | لا يظهر trigger معرف في `on:`، وخطوة TT-01 مقفلة بـ`if: false`. | لا يظهر مسار تنفيذ معرف في YAML المقروء |
| `tt01-report-sanity.yml` | Compile واختبار حالة تقرير ناقص فقط. | لا يظهر تشغيل مباراة/قياس قوة |

## 7. سكربتات وسلاسل الاستدعاء المقروءة

- `tools/benchmark_engine_ab.py`: يستورد `subprocess` ويكوّن أوامر Fastchess ويستدعي عملية التجربة؛ يتضمن دوال بناء الأمر والتحقق من سجلات المباريات وقراءة PGN. لم يُشغّل.
- `tools/benchmark_opponent_strength.py`: يعرّف `run_calibration` وآليات المحاكاة وتسجيل النقلات/النتائج؛ هو مسار معايرة خصوم ومباريات محرك. لم يُشغّل.
- `tools/benchmark_opponent_tuning.py`: يستورد `run_calibration` ويعرّف `run_experiment` لتشغيل استكشاف/تأكيد ملفات الخصوم. لم يُشغّل.
- `tools/benchmark_stockfish_levels.py` في فرع PR #68: يستدعى من خطوة paired cross-play المقفلة في نسخة Workflow المقروءة. لم يُشغّل.
- `tools/capture_mvp.py` على فرع المراجعة: يشغّل خادماً محلياً عبر `subprocess.Popen` ويستخدم Playwright؛ هذا مسار Browser/UCI evidence وظيفي، وليس دليلاً على مباراة قوة أو Benchmark Stockfish/Fastchess.
- `.github/scripts/run-android-instrumentation.sh`: مسار اختبار Android instrumentation، لا يظهر كمسار Benchmark شطرنج.

وجود هذه الدوال أو الأوامر في المصدر يثبت إمكان الاستدعاء عند وصول التنفيذ إليها، لا أنها نُفذت في تشغيل بعينه. أقفال `if: false` المقروءة تخص النسخ المحددة فقط ولا تُعمم على كل الفروع.

## 8. الحماية والصلاحيات

- قائمة الفروع أعادت `protected=false` على **92/92** فرعاً، بما فيها `main` وفرع المراجعة.
- كائن `main` يعيد `protection.enabled=false` و`required_status_checks.enforcement_level=off`.
- endpoint الخاص بـRepository Rulesets أعاد قائمة فارغة `[]`.
- endpoint تفاصيل Branch Protection أعاد HTTP 403 من اتصال GitHub المتاح؛ لم أستطع قراءة القواعد التفصيلية أو bypass actors.
- ملخص صلاحيات المستودع للاتصال الحالي يعرض `admin=true`, `maintain=true`, `push=true`, `pull=true`, `triage=true`. هذا يصف صلاحية الاتصال الحالي ولا يثبت صلاحيات كل مستخدم أو كل فريق.
- endpoints قراءة Actions permissions وEnvironments لم تكن متاحة عبر الاتصال الحالي؛ لذلك إعدادات السماح الافتراضي للـActions، ومراجعي Environments، وقواعد النشر، وصلاحيات التجاوز التفصيلية **NOT VERIFIED**.
- نتيجة Repository Rulesets الفارغة لا تنفي وحدها وجود ضوابط على مستوى المؤسسة/Enterprise غير متاحة في نطاق القراءة.

## 9. مصفوفة Gate A3

| الشرط | الحالة | السبب |
|---|---|---|
| عدم وجود تشغيل Benchmark/مباراة غير مصرح به في main | **FAIL** | خمس Workflows نشطة تحتوي مسارات حساسة غير مقفلة |
| منع تشغيل القياس في نسخ review المقروءة | **PASS محدود** | خطوات/Jobs القياس المقروءة مقفلة؛ Dispatch يبقى في الملفات الحساسة |
| توحيد سياسة Dispatch ومنع التشغيل اليدوي الحساس | **FAIL / UNRESOLVED** | اختلاف اختبار PR #71 عن اختبار فرع المراجعة |
| PR #68 CI | **FAIL / NOT VERIFIED** | ثلاث Push failures وقوائم Jobs فارغة |
| PR #69 CI | **PASS محدود** | 3 تشغيلات PR ناجحة على الرأس المحدد؛ قياسات Benchmark الفعلية skipped |
| PR #70 CI | **PASS محدود** | 3 تشغيلات PR ناجحة على الرأس المحدد؛ قياسات Benchmark الفعلية skipped |
| PR #71 CI | **FAIL** | اختبار dispatch فاشل على Python 3.11/3.12 وAndroid instrumentation فاشل |
| EngineBridge على أب فرع المراجعة | **PASS محدود** | نجاح على SHA `828725e` فقط؛ تشغيل الرأس الحالي لا يزال in progress وقت الفحص |
| جرد Git trees | **PASS** | 92/92 شجرة، `truncated=false` |
| فحص محتوى كل Workflow blob عبر كل الفروع | **NOT VERIFIED / INCOMPLETE** | لم تُقرأ كل النسخ الفريدة على مستوى المحتوى |
| Composite Actions المحلية | **PASS محدود** | لم يظهر `action.yml/yaml` محلي في الأشجار الـ92 |
| Actions الخارجية وسلاسل Script غير المباشرة | **NOT VERIFIED / INCOMPLETE** | لم يكتمل فحص المصادر الخارجية وكل مسارات الاستدعاء |
| Branch Protection / Rulesets / Environments / bypass | **FAIL / NOT VERIFIED** | مؤشرات protected غائبة وRulesets فارغة؛ التفاصيل الإدارية غير متاحة كاملة |
| **Gate A3** | **FAIL / HOLD** | شروط الإغلاق والأدلة غير مكتملة |

## 10. إجراءات الإغلاق المحددة

1. إنشاء إصلاح على فرع/PR مستقل لملفات main الحساسة؛ فصل Workflows الوظيفية عن Workflows القياس، ومنع أحداث Push/Dispatch غير المصرح بها. لا يُعدل main مباشرة.
2. اعتماد سياسة Dispatch مكتوبة: إذا كان المطلوب منع التشغيل اليدوي لأي Workflow يحتوي نمطاً حساساً، فيجب إزالة `workflow_dispatch` من هذه الملفات أو فصل أوامر القياس في ملفات مستقلة غير قابلة للتشغيل اليدوي. لا يكفي قفل الخطوة وحده لاجتياز اختبار PR #71.
3. توحيد اختبار الأمان بين PR #71 وفرع المراجعة؛ الإبقاء على اختبارات fail-closed، ومنع Push في Workflows المباريات حسب السياسة، وإضافة اختبار Dispatch أو توثيق استثناءات ضيقة قابلة للتدقيق.
4. حل فشل PR #71 على SHA جديد: معالجة فشل اختبار سياسة Workflow دون إضعاف السياسة، وتشخيص Android من سجلات/artifacts المحاكي قبل تغيير التطبيق.
5. استرجاع أدلة كافية لتفسير تشغيلات PR #68 الثلاثة؛ لا تصنيف لها كنجاح أو فشل خطوة محددة حتى تظهر Jobs أو سجلات مفيدة.
6. استكمال فحص محتوى كل Blob فريد لملفات Workflows على الفروع الـ92، ثم تتبع Scripts والـComposite/Reusable/External Actions حتى نهاية سلسلة التنفيذ.
7. استكمال قراءة Branch Protection وRulesets وEnvironments وbypass بصلاحية إدارية صالحة، وتوثيق من يمكنه dispatch وإعادة التشغيل والتجاوز.
8. بعد إصلاحات الكود فقط، قراءة SHA النهائي وربط CI به. يسمح باختبارات وظيفية/أمنية غير قياسية القوة فقط؛ لا Benchmarks أو Stockfish أو Fastchess أو مباريات/معايرة ضمن هذه المراجعة.

## 11. حدود التنفيذ ومنع التشغيل

- لم أعدل `main` أو أي فرع عمل، ولم أدمج أي PR، ولم أغير إعدادات الحماية أو صلاحيات المستودع.
- لم أبدأ Workflow أو أعد تشغيله، ولم أشغّل Stockfish أو Fastchess أو أي Benchmark أو مباراة أو معايرة قوة.
- ظهر تشغيل تلقائي `51499186650` على الرأس `2a967d6f44d34841b4da2cc3db7e24d2060be8a2` بعد التزام توثيقي سابق على الفرع، وكان `in_progress` وقت القراءة؛ لم أبدأه ولم ألغِه.
- استخدم هذا التحديث علامة `[skip ci]` في رسالة الالتزام حتى لا يطلق التحديث التوثيقي Push workflows جديدة. تدعم GitHub تخطي تشغيلات `push` و`pull_request` بعلامة skip في رسالة الالتزام؛ وقد تبقى checks الخاصة بالـWorkflow المتخطى Pending وفق توثيق GitHub: https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs
- هذه المذكرة لا تحول المؤشرات غير المقروءة إلى PASS؛ كل عنصر غير مثبت باقٍ `NOT VERIFIED`.

**القرار النهائي لهذه الجولة: Gate A3 = FAIL / HOLD. لا إغلاق ولا انتقال إلى Gate B.**


---

## 12. ملحق متابعة PR #71 — رأس جديد ونتائج CI (2026-12-24)

**وقت القراءة:** بعد تحديث PR #71 إلى SHA جديد؛ لم تُجرَ أي إعادة تشغيل يدوية.

### 12.1 رأس PR #71 والتغيير الجديد

- HEAD الحالي المقروء: `31d6baec85d1ff28ca151137f0d9c9c698d85185`.
- الالتزام الجديد: `ci: disable manual dispatch for educational benchmark workflow`.
- الأب: `f42019f33a9a65de545441750fdc92725609ba2c`.
- التغيير في هذا الالتزام تحديداً: حذف `workflow_dispatch` من `educational-arrows-mvp.yml` (حذف سطر واحد).
- ملفات PR #71 مجتمعة تتضمن أيضاً التعديلات السابقة على Engine A/B وCalibration وTuning وSearch، وإضافة `tests/test_workflow_execution_safety.py`.

### 12.2 CI الجديد المرتبط بالرأس

| التشغيل | الحالة وقت القراءة | الدليل المقروء |
|---|---|---|
| [Educational #51500026176](https://github.com/abac332211-droid/PyChess/actions/runs/51500026176) | `in_progress` | اختبارات unittest نجحت على Python 3.11 و3.12؛ خطوات TT-history وSEE كانت `skipped`. لم يصدر conclusion نهائي. |
| [Search #51500026020](https://github.com/abac332211-droid/PyChess/actions/runs/51500026020) | `in_progress` | خطوات القياس Quiescence generation وQuiescence microbenchmark وFull-search A/B كانت `skipped`. اختبارات unittest على Python 3.11 و3.12 ظهرت `success`، لكن التشغيل لم يصدر conclusion نهائي عند القراءة. |
| [Android #51500026067](https://github.com/abac332211-droid/PyChess/actions/runs/51500026067) | `in_progress` | APK build، وفحص 16 KiB، وحساب checksum، ورفع APK، وADB readiness guard ظهرت `success`. instrumentation لم تكن قد بدأت/تكتمل في اللقطة المقروءة؛ لا حكم نهائي. |

**مهم:** لا تُحوّل نجاح خطوات جزئية إلى نجاح Workflow كامل. لا تزال هذه التشغيلات غير نهائية في لقطة GitHub المقروءة.

### 12.3 ثلاث تشغيلات Push فاشلة بلا Jobs

على SHA نفسه ظهرت:
- [Engine A/B #51500018409](https://github.com/abac332211-droid/PyChess/actions/runs/51500018409)
- [Calibration #51500020073](https://github.com/abac332211-droid/PyChess/actions/runs/51500020073)
- [Opponent tuning #51500021470](https://github.com/abac332211-droid/PyChess/actions/runs/51500021470)

الثلاثة `completed/failure`، وطلب Jobs أعاد مصفوفة فارغة لكل تشغيل. لا توجد سجلات Jobs يمكن أن تثبت سبب الفشل.

قراءة ملفات YAML الثلاثة على فرع PR #71 أظهرت أن بداية كل ملف تحتوي `on:` دون أي أحداث متداخلة تحته. هذا دليل على أن إزالة أحداث Push/Dispatch تركت event block فارغاً. يتسق ذلك مع فشل التشغيلات بلا Jobs، لكن **السبب الجذري الدقيق غير مثبت من سجل GitHub المتاح**؛ لا ننسب الفشل قطعاً إلى parser أو سبب بعينه دون رسالة تحقق رسمية.

كما أن وجود Workflows داخل `.github/workflows/` مع event block فارغ ليس حالة نعتبرها إغلاقاً سليماً؛ يجب حذف/نقل ملفات القياس التي لا تحتاج تشغيل CI، أو إعطاؤها حدث تحقق آمن مقصوداً مع إبقاء كل أوامر القياس مقفلة، ثم إثبات صحة التكوين عبر PR CI.

### 12.4 تقييم التغيير

- إزالة `workflow_dispatch` من Educational تعالج سبب الاختبار الأمني السابق في هذا الملف.
- اختبارات unittest على Python 3.11/3.12 ظهرت ناجحة في التشغيل الجديد، بما فيها مرحلة الاختبارات التي كانت تفشل سابقاً وفق اللقطة الجزئية.
- لا يوجد بعد conclusion نهائي للتشغيلات الثلاثة PR.
- ثلاث Workflows قياس أصبحت ذات `on:` فارغ، وثلاث تشغيلات Push لها فشلت بلا Jobs.
- لم يُثبت نجاح Android instrumentation بعد.
- لم تتغير حقيقة أن `main` ما زال عند SHA السابق وأن Workflows الحساسة فيه غير مقفلة وفق التدقيق السابق.

**قرار PR #71 في هذه اللقطة: تحسن أمني جزئي، لكن CI غير نهائي وفيه إخفاقات Push موثقة؛ لا يُعتمد ولا يُغلق.**

## 13. أعمال المتابعة التالية

1. إصلاح تعريفات Workflows الثلاثة ذات `on:` الفارغ، دون إعادة تفعيل Push أو Dispatch الذي قد يشغّل قياساً؛ إن لم تكن مطلوبة للتحقق الآلي، انقلها خارج مجلد Workflows أو احذفها عبر مراجعة PR.
2. انتظر النتائج النهائية للتشغيلات `51500026176`, `51500026020`, `51500026067`، واحتفظ بكل conclusion مرتبطاً بـSHA `31d6baec...`.
3. لا تعتبر نجاح unittest كافياً لإثبات سلامة Android؛ يلزم conclusion لمرحلة instrumentation.
4. استكمل تدقيق كل نسخ Workflow الفريدة ومسارات Actions الخارجية/السكربتات غير المباشرة على الفروع الـ92؛ الجرد الشجري وحده لا يغلق هذا الشرط.
5. أبقِ قرار Gate A3 كما هو: **FAIL / HOLD** حتى معالجة مخاطر main والحماية وبقية عناصر NOT VERIFIED.

**حدود هذه الجولة:** لم أعدل PR #71 أو أي فرع عمل، ولم أدمج PR، ولم أغير الحماية أو الصلاحيات، ولم أشغّل أو أعد تشغيل أي Workflow أو Benchmark أو Stockfish أو Fastchess أو مباراة. قرأت فقط تغييرات GitHub وسجلات CI التي بدأت تلقائياً نتيجة التزام PR #71 الموجود.


---

## 14. ملحق متابعة نتائج PR #71 وفحص عقد Workflow (2026-12-24)

**رؤوس الفروع عند هذه القراءة:**
- `main`: `93b708047d84b58118b005876bbdef5f407c919a` (لم يتغير).
- `review/engineering-plan-v2`: `c0733d2ebe295e5ab2b034462398b83bdbcbe453` قبل هذا التحديث.
- PR #71: مفتوح، Draft، غير مدمج؛ HEAD `31d6baec85d1ff28ca151137f0d9c9c698d85185`.
- PRs #68 و#69 و#70: ما زالت مفتوحة وDraft وغير مدمجة؛ لم يُجر أي تغيير عليها.

### 14.1 النتائج النهائية التي ظهرت منذ الملحق السابق

| التشغيل على SHA `31d6baec...` | النتيجة | ما تثبته فعلياً |
|---|---|---|
| Search `51500026020` | `completed / success` | نجحت Functional tests على Python 3.11 و3.12، وcompile وselftest وevaluation/Zobrist وperft. كل خطوات Quiescence وFull-search A/B الفعلية بقيت `skipped`. |
| Educational `51500026176` | `completed / success` | نجحت اختبارات Python 3.11 و3.12، وcompile وselftest وevaluation/Zobrist وperft، كما نجح Browser integration باستخدام UCI/HTTP/Playwright مع إنشاء ورفع manifest للأدلة. خطوات TT-history وSEE بقيت `skipped`. |
| Android `51500026067` | `in_progress` في آخر قراءة | نجح بناء APK وtest APK وفحص 16 KiB alignment وحساب checksum ورفع APK وADB readiness guard. اختبار Android emulator instrumentation ما زال قيد التنفيذ؛ لا نتيجة نهائية بعد. |
| Engine A/B Push `51500018409` | `completed / failure` | Jobs فارغة؛ لا دليل على تشغيل مباراة أو Fastchess. |
| Calibration Push `51500020073` | `completed / failure` | Jobs فارغة؛ لا دليل على تشغيل معايرة. |
| Opponent tuning Push `51500021470` | `completed / failure` | Jobs فارغة؛ لا دليل على تشغيل تجارب ضبط القوة. |

هذه نتائج على رأس PR #71 المذكور فقط، ولا تعني اجتياز بوابة الإصدار أو إثبات قياس القوة. لم أبدأ هذه التشغيلات أو أعد تشغيلها.

### 14.2 عيب في عقد التحقق من أحداث Workflows

أُعيدت قراءة ملفات PR #71 الثلاثة:
- `.github/workflows/engine-ab-benchmark.yml` — blob `de87a93f0dbbaae27e68e6a4df5a997e3e1c841d`.
- `.github/workflows/opponent-strength-calibration.yml` — blob `b784585d516ef808e90d08b974322f730a8abf62`.
- `.github/workflows/opponent-strength-tuning.yml` — blob `65d02f2fd18744828890e1719f6787458502612a`.

تحتوي الملفات الثلاثة على مفتاح علوي `on:` بلا أحداث متداخلة. كما أن اختبار `test_real_match_workflows_do_not_run_from_push` يستخرج كتلة الحدث ثم يبحث عن `push:`؛ مع كتلة فارغة ينجح الاختبار دون أن يثبت وجود تعريف حدث صالح. واختبار منع `workflow_dispatch` لا يتحقق بدوره من أن كتلة الأحداث غير فارغة. لذلك فإن نجاح unittest الحالي لا يثبت صحة تعريف أحداث هذه الملفات. هذا عيب في كفاية اختبار السياسة، وليس إثباتاً أن فراغ `on:` هو السبب الجذري لتشغيلات Push الفاشلة؛ سجلات تلك التشغيلات ما زالت بلا Jobs ولا تحسم السبب.

**الإجراء المطلوب في PR منفصل/مراجعة مستقلة:** إضافة تحقق fail-closed يرفض أي Workflow بلا حدث صالح صريح، والتحقق من أن ملفات Workflows القياس إما خارج مجلد Workflows إذا لم تكن مطلوبة للتحقق، أو ذات حدث تحقق آمن ومقصود لا يتيح تشغيل القياس. يجب أن يغطي الاختبار أيضاً سياسة Push وDispatch دون الاكتفاء بغياب النص من كتلة فارغة. لم أعدل PR #71 أو أي فرع عمل.

### 14.3 القرار المحدث

- تحسن التحقق الوظيفي وBrowser integration على PR #71 مثبت بنتائج نهائية ناجحة.
- Android instrumentation لم يكتمل في آخر قراءة.
- ثلاث Push runs فشلت بلا Jobs، وثلاث ملفات Workflow لديها كتلة أحداث فارغة، واختبار السياسة الحالي لا يرفض هذا الفراغ.
- تدقيق كل Workflow blob الفريد ومسارات الاستدعاء الخارجية عبر جميع الفروع لم يكتمل؛ حماية الفروع وRulesets وEnvironments وصلاحيات التجاوز لا تزال غير مثبتة بالكامل.

**القرار: Gate A3 = FAIL / HOLD. لا إغلاق ولا انتقال إلى Gate B.**

**حدود التنفيذ:** لم أعدل `main` أو PR #71 أو أي فرع عمل، ولم أدمج PR، ولم أغير الحماية أو الصلاحيات، ولم أشغّل أو أعد تشغيل أي Workflow أو Benchmark أو Stockfish أو Fastchess أو مباراة أو معايرة قوة. هذا التحديث توثيقي فقط، واستخدم `[skip ci]` لتفادي إطلاق Push workflow جديد.


---

## 15. تصحيح حالة Android بعد اكتمال القراءة (2026-12-24)

بعد نشر الملحق 14، أُعيدت قراءة التشغيل `51500026067` وسجل Job نفسه. النتيجة النهائية هي `completed / cancelled`، وليست `in_progress` كما كانت في اللقطة السابقة. خطوة `Run instrumentation test on Android emulator` انتهت `cancelled`؛ لذلك لا يوجد نجاح Instrumentation ولا فشل اختبار يمكن تشخيصه من هذه النتيجة. بقية خطوات بناء APK وفحص 16 KiB وchecksum والرفع وADB readiness guard كانت `success` قبل الإلغاء.

لم يُظهر استعلام Push runs على التزام هذا التقرير `52b39a043a1a1659d66917a1e71a250058a24b2d` أي تشغيلات جديدة؛ التزام التوثيق لم يطلق Push workflow في اللقطة المقروءة.

**الأثر على القرار:** بوابة Android instrumentation ما زالت غير مجتازة، وتحتاج تشغيل تحقق مصرحاً به على رأس مرشح واضح؛ لم أعد تشغيلها. يظل القرار `Gate A3 = FAIL / HOLD` دون تغيير.


---

## 16. متابعة رأس PR #71 الجديد — إصلاح تعريف الأحداث (2026-12-24)

**رأس PR #71 الحالي عند القراءة:** `637e232c9f4e694d45f5fe50290c10b5bb0adb05`؛ PR ما زال مفتوحاً وDraft وغير مدمج، والقاعدة `main` عند `93b708047d84b58118b005876bbdef5f407c919a`.

### 16.1 التغييرات المقروءة على الرأس الجديد

أظهرت قراءة Diff وملفات YAML الأربعة ما يلي:
- ملفات Engine A/B وOpponent calibration وOpponent tuning لم تعد تحتوي `on:` فارغاً؛ أصبحت أحداثها `pull_request` إلى `main` فقط.
- وظائف القياس في الملفات الثلاثة معطلة على مستوى Job باستخدام `if: false`، مع قفل خطوات تنزيل Fastchess/المباريات/المعايرة/الضبط أيضاً. لا ينبغي أن تنفذ هذه الوظائف أوامر قياس.
- أضيف اختبار `test_disabled_match_workflows_are_noop_pull_request_checks`، وهو يتحقق من وجود `pull_request`، وغياب Push/Dispatch، ووجود Jobs، وأن كل Job في هذه Workflows الثلاثة معطل. هذا يعالج ثغرة الاختبار السابقة التي كانت تقبل كتلة أحداث فارغة.
- ظل حذف `workflow_dispatch` من Educational قائماً، وأضيف قفل صريح لخطوات TT-history وSEE في Diff الجديد.

هذا تحسن ملموس في بنية PR #71 مقارنة بالرأس السابق، لكنه ليس اعتماداً نهائياً: يلزم نجاح CI على SHA الجديد ومراجعة Diff كاملة. كما أن إعداد `pull_request` هنا لا يغير إعدادات الحماية ولا يثبت منع إعادة التشغيل/التجاوز من صلاحيات GitHub.

### 16.2 CI على الرأس الجديد

| التشغيل | الحالة عند القراءة | التفسير |
|---|---|---|
| Engine A/B `51500830377` | `completed / skipped` | Job القياس المعطل لم ينفذ. |
| Opponent tuning `51500830322` | `completed / skipped` | Job القياس المعطل لم ينفذ. |
| Opponent calibration `51500830473` | `completed / skipped` | Jobs القياس المعطلة لم تنفذ. |
| Android `51500830338` | `in_progress` | لا نتيجة نهائية بعد. |
| Educational `51500830250` | `in_progress` | لا نتيجة نهائية بعد. |
| Search `51500830413` | `pending` | لم يبدأ/يكتمل عند القراءة. |

كل التشغيلات أعلاه مرتبطة بـSHA `637e232c...` وحدث `pull_request`. لا أنسب هذه التغييرات إلى عملي؛ هي تغييرات ظهرت على رأس PR أثناء المتابعة. لم أبدأ أو أعد تشغيل أي Workflow.

### 16.3 القرار

تمت معالجة عيب كتلة الأحداث الفارغة في الرأس الجديد، وأصبحت Workflows الثلاثة ذات أحداث PR صريحة وJobs معطلة. يبقى قبول ذلك مشروطاً باكتمال CI ومراجعة كل مسارات الاستدعاء. والأهم أن `main` لم يتغير؛ لذلك لم تُعالج بعد مخاطر Workflows الموجودة على `main` ولا غياب الحماية المؤكدة ولا نقص جرد كل النسخ عبر الفروع.

**القرار الحالي: Gate A3 = FAIL / HOLD. لا إغلاق ولا انتقال إلى Gate B.**

**حدود المتابعة:** لم أعدل PR #71 أو أي فرع عمل، ولم أدمج PR، ولم أغير إعدادات الحماية أو الصلاحيات، ولم أشغل أي Benchmark أو Stockfish أو Fastchess أو مباراة أو معايرة قوة. هذا تحديث توثيقي فقط بعلامة `[skip ci]`.


---

## 17. تحديث حالة CI على PR #71 — لقطة لاحقة (2026-12-24)

أُعيد فحص التشغيلات الستة المرتبطة بالرأس `637e232c9f4e694d45f5fe50290c10b5bb0adb05`. تغيرت حالة Search من `pending` في اللقطة السابقة إلى `in_progress`؛ لذلك لا يوجد conclusion نهائي حتى هذه القراءة.

| التشغيل | الحالة الحالية | أحدث خطوة مقروءة |
|---|---|---|
| Engine A/B `51500830377` | `completed / skipped` | لم ينفذ Job القياس المعطل. |
| Opponent tuning `51500830322` | `completed / skipped` | لم ينفذ Job القياس المعطل. |
| Opponent calibration `51500830473` | `completed / skipped` | لم تنفذ Jobs القياس المعطلة. |
| Android `51500830338` | `in_progress` | إعداد Android SDK جارٍ؛ لم يصل بعد إلى البناء أو instrumentation. |
| Educational `51500830250` | `in_progress` | اختبارات unittest على Python 3.11 و3.12 قيد التنفيذ؛ compile وتهيئة الاعتماديات نجحت، وخطوة TT-history skipped. |
| Search `51500830413` | `in_progress` | Functional unittest على Python 3.11 و3.12 قيد التنفيذ؛ وظائف قياس Quiescence وFull-search A/B المكتملة حتى الآن جميعها skipped. |

هذه لقطة تشغيلية فقط وليست نتائج نهائية. لا يجوز احتساب اختبارات Python الجارية كنجاح قبل إكمالها، ولا احتساب وظائف القياس المتخطاة كقياسات منفذة. لم أبدأ أو أعد تشغيل أي تشغيل.

**القرار لم يتغير: Gate A3 = FAIL / HOLD.**
