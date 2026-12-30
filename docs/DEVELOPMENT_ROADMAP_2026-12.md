# Current verified state — 30 December 2026

This dated snapshot supersedes the historical "current state" statements below. Earlier dated records are retained as history and are not rewritten.

- Current `main` commit: `53fb49728cefa907a86299952dbad90ae2986855`.
- Current `main` tree: `b9f5c1f59ba028eedd4d9906160cf81ddb57977e`.
- Ruleset `30610450`: active on `refs/heads/main`; pull request required, four strict required checks, branch must be up to date, review conversations must be resolved, deletion and force-push prohibited, squash-only, zero required human approvals, no bypass actors.
- PR #88 merged as `de5bba92c894e491c295f8b6fb94cfabbb1eb5ba` from tested head `f95d1ca33e7dcc9121ad9507aed95aafd5b8a9a1`; its tested tree `d68e46cdd189662901c43619e4b7ab0e08d8710f` is historical and is not the current complete repository tree.
- PR #89 merged as `0d3f57840d1269683713c0ee451727319201617b`; PR #90 merged as `454b39ed7df7a2825b2877826b0d5ec0ec356c8e`. Their history remains recorded below and their Android-path scope predates PR #92 and #93.
- PR #92 merged as `2ddcb996d50e5b68df445d9b60c64e0e7587829d` from tested head `76c3f02c47b67531ef40e7a6341d87a9c3fad13e`. It added per-process Android loopback API session authentication and stale-Activity/session-lifecycle protection. Its Python/browser run `52747751476` and Android emulator run `52747751547` succeeded on that PR head.
- PR #93 merged as `53fb49728cefa907a86299952dbad90ae2986855` from tested head `ed109d9c94aaeebefc490c52042fe0d776a22b1d`. The tested head tree `b9f5c1f59ba028eedd4d9906160cf81ddb57977e` is identical to the current `main` tree.
- PR #93's exact tested head passed the four required checks: Python 3.11, Python 3.12, Browser integration/evidence, and Android APK/emulator instrumentation. Runs: [Python/browser 52769242853](https://github.com/abac332211-droid/PyChess/actions/runs/52769242853) and [Android 52769242797](https://github.com/abac332211-droid/PyChess/actions/runs/52769242797).
- Android run `52769242797` passed on `run_attempt=2` with AndroidJUnitRunner result `OK (1 test)`. Attempt 1 failed before instrumentation because ADB repeatedly reported `device offline`, followed by `Can't find service: package` during APK installation. This is recorded as an emulator/service startup failure, not as an application test failure.
- The PR #93 renderer-overlay assertion checks visibility, stacking above the replacement WebView, and `isClickable=false`. It does not dispatch a touch event and therefore does not prove by itself that real taps are never intercepted. The evidence is from an emulator, not a physical Android device.
- **AND-STOP-01 remains HOLD.** PR #93 did not change `educational_arrows/android_host.py` or `tests/test_android_embedded_host.py`; PR #92's session revocation, startup/shutdown serialization, and stale-Activity protections remain in the integrated base.
- A stable Android release remains blocked on physical-device validation, human source review, acceptance or closure of remaining engine limitations, documented distribution rights/license obligations, and separately authorized release signing/publication.
- PR #93 artifact provenance is recorded in `docs/ANDROID_RELEASE_GATE.md` and `docs/RELEASE_ACCEPTANCE.md`: Browser evidence artifact `18248623908`, final Android reports artifact `18254625392`, and debug APK artifact archive `18252972241`, with their GitHub SHA-256 digests. These are PR #93 historical artifacts; the APK's internal checksum remains NOT TESTED.
- Depth distinction: educational analysis selector is 2–8 (default 3); server accepts 1–8 (default 3); live-play opponent levels 1–5 use independent fixed profiles with search depths 2, 3, 3, 4, and 5. README's 2–5 statement refers to play-mode depth, not the educational analysis selector.

# PyChess — خطة التطوير الهندسية | ديسمبر 2026

> **English summary:** This roadmap prioritizes correctness and release integrity before playing-strength work. It records the current PR/release-gate state, defines a reproducible strength baseline, then sequences SEE, evaluation, Syzygy coverage, performance work, NNUE and true multithreading. Passing CI is not proof of playing strength or human release approval.

- **آخر تحديث للتحقق:** 15 ديسمبر 2026 (فحص مباشر من GitHub).
- **رأس main الحالي:** `90a580c75a6b69dc99309e5f1e6ecf76ac7ffa2a`.
- **Tree SHA لـ main:** `77737f4d99b5ab729af1d10565b7fe740150ba6b`.
- **آخر سلسلة دمج مكتملة:** PRs #20 و#21 و#22 و#23 و#26.
- **نوع الوثيقة:** خطة عمل متدرجة قابلة للتحديث، وليست وعداً بموعد إصدار.

---

## 1. الهدف ومبادئ العمل

