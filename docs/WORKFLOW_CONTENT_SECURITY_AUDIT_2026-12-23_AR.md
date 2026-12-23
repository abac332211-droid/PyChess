# تدقيق محتوى Workflows على الفروع المستهدفة — ملحق Gate A3

**التاريخ:** 2026-12-23 (UTC+03:00)  
**رأس main المفحوص:** `93b708047d84b58118b005876bbdef5f407c919a`  
**رأس فرع المراجعة قبل هذا الملحق:** `5ac3952a63c57172b5e88f7ff2b486bd26103093`  
**الحكم:** Gate A3 = **FAIL / HOLD**؛ لا إغلاق ولا بدء Gate B.

## 1. الغرض والنتيجة المختصرة

هذا الملحق يكمل تقرير [تدقيق Gate A3 اللاحق](GATE_A3_FOLLOWUP_AUDIT_2026-12-23_AR.md) بفحص محتوى ملفات Workflow على الفروع الإحدى عشرة التي سردتها الخطة، لا الاكتفاء بجرد أسمائها.

- تم جلب 11 Git tree recursive على رؤوس الفروع الفعلية؛ جميع الأشجار عادت `truncated=false`.
- تمت قراءة **21 نسخة Workflow مميزة بحسب (المسار، Blob SHA)** ضمن تلك الأشجار.
- اكتُشفت نسخة Engine A/B غير مقفلة في فرع `feature/search-depth-8-2026-12-14`.
- وعلى `main` توجد خمسة Workflows تحمل أوامر قياس/مباريات من دون قفل صريح `if: false`: Engine A/B، Calibration، Tuning، Search Depth/Quiescence، وEducational TT/SEE.
- توجد فروع أخرى تقفل خطوات القياس فعلياً، لكنها تحتفظ بـ`workflow_dispatch` في ملفات تحتوي نصوص أوامر حساسة؛ وهذا لا يطابق الاختبار الأمني الذي أضافه PR #71.
- لم يتم تشغيل أي من هذه الأدوات. نتائج هذا الملحق تحليل ساكن لملفات YAML ولا تثبت أن أي أمر قد نُفذ بالفعل.

## 2. نتيجة التدقيق على main

رأس `main` بقي `93b708047d84b58118b005876bbdef5f407c919a`. فيما يلي ملفات الـWorkflow الفعلية على ذلك الرأس، مع Blob SHA الخاص بكل ملف:

