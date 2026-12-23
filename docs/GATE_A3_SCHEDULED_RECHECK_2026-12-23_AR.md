# إعادة فحص Gate A3 — تقرير متابعة موثق

**تاريخ الفحص:** 2026-12-23 (UTC+03:00)  
**المستودع:** [abac332211-droid/PyChess](https://github.com/abac332211-droid/PyChess)  
**فرع التوثيق:** `review/engineering-plan-v2`  
**رأس الفرع قبل النشر:** `422f837ce13047885e6d17712cea3c9042e1910d`  
**رأس main وقت الفحص:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار:** **Gate A3 = HOLD — لا إغلاق.**  
**Gate B:** لم تبدأ.

> هذا فحص قراءة وتوثيق فقط. لم يتم تشغيل Workflow أو إعادة تشغيل Job أو تشغيل Benchmark أو Stockfish أو Fastchess أو مباراة أو معايرة قوة. ولم يتم تعديل main أو دمج PR أو تغيير الحماية.

## 1. تثبيت الرؤوس وحالة PRs

| المرجع | SHA / الحالة |
|---|---|
| main | `93b708047d84b58118b005876bbdef5f407c919a` |
| review/engineering-plan-v2 قبل هذا التقرير | `422f837ce13047885e6d17712cea3c9042e1910d` |
| PR #68 | `04f73a14d5c984581ef3e80037c4120103a7b1a5` — open, draft, mergeable=false |
| PR #69 | `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a` — open, draft |
| PR #70 | `9294329c9cf703f2001e3f49230937aea97d279e` — open, draft |
| PR #71 | `f42019f33a9a65de545441750fdc92725609ba2c` — open, draft, mergeable=true تقنياً فقط |

روابط: [#68](https://github.com/abac332211-droid/PyChess/pull/68) · [#69](https://github.com/abac332211-droid/PyChess/pull/69) · [#70](https://github.com/abac332211-droid/PyChess/pull/70) · [#71](https://github.com/abac332211-droid/PyChess/pull/71).

تغيّر رأس فرع المراجعة منذ تقارير سابقة ووصل إلى `422f837...`؛ لذلك لا يجوز استخدام SHA قديم لتقرير نجاح CI الحالي. بقي رأس `main` على `93b708...` في هذا الفحص.

## 2. نتائج CI المرتبطة بالرؤوس الحالية

### PR #68 — رأس `04f73a1...`

- لا توجد تشغيلات `pull_request` معادة على هذا SHA.
- توجد ثلاثة تشغيلات Push فاشلة:
  - [51281067913 — engine-ab-benchmark](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913)
  - [51281066264 — opponent-strength-tuning](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264)
  - [51281063965 — opponent-strength-calibration](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965)
- استعلام Jobs لهذه التشغيلات أعاد صفر Jobs؛ لذلك **سبب الفشل غير مثبت**. لا نعدّها نجاحاً ولا ننسب الفشل إلى قفل خطوة بعينها.
- الحكم: **CI على الرأس غير مستوفى**.

### PR #69 — رأس `6fb1ae5...`

ثلاثة تشغيلات `pull_request` اكتملت بنجاح:
- [Android 51275072853](https://github.com/abac332211-droid/PyChess/actions/runs/51275072853)
- [Educational 51275072774](https://github.com/abac332211-droid/PyChess/actions/runs/51275072774)
- [Search Depth 51275072763](https://github.com/abac332211-droid/PyChess/actions/runs/51275072763)

هذا يثبت نجاح تلك التشغيلات على SHA المحدد فقط، ولا يثبت حماية المستودع أو اكتمال Gate A3.

### PR #70 — رأس `9294329...`

ثلاثة تشغيلات `pull_request` اكتملت بنجاح:
- [Android 51275089181](https://github.com/abac332211-droid/PyChess/actions/runs/51275089181)
- [Search Depth 51275089098](https://github.com/abac332211-droid/PyChess/actions/runs/51275089098)
- [Educational 51275089150](https://github.com/abac332211-droid/PyChess/actions/runs/51275089150)

النتيجة تخص SHA هذا فقط، ولا تعوض أدلة الحماية أو جرد بقية الفروع.

### PR #71 — رأس `f42019f...`

- [Educational 51280921640](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640): فشل Python 3.11 و3.12 في unittest.
- [Search Depth 51280921672](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672): فشل الاختبارات الوظيفية على Python 3.11 و3.12.
- [Android 51280921783](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783): بناء APK وفحص محاذاة 16 KiB نجحا، لكن Android emulator instrumentation فشل.
- Jobs قياس Quiescence وFull-search التي ظهرت ناجحة كانت خطوات القياس داخلها **skipped**؛ لا توجد نتيجة Benchmark منها.
- التشغيلات الثلاثة Push للـEngine A/B وCalibration وTuning انتهت failure مع صفر Jobs معادة؛ السبب التفصيلي غير مثبت.

توضح سجلات الوظائف أن اختبار الحماية الفاشل في Python هو `test_sensitive_workflows_are_not_manually_dispatchable`، بسبب وجود `workflow_dispatch` في `educational-arrows-mvp.yml` على رأس PR #71. لذلك لا يصح وصف PR #71 بأنه اجتاز CI.

### فرع المراجعة — رأس `422f837...`

التشغيل [51414300255](https://github.com/abac332211-droid/PyChess/actions/runs/51414300255) على رأس الفرع اكتمل بنجاح في Python 3.11 و3.12 ضمن Workflow `engine-bridge-lifecycle`، بما في ذلك اختبارات دورة الحياة والإغلاق وHTTP وSIGTERM وUCI concurrency ومجموعة الاختبارات التي يشغلها ذلك الـWorkflow. هذا **PASS محدود لذلك الـWorkflow والرأس**، وليس دليلاً على أن كل Workflows في المستودع أو كل سياسات Gate A3 اجتازت.

## 3. جرد Workflows ومسارات التنفيذ

### ما ظهر في الشجرة الحالية لفرع المراجعة

تحت `.github/workflows` ظهرت ثمانية ملفات:
1. `android-apk.yml`
2. `educational-arrows-mvp.yml`
3. `engine-ab-benchmark.yml`
4. `engine-bridge-lifecycle.yml`
5. `opponent-strength-calibration.yml`
6. `opponent-strength-tuning.yml`
7. `search-depth-benchmark.yml`
8. `tt01-postmerge-validation.yml`

وتحت `.github/scripts` ظهر:
- `run-android-instrumentation.sh`
- `adb`

لا تظهر في شجرة `.github` الحالية مجلدات Composite Actions محلية. كما لا تظهر في نسخ Workflows المقروءة تعريفات أحداث `workflow_call` أو `workflow_run` أو `repository_dispatch`. هذا استنتاج عن الشجرة والملفات التي تمت قراءتها، وليس إثباتاً شاملاً لصلاحيات أو إعدادات تشغيل خارج YAML.

### فحص رأس PR #71

شجرة الرأس `f42019f...` تحتوي سبعة Workflows: Android وEducational وEngine A/B وCalibration وTuning وSearch Depth وTT-01. في الملفات المقروءة:
- خطوات تنزيل Fastchess وتشغيل مباريات Engine A/B تحمل `if: false`.
- خطوات المباريات الفعلية في Calibration وTuning تحمل `if: false`.
- خطوات Quiescence وFull-search المقاسة تحمل `if: false`.
- `educational-arrows-mvp.yml` ما زال يحتوي `workflow_dispatch`، ويشغل اختبار unittest وBrowser/UCI integration. خطوات TT-history وSEE المقاسة مقفلة، لكن اختبار الحماية في PR #71 يمنع dispatch للـWorkflow الحساس.
- بعض ملفات Engine A/B وCalibration وTuning تعرض كتلة `on:` بلا أحداث فرعية في هذا الرأس، مع بقاء سجلات Push قديمة/مرتبطة بالرأس بلا Jobs. لا أستنتج من ذلك وحده أن كل وسيلة تشغيل خارج YAML مستحيلة.

### حدود تتبع السكربتات

- `capture_mvp.py` يُستدعى من Browser evidence ويشغل تكامل UCI/HTTP/Playwright؛ هذا ليس بحد ذاته دليل مباراة Stockfish/Fastchess أو Benchmark قوة، لكنه مسار تشغيل محرك حقيقي يجب إبقاؤه ضمن مراجعة سياسة UCI والتكامل.
- `.github/scripts/run-android-instrumentation.sh` ينفذ تثبيت APK وتشغيل Android instrumentation ويجمع تشخيصات ADB؛ لا يظهر في المقتطف المقروء أنه يستدعي Stockfish/Fastchess أو أدوات معايرة.
- لم يثبت هذا الفحص الحالي تتبع كل استدعاء داخل جميع السكربتات والاعتماديات الخارجية في كل فرع؛ لذلك لا أدعي اكتمال تدقيق المسارات غير المباشرة على مستوى المستودع كله.

## 4. حالة الحماية الإدارية

- قائمة الفروع: **91 فرعاً** في الصفحة الأولى ونتيجة فارغة للصفحة الثانية.
- كل الفروع الـ91 أعادت `protected=false`، بما فيها `main` وفرع المراجعة والفرع الأمني.
- استعلام Repository Rulesets أعاد `[]`.
- قراءة تفاصيل Branch Protection على `main` تعذرت بـ403: `Resource not accessible by integration`.

النتيجة:
- مؤشر `protected`: **0/91**.
- لا توجد Rulesets معادة في الاستعلام.
- تفاصيل الحماية الفعلية، وقيود Environment، وRequired Reviewers/Status Checks، وصلاحيات bypass ونطاق المنظمة/Enterprise: **NOT VERIFIED** بسبب نقص صلاحية القراءة. لا يمكن تحويل 403 إلى إثبات أن الإعدادات غير موجودة، لكنه يمنع اعتمادها كدليل حماية.

## 5. مقارنة بالخطة والسجل السابق

خطة Gate A3 تشترط جرد جميع الفروع وWorkflows ومسارات الاستدعاء، وفحص الرؤوس وCI على SHA الحالي، وإثبات Branch Protection/Rulesets/Environments/bypass. كما تمنع تشغيل Stockfish/Fastchess والمباريات والـBenchmarks دون تفويض مستقل.

السجل السابق `docs/ALL_BRANCH_WORKFLOW_EXECUTION_AUDIT_2026-12-23_AR.md` يوثق فحصاً أوسع لشجرات الفروع الـ91 ويذكر وجود نسخ Workflows غير مقفلة في فروع أخرى، بينما `docs/CONTINUATION_GATE_A3_AUDIT_2026-12-23_AR.md` يوضح اختلاف عقد اختبار الأمان بين PR #71 وفرع المراجعة. لم يُعد هذا التشغيل جلب كل شجرة من الأشجار الـ91 من جديد؛ لذا أتعامل مع نتائج الجرد السابق كأدلة سجلية منشورة تحتاج إعادة تثبيت عند أي تغيير فرعي، لا كإعادة تنفيذ كاملة في هذه الجولة.

## 6. مصفوفة القرار

| شرط Gate A3 | الحالة الحالية |
|---|---|
| main لم يتغير أثناء هذا الفحص | PASS — SHA بقي `93b708...` |
| فرع المراجعة عليه CI وظيفي ناجح على الرأس الحالي | PASS محدود — Workflow واحد `engine-bridge-lifecycle` |
| PR #68 CI ناجح على الرأس الحالي | FAIL / غير مستوفى |
| PR #69 و#70 CI على الرؤوس الحالية | PASS للتشغيلات المسجلة |
| PR #71 اختبار حماية ناجح | FAIL — dispatch test |
| Android instrumentation في PR #71 | FAIL |
| جميع خطوات القياس محظورة في كل الفروع | NOT VERIFIED؛ سجل الجرد السابق وجد نسخاً غير مقفلة خارج نطاق الرأس الأمني |
| كل مسارات workflow_call/workflow_run/repository_dispatch/composite/script مفحوصة | INCOMPLETE |
| Branch Protection وRulesets وEnvironments وbypass مثبتة | NOT VERIFIED |
| لا توجد تشغيلات Benchmark/Stockfish/Fastchess ضمن هذه الجولة | PASS — لم نشغّلها |

## 7. إجراءات الإغلاق المطلوبة

1. حسم سياسة `workflow_dispatch`: إما منع dispatch عن Workflows الحساسة، أو بناء موافقة/Environment محمي قابل للتحقق؛ ثم توحيد اختبار الحماية على جميع الرؤوس ذات الصلة.
2. إصلاح فشل unittest في PR #71 وإعادة فحص CI على SHA جديد، دون تشغيل أي خطوة Benchmark.
3. تشخيص Android instrumentation مستقلاً؛ نجاح بناء APK لا يعوض فشل الاختبار.
4. تفسير تشغيلات Push الفاشلة ذات Jobs الصفرية في PR #68 و#71 من أدلة GitHub الإضافية.
5. استكمال جرد كل الفروع ونسخ Workflows ومسارات الاستدعاء والسكربتات، وتسجيل SHA/Blob لكل نسخة حساسة؛ ثم تأمين كل نسخة غير مقفلة على فرعها المصرح به فقط.
6. الحصول على أدلة إدارية مقروءة لـBranch Protection وRulesets وEnvironments وbypass، أو تسجيلها صراحةً كعائق صلاحية وعدم إغلاق البوابة.
7. إعادة فحص جميع الرؤوس ونتائج CI على SHA الحالي عند كل قرار إغلاق.

## 8. حدود التنفيذ

لم يتم تعديل `main`، أو دمج أي PR، أو تغيير حماية الفروع/Rulesets/Environments، أو تشغيل Workflow/Job أو Benchmark أو Stockfish أو Fastchess أو مباراة أو معايرة قوة. يقتصر هذا التقرير على قراءات GitHub والتوثيق.

**الحكم النهائي: Gate A3 = HOLD. لا تغلق البوابة ولا تبدأ Gate B.**

---
*تقرير تدقيق توثيقي، لا يمنح موافقة دمج أو تشغيل أو تغيير إعدادات الحماية.*