الهدف هو تطوير PyChess من محرك تعليمي يعمل عبر UCI إلى محرك أكثر صحة واستقراراً وقابلية للقياس، مع الحفاظ على بساطة المشروع وإمكانية تشغيله ضمن تطبيق Android.

ترتيب الأولويات الحاكم:

1. **الصحة أولاً:** قانونية النقلات، قواعد التعادل، تاريخ التكرار، سلامة TT، وسلوك UCI.
2. **قابلية إعادة الإنتاج:** كل نتيجة اختبار أو مباراة ترتبط بـCommit وإعدادات معلومة.
3. **قياس القوة قبل ادعائها:** لا Elo ولا SPRT من الانطباعات أو عينة صغيرة.
4. **تحسين واحد قابل للعزل في كل مرة:** لا نخلط إصلاحات الصحة مع تغييرات التقييم والبحث في تجربة واحدة.
5. **عدم التضحية بالصحة من أجل NPS:** السرعة وحدها ليست تحسناً إذا أدت إلى قرارات بحث غير صحيحة.
6. **مراجعة بشرية مستقلة:** نجاح CI دليل تقني على الاختبارات المنفذة فقط، وليس موافقة على الدمج أو الإصدار.

## 2. الحالة الحالية: ما أُنجز وما يزال قيد المراجعة

### الفرع الرئيسي

تم التحقق من الحالة مباشرة عبر GitHub في 15 ديسمبر 2026:

- رأس `main`: `90a580c75a6b69dc99309e5f1e6ecf76ac7ffa2a`.
- Tree SHA: `77737f4d99b5ab729af1d10565b7fe740150ba6b`.
- سلسلة PRs #20 و#21 و#22 و#23 و#26 مكتملة ومُدمجة في `main` بالترتيب.
- لا توجد في شجرة `main` ملفات أو مسارات مؤقتة/مسماة Draft؛ أزيلت لقطة المصدر النصية القديمة غير التشغيلية `شطرنج PyChess v5.4.2.txt`.
- فرع `main` غير محمي حاليًا، وفحوص الحالة الإلزامية غير مفعلة. يجب تفعيل حماية الفرع قبل سلسلة الدمج التالية.

### سلسلة الدمج المعتمدة