| الملف | الأحداث المعلنة | أوامر التنفيذ الحساسة الموجودة | الحكم |
|---|---|---|---|
| [engine-ab-benchmark.yml](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/engine-ab-benchmark.yml) — `bbbfefdcfb699f97c8b17503cd5c9bfaff8d2ee6` | `push` إلى `research/engine-ab-baseline-2026-12-14` و`workflow_dispatch` | تنزيل Fastchess وتشغيل `tools/benchmark_engine_ab.py` | **FAIL** — لا يظهر `if: false` على خطوتي التنزيل والتشغيل |
| [opponent-strength-calibration.yml](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-calibration.yml) — `70079f9cc24e773ae7f4dae811b8e3cadc17c7a1` | `push` إلى ثلاثة فروع و`workflow_dispatch` | `tools/benchmark_opponent_strength.py` في Job المعايرة والمصفوفة الكاملة | **FAIL** — شروط branch داخل Jobs ليست قفلاً fail-closed عاماً |
| [opponent-strength-tuning.yml](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/opponent-strength-tuning.yml) — `6e7f8c58eaaeb0f412ab037fde61fef6a96fe8aa` | `push` إلى فرعين و`workflow_dispatch` | `tools/benchmark_opponent_tuning.py` واستدعاء `run_experiment` | **FAIL** — أوامر التجربة غير مقفلة بـ`if: false` |
| [search-depth-benchmark.yml](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/search-depth-benchmark.yml) — `cdb43a3ec49ed9b8ada258b29a7670f22a465504` | `push` و`pull_request` بقيود paths و`workflow_dispatch` | Quiescence، Quiescence generation A/B، وFull-search A/B | **FAIL** — خطوات القياس موجودة دون قفل `if: false` |
| [educational-arrows-mvp.yml](https://github.com/abac332211-droid/PyChess/blob/93b708047d84b58118b005876bbdef5f407c919a/.github/workflows/educational-arrows-mvp.yml) — `734c55df62c4a54c0423ddea93423444a727840d` | `push` و`pull_request` و`workflow_dispatch` | `tools/benchmark_tt_history.py` و`tools/benchmark_see_ordering.py` | **FAIL** — أوامر القياس لا تحمل قفل تعطيل صريحاً |

هذه النتيجة تعني أن تعريفات YAML على `main` لا تثبت عزل هذه المسارات. لا أستنتج أن أحداثاً بعينها أطلقتها أو أن الأوامر نُفذت؛ حالة تفعيل Workflows من إعدادات GitHub UI **NOT VERIFIED**، كما أن الفحص لا يثبت سجلاً تنفيذياً لأي Benchmark. لكن غياب القفل من الخطوات الحساسة على رأس `main` يجعل معيار العزل غير مستوفى.

## 3. مصفوفة الفروع الإحدى عشرة

رؤوس SHA أدناه هي التي طابقتها قائمة الفروع عند التدقيق. نتيجة كل صف محصورة في ملفات Workflow الموجودة على ذلك الرأس:

| الفرع | رأس SHA | خلاصة محتوى Workflows |
|---|---|---|
| `research/engine-ab-baseline-2026-12-14` | `1b37cdb5c5a1214463dcb4fa4a7f0adefc451197` | ملفات Engine A/B وCalibration وEducational تحتفظ بـ`workflow_dispatch`؛ خطوات القياس المقروءة مقفلة بـ`if: false`. **جزئي**. |
| `feat/opponent-levels-undo-2026-12-11` | `f1c57b52310ef905b9360e4c8563ad53266a8650` | Calibration وEducational يحتويان نصوص أوامر قياس مع قفل الخطوات، مع بقاء dispatch. **جزئي**. |
| `ops/calibration-unbounded-auto-draw-2026-12-15` | `7e252cf82db0eb6bdf8ff12f79d75ca0eb2b69a4` | Engine A/B وCalibration وEducational: خطوات القياس المقروءة مقفلة، مع بقاء dispatch في الملفات الحساسة. **جزئي**. |
| `integration/search-depth-opponent-calibration-2026-12-16` | `4a499439f19ea1f98608a6a4d014ac6f57d957e2` | Engine A/B وCalibration وTuning وSearch Depth مقفلة في النسخ المفحوصة؛ Educational يحتفظ بـdispatch مع خطوات TT/SEE مقفلة. **جزئي**. |
| `ops/opponent-level-tuning-protocol-2026-12-16` | `478bc2950940789c4524836e56d2d9888adede63` | ملفات Tuning وCalibration وEngine A/B وEducational تتضمن dispatch؛ خطوات القياس المقروءة مقفلة. **جزئي**. |
| `feature/search-depth-8-2026-12-14` | `56ad33af0ac20b127bf6926c33337157242b691e` | Engine A/B يستخدم Blob `bbbfef...`: تنزيل Fastchess وتشغيل A/B بلا قفل ظاهر، مع `workflow_dispatch`. **FAIL**. |
| `fix/quiescence-benchmark-validation` | `11606e5464ac072c812c59e0aa89a764c7a493ba` | خطوات Search Depth/Quiescence وEngine A/B وCalibration وTuning المقروءة مقفلة؛ بقي dispatch في بعض الملفات الحساسة. **جزئي**. |
| `feature/educational-arrows-mvp` | `ff615faceba1838371b34ced52c6be6bcabbdddc` | Workflow تعليمي وظيفي؛ لم تظهر فيه أنماط أوامر Benchmark المستهدفة. **PASS محدود**. |
| `fix/engineering-remediation` | `e6f9c0e3d87876da35f809b892d47216ce836dc8` | Workflow تعليمي للاختبارات والتحقق والتقاط الدليل؛ لم تظهر فيه أنماط القياس المستهدفة. **PASS محدود**. |
| `hardening/tt-uci-atomic-2026-12-08` | `bb671548debe0c51e1d450dc872378a567eee392` | Workflow تعليمي وظيفي؛ لم تظهر فيه أنماط Benchmark المستهدفة. **PASS محدود**. |
| `hardening/release-acceptance-gates-2026-12-08` | `62f762df07082872f97361a0f6ea107127c4ab9e` | Workflow التعليمي يحتفظ بنصوص TT/SEE مع قفل الخطوات، لكنه يحتفظ أيضاً بـ`workflow_dispatch`. **جزئي**. |

**تفسير مهم:** لا يمكن إعطاء وصف واحد لكل الفروع. بعض النسخ تقفل خطوات القياس، لكن بعض الملفات الحساسة لا تزال تعرض dispatch؛ ونسخة Engine A/B في فرع Search Depth لا تعرض قفل تعطيل للخطوات الحساسة. الأحكام مقيدة بالـSHA المذكور ولا تستبدل تدقيق جميع الفروع الـ91.

## 4. PR #71 — التعارض الذي أثبته CI

PR #71 على الرأس `f42019f33a9a65de545441750fdc92725609ba2c` أزال أحداث التشغيل من ملفات Engine A/B وCalibration وTuning، ووضع `if: false` على خطوات القياس فيها. كما أبقى خطوات القياس في Search Depth مقفلة.

لكن `educational-arrows-mvp.yml` ما زال يتضمن `workflow_dispatch` مع أسماء أوامر TT-history وSEE، رغم أن الخطوتين نفسيهما مقفلتان. اختبار `test_sensitive_workflows_are_not_manually_dispatchable` يبحث عن النمط الحساس في كامل ملف YAML، ثم يرفض وجود `workflow_dispatch`؛ ولا يستثني أوامر الخطوات المقفلة.

هذا الفشل مثبت على Python 3.11 و3.12 في:
- [Educational run 51280921640](https://github.com/abac332211-droid/PyChess/actions/runs/51280921640).
- [Search Depth run 51280921672](https://github.com/abac332211-droid/PyChess/actions/runs/51280921672).

كل تشغيل unittest سجّل `Ran 495 tests` ثم `FAILED (failures=1)`. إذن PR #71 **FAIL** في معيار الأمان عند الرأس الحالي؛ لا يُقبل كإغلاق للبوابة قبل حل التعارض وإعادة CI على SHA جديد.

في [Android run 51280921783](https://github.com/abac332211-droid/PyChess/actions/runs/51280921783)، بناء APK ومحاذاة 16 KiB ورفع artifact نجحت، بينما فشلت خطوة Instrumentation أثناء التثبيت برسالة ADB `Broken pipe (32)`. السبب الجذري وراء ذلك **NOT VERIFIED**.

## 5. الضوابط الإدارية ونتائج CI الأخرى

- قائمة الفروع أعادت 91 فرعاً في الصفحة الأولى، وكانت الصفحة الثانية فارغة في جرد pagination؛ جميع المؤشرات في اللقطة `protected=false`.
- استعلام Rulesets أعاد قائمة فارغة. تفاصيل Branch Protection أعادت 403، لذلك تفاصيل required reviews/status checks وforce-push/deletion وbypass actors وEnvironments ونطاق المنظمة/Enterprise **NOT VERIFIED**.
- PR #68 ما زال مفتوحاً وDraft و`mergeable=false`، ولديه ثلاث Push runs فاشلة: [51281067913](https://github.com/abac332211-droid/PyChess/actions/runs/51281067913)، [51281066264](https://github.com/abac332211-droid/PyChess/actions/runs/51281066264)، [51281063965](https://github.com/abac332211-droid/PyChess/actions/runs/51281063965). لم تتوفر Jobs تشخيصية لهذه التشغيلات؛ سبب الفشل **NOT VERIFIED**.
- PR #69 وPR #70 لديهما ثلاث تشغيلات PR ناجحة لكل منهما على رأسيهما الحاليين؛ اختبارات Python/Browser/Android الوظيفية PASS، لكن خطوات القياس الفعلية ظهرت SKIPPED، فلا تُحسب نجاح Benchmark.
- ظهر على رأس التوثيق السابق `c34454dc...` تشغيل push ناجح واحد [51410386390](https://github.com/abac332211-droid/PyChess/actions/runs/51410386390) باسم `engine-bridge-lifecycle`؛ هذا لا يثبت نجاح جميع Workflows على رأس التوثيق ولا على الرأس الجديد.

## 6. ما بقي خارج إثبات هذا الملحق

1. لم يتم تدقيق كل ملفات Workflow في الفروع الـ91؛ النطاق هنا هو 11 فرعاً مستهدفاً و21 نسخة ملف.
2. لم يكتمل تتبع كل Script مستدعى وكل Composite Action وكل إصدار Action خارجي ومسارات الاستدعاء غير المباشرة.
3. حالة تفعيل Workflows من واجهة GitHub UI **NOT VERIFIED**؛ لم تتوفر قراءة موثوقة لحالة enabled/disabled.
4. إعدادات Branch Protection التفصيلية وRulesets الفعالة على مستوى المنظمة وbypass وEnvironments **NOT VERIFIED**.
5. لا يثبت YAML وحده أن أي أمر قد نُفذ أو لم يُنفذ؛ يلزم ربطه بأدلة تشغيل فعلية، وعمليات Push الفاشلة على PR #68/#71 لا تملك Jobs تفصيلية في الاستجابات التي تمت مراجعتها.

## 7. القرار والخطوات المطلوبة

**Gate A3 = FAIL / HOLD.** الأسباب المستقلة: Workflows غير معزولة على `main`، ونسخة Engine A/B غير مقفلة في فرع Search Depth، واختبار الأمان في PR #71 فاشل، وحماية الفروع غير مثبتة، كما أن تدقيق الاستدعاءات غير المباشرة والفروع المتبقية لم يكتمل.

الإجراءات قبل أي إغلاق:
1. إعداد PR مستقل يعزل أو يفصل أوامر Benchmark/المباريات في Workflows الخمسة الموجودة على `main`، مع إبقاء الاختبارات الوظيفية الضرورية.
2. إصلاح تعارض `workflow_dispatch` في Workflow التعليمي بما يتفق مع سياسة الاختبار الأمني؛ لا تُخفف الاختبار لمجرد جعله أخضر.
3. توثيق سبب تشغيلات Push الفاشلة على PR #68 و#71 من سجلات موثوقة دون إعادة تشغيلها.
4. إكمال فحص بقية الفروع وسلسلة الاستدعاء والأدوات الخارجية.
5. الحصول على أدلة إدارية للحماية وEnvironments وbypass.
6. إعادة CI الوظيفي المسموح على الرؤوس المصححة، دون تشغيل أي Benchmark أو مباراة.

## 8. حدود التنفيذ

هذا الملحق توثيقي فقط. لم يتم تعديل `main` أو أي فرع عمل، ولم تتغير إعدادات الحماية أو Workflows، ولم يُدمج أي PR ولم تُعد تشغيل Actions. لم يتم تنزيل أو تشغيل Stockfish أو Fastchess، ولم تُجرَ أي مباراة أو Benchmark أو معايرة قوة.
