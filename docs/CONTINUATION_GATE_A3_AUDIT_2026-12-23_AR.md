# تقرير متابعة تدقيق Gate A3 — مراجعة ما بعد الظهر

**تاريخ الفحص:** 2026-12-23  
**وقت إعداد الملحق:** مراجعة لاحقة لتقرير الظهر، بتوقيت اليمن (UTC+03:00)  
**المستودع:** [abac332211-droid/PyChess](https://github.com/abac332211-droid/PyChess)  
**فرع التوثيق:** `review/engineering-plan-v2`  
**رأس الفرع قبل هذا التقرير:** `ba2140bfeb10211ed98843359c8cd73dacc46e5e`  
**رأس main وقت الفحص:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار:** **Gate A3 = HOLD — لا إغلاق.**  
**Gate B:** لم تبدأ.

> هذا الملحق يسجل أدلة إضافية تحققت منها مباشرة بعد تقرير الظهر وملحق قرار ما بعد الظهر. لا يعدّل أي فرع عمل أو إعدادات حماية، ولا يحل محل تقرير الظهر أو سجل القرار السابق.

## 1. تثبيت رؤوس GitHub الحالية

| المرجع | الرأس / الحالة وقت الفحص |
|---|---|
| `main` | `93b708047d84b58118b005876bbdef5f407c919a` |
| `review/engineering-plan-v2` قبل هذا الملحق | `ba2140bfeb10211ed98843359c8cd73dacc46e5e` |
| PR #68 — `benchmark/stockfish-levels` | `04f73a14d5c984581ef3e80037c4120103a7b1a5` |
| PR #69 — `test/tt-pv-legal-intermediate-history-2026-12-21` | `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a` |
| PR #70 — `fix/release-blockers-search-explain-android` | `9294329c9cf703f2001e3f49230937aea97d279e` |
| PR #71 — `security/workflow-execution-hardening-2026-12-23` | `f42019f33a9a65de545441750fdc92725609ba2c` |

روابط PRs: [#68](https://github.com/abac332211-droid/PyChess/pull/68) · [#69](https://github.com/abac332211-droid/PyChess/pull/69) · [#70](https://github.com/abac332211-droid/PyChess/pull/70) · [#71](https://github.com/abac332211-droid/PyChess/pull/71).

## 2. إعادة التحقق من جرد الفروع والحماية

استخدمت قائمة GitHub REST المباشرة:
- `GET /repos/abac332211-droid/PyChess/branches?per_page=100&page=1`: أعادت **91 فرعاً**.
- الطلب نفسه مع `page=2`: أعاد `[]`.
- كل العناصر الـ91 في الصفحة الأولى أعادت `protected=false`، بما فيها `main` و`review/engineering-plan-v2` و`security/workflow-execution-hardening-2026-12-23`.

نتيجة Repository Rulesets:
- `GET /repos/abac332211-droid/PyChess/rulesets?includes_parents=true` أعاد `[]`.

اختبار الوصول إلى تفاصيل Branch Protection:
- `GET .../branches/main/protection`: **403 Resource not accessible by integration**.
- النتيجة نفسها على `review/engineering-plan-v2` و`benchmark/stockfish-levels` و`security/workflow-execution-hardening-2026-12-23`.

**التصنيف:**
- مؤشر الحماية التقليدية: **FAIL** في اللقطة — 0/91 فروع بقيمة `protected=true`.
- قواعد Rulesets المعادة: **لا توجد قواعد معادة** في الاستعلام المحدد.
- تفاصيل القواعد الفعلية، ونطاق قواعد المنظمة/Enterprise، وRequired Reviews/Status Checks، ومنع force-push/deletion، وbypass actors والاستثناءات: **NOT VERIFIED** بسبب حدود الصلاحية.
- GitHub Environments وRequired Reviewers وقيود النشر: **NOT VERIFIED**؛ واجهة الاتصال المتاحة لم تسمح بقراءة هذا المسار الإداري.
- لا يجوز تحويل `protected=false` وحدها إلى حكم شامل على كل آليات Rulesets، لكن اجتماعها مع قائمة Rulesets الفارغة و403 على تفاصيل الحماية يعني أن الحماية الشاملة **غير مثبتة**.

## 3. PR #68 — فحص رأس الفرع وتشغيلات CI

الرأس الحالي `04f73a14d5c984581ef3e80037c4120103a7b1a5`، وPR مفتوح، و`mergeable=false`.

### تشغيلات Actions المرتبطة بالرأس

| التشغيل | الحدث | النتيجة | Jobs المعادة |
|---|---|---|---:|
| [51281067913 — Engine A/B](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913) | push | failure | 0 |
| [51281066264 — Opponent tuning](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264) | push | failure | 0 |
| [51281063965 — Opponent calibration](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965) | push | failure | 0 |

- استعلام تشغيلات `pull_request` على SHA نفسه لم يُرجع تشغيلات.
- واجهة `jobs` المباشرة لكل تشغيل Push أعادت `total_count=0` و`jobs=[]`.
- فحص Combined Commit Status أعاد قائمة فارغة.

**الحكم:** لا يوجد CI أخضر مثبت على رأس PR #68. وحالات الفشل الثلاث مثبتة، لكن سببها التفصيلي ومرحلة الفشل قبل إنشاء Jobs **NOT VERIFIED**؛ لا توجد سجلات Jobs يمكن فحصها. لا يصح افتراض أنها فشلت بسبب قفل القياس، ولا يصح اعتبارها نجاحاً.

### فحص ساكن لملفات Workflow على رأس PR #68

الملفات المتغيرة وفق قائمة GitHub:
- `.github/workflows/engine-ab-benchmark.yml`
- `.github/workflows/opponent-strength-calibration.yml`
- `.github/workflows/opponent-strength-tuning.yml`
- `.github/workflows/search-depth-benchmark.yml`
- `.github/workflows/stockfish-level-benchmark.yml`
- `.github/workflows/educational-arrows-mvp.yml`
- `tests/test_workflow_execution_safety.py`
- `tools/benchmark_stockfish_levels.py` واختباراته ووثائقه.

المراجعة الساكنة للملفات ذات الصلة أظهرت:
- Workflows الخاصة بـEngine A/B ومعايرة الخصوم وتجارب مستويات القوة لا تعرض أحداثاً ضمن كتلة `on:` في النسخ المقروءة، وخطوات تشغيل المباريات/المعايرة الحساسة مقفلة بـ`if: false`.
- Workflow الخاص بـStockfish 19 يعمل على `pull_request` لمسارات محددة؛ التنزيل وتشغيل cross-play مقفلان بـ`if: false`، بينما يظل compile واختبار adjudication/configuration فعالين.
- Workflow الخاص بـSearch Depth يحتفظ بالاختبارات الوظيفية؛ خطوات Quiescence وFull-search المقاسة مقفلة بـ`if: false`.
- Workflow التعليمي يحتفظ باختبارات Python وBrowser integration، لكن كتلة الأحداث ما زالت تتضمن `workflow_dispatch`.
- ملف `tests/test_workflow_execution_safety.py` يتضمن اختباراً يمنع `workflow_dispatch` في أي Workflow يحتوي أنماطاً حساسة. لذلك فإن الجمع الحالي بين `workflow_dispatch` في Workflow التعليمي ووجود أوامر قياس حساسة فيه يتعارض مع اختبار الحماية.

**النتيجة:** أقفال خطوات Stockfish/Fastchess والمباريات ظاهرة في الملفات المقروءة، لكن CI لا يثبت اجتياز الاختبار الساكن على رأس PR #68. وبوجود العيب نفسه المثبت في PR #71 (القسم 4)، فإن اختبار مجموعة الحماية على PR #68 مرشح للفشل إذا نُفذت مجموعة unittest التي تحتويه؛ لم يظهر تشغيل PR على هذا الرأس لتأكيد النتيجة.

## 4. PR #71 — فشل اختبار الحماية مثبت من سجلات الوظائف

PR #71 مفتوح وDraft، على الرأس `f42019f33a9a65de545441750fdc92725609ba2c`، والدمج قابل تقنياً حالياً (`mergeable=true`) لكنه غير مقبول من ناحية Gate A3.

### Python/Functional CI

- [تشغيل Educational 51280921640](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640): فشل Python 3.11 و3.12 في خطوة unittest.
- [تشغيل Search Depth 51280921672](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672): فشل Functional tests على Python 3.11 و3.12.
- سجلات الوظائف تثبت أن الاختبار الفاشل هو `test_sensitive_workflows_are_not_manually_dispatchable`.
- الملف المخالف: `.github/workflows/educational-arrows-mvp.yml`.
- السبب الدقيق: وجود `workflow_dispatch:` في كتلة الأحداث، بينما يطابق محتوى Workflow أنماط الأوامر الحساسة التي تجعل الاختبار يمنع الإتاحة اليدوية.
- كل تشغيل unittest سجّل `Ran 495 tests` ثم `FAILED (failures=1)`.
- فحوص compile والتجهيز نجحت قبل خطوة unittest؛ أما selftest وevaluation/Zobrist وperft فتجاوزت بسبب فشل unittest المبكر.

هذه **FAIL مثبتة** وليست مجرد احتمال أو استنتاج من ملخص التشغيل.

### Search Depth jobs

في تشغيل 51280921672:
- الاختبارات الوظيفية على Python 3.11 و3.12: **FAIL** بسبب اختبار الحماية نفسه.
- Jobs الخاصة بـQuiescence generation وQuiescence-only وFull-search على الأعماق 5 و6 و7 و8: ظهرت ناجحة كـJobs، لكن خطوات القياس نفسها كانت **skipped**. لا تُحسب أي منها Benchmark PASS.

### Android

في [تشغيل Android 51280921783](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783):
- بناء Debug APK وAndroid test APK: **PASS**.
- فحص محاذاة 16 KiB: **PASS**.
- رفع APK والتقارير: **PASS**.
- Android emulator instrumentation: **FAIL**.
- السجل أظهر تكرار `adb ... failed with exit code 1`، ثم `Failure calling service package: Broken pipe (32)` أثناء تثبيت التطبيق، وانتهت خطوة instrumentation برمز خروج 1. هذا يحدد العارض المباشر في السجل، لكنه لا يثبت وحده السبب الجذري في بيئة المحاكي.

### Push runs على PR #71

التشغيلات [51280910033](https://github.com/abac332211-droid/PyChess/actions/runs/51280910033) و[51280908353](https://github.com/abac332211-droid/PyChess/actions/runs/51280908353) و[51280906173](https://github.com/abac332211-droid/PyChess/actions/runs/51280906173) انتهت `failure`، وأعاد كل منها `total_count=0` من Jobs. السبب **NOT VERIFIED**.

## 5. مراجعة فرع الحماية المستقل

الفرع `security/workflow-execution-hardening-2026-12-23` رأسه `f42019f33a9a65de545441750fdc92725609ba2c`، وهو رأس PR #71 نفسه.

شجرة هذا الرأس تحتوي سبعة Workflows:
- `android-apk.yml`
- `educational-arrows-mvp.yml`
- `engine-ab-benchmark.yml`
- `opponent-strength-calibration.yml`
- `opponent-strength-tuning.yml`
- `search-depth-benchmark.yml`
- `tt01-postmerge-validation.yml`

الفحص الساكن أكد وجود أقفال صريحة لخطوات القياس في Workflows المباريات/المعايرة وSearch Depth، لكنه أكد أيضاً بقاء `workflow_dispatch` في Workflow التعليمي، وهو ما يفسر فشل اختبار الحماية في CI. هذه مراجعة لفرع أمني واحد ومجموعة ملفات محددة؛ ليست إثباتاً لتدقيق Workflows في جميع الفروع الـ91.

## 6. حالة CI على فرع التوثيق

- الرأس `0b4aa6da74fb9276deaec25387f2201b2cb33f3c` كان عليه تشغيل [51315506152](https://github.com/abac332211-droid/PyChess/actions/runs/51315506152) ناجحاً، بوظيفتي Python 3.11 و3.12.
- أضيف بعده التزام توثيقي `ba2140bfeb10211ed98843359c8cd73dacc46e5e`، وهو الرأس الذي قرأته قبل إنشاء هذا الملحق.
- التشغيل [51394135473](https://github.com/abac332211-droid/PyChess/actions/runs/51394135473) مرتبط بالرأس `ba2140bfeb10211ed98843359c8cd73dacc46e5e`، وكانت حالته عند آخر استعلام **in_progress**. لذلك لا أعلن PASS لهذا الرأس حتى يكتمل.

## 7. مصفوفة Gate A3 المحدثة

| المعيار | الحالة | الدليل |
|---|---|---|
| تعداد الفروع مع pagination | PASS للنطاق العددي في اللقطة | 91 في الصفحة الأولى و0 في الثانية |
| Branches `protected=true` | FAIL | 0 من 91 |
| Repository Rulesets | لا توجد قواعد معادة | استعلام `includes_parents=true` أعاد `[]` |
| تفاصيل Branch Protection | NOT VERIFIED | 403 على أربعة فروع ممثلة |
| bypass والاستثناءات ونطاق المنظمة/Enterprise | NOT VERIFIED | لا استجابة إدارية كافية |
| Environments وRequired Reviewers | NOT VERIFIED | المسار الإداري غير متاح عبر الاتصال |
| أقفال Workflow في PR #68 | جزئي / يحتاج CI | الأقفال ظاهرة؛ لا تشغيل PR أخضر، وسبب فشل Push بلا Jobs غير معروف |
| اختبار الحماية في PR #71 | FAIL | فشل مثبت على Python 3.11 و3.12 بسبب `workflow_dispatch` |
| Android instrumentation في PR #71 | FAIL | ADB package service Broken pipe أثناء التثبيت |
| CI PR #69 و#70 | PASS وفق التشغيلات المسجلة على رأسيهما | لا يزيل فجوات حماية المستودع أو فشل PR #68/#71 |
| CI رأس فرع التوثيق الحالي قبل هذا الملحق | PENDING | run 51394135473 كان in_progress |
| تدقيق جميع Workflows عبر 91 فرعاً | INCOMPLETE | فُحصت مجموعة PR #68 والفرع الأمني، لا كل نسخ Workflows عبر كل الفروع |
| عدم تشغيل Benchmark/Stockfish/Fastchess | لم تُشغّلها هذه المراجعة | الخطوات المقروءة كانت مقفلة أو skipped؛ لم يتم أي dispatch أو تشغيل يدوي |

## 8. التوصية المرحلية

**الإبقاء على Gate A3 في HOLD.** لا أوصي بإغلاقها أو بدء Gate B.

الأولويات قبل إعادة التقييم:
1. إصلاح تعارض `workflow_dispatch` في `educational-arrows-mvp.yml` على PR #71 أو اعتماد تصميم موافقة/بيئة محمية يطابق معيار الحماية؛ لا تُعدّل هذه المهمة الفرع.
2. إعادة CI الوظيفي على رأس PR #71 جديد، مع نجاح اختبار الحماية كاملاً على Python 3.11 و3.12.
3. تشخيص Android instrumentation منفصلاً عن بناء APK ومحاذاة 16 KiB.
4. تفسير تشغيلات Push ذات Jobs الصفرية في PR #68 وPR #71 من أدلة GitHub الإضافية؛ لا تُعامل كنجاح ولا تنسب سبباً غير مثبت.
5. إكمال تدقيق ملفات Workflow ومسارات الاستدعاء عبر الفروع ذات الصلة، مع سجل SHA لكل فرع.
6. الحصول على قراءة إدارية صريحة لBranch Protection/Rulesets/Environments/bypass، ثم إثبات نطاق التغطية لكل الفروع المطلوبة.
7. إعادة فحص جميع الرؤوس وCI على SHA الحالي قبل قرار إغلاق مستقل.

## 9. حدود التنفيذ

خلال هذه المتابعة:
- لم أعدّل `main` أو أي فرع عمل.
- لم أغيّر Branch Protection أو Rulesets أو Environments أو bypass.
- لم أدمج PR #68 أو #69 أو #70 أو #71.
- لم أعد تشغيل أي Workflow ولم أعمل rerun لأي Job.
- لم أشغّل Stockfish أو Fastchess أو مباريات أو Benchmark قوة أو معايرة خصوم.
- التغيير المقصود الوحيد هو إضافة هذا التقرير إلى فرع التوثيق باستخدام تحديث مرجعي مشروط بـSHA المتوقع.

**الخلاصة:** توجد أدلة CI ناجحة على بعض الرؤوس، لكن PR #71 لديه فشل حماية محدد وفشل Android instrumentation، وPR #68 لديه ثلاث تشغيلات فاشلة بلا Jobs، كما أن الحماية الإدارية الشاملة لم تُثبت. لا يوجد أساس هندسي لإغلاق Gate A3 الآن.

---
*وثيقة متابعة توثيقية؛ لا تمنح موافقة دمج أو تشغيل أو تغيير إعدادات الحماية.*