| PR | رأس PR قبل الدمج | Merge commit | وقت الدمج UTC |
|---|---|---|---|
| [#20](https://github.com/abac332211-droid/PyChess/pull/20) | `997739b3984539c273abc07698d63059fde105cf` | `d00d1d7e5201de90f56b4309830e2983478b673f` | 19:59:32 |
| [#21](https://github.com/abac332211-droid/PyChess/pull/21) | `a5ac6facdc5b122520dbffd029271485152551aa` | `549da748c003fa5dff012ae100945eeb49cd1487` | 20:00:03 |
| [#22](https://github.com/abac332211-droid/PyChess/pull/22) | `86810555bd1b3803bc788c748819a55bdaef51db` | `bd82468687a73285295b84c013f7040591462c31` | 20:00:25 |
| [#23](https://github.com/abac332211-droid/PyChess/pull/23) | `96ee3510d6c7ba0a686cde41c4737482449ffdc6` | `9e1a81a641525a1bb2b8b2216df08fb00c191361` | 20:00:47 |
| [#26](https://github.com/abac332211-droid/PyChess/pull/26) | `559a128c660142498c34baf918503d50c98a4740` | `3a8076a548e714c16ae96555a376fbbd599a323f` | 20:01:32 |

### أدلة CI والقيود

- #20: نجحت فحوص Python/Browser وAndroid instrumentation.
- #21–#23: نجحت فحوص Python/Browser وAndroid لكل رأس مرشح.
- #23: نجح أيضًا فحص محاذاة مكتبات Android الأصلية عند 16 KiB.
- #26: نجحت فحوص Python 3.11 و3.12 والمتصفح؛ نجحت اختبارات أداة A/B وعددها 47.
- تشغيل A/B على [الرأس #26](https://github.com/abac332211-droid/PyChess/actions/runs/49369285532) كان Smoke تشغيليًا صالحًا: أربع مباريات في كل من Fixed Nodes وFixed Time دون أخطاء تحقق أو تحذيرات. لكن `strength_eligible=false` ونتيجة SPRT غير حاسمة؛ لذلك لا يثبت هذا التشغيل زيادة Elo أو قوة اللعب.
- لا تعني نتائج CI اختبار التطبيق على جهاز Android فعلي، ولا توقيع APK إنتاجي، ولا اعتماد إصدار مستقر.

### طلبات الدمج التي ما تزال خارج main

- المسودات المفتوحة حاليًا: #13 و#14 و#24 و#27 و#28 و#29. كلها فروع منفصلة، ولا يدخل أي منها في `main` قبل دمجه.
- أُغلقت المسودات القديمة #1 و#15 و#16: #1 لقطة مراجعة ناقصة لا تصلح للدمج، و#15/#16 سبقتا تنفيذ الميزتين اللتين دُمجتا لاحقًا ضمن #21. أُبقيت فروعها محفوظة ولم تُحذف.
- طلبات الدمج غير المدمجة وغير المصنفة Draft: #5 و#6 و#7 و#10. بقاؤها مفتوحة لا يعني اعتمادها، ولا يؤثر في محتوى `main`.
- #8 و#9 و#19 طلبات مغلقة ومُدمجة؛ وقد دُمج #19 في 11 ديسمبر 2026.

### حالة الإصدار

الفرع الحالي يتضمن سلسلة المصدر المدمجة، لكنه ليس اعتمادًا تلقائيًا لإصدار Android مستقر. يلزم فحص جهاز فعلي، ومراجعة بشرية مستقلة للقيود المعروفة، وتوقيع Release مصرح به. كما يجب تفعيل حماية `main` وفحوص الحالة المطلوبة قبل الدمجات المستقبلية.

## 3. صورة تقنية مختصرة لخط الأساس

وفق مراجعة مصدرية للنسخة المرجعية، يحتوي المحرك بالفعل على بنية بحث تشمل Negamax/Alpha-Beta وIterative Deepening وQuiescence وTransposition Table وPVS وAspiration Windows وNull Move Pruning وLMR وترتيب النقلات باستخدام TT move وMVV-LVA-like scoring وKiller/History. كما توجد MultiPV وواجهة UCI وكتاب افتتاحيات صغير وتكامل Syzygy.

لكن وجود هذه المكونات لا يساوي تلقائياً جودة تنفيذها أو تحسن القوة.

أهم الحدود التي ينبغي أن توجه العمل:

- **التقييم الحالي HCE:** تقييم tapered بين Middlegame وEndgame يعتمد أساساً على قيم القطع ومربعاتها. لا توجد بعد منظومة مستقلة ناضجة لتقييم بنية البيادق، وأمان الملك، والحركة، والبيادق المارة، وزوج الفيلة ونشاط القلاع.
- **ترتيب النقلات وSEE:** توجد بالفعل دالة SEE في `pychess_engine/see.py` واختبارات في `tests/test_see.py`، لكنها تجريبية وغير مفعلة افتراضيًا (`SearchConfig.use_see_ordering=False`). المسار انتقائي: `_score_move` يعيد ترتيب الترقية قبل SEE، ولا يستدعي SEE للأخذ المتكافئ أو المواتي؛ يستدعيه عندما تكون قيمة المهاجم أكبر من الضحية. أداة `tools/benchmark_see_ordering.py` تقارن MVV-LVA وSelective SEE على ثلاثة أوضاع ثابتة بعمق 5 وخمس إعادات، وتقيس العقد والزمن وNPS والنقلة والتقييم؛ لكنها ليست اختبار مباريات ولا تثبت زيادة قوة اللعب.
- **تعدد الخيوط:** خيار Threads لا يفعّل بحثاً متوازياً حقيقياً؛ التنفيذ الحالي يقتصر على خيط واحد.
- **Syzygy:** وجود مدير قواعد النهايات أو قبول مسار الملفات لا يعني وجود مجموعة كاملة. ملفات الاختبار الصغيرة المضافة في PR #9 (`KPvK` و`KQvK` بصيغتي WDL وDTZ) تثبت مسار قراءة عينات فعلية، لا تغطية جميع التركيبات ولا دعم سبع قطع كاملاً.
- **القوة المقاسة:** تشغيل A/B على رأس #26 `559a128c660142498c34baf918503d50c98a4740` صالح تشغيليًا كـSmoke (4 مباريات في كل نمط، دون تحذيرات أو أخطاء تحقق)، لكن `strength_eligible=false` وSPRT غير حاسم؛ لا يوجد قياس مؤهل لإثبات تحسن Elo أو قوة اللعب.
- **تاريخ التكرار وGHI:** سياق التاريخ يؤثر في صلاحية إعادة استخدام نتائج TT. المعالجة الحالية تخفيف محافظ للمشكلة وليست برهاناً رياضياً على زوال جميع تفاعلات Graph History Interaction.

## 4. بوابة الصحة قبل إضافة مزايا القوة

هذه قائمة العمل ذات الأولوية القصوى. يجب إغلاقها أو توثيق قبول حدودها قبل بدء تقليمات جديدة أو تغيير جوهري للتقييم.

### 4.1 تاريخ التكرار وTransposition Table

- اختبار مواضع لها FEN وZobrist وعداد نصف النقلة نفسها، لكن تاريخ تكرار مختلف، والتحقق من عدم تبادل نتائج TT بينها.
- مقارنة نتائج البحث مع TT وبدونه في أوضاع ذات تاريخ تكرار مختلف.
- اختبار تفاعل التاريخ مع Null Move وLMR وQuiescence وPVS وMultiPV.
- مراجعة حدود `rep_floor` وإعادة ضبط سياق التكرار بعد النقلات غير القابلة للعكس، واستعادة السياق بدقة عند `unmake_move` والنسخ.
- قياس كلفة بصمة التاريخ داخل عقد البحث. PR #9 يستخدم بصمة متعددة المجموعة تشمل عدد مرات الظهور؛ وPR #10 يقدم توقيعاً متدرجاً يُحدّث أثناء `make/unmake`. لا يُعتمد بديل أسرع لمجرد أنه أسرع؛ يجب أن يمر باختبارات التكافؤ أولاً.
- توثيق أن أي بصمة 64-bit تظل عرضة نظرياً للتصادم، وأن نجاح الاختبارات المحددة لا يثبت إزالة كل GHI في جميع خوارزميات البحث.

### 4.2 Null Move وحدود قاعدة الخمسين نقلة

إضافة اختبارات صريحة عندما يكون عداد نصف النقلة 99 قبل Null Move افتراضية، للتحقق من أن النقلة الافتراضية لا تتحول إلى مطالبة تعادل حقيقية أو تخلق نتيجة بحث غير صحيحة عند بلوغ 100. هذه حالة تحقق مطلوبة وليست حكماً مسبقاً بوجود خطأ.

يجب أن تقارن الاختبارات أيضاً البحث مع Null Move مفعّلة ومعطلة، وأن تستعيد العداد والتاريخ وسياق التكرار بعد التراجع.

### 4.3 التعادل والتحكيم

- الفصل الصريح بين التعادل التلقائي (مثل خمس مرات تكرار وقاعدة 75 نقلة) والتعادل الذي يحتاج مطالبة (ثلاث مرات تكرار وقاعدة 50 نقلة).
- اختبار المطالبة في الوضع الحالي، والمطالبة بإعلان نقلة قانونية مقصودة إذا كانت القواعد تسمح بذلك.
- تقديم الكش مات على قاعدة 75 نقلة عند انطباقهما معاً.
- إبقاء مسؤولية قبول المطالبة في متحكم المباراة/HTTP؛ بروتوكول UCI القياسي لا يملك أمراً مستقلاً لتمثيل مطالبة اللاعب بالتعادل.
- عدم استنتاج تاريخ التكرار من FEN منفرد. عند تقديم FEN مخصص دون سجل نقلات موثوق، لا يمكن إثبات تكرارات حدثت قبل ذلك الـFEN.
- توسيع اختبارات الوضعيات الميتة؛ كاشف نقص المادة الحالي يغطي حالات شائعة لكنه ليس برهاناً شاملاً لكل وضعية ميتة وفق قوانين FIDE.

### 4.4 Syzygy وقاعدة الخمسين نقلة

- استعمال واجهة DTZ العامة في فحص الجذر عندما تكون النقلة السابقة هادئة؛ فشرط WDL العام مرتبط بوضعية جاءت مباشرة بعد أسر أو نقلة بيدق.
- اختبار حدود عداد نصف النقلة 95–99، وإشارات DTZ والنتائج المشروطة بالفوز أو الخسارة، والأخذ بالتجاوز، والترقية، والكش مات.
- التحقق من وجود ملفات WDL وDTZ المتوافقة معاً لكل تركيب مطلوب.
- إبقاء حد عدد القطع محافظاً إلى أن تتوفر ملفات التركيبات المطلوبة وتُختبر. تغيير `max_pieces` إلى 7 وحده لا ينشئ تغطية سبع قطع.

### 4.5 واجهات المخرجات والحالات الطرفية

- الحفاظ على وجهة إخراج واحدة متسقة عند تشغيل `Searcher` مباشرة أو عبر UCI، واختبار `output_stream=None` ومجرى مخصص. مسار PR #9 الخاص بنجاح فحص Syzygy يستخدم مجرى احتياطياً للطباعة ثم يستدعي `self.output_stream.flush()`؛ ينبغي ألا يُعاد هذا السلوك في النسخة المدمجة. نسخة PR #10 غيّرت هذا المسار، ويجب التأكد عند الدمج من الحفاظ على توجيه المخرجات إلى المجرى الصحيح.
- اختبار الاستثناءات في عامل البحث، والتأكد من أن `bestmove 0000` يعبر عن فشل/عدم توفر نقلة، لا عن نتيجة لعب طبيعية أو نقلة احتياطية مصطنعة.
- اختبار أن الوضعيات المنتهية تُفحص قبل مسارات الحدود مثل `node_limit <= 0`.
- عدم اعتبار `bestmove 0000` مطالبة تعادل؛ إنها استجابة UCI بلا نقلة متاحة، ويجب أن تتعامل معها الواجهة كحالة نهائية أو فشل حسب السبب الموثق.

## 5. دمج التغييرات: مسار مرجعي واحد

PRs #7 و#8 و#9 و#10 تتقاطع في البحث والوضعية وUCI وSyzygy وسجل المباراة. لذلك لا يُنصح بدمجها عشوائياً كطلبات مستقلة دون مقارنة الفروق النهائية.

الترتيب المقترح:

1. اختيار فرع تكامل مرجعي واحد مبني على `main`.
2. مقارنة التغييرات المتكررة في `position.py` و`search.py` و`uci.py` وطبقة HTTP.
3. نقل الإصلاحات غير المتعارضة والاختبارات اللازمة، مع توثيق ما تم استبعاده وسببه.
4. اختبار تدفق سجل المباراة كاملاً حتى أمر UCI `position ... moves ...` مع مفتاح TT الحساس للتاريخ؛ لا نفترض أن نجاح PR منفرداً يثبت تكامل PR آخر معه.
5. إعادة تشغيل CI على Commit التكامل نفسه، ثم طلب مراجعة بشرية قبل الدمج.

**سياسة الفشل:** لا ينبغي أن يخفي التطبيق فشل البحث باعتباره نقلة عادية. يجب أن يسجل التشخيص، ويحافظ على عقد UCI، ويعرض للواجهة أن نتيجة التحليل غير متاحة. كما يجب أن تكون سياسة أي fallback موثقة ومختبرة ولا تنسب إليه تقييماً لم ينتجه المحرك.

## 6. معيار قياس القوة: قبل أي تغيير في البحث أو التقييم

يجب إنشاء خط أساس قابل لإعادة الإنتاج قبل إدخال تعديل في البحث أو HCE. توجد ثلاثة اختبارات مختلفة ولا يجوز الخلط بينها:

1. **معايرة مستويات الخصم:** tools/benchmark_opponent_strength.py تقارن سياسات المستويات 1–5. وهي لا تقارن نسختين برمجيتين.
2. **قياس ترتيب الالتقاطات:** tools/benchmark_see_ordering.py يقارن MVV-LVA وSelective SEE على أوضاع ثابتة. وهو اختبار أداء/بحث محلي، وليس بطولة مباريات.
3. **اختبار قوة نسخة مقابل نسخة:** tools/benchmark_engine_ab.py يشغّل Fastchess بين SHA مرجعي وSHA مرشح، وهو المعيار المطلوب لقبول تغيير في قوة اللعب.

### بروتوكول A/B

- يثبت كل تشغيل SHA كاملًا للنسختين، ونسخة Python وFastchess والجهاز ونظام التشغيل.
- يشغّل المرشح والمرجع من Git worktrees منفصلين، detached ونظيفين ومثبتين على SHA المحدد لكل نسخة؛ يتحقق من `git rev-parse HEAD` ومن خلو `git status --porcelain` في كل worktree. يوجّه Fastchess كل محرك إلى مجلد نسخته (`dir=`)، ولا يستخدم checkout المنسق للتجربة مجلدًا لتشغيل المحرك. تُزال النسختان المؤقتتان بعد انتهاء القياس. يستخدم الطرفان نفس Python executable وHash=32MB وThreads=1 وOwnBook=false وإعدادات Syzygy متطابقة.
- يستعمل 320 وضعية EPD فريدة (20 عائلة × 16 تنويعًا) مولّدة ببذرة مسجلة، ومتحققًا من قانونيتها عبر python-chess ثم فحص FEN صارم في Position داخل PyChess؛ يرتبها Fastchess عشوائيًا ببذرة ثابتة ويعيد كل جولة بلونين متبادلين.
- تحافظ أداة `benchmark_engine_ab.py` افتراضيًا على خط أساس تاريخي ثابت هو رأس PR #23: `42e99cab2a90f3207ee4165577f9624491db5a9a`. هذا الاختيار مقصود لاستمرارية القياسات وعزل التغييرات اللاحقة عن سلسلة #20–#23؛ وهو ليس رأس `main` الحالي.
- عند إجراء مقارنة يكون مرجعها `main` الحالي بدل خط الأساس التاريخي، مرّر SHA صراحةً. رأس `main` الذي تم التحقق منه في 15 ديسمبر 2026 هو `90a580c75a6b69dc99309e5f1e6ecf76ac7ffa2a`. لا تغيّر الافتراضي التاريخي إلا بقرار موثق لأن ذلك يغيّر نطاق المقارنة ومعنى السلاسل السابقة.
- يشغل المرشح أولًا في أمر Fastchess؛ وبذلك تشير H1 إلى أن المرشح أقوى من baseline ضمن فرضيتي Elo المعلنتين.
- ينفذ تجربتين مستقلتين على مجموعة الافتتاحيات نفسها:
  - **Fixed Nodes:** ميزانية عقد متساوية لكل نقلة لعزل اختلاف سرعة الجهاز قدر الإمكان.
  - **Fixed Time:** وقت UCI متساوٍ للطرفين لقياس القوة العملية بما فيها كفاءة التنفيذ وNPS.
- يحفظ PGN بترميز UCI مع العقد وNPS وPV، وسجل أحداث NDJSON، وسجلات Fastchess، وبصمة الافتتاحيات، وSHA ملفات البحث والتقييم.
- يستخدم SPRT بنموذج logistic؛ الإعداد الابتدائي elo0=0, elo1=2, alpha=0.05, beta=0.05. يجب تسجيل الفرضيات قبل تشغيل المباريات.
- rounds=100 افتراضيًا (حتى 200 مباراة في النمط الواحد عند لعب مباراتين لكل جولة)، مع حد أقصى 320 جولة. تشغيل الدفع التلقائي يقتصر على جولتين (أربع مباريات) كـsmoke test؛ لا تستخدمه للاستدلال على Elo. للتقييم الجاد، استخدم عدد جولات يناسب حجم العينة والموارد، واترك SPRT يقرر أو سجّل النتيجة غير الحاسمة.
- إذا انتهت المباريات عند الحد الأقصى دون حد قرار SPRT فالنتيجة **INCONCLUSIVE**، لا PASS ولا فشل. لا يُحوّل NPS أو فرق التقييم أو عينة قصيرة إلى Elo مؤكد.
- يفصل التقرير بين نجاح العملية (`run_succeeded`) وصلاحية بيانات المباراة (`measurement_valid`) وأهلية الاستنتاج (`strength_eligible`) وقرار القوة (`strength_status`). يقرأ جميع أسطر LLR ويستخدم آخر ملخص، ويربطه بأسباب Fastchess الصحيحة: `completed` لاستكمال الجولات، أو `sprt_h0`/`sprt_h1` لبلوغ حد القرار، ويشترط تطابق السبب مع آخر LLR؛ أما `error` و`interrupted` فيبطلان القياس.
- يطابق `game_finished.plies` مع تسلسل `ply=1..N` دون فجوات، ويعيد تشغيل UCI moves قانونيًا من FEN البداية، ويتحقق من FEN بعد كل نقلة ومن تطابق تسلسل PGN وNDJSON ووسمي النتيجة وPlyCount وTermination.
- يمنع إصدار حكم قوة عند تشغيل Smoke، أو أقل من 20 جولة، أو عدم تغير ملفات منطق قرار المحرك؛ يسجل `not_evaluable_smoke_or_no_engine_change` بدل ادعاء تحسن.
- يرفض تحذيرات Fastchess، و`time_forfeit` و`game_aborted` والإنهاءات غير الطبيعية، ومخالفات PGN/NDJSON، والزوج غير المكتمل، والتوقف المبكر دون حد SPRT.


### تجربة A/B السابقة وما استدعت تصحيحه

تشغيل Fastchess السابق [49235996455](https://github.com/abac332211-droid/PyChess/actions/runs/49235996455) أنهى العملية برمز خروج صفر، لكن مباريات Fixed Time الأربع انتهت كلها بـ`time_forfeit`، مع تحذيرات `No info line available to extract score`. كانت البوابة الأولى تكتفي برمز الخروج، ولذلك ظهر التشغيل Success رغم عدم صلاحية بيانات Fixed Time. التصحيح في PR #26 يقرأ أحداث NDJSON وPGN ويرفض الإنهاءات غير الطبيعية والتحذيرات حتى مع exit code صفر. النتيجة السابقة غير صالحة لقياس القوة؛ وFixed Nodes لم يتجاوز حدود SPRT فبقي غير حاسم.

تشغيل الدفع على فرع الأداة يظل جولتين فقط لكل نمط ويمرر `--smoke-test` صراحة؛ إنه اختبار تشغيل وليس اختبار قوة. كما أن التشغيل اليدوي الأقل من 20 جولة أو الذي لا يتغير فيه منطق قرار المحرك لا يكتسب أهلية استنتاج القوة حتى لو كانت ملفات المباريات سليمة.

### الاستخدام

يُشغّل السكربت من نسخة عمل نظيفة عند Commit المرشح، ويجب أن يطابق candidate-sha قيمة git rev-parse HEAD:

~~~bash
python tools/benchmark_engine_ab.py \
  --baseline-sha 90a580c75a6b69dc99309e5f1e6ecf76ac7ffa2a \
  --candidate-sha "$(git rev-parse HEAD)" \
  --fastchess ./fastchess \
  --rounds 100 --nodes-per-move 100000 --time-control 10+1 \
  --opening-seed 20261214 --timeout-minutes 150
~~~

يقوم السكربت بإنشاء Git worktree مؤقت للـbaseline ولا يغيّر أي فرع أو main. ترفع GitHub Actions التقرير وPGN والأحداث والسجلات كأدلة مرتبطة بالرأس. إصدار Fastchess المثبت في Workflow هو v1.8.3-alpha، مع التحقق من SHA-256 للأرشيف قبل التنفيذ.

**تنبيه خاص بخط الأساس الأول:** المقارنة بين main عند d7440f6… والرأس المتكامل #23 عند 42e99ca… تتضمن تغييرات تحقق FEN وإدارة UCI، لكن ينبغي قراءة قائمة decision_logic_files_changed في التقرير قبل وصف النتيجة بأنها تحسن في القوة. إذا لم تتغير ملفات البحث/التقييم ذات الصلة، تكون التجربة اختبار توافق/عدم تراجع، لا دليلًا على زيادة قوة.

### آخر تشغيل Smoke موثق لـPR #26 — 14 ديسمبر 2026

قورن رأس PR #26 `559a128c660142498c34baf918503d50c98a4740` بمرجع PR #23 `96ee3510d6c7ba0a686cde41c4737482449ffdc6`. اكتملت فحوص PR وPush على رأس #26، واكتمل تشغيل A/B على الرأس نفسه.

- اختبارات `tests.test_engine_ab_benchmark`: 47/47 ناجحة.
- Fixed Nodes: أربع مباريات بدأت وأربع انتهت، بلا أخطاء تحقق.
- Fixed Time: أربع مباريات بدأت وأربع انتهت، بلا أخطاء تحقق.
- لا تحذيرات Fastchess؛ `measurement_status=valid`.
- `strength_eligible=false` بسبب `smoke_test_run` وقلة الجولات وعدم تغير ملفات منطق قرار المحرك؛ وSPRT غير حاسم.
- لا يجوز تفسير النتيجة على أنها زيادة Elo أو تحسن مثبت في قوة اللعب.
- [Push CI](https://github.com/abac332211-droid/PyChess/actions/runs/49369285568)، [PR checks](https://github.com/abac332211-droid/PyChess/actions/runs/49369300023)، [تشغيل A/B](https://github.com/abac332211-droid/PyChess/actions/runs/49369285532).
- [أرشيف A/B](https://github.com/abac332211-droid/PyChess/actions/runs/49369285532/artifacts/16799258263)، SHA-256: `efd018b98f50348202f5004cb86df662af7c0d9b352020c83538b2f380059`، صالح حتى 13 يناير 2027.

## 7. مراحل التطوير

### المرحلة 0 — تثبيت main وحماية الدمجات المستقبلية

- اكتملت سلسلة #20 و#21 و#22 و#23 و#26 ودُمجت جميعها في `main`.
- تُعامل المسودات والفروع غير المدمجة كعمل منفصل؛ لا تُنسخ منها ملفات إلى `main` يدويًا.
- تُجرى التغييرات المستقبلية عبر PR مستقل، مع فحوص CI على رأس PR ومراجعة قبل الدمج.
- تفعيل حماية `main` وفحوص الحالة المطلوبة؛ الحماية غير مفعلة في الحالة التي تم التحقق منها.
- اختبار APK على جهاز فعلي، ثم توقيع Release وفق بوابة قبول منفصلة.

**بوابة الخروج:** حماية الفرع مفعلة، وفحوص CI المطلوبة ناجحة، ومراجعة التغيير مكتملة قبل الدمج.

### المرحلة 1 — إنشاء خط أساس A/B

- تثبيت Commit baseline وCommit candidate وإعدادات المحرك والافتتاحيات.
- تشغيل تجربتي العقد الثابت والوقت الثابت.
- حفظ PGN وسجلات الأحداث ونتائج SPRT وملفات الإعداد وبصمات المصدر.
- إذا لم تتغير ملفات منطق القرار المدرجة في `DECISION_FILES`، أو كان التشغيل Smoke أو أقل من 20 جولة، تبقى بيانات المباراة قابلة للفحص لكن لا تُمنح النتيجة أهلية استنتاج القوة.

**بوابة الخروج:** تشغيل قابل لإعادة الإنتاج ومخرجات كاملة قبل أي تعديل جدي للبحث أو التقييم.

### المرحلة 2 — تجربة SEE الانتقائي

- عدم إعادة بناء SEE الموجود؛ توسيع الاختبارات للأخذ مع الترقية والتبادلات المتتابعة والحالات الحدية.
- مقارنة MVV-LVA مع Selective SEE في قياس الأداء الحالي، ثم مباريات A/B مستقلة.
- إبقاء use_see_ordering معطلاً افتراضيًا حتى تظهر فائدة قوة مقاسة ولا يوجد تراجع صحة/أداء غير مقبول.
- عدم استخدام SEE في التقليم قبل مراجعة مستقلة وصحة حالات التثبيت والملك والأخذ بالتجاوز.

**بوابة الخروج:** اختبارات مرجعية وA/B صالح يدعم قرارًا موثقًا.

### المرحلة 3 — تطوير HCE

إضافة مكونات قابلة للعزل: Passed Pawns، Pawn Structure، King Safety، Mobility، Bishop Pair، وRook Activity/Open Files.

- إدخال مكون واحد في كل Commit مرشح.
- إجراء A/B مع نفس بروتوكول الافتتاحيات والموارد.
- اختبار تفاعلات المكونات بعد القياس الفردي، لا افتراض أن مكاسبها تتجمع.
- حفظ مجموعة تحقق منفصلة للحد من الإفراط في ملاءمة الأوزان.

**بوابة الخروج:** تحسن مثبت أو قرار موثق بعدم اعتماد المكون.

### المرحلة 4 — Profiling وتحسين التنفيذ

- إجراء Profiling أولًا على عينات بحث واقعية.
- تحديد تكلفة evaluate، وتوليد النقلات، وmake_move/unmake_move، وTT قبل اختيار التحسين.
- تجربة التقييم التزايدي أو Pawn Hash Table فقط إذا أثبت القياس أن إعادة حساب الخصائص مكلفة.
- مقارنة التقييم التزايدي بالتقييم الكامل بعد النقلات والتراجعات، بما فيها التبييت والأخذ بالتجاوز والترقية.

**بوابة الخروج:** زيادة أداء قابلة للتكرار مع تكافؤ التقييم وصحة النقلات وعدم تراجع قوة اللعب.

### المرحلة 5 — Syzygy

- تحسين WDL/DTZ وحدود قاعدة الخمسين نقلة.
- توثيق مجموعات الملفات الموجودة فعليًا واختبار كل تركيبة مدعومة.
- إبقاء التخزين خارج المستودع، وعدم الادعاء بدعم سبع قطع دون الملفات الكاملة والتغطية المطلوبة.

### المرحلة 6 — NNUE والبحث المتوازي الحقيقي

- بدء نموذج NNUE فقط بعد وجود بيانات وخط A/B ثابتين وميزانية ذاكرة/حجم/سرعة Android.
- دراسة التعدد الخيطي كتغيير معماري مستقل يشمل مشاركة TT والإلغاء وتزامن العمال.
- قيمة Threads الأكبر من 1 لا تعني أن البحث أصبح متوازيًا؛ التنفيذ الحالي يقيّدها إلى خيط واحد.

## 8. شروط قبول أي تغيير مستقبلي

يجب أن يحقق كل تغيير واحداً أو أكثر من الأهداف التالية، مع عدم إفساد الأهداف الأخرى:

- **أصحّ:** اختبار جديد يكشف خللاً ويثبت إصلاحه أو يزيد التغطية الموثقة.
- **أقوى:** نتيجة مباريات زوجية ذات دلالة إحصائية وفق البروتوكول.
- **أسرع:** تحسن أداء قابل للتكرار دون فقد قوة أو صحة.
- **أكثر استقراراً:** سلوك UCI/HTTP/Android أوضح وأكثر تحملاً للأخطاء.

ولا يُدمج تغيير لمجرد زيادة عدد الأسطر أو إضافة ميزة اسمية. يجب أن تكون له فرضية، واختبار، وقياس، وسجل قرار.

## 9. حدود الادعاءات الحالية

حتى تُغلق بوابات القبول، يجب تجنب الادعاءات التالية:

- أن GHI حُلّت بالكامل؛ الموجود معالجة محافظة لسياق التاريخ.
- أن Syzygy لسبع قطع مدعوم بالكامل؛ ملفات الاختبار الصغيرة ليست توزيعاً كاملاً.
- أن كل الوضعيات الميتة تُكتشف بشكل رسمي شامل.
- أن UCI يستطيع تمثيل مطالبة اللاعب بالتعادل كأمر مستقل.
- أن Threads ينفذ بحثاً متوازياً حقيقياً.
- أن SEE مفعّل افتراضيًا أو ثبت أنه يزيد القوة؛ هو موجود كتجربة انتقائية فقط، ونتيجة benchmark الأداء ليست إثباتًا لقوة اللعب. NNUE ومكونات HCE الإضافية لم تُعتمد.
- أن قوة PyChess أو Elo تحسنت قبل وجود مباريات مقارنة ذات دلالة.
- أن نجاح GitHub Actions يعادل مراجعة بشرية أو اعتماد إصدار Android مستقر.

---

## 10. المراجع التشغيلية

- [مستودع PyChess](https://github.com/abac332211-droid/PyChess)
- [PR #7 — اعتمادية Syzygy وEvalFile وUCI](https://github.com/abac332211-droid/PyChess/pull/7)
- [PR #8 — سجل المباراة وقواعد التعادل](https://github.com/abac332211-droid/PyChess/pull/8)
- [PR #9 — بوابة قبول الإصدار](https://github.com/abac332211-droid/PyChess/pull/9)
- [PR #10 — TT history وponderhit](https://github.com/abac332211-droid/PyChess/pull/10)
- [Fastchess](https://github.com/Disservin/fastchess)
- [مواصفة اختبار A/B](ENGINE_AB_BENCHMARK.md)
- [أداة اختبار A/B](../tools/benchmark_engine_ab.py)
- [أداة قياس SEE الانتقائي](../tools/benchmark_see_ordering.py)
- [وثيقة قبول الإصدار الحالية في PR #9](https://github.com/abac332211-droid/PyChess/blob/hardening/release-acceptance-gates-2026-12-08/docs/RELEASE_ACCEPTANCE.md)

> **سياسة تحديث الوثيقة:** عند كل تحديث، يجب تغيير تاريخ التحقق، وتحديث حالات PRs ونتائج CI من GitHub مباشرة، وربط أي ادعاء بCommit أو تشغيل واضح. هذه الوثيقة خطة عامة؛ أما قرار الدمج والإصدار فيبقى خاضعاً للمراجعة والاختبارات الخاصة بالـCommit النهائي.
