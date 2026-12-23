# متابعة تدقيق Gate A3 — تحديث المسارات ونتائج CI

**التاريخ:** 2026-12-23 (UTC+03:00)  
**المستودع:** [abac332211-droid/PyChess](https://github.com/abac332211-droid/PyChess)  
**فرع هذا التقرير:** `review/engineering-plan-v2`  
**رأس الفرع قبل إضافة هذا التقرير:** `c34454dc9c083ceca0a256ac4fc83d3846a619c7`  
**رأس `main` عند الفحص:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار:** **Gate A3 = HOLD — لا إغلاق.**  
**Gate B:** لم تبدأ.

> هذا تقرير متابعة مبني على قراءات GitHub وملفات المستودع. لم يتم تشغيل أي Workflow أو Benchmark أو Stockfish أو Fastchess أو مباريات، ولم تُغيّر الفروع أو إعدادات الحماية أو تُدمج PRs.

## 1. الخلاصة التنفيذية

ظهرت أدلة جديدة تثبت أن PR #71 لا يجتاز بوابة السلامة حالياً، وأن ثلاث عمليات Push مرتبطة به لا يمكن تفسيرها من بيانات Jobs المتاحة. كما ظهر خلل في اختبار الحماية نفسه: اختبار منع التشغيل اليدوي يرفض بقاء `workflow_dispatch` في Workflow التعليم، رغم أن خطوات القياس الحساسة داخله مقفلة. وعلى مستوى المستودع، بقيت الفروع الـ91 المعادة من GitHub جميعها `protected=false`، ولم تُرجع واجهة Rulesets أي قواعد.

لا يمكن إغلاق Gate A3 بسبب موانع مستقلة بعضها عن بعض: الحماية غير مثبتة، وتغطية تدقيق جميع الفروع ومسارات الاستدعاء غير المباشرة لم تكتمل، وCI على PR #71 فاشل، كما بقيت عمليات Push فاشلة بلا تفاصيل Jobs.

## 2. حالة الفروع والحماية

أُعيدت قراءة قائمة الفروع باستخدام صفحتين (100 فرع في الطلب):
- الصفحة الأولى أعادت **91 فرعاً**.
- الصفحة الثانية أعادت **0**.
- جميع الفروع الـ91 في الصفحة الأولى تحمل `protected=false`، بما فيها `main` و`review/engineering-plan-v2` و`security/workflow-execution-hardening-2026-12-23`.
- قراءة `main` أعادت `protection.enabled=false`، و`required_status_checks.enforcement_level=off`، بلا فحوص مطلوبة.
- قراءة Rulesets أعادت `[]` سواء مع `includes_parents=true` أو من دونها.
- طلب تفاصيل Branch Protection لـ`main` أعاد **403 Resource not accessible by integration**. لذلك لا يمكنني إثبات إعدادات المراجعة الإلزامية أو قيود التجاوز أو نطاق المؤسسة/Enterprise من الاتصال الحالي.
- لم أتمكن من قراءة قائمة GitHub Environments عبر واجهة الموصل؛ إعدادات Required reviewers وقيود النشر فيها **NOT VERIFIED**.

**الحكم:** معيار حماية الفروع غير مستوفى على الأدلة المتاحة. لا يجوز افتراض وجود قواعد موروثة أو صلاحيات حماية لم تُقرأ.

## 3. PR #71 — نتائج CI على الرأس الدقيق

[PR #71](https://github.com/abac332211-droid/PyChess/pull/71) ما زال مفتوحاً وDraft وغير مدمج. رأسه الذي تمت مطابقته:
`f42019f33a9a65de545441750fdc92725609ba2c`.

### تشغيلات Pull Request

| التشغيل | النتيجة | التفاصيل |
|---|---|---|
| [Android 51280921783](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783) | FAILURE | فشل ADB في الاتصال بالخدمة على المنفذ 5037، ثم فشل تثبيت APK برسالة Broken pipe. السجل يشير إلى تعطل بيئة المحاكي/خدمات Android؛ لا يثبت وحده عيباً في منطق التطبيق. |
| [Educational 51280921640](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640) | FAILURE | فشل اختبار السلامة نفسه على Python 3.11 و3.12. |
| [Search Depth 51280921672](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672) | FAILURE | فشل الاختبار نفسه على Python 3.11 و3.12. |

السبب الدقيق لفشل Python 3.11 و3.12 هو:
`test_sensitive_workflows_are_not_manually_dispatchable` في `tests/test_workflow_execution_safety.py`. وجد الاختبار الحدث `workflow_dispatch:` في `.github/workflows/educational-arrows-mvp.yml`، وأصدر الرسالة:
`Sensitive workflow must not be manually dispatchable before protected-environment approval.`

نتيجة ذلك، تخطّت Jobs اللاحقة في هذه التشغيلات، ومنها Browser integration وSelftest وEvaluation/Zobrist وPerft. لا يجوز احتسابها نجاحاً.

في تشغيل Search Depth، ظهرت Jobs الخاصة بـQuiescence وFull-search بنتيجة Job ناجحة، لكن خطوات القياس الفعلية كانت **SKIPPED** بسبب `if: false`. هذه ليست نتائج Benchmark، ولا تعني تنفيذ قياس قوة أو أداء.

### تشغيلات Push على SHA نفسه

أظهرت واجهة GitHub ثلاث عمليات Push على الرأس نفسه `f42019f...`:

- [51280910033 — engine-ab-benchmark](https://github.com/abac332211-droid/PyChess/actions/runs/51280910033): FAILURE.
- [51280908353 — opponent-strength-tuning](https://github.com/abac332211-droid/PyChess/actions/runs/51280908353): FAILURE.
- [51280906173 — opponent-strength-calibration](https://github.com/abac332211-droid/PyChess/actions/runs/51280906173): FAILURE.

طلبات Jobs لهذه التشغيلات أعادت قوائم فارغة، ولم تتوفر سجلات تنفيذ قابلة للفحص. لذلك الحالة الداخلية لكل تشغيل **NOT VERIFIED**.

وهذه نقطة جوهرية: ملفات هذه الـWorkflows في رأس PR #71 لا تعرض أحداث تشغيل تحت `on:`، ومع ذلك ظهرت عمليات Push على SHA نفسه. لا أستنتج من ذلك وحده أن مباريات أو قياسات قد نُفذت؛ لكنني كذلك لا أعتبر حذف أحداث التشغيل من الملف دليلاً مثبتاً على توقف التشغيل. يجب تفسير مصدر هذه التشغيلات والحصول على تفاصيل Jobs/Summary/Logs قبل إغلاق هذا البند.

## 4. تدقيق ملفات Workflow في فرع PR #71

تم فحص شجرة Git الكاملة للرأس `f42019f...`؛ أعادت 143 مدخلاً، وكانت `truncated=false`. احتوت على سبعة ملفات Workflow:

1. `android-apk.yml`
2. `educational-arrows-mvp.yml`
3. `engine-ab-benchmark.yml`
4. `opponent-strength-calibration.yml`
5. `opponent-strength-tuning.yml`
6. `search-depth-benchmark.yml`
7. `tt01-postmerge-validation.yml`

لم يظهر مجلد `.github/actions/` أو ملف Composite Action في هذه الشجرة. هذا فحص لشجرة هذا الفرع وحده، وليس تدقيقاً شاملاً لكل الفروع الـ91.

### ضوابط التنفيذ التي تمت معاينتها

- `engine-ab-benchmark.yml`: خطوة تنزيل Fastchess وخطوة تشغيل مباريات A/B تحملان `if: false`. خطوة تحقق الـharness والاختبارات الوظيفية تبقى متاحة. قسم `on:` فارغ في نسخة الفرع.
- `opponent-strength-calibration.yml`: خطوتا المباريات الفعلية والمعايرة الكاملة تحملان `if: false`. قسم `on:` فارغ في نسخة الفرع.
- `opponent-strength-tuning.yml`: خطوات الاستكشاف والمقارنة والتأكيد المستقل الفعلية تحمل `if: false`. قسم `on:` فارغ في نسخة الفرع.
- `search-depth-benchmark.yml`: خطوات Quiescence وGeneration A/B وFull-search A/B الفعلية تحمل `if: false`. يبقى Job الاختبارات الوظيفية متاحاً. هذا يطابق تخطي خطوات القياس في CI المرصود.
- `educational-arrows-mvp.yml`: خطوتا TT-history وSEE benchmark مقفلتان بـ`if: false`، لكن الـWorkflow لا يزال يحتوي `workflow_dispatch`. هذا هو السبب المباشر لفشل اختبار الحماية. يحتفظ الـWorkflow أيضاً بـPush/PR triggers وبـBrowser integration الذي يشغل `tools/capture_mvp.py` لتشغيل خادم محلي واختبارات Playwright/UCI/HTTP؛ هذا مسار تكامل وظيفي، وليس مسار مباريات Stockfish/Fastchess.
- `android-apk.yml`: بناء APK واختبار Android emulator؛ لم يظهر فيه مسار Stockfish/Fastchess أو مباريات/معايرة.
- `tt01-postmerge-validation.yml`: compile/unittest/selftest/evaluation/perft على فرع تحقق محدد؛ لم يظهر فيه مسار Benchmark قوة.

**محدودية اختبار السلامة الجديد:** يفحص الاختبار أنماطاً نصية في ملفات YAML، ويمنع بعض أحداث Push وManual dispatch ويمنع بعض واجهات reusable workflow. لكنه لا يثبت تحليلاً عميقاً متكرراً لكل سكربت مستدعى، ولا يثبت سلامة كل Action خارجي وإصداره وسلوكه. لذلك يظل تدقيق سلسلة الاستدعاء والاعتماديات غير مكتمل.

## 5. PR #68 — Workflow Stockfish مستقل

[PR #68](https://github.com/abac332211-droid/PyChess/pull/68) مفتوح وDraft، رأسه:
`04f73a14d5c984581ef3e80037c4120103a7b1a5`.

- لا توجد تشغيلات `pull_request` معادة على هذا الرأس.
- ظهرت ثلاث عمليات Push فاشلة: [51281067913](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913)، [51281066264](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264)، [51281063965](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965). لم تتوفر تفاصيل Jobs لها، ولذلك لا يمكن تفسير فشلها أو التحقق من خطواتها الداخلية.
- يتضمن PR ملفاً مستقلاً `.github/workflows/stockfish-level-benchmark.yml` وبرنامج `tools/benchmark_stockfish_levels.py`.
- ملف الـWorkflow الحالي يحتوي حدث `pull_request` فقط، ولا يحتوي `workflow_dispatch`، رغم أن وصف PR يصف المقارنة بأنها يدوية. هذه فجوة اتساق بين الوصف والملف الفعلي يجب تصحيحها.
- خطوة تنزيل Stockfish 19 وخطوة تشغيل مصفوفة المباريات كلتاهما تحملان `if: false`. وتبقى اختبارات compile واختبار adjudication/UCI متاحة.
- لم يظهر تشغيل لهذا الـWorkflow على رأس PR #68 في نتائج `pull_request` التي فُحصت. لا توجد نتيجة Benchmark أو مباراة Stockfish مثبتة، ولم يتم تشغيله في هذه المراجعة.

رأس PR #68 متباعد عن `main` في مقارنة GitHub: `ahead_by=33` و`behind_by=1`، ولذلك لا ينبغي دمجه أو اعتباره جاهزاً دون مراجعة Diff/CI مستقلين على الرأس الدقيق.

## 6. PR #69 و#70 — ما الذي تثبته النجاحات؟

الرأسان لم يتغيرا في قراءة PR الحالية:

- [PR #69](https://github.com/abac332211-droid/PyChess/pull/69): `6fb1ae58d3e3ea35f632c2e81197b56d4cfc7a2a`، مفتوح وDraft. تشغيلات Pull Request الثلاثة (Android/Educational/Search Depth) انتهت بالنجاح.
- [PR #70](https://github.com/abac332211-droid/PyChess/pull/70): `9294329c9cf703f2001e3f49230937aea97d279e`، مفتوح وDraft. تشغيلات Pull Request الثلاثة نفسها انتهت بالنجاح.

هذه نجاحات CI وظيفية على هذين الرأسين كما وثقها تقرير المتابعة السابق. خطوات Benchmarks الفعلية في تشغيلات Search Depth كانت متجاوزة، فلا تثبت قوة أو سرعة. كما أنها لا تعالج حماية الفروع أو التغطية الأمنية الشاملة، ولا ترفع حالة PR #71 أو #68.

## 7. حدود الجرد الحالي

- تم جرد أسماء ملفات Workflows بالكامل في شجرة PR #71 وفي شجرة PR #68.
- التقرير السابق على فرع المراجعة وثّق وجود ملفات Workflow في 11 فرعاً إضافياً، لكنه نص صراحة على أن مراجعة محتوى كل ملف في كل فرع لم تكتمل.
- لم يكتمل في هذه المتابعة فحص محتوى جميع Workflows والسكربتات المستدعاة عبر الفروع الـ91. لذلك لا أصف المستودع كله بأنه خالٍ من مسارات التنفيذ الحساسة.
- لم تُقرأ صلاحيات bypass الفعلية أو إعدادات Environments أو قواعد المؤسسة/Enterprise بسبب حدود الوصول المشار إليها أعلاه.

## 8. إجراءات الإغلاق المطلوبة

1. **إصلاح تعارض الاختبار والحدث:** إما إزالة `workflow_dispatch` من `educational-arrows-mvp.yml` إذا لم تكن هناك حاجة تشغيلية معتمدة له، أو فصل Browser evidence في Workflow مستقل غير حساس، ثم إعادة اختبار عقد السلامة. لا تُعدّل هذه المتابعة فرع PR #71 بنفسها.
2. **تفسير تشغيلات Push الستة غير المكتملة التفاصيل:** #71: `51280910033` و`51280908353` و`51280906173`؛ #68: `51281067913` و`51281066264` و`51281063965`. يلزم الحصول على Jobs/Logs/Summaries من اتصال GitHub بصلاحيات مناسبة أو من مالك المستودع. لا تُشغّلها مجدداً للتحقق.
3. **تأكيد سلوك منع التشغيل:** لا يُكتفى بغياب trigger في YAML. يلزم دليل موثوق يفسر سبب ظهور Push runs على SHA المقفل ويثبت عدم تنفيذ أوامر المباريات/القياس.
4. **إكمال جرد Workflows عبر الفروع:** فحص محتوى الملفات على جميع الفروع ذات الصلة، مع تتبع Scripts وComposite/Reusable Actions وسلسلة الاستدعاء والأحداث والشروط. يوثق كل صف بالفرع وSHA والملف وJob/Step وحالة القفل.
5. **إثبات الحماية الإدارية:** قراءة Branch Protection/Rulesets الفعالة، required reviews/status checks، منع force-push/deletion، bypass actors، Environments وRequired reviewers على مستوى المستودع والمؤسسة عند الاقتضاء.
6. **إعادة CI آمن على الرؤوس الدقيقة بعد الإصلاحات:** السماح بالاختبارات الوظيفية فقط، وتأكيد أن القياسات الحساسة تبقى SKIPPED/LOCKED. لا تُشغّل Benchmarks أو مباريات لإغلاق Gate A3.
7. **إعادة حساب القرار:** لا يُغلق Gate A3 حتى تكتمل الأدلة السابقة ويُعاد فحص رؤوس الفروع وPRs وCI على SHA الدقيق.

## 9. حدود العمل المنفذ في هذه المتابعة

لم يتم تعديل `main`، ولم يتم دمج أي PR، ولم يتم تغيير أي فرع أو إعداد حماية، ولم يتم تشغيل Workflow أو إعادة تشغيل CI. لم يتم تنزيل أو تشغيل Stockfish أو Fastchess، ولم تُجرَ مباريات أو Benchmarks أو معايرة قوة. هذا التقرير فقط هو التغيير التوثيقي المقصود على فرع المراجعة.
