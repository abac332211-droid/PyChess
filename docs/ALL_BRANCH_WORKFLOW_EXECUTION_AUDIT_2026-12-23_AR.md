# جرد الفروع الـ91 وتوسيع تدقيق مسارات تنفيذ Workflows — PyChess

**تاريخ التحديث:** 2026-12-23 (UTC+03:00)  
**المستودع:** [abac332211-droid/PyChess](https://github.com/abac332211-droid/PyChess)  
**فرع التوثيق:** `review/engineering-plan-v2`  
**رأس فرع التوثيق الذي بُني عليه هذا التقرير:** `fa66c2bc89cb470c06c43de25e8544b9ef84e844`  
**رأس main خلال الفحص:** `93b708047d84b58118b005876bbdef5f407c919a`  
**القرار:** Gate A3 = **FAIL / HOLD**.

## 1. ما اكتمل في هذه المرحلة

1. جلبت قائمة الفروع عبر pagination: الصفحة الأولى أعادت 91 فرعاً، والصفحة الثانية أعادت قائمة فارغة.
2. جلبت Git tree recursive لكل رأس فرع من الفروع الـ91. نتيجة كل شجرة في الاستجابات المراجعة كانت `truncated=false`.
3. لكل فرع تم استخراج مسارات `.github/workflows/*.yml` و`.yaml` وBlob SHA؛ وهذا يثبت وجود/غياب ملفات Workflows على رأس ذلك الفرع، لا حالة تفعيلها من إعدادات GitHub.
4. وسّعت قراءة المحتوى الساكن لنسخ متعددة من Workflows الحساسة في عائلات Engine A/B وCalibration وTuning وSearch Depth وEducational وTT-01 وStockfish. لا أدعي أن كل ملف غير حساس أو كل Script/Action خارجي في الفروع الـ91 قد خضع بعدُ لتدقيق محتوى كامل؛ بقي هذا نطاقاً لاحقاً موضحاً أدناه.

**الاستنتاج من الجرد:** لم يعد من الدقيق التعامل مع مشكلة عزل Benchmarks باعتبارها موجودة في `main` فقط. توجد نسخ غير مقفلة في فروع تطوير ومراجعة أخرى، كما توجد نسخ مقفلة جزئياً لكنها تظل قابلة للتشغيل اليدوي وفق تعريف الحدث، وهو ما يتعارض مع معيار الأمان الذي أضيف في PR #71.

## 2. نتائج مؤكدة لمسارات غير مقفلة خارج main

### 2.1 Engine A/B وFastchess

- على `main` SHA `93b708047d84b58118b005876bbdef5f407c919a`، ملف `engine-ab-benchmark.yml` Blob `bbbfefdcfb699f97c8b17503cd5c9bfaff8d2ee6` يعلن `push` إلى فرع baseline و`workflow_dispatch`. خطوة تنزيل Fastchess وخطوة `tools/benchmark_engine_ab.py` لا تحملان قفل `if: false` في هذه النسخة. **FAIL**.
- النسخة نفسها موجودة على فرع `feature/search-depth-8-2026-12-14` SHA `56ad33af0ac20b127bf6926c33337157242b691e`. **FAIL**.
- توجد نسخ أخرى من Engine A/B تستخدم قفل `if: false` على التنزيل والمباراة، مثل Blobs `1cbb06f47f33c628d867693df56a22be86c39b87` و`b76a8b3b2eb6db1d113dc06389edecb4381b9463` و`8ce77f86d748746306c57e35ec9f386a9848c481` و`de87a93f0dbbaae27e68e6a4df5a997e3e1c841d`. هذه **PASS محدودة لقفل الخطوات فقط**، ولا تعني اجتياز معيار منع التشغيل اليدوي ما دام `workflow_dispatch` باقياً في الملف.

### 2.2 معايرة الخصوم ومباريات القوة

ظهرت أكثر من نسخة مختلفة، ولا يجوز دمج أحكامها:

| Blob SHA | نمط التشغيل | القفل الساكن | الحكم |
|---|---|---|---|
| `70079f9cc24e773ae7f4dae811b8e3cadc17c7a1` | push إلى فروع متعددة و`workflow_dispatch`، مع أوامر `benchmark_opponent_strength.py` | لا يظهر قفل على أوامر القياس في النسخة على main | **FAIL** |
| `0af2ebca2d8c2b1301b74013b0f43898534e1628` | push إلى فرع `feat/opponent-levels-undo` و`workflow_dispatch` | أمر المعايرة بلا `if: false` | **FAIL** |
| `b06d833ac85245f3b7c6e9574dd260dc2b2e60ba` | push إلى `feat/opponent-difficulty` و`workflow_dispatch` | أمر المباراة/المعايرة بلا قفل | **FAIL** |
| `b4d33710cbe07c78ee92c6a3afaa974768e8f274` و`6a609d098dba0ba27f29906a6973997aa4155446` | dispatch مع وظائف معايرة مقيدة | خطوات القياس مقفلة بـ`if: false` | **PASS محدود للخطوات؛ تعارض dispatch قائم** |
| `e8fbd0bf7a241ba43e1c8538ac214e8051dfccbb` و`d0d4dd85e6175e9acec4f6658455663a33b15194` و`5973cea3e7c8153636fe3ddb7d8e7f962a82e4c4` و`da2c7777fcf099b41b580c0c32e3fc7da22084a4` | نسخ مختلفة من Workflow المعايرة | خطوات المباريات المقروءة مقفلة بـ`if: false` | **PASS محدود للخطوات؛ يراجع dispatch بحسب معيار الاختبار** |

أمثلة فروع مؤكدة تحمل نسخاً من عائلة المعايرة:
- `main` — SHA `93b708047d84b58118b005876bbdef5f407c919a`.
- `engine/p0-search-telemetry-2026-12-15` — SHA `253ed39f91c489fab2a19872e4e4a98504dfb8ed`، ويحمل نسخة Educational ذات أوامر قياس فعالة ونسخة معايرة من عائلة `0af2...`.
- `hardening-http-admission-and-storage-2026-12-12` — SHA `96ee3510d6c7ba0a686cde41c4737482449ffdc6`، ويحمل نسخة Educational من عائلة أوامر TT/SEE الفعالة.
- `feat/play-undo-stacked-2026-12-09` — SHA `a4c11e4d4f451db94e8ad7d7675cd8a05a88d8eb`، ويحمل نسخة معايرة `b06d...` ونسخة Educational `24ef9...` ذات أوامر TT/SEE غير مقفلة.
- `feat/opponent-difficulty-2026-12-09` — SHA `76c99df8adf491412dc3efbb9b6fbc87d7639a54` يحمل نسخاً مقفلة مختلفة؛ لا أضعه ضمن حالات FAIL الخاصة بالمعايرة لمجرد تشابه الاسم.

### 2.3 ضبط مستويات الخصوم

- نسخة `main` `opponent-strength-tuning.yml` Blob `6e7f8c58eaaeb0f412ab037fde61fef6a96fe8aa` تحتوي أوامر `benchmark_opponent_tuning.py` و`run_experiment` دون قفل صريح. **FAIL**.
- النسخ `2175cec4e13c03c4026e9b331aa4f4b3097714ac` و`3f1998efc138f0a4f8f203658ac0ddf81ac1d44a` و`bc1d8518ffad73d91ac356bcb04c41bdaf724dd8` و`65d02f2fd18744828890e1719f6787458502612a` و`fe846c89836e97c3c2880ce5fc7156ecd8b28e41` تقفل خطوات التجربة/التأكيد التي قرأتها بـ`if: false`. **PASS محدود لقفل الخطوات**، مع بقاء مسألة `workflow_dispatch` حيث يظهر.

### 2.4 Educational: TT-history وSEE ومرجع البحث

تم العثور على نسخ Educational مختلفة جوهرياً:

- `734c55df62c4a54c0423ddea93423444a727840d` (على main): أوامر TT-history وSEE موجودة من دون قفل `if: false`. **FAIL**.
- `eabf89025a22a2c2bac1443d7776f0c80ce3f2af`: TT-history بلا قفل، وSEE مقيّد بمصفوفة Python 3.12 فقط، وليس معطلاً. **FAIL**.
- `32dc542e3404b13faa2b84714046cf3705b5d3c2`: TT-history وSEE وأمر EPD reference smoke مفعّلة بشروط المصفوفة، لا بقفل تعطيل. **FAIL**.
- `73683b8d3bbfae20de6fd09efa39cd37bfc160de` و`8bf361567f69756421f3606d52ec27dce9a80a93` و`ec769c40f70f5be44fe9da90108f83370d3cffe9` و`6387acc34b4557876e82830f31fc7816a615ac16` و`87f2796b4f58b5844b5fd78ee7dfc9c3d4fcfa22` تحمل أيضاً أوامر TT/SEE غير المقفلة في النسخ المقروءة. **FAIL**.
- النسخ `a51961a11f1a24a4b44d579a6df8d6078cee9165` و`aad064f380aa86ab446884856e5575c4e1fdb890` و`6725d76fd1707b8bb7d9302dbddd48f78449a010` و`123377ff7645261f50a56d7bc952d7330ad0f370` و`32580c41041318c463a3ba40ee31fe6b649df803` و`6e31ef33b8b85edf225333af5e946c10a8e0722b` و`6b8f37e0e5f881633c85666c517b86fe14ce8605` تتضمن أقفالاً صريحة على خطوات القياس التي فُحصت. **PASS محدود للخطوات**.
- فرع `fix/strict-fen-bounded-uci-stop-2026-12-11` SHA `997739b3984539c273abc07698d63059fde105cf` يحمل النسخة `eabf...` الفعالة.
- فرع `hardening/game-persistence-recovery-2026-12-10` SHA `dccba7868757074526780d59da31e25e3ba4c0ce` يحمل النسخة `6387...` الفعالة.
- فرع `feat/play-undo-stacked-2026-12-09` SHA `a4c11e4d4f451db94e8ad7d7675cd8a05a88d8eb` يحمل النسخة `24ef9...` الفعالة.
- فرع `test/p2-castling-explanation-coverage-2026-12-16` SHA `79900858da6f9412342d323c9118a2b2b3cb6338` يحمل النسخة `aad064...` ذات TT-history غير المقفلة وSEE المشروط بـPython 3.12.

### 2.5 Search Depth وQuiescence وFull-search

هذه الملفات تعطي أمثلة واضحة على سبب ضرورة فحص كل خطوة لا اسم Job فقط:

| Blob SHA | الأمر/الخطوة | القفل | الحكم |
|---|---|---|---|
| `cdb43a3ec49ed9b8ada258b29a7670f22a465504` (main) | خطوات Quiescence / Full-search | لا يظهر قفل تعطيل على خطوات القياس | **FAIL** |
| `90666a75b00e90ff88ecbf9d529377673f59e026` | `tools/benchmark_search_depth.py` | خطوة القياس بلا قفل، مع push/PR paths/dispatch | **FAIL** |
| `1760df28103bd181cdd8c3d023e0f5e79f820a22` | Quiescence microbenchmark وFull-search | كلا مساري القياس بلا قفل | **FAIL** |
| `cf24d58d26df1cacc789ef1a9a0bbbaf26efd599` | Quiescence microbenchmark مقفل، لكن Full-search بقي بلا قفل | **FAIL جزئي** |
| `0d300a6792ddc1c9d042b75529c3991c90610b9c` و`39cc9dad97c18f460dfb454fca5480996a6bcc39` | Quiescence وFull-search المقروءة | خطوات القياس مقفلة | **PASS محدود للخطوات** |
| `591782e2523b20b2033d297b40789330f5eb53c9` و`d9125eda5c30783ddc1e3b0b77a7c21f4fb75ca4` و`c7c8e8744562c5471b8872da29e1df13b027a512` و`e4340ed39b8d463c26a1d4f94f05ce3c5a93d70b` و`cd4671d1aca5fadad9311c2bcb4aa74d86fefe87` | قياسات Search/Quiescence | الخطوات التي فُحصت مقفلة بـ`if: false` | **PASS محدود للخطوات** |
| `639aa5bed07f619af6d15c921f68b1f76f9505ab` (فرع المراجعة الحالي) | Functional job محفوظ؛ خطوات القياس مقفلة | أقفال خطوات موجودة، لكن dispatch باقٍ | **PASS للخطوات، غير متوافق مع منع dispatch** |

أمثلة الفروع:
- `main` SHA `93b708...`: نسخة `cdb43...` غير المقفلة.
- `chore/android-actions-node24-2026-12-17` SHA `2921d10d211c05cdc1bd3d17fda3ac7a39bdf444`: نسخة Search Depth `90666...` غير المقفلة.
- `strength/hce-passed-pawns-2026-12-17` SHA `b59567e1d7bb0ceda0f38cabb40de74542cb9a26`: نسخة `90666...` غير المقفلة.
- `review/draw-claim-book-ponder-explain-2026-12-17` SHA `9142a43a6fab6c40904d64d4f3004f43420ac92b`: نسخة `90666...` غير المقفلة.
- `research/search-01-profile-baseline-2026-12-19` SHA `17baf63b40b42d47b2f49d82cb33e21b941ec505`: نسخة `cf24...` ذات Full-search غير المقفل.
- `review/quiescence-benchmark-audit-2026-12-18` SHA `f26fbde0095b66ffd91d0052965466bc3c8b4c9b`: نسخة `1760...` ذات Quiescence وFull-search غير المقفلين.

## 3. Workflows الخاصة بـTT-01 وStockfish وFastchess

- `stockfish-level-benchmark.yml` Blob `db851ec12f91631f21e31fb43aecc3dd7f317113`: ملف PR #68 يعلن `pull_request` بقيود paths في مقطع الأحداث المقروء، وليس `workflow_dispatch` كما يوحي وصف PR. تنزيل Stockfish 19 وخطوة cross-play كلاهما يحملان `if: false`. **PASS محدود لقفل الخطوات، مع اختلاف بين وصف PR وتعريف YAML**.
- `tt01-base-vs-candidate.yml` Blob `d5eb3e6a685f2e4a3c25484f5142dcc194d0d6cc`: يعلن `workflow_dispatch`، وصلاحية `contents: write`. خطوة القياس وخطوة التجميع/النشر التي تتضمن `git push origin` تحملان `if: false`. **لا يظهر مسار قياس أو نشر فعّال في هذه النسخة، لكن الملف يظل قابلاً للdispatch وذو صلاحية كتابة؛ يحتاج مراجعة مستقلة للحد الأدنى من الصلاحيات وإزالة تعارض سياسة dispatch**.
- `tt01-ab-benchmark-v2.yml` Blob `22ebd7e755de77cee6390c4b7eeee2110c32f264`: حدث `on:` فارغ في الملف المقروء، وخطوة تشغيل TT-01 مقفلة بـ`if: false`. **لا أرى trigger تنفيذ معرفاً في YAML المعروض؛ يظل فحص سياق التفعيل الإداري NOT VERIFIED**.
- `engine-strength-pilot.yml` Blob `529dea3939659bfb9312d96c579fb4cea601fc43`: يعلن `workflow_dispatch`، لكن تنزيل Fastchess وتشغيل 20-opening pilot كلاهما `if: false`. **PASS محدود لقفل الخطوات؛ تعارض dispatch قائم**.
- `opponent-strength-confirmation.yml` Blob `8ba613db1240e230a3e04154afe067790196835a`: لا يوجد trigger معرف بعد `on:` في النص المقروء، والـJob مشروط بفرع محدد وخطوة `run_experiment` مقفلة بـ`if: false`. **PASS محدود للقفل، مع ضرورة التحقق الإداري من حالة الملف**.
- نسخ L2 refinement وfinal confirmation التي فُحصت (`ff4c333...`, `48cc383...`, `4b52ac...`) تقفل أوامر التجربة/التأكيد بـ`if: false`.

## 4. معيار اختبار الأمان: فرق القفل عن منع dispatch

قرأت اختبار `tests/test_workflow_execution_safety.py` على رأس PR #71 `f42019f33a9a65de545441750fdc92725609ba2c`، Blob `5461a39fade059e6c71881ff6d698d7f7560ca16`.

- `test_all_sensitive_workflow_steps_fail_closed` يتجاوز Job إذا كان `if: false`، ويتطلب أن تكون كل خطوة ذات نمط حساس مقفلة أيضاً بـ`if: false`.
- `test_sensitive_workflows_are_not_manually_dispatchable` يفحص نص كل Workflow: إذا احتوى الملف أي نمط حساس من قائمة `RISK_PATTERNS` فإنه يرفض وجود `workflow_dispatch` في Event block، **حتى لو كانت خطوة القياس نفسها مقفلة**.
- قائمة المخاطر تتضمن benchmark scripts، Fastchess، Stockfish، `run_experiment`، `run_calibration`، وتشغيل `git push origin`.

هذا يفسر فشل PR #71 المثبت سابقاً في `educational-arrows-mvp.yml`. كما يعني أن نسخاً أخرى مقفلة الخطوات لكنها ما زالت dispatchable لا تحقق معيار منع dispatch نفسه.

### فرع المراجعة الحالي

على رأس `review/engineering-plan-v2` الحالي أثناء الفحص `fa66c2bc89cb470c06c43de25e8544b9ef84e844`، وجدت خمس نسخ حساسة ما زالت تتضمن `workflow_dispatch` مع نصوص أوامر من أنماط `RISK_PATTERNS`، رغم وجود أقفال `if: false` على خطوات القياس:
- `educational-arrows-mvp.yml` Blob `3e52518bd9956553990081ce7dfa8441ccfe0163`.
- `engine-ab-benchmark.yml` Blob `871e9a3bcc8f15992122ff908c6e2a1418818ab2`.
- `opponent-strength-calibration.yml` Blob `3145df2ce4ed1628ee6f2b4855ab4906327a7af0`.
- `opponent-strength-tuning.yml` Blob `fe846c89836e97c3c2880ce5fc7156ecd8b28e41`.
- `search-depth-benchmark.yml` Blob `639aa5bed07f619af6d15c921f68b1f76f9505ab`.

**لم أشغّل اختبار الأمان على فرع المراجعة.** لكن تطبيق دالة الاختبار المذكورة حرفياً على هذه النصوص سيجعل اختبار منع dispatch يرفضها؛ هذا استنتاج ثابت من شروط الاختبار والمحتوى، وليس CI failure تم رصده على فرع المراجعة.

## 5. حالة CI على التقرير السابق

على الالتزام `fa66c2bc89cb470c06c43de25e8544b9ef84e844`:
- [تشغيل EngineBridge lifecycle رقم 51412254941](https://github.com/abac332211-droid/PyChess/actions/runs/51412254941) اكتمل **success**.
- اجتازت Jobs Python 3.11 و3.12 جميع خطواتها، بما فيها EngineBridge lifecycle وshutdown regression وHTTP/SIGTERM وUCI concurrency/process recovery وcomplete test suite.
- هذا Workflow لا يشغّل اختبار `test_workflow_execution_safety.py`، ولذلك لا يزيل الملاحظة الساكنة في القسم 4، ولا يمثل إثباتاً لسلامة جميع Workflows.

## 6. مصفوفة القرار المرحلي

| المعيار | النتيجة | التفسير |
|---|---|---|
| Pagination وجرد الفروع | **PASS** | 91 فرعاً في الصفحة الأولى، الصفحة الثانية فارغة |
| Git tree recursive | **PASS** | 91/91 شجرة، `truncated=false` |
| حماية مؤشر `protected` | **FAIL** | لقطة الفروع أظهرت 0/91 بقيمة `protected=true` |
| إعدادات الحماية الإدارية التفصيلية | **NOT VERIFIED** | API التفصيلي أعاد 403؛ لا يمكن استنتاج غياب القواعد من ذلك |
| Rulesets المعادة عبر endpoint | **لا توجد نتائج معادة** | القائمة كانت فارغة، ولا يغطي ذلك وحده نطاقات org/Enterprise غير المتاحة |
| العزل على `main` | **FAIL** | خمسة مسارات Workflow تحتوي أوامر قياس غير مقفلة |
| العزل في بقية الفروع | **FAIL** | أمثلة مثبتة لنسخ Engine A/B وCalibration وEducational وSearch Depth غير مقفلة |
| أقفال `if: false` في نسخ معينة | **PASS محدود** | قفل الخطوة لا يحولها إلى Benchmark PASS، ولا يلغي وجود dispatch |
| سياسة منع dispatch على فرع المراجعة | **FAIL بحسب اختبار PR #71؛ لم تشغّل** | خمس ملفات حساسة تجمع dispatch مع أنماط الأوامر الحساسة |
| CI على commit التوثيق | **PASS محدود** | EngineBridge workflow نجح على Python 3.11/3.12؛ لا يشغّل اختبار Workflow safety |
| التدقيق الداخلي لكل السكربتات والـComposite Actions الخارجية | **NOT VERIFIED / INCOMPLETE** | لم يكتمل تتبع جميع الاستدعاءات غير المباشرة |
| Gate A3 | **FAIL / HOLD** | لا يثبت العزل في main والفروع، ولا تكتمل حماية الفروع أو مراجعة جميع سلاسل الاستدعاء |

## 7. ما يلزم قبل إغلاق Gate A3

1. إزالة المسارات غير المقفلة من `main` عبر PRs صريحة، دون تشغيلها خلال الإصلاح.
2. توحيد سياسة `workflow_dispatch`: إما فصل Workflows الوظيفية عن ملفات القياس، أو عدم إعلان dispatch في أي ملف يصنفه الاختبار حساساً. لا يكفي `if: false` وحده لتجاوز اختبار منع dispatch الحالي.
3. مراجعة صلاحيات `contents: write` في TT-01، مع إبقاء خطوات الكتابة معطلة حتى إثبات تفويضها وحصر صلاحياتها.
4. مواءمة وصف PR #68 مع triggers الحقيقية في YAML، والتحقق من أن الـWorkflow لا يملك حدث تشغيل غير مقصود.
5. فحص المتبقي من إصدارات YAML غير المقروءة وكل Script/Composite Action/Reusable workflow المشار إليه.
6. استكمال مراجعة إعدادات Branch Protection وRulesets وbypass وEnvironments بأدلة إدارية.
7. تشغيل CI الوظيفي واختبار الأمان على SHA إصلاح جديد، دون تشغيل أي Benchmark أو مباراة أو معايرة.

## 8. حدود التنفيذ

هذا التدقيق ساكن وتوثيقي. لم يتم تعديل `main` أو فروع العمل، ولم تتغير إعدادات الحماية أو Workflows، ولم يدمج أي PR أو يشغّل أي Workflow يطلق Benchmark. لم يتم تنزيل أو تشغيل Stockfish أو Fastchess، ولم تُجرَ أي مباراة أو تجربة قياس أو معايرة قوة. لا يُستنتج من وجود أمر في YAML أنه نُفذ بالفعل، كما لا يُستنتج من `if: false` وحده أنه لا توجد أي وسيلة تشغيل إدارية خارج الملف.


## 9. توضيح جوهري: اختلاف نسخة اختبار الأمان بين PR #71 وفرع المراجعة

بعد جلب ملف الاختبار نفسه من الرأسين، اتضح أن عقد الاختبار ليس متطابقاً:

### نسخة PR #71

- الرأس: `f42019f33a9a65de545441750fdc92725609ba2c`.
- Blob الاختبار: `5461a39fade059e6c71881ff6d698d7f7560ca16`.
- تتضمن `test_real_match_workflows_do_not_run_from_push`.
- تتضمن `test_sensitive_workflows_are_not_manually_dispatchable`، وتمنع `workflow_dispatch` لأي Workflow يحتوي نمطاً من `RISK_PATTERNS` حتى إن كانت خطوة القياس مقفلة.
- هذا هو الاختبار الذي فشل في PR #71 على Workflow التعليمي، وفق تشغيلات CI المسجلة سابقاً.

### نسخة فرع المراجعة الحالية

- الرأس السابق لهذا الملحق: `fa66c2bc89cb470c06c43de25e8544b9ef84e844`، ورأس الملحق الحالي موثق في سجل Git.
- Blob الاختبار: `648fa1bf665267fe0d28a80c67e3437101ae72b6`.
- تحتوي `test_all_sensitive_workflow_steps_fail_closed`، أي أنها تتحقق من قفل كل خطوة حساسة بـ`if: false` أو قفل الـJob.
- تحتوي `test_no_unreviewed_reusable_workflow_or_event_dispatch_surface`، لكنها تمنع `workflow_call` و`workflow_run` و`repository_dispatch` والاستدعاءات القابلة لإعادة الاستخدام؛ **ولا تمنع `workflow_dispatch`**.
- لا تظهر فيها أيضاً دالة `test_real_match_workflows_do_not_run_from_push`.

### أثر هذا الاختلاف

ملفات Workflows الخمسة على فرع المراجعة (`educational-arrows-mvp.yml` و`engine-ab-benchmark.yml` و`opponent-strength-calibration.yml` و`opponent-strength-tuning.yml` و`search-depth-benchmark.yml`) تحتوي `workflow_dispatch` مع أن خطوات القياس فيها مقفلة بـ`if: false`.

- وفق اختبار PR #71 الأشد، ستفشل هذه الملفات في فحص منع dispatch.
- وفق نسخة اختبار فرع المراجعة الحالية، لا يمثل وجود `workflow_dispatch` وحده فشلاً؛ وقد تجتاز فحص قفل الخطوات إذا بقيت كل أوامر المخاطر مقفلة.
- لا يوجد دليل CI على أن نسخة اختبار فرع المراجعة الحالية نُفذت على رأس الفرع؛ تشغيل `engine-bridge-lifecycle` ليس دليلاً على ذلك.

**الحكم:** هناك اختلاف فعلي في تغطية سياسة التشغيل اليدوي بين نسختي الاختبار. لا أسميه نجاحاً في منع dispatch، لأن النسخة الحالية لا تتحقق منه. يجب اتخاذ قرار صريح بشأن السياسة المطلوبة وإعادة تضمين اختبار مناسب إذا كان منع التشغيل اليدوي شرطاً من شروط Gate A3.
