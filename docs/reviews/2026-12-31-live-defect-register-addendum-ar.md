# سجل العيوب الموحد — ملحق المتابعة الحية 31 ديسمبر 2026

**المستودع:** [abac332211-droid/PyChess](https://github.com/abac332211-droid/PyChess)  
**فرع حفظ المراجعات:** `review/engineering-plan-v2`  
**الغرض:** حفظ نتائج مراجعات GitHub بصورة دائمة لا تعتمد على بقاء محادثة ChatGPT مفتوحة.  
**السجل المركزي:** [Issue #76 — Release v1.0 / Consolidated defect register](https://github.com/abac332211-droid/PyChess/issues/76). هذا الملحق لا يستبدل Issue #76 ولا ينشئ معرفات مكررة للعيوب القديمة.

---

## 1. قواعد السجل

1. لا يُحذف أي بند تاريخي لمجرد أن محادثة انتهت؛ يُنقل إلى حالة `CLOSED` فقط بدليل.
2. كل حالة إصلاح مرتبطة بفرع وSHA محدد وPR واختبار أو تقرير.
3. لا تنتقل نتيجة CI من SHA إلى آخر.
4. نميز بين:
   - `CONFIRMED`: عيب مثبت في المصدر أو أعيد إنتاجه.
   - `FIXED — VALIDATION PENDING`: تعديل موجود، لكن بوابة التحقق اللازمة لم تكتمل على الرأس المحدد.
   - `CLOSED — VERIFIED`: اختبار انحدار مناسب ونتيجة CI ناجحة على SHA الإصلاح نفسه.
   - `HYPOTHESIS`: خطر مشروط لم يثبت حدوثه.
   - `TEST GAP`: سلوك لم يغطه الاختبار بعد.
   - `RELEASE GATE`: شرط إصدار وليس عيباً برمجياً.
5. لا يعني وجود الإصلاح في فرع PR أنه دخل `main`. ولا يعني نجاح المحاكي اختبار هاتف فعلي.
6. لا Benchmark أو Fastchess أو SPRT أو Elo ضمن هذا السجل.

## 2. تحديث Android — PR #100

**PR:** [#100 — fix(android): resolve loopback port and asset lifecycle races](https://github.com/abac332211-droid/PyChess/pull/100)
**الفرع:** `fix/android-port-life-2026-12-31`
**PR HEAD الفعلي:** `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`
**Base/main عند التشغيل:** `fd94b9ce69567897514a728f427fea5f2d8b899c`
**CI checkout / merge candidate:** `ba2038037f4d34f15c858869eb6bb70e28d25ff3` — دمج PR HEAD مع Base؛ ليس PR HEAD ذاته.
**حالة PR:** مفتوح، غير Draft، غير مدمج، وGitHub يعرض `mergeable=true`.
**حالة main:** لم يتغير في هذه المتابعة.

### أدلة CI المكتملة على merge candidate

- [Python + Browser run 52979246696](https://github.com/abac332211-droid/PyChess/actions/runs/52979246696): Success. Python 3.11 و3.12؛ 550 اختباراً في كل منهما، 0 skipped و0 failures و0 errors؛ selftest؛ Verify (Eval 22/22 وZobrist 145)؛ Perft؛ Browser/Playwright integration.
- [Android APK + emulator run 52979246703](https://github.com/abac332211-droid/PyChess/actions/runs/52979246703): Success على merge candidate نفسه. APK وtest APK؛ فحص 16 KiB ناجح (84 مكتبة native مصطفّة و42 مكتبة 64-bit ذات PT_LOAD متوافق)؛ instrumentation `OK (3 tests)`.
- Android instrumentation: `launchesArabicBoardAndRunsEmbeddedEngine`, `versionedAssetsRemainCompleteDuringActivityRecreation`, `embeddedHostSurvivesBackgroundForegroundAndColdActivityRestart`.
- Artifacts: Android instrumentation report `18337377541`؛ APK `18336086012`؛ Browser evidence `18335118366`.
- التشغيلان يختبران merge candidate المركب من Base وPR HEAD. لا ننسب merge candidate إلى PR HEAD نفسه، ولا ننقل النتائج إلى SHA مختلف.

### العيوب التي أغلقها هذا PR على المرشح

| ID | الحالة | الدليل وحدوده |
|---|---|---|
| AND-PORT-01 | `CLOSED — VERIFIED` على PR candidate | اختبار حجز المنفذ 18765، اختيار منفذ بديل، والتحقق من رمز جلسة health ضمن Android instrumentation. |
| AND-LIFE-01 | `CLOSED — VERIFIED` على PR candidate | اختبار اكتمال الأصول خلال Activity recreation وإعادة التشغيل البارد على محاكي CI. |
| AND-HOST-DRAIN-ORDER-01 | `CLOSED — VERIFIED` على PR candidate | اختبار ترتيب إغلاق المحرك وتصريف HTTP ضمن Python suite على merge candidate. |

**قرار PR #100:** `PASS — READY TO MERGE` من الناحية الفنية. لا يوجد دمج أو تعديل على `main` في هذه المتابعة.

**حدود منفصلة:** الهاتف الفعلي `NOT TESTED`. وقرار إصدار v1.0 يبقى `HOLD` حتى استكمال الحقوق والتراخيص، واختبارات الأجهزة أو استثناء موثق، وتوقيع Release، ومعايرة المستويات، والمراجعة البشرية للتفسيرات العربية. هذه بوابات إصدار ولا تمنع دمج إصلاحات PR #100.

## 3. العيوب التاريخية التي يجب ألا تضيع

تظل المعرفات التاريخية التالية محفوظة في [Issue #76](https://github.com/abac332211-droid/PyChess/issues/76)، ولا تُعتبر مغلقة أو مؤكدة حالياً دون إعادة فحص على SHA حديث:

- `FUNC-01`, `FUNC-02`, `FUNC-03`
- `AND-UI-01b`, `AND-STOP-01`, `SEC-01`
- `TEST-BROWSER-01`, `TEST-ANDROID-01`
- `RELEASE-LICENSE-01`, `RELEASE-DEVICE-01`
- `HIST-TT-01`, `HIST-EVAL-01`, `HIST-TT-ALLOC-01`, `HIST-SYZYGY-01`, `HIST-ROOT-REP-01`, `HIST-PONDER-01`, `HIST-SYZYGY-STOP-01`, `HIST-QS-01`, `HIST-UCI-POS-01`, `HIST-TT-HISTORY-01`.

تبقى البنود التاريخية من Issue #2 `NOT REVALIDATED` ما لم يثبت فحص المصدر الحالي خلاف ذلك. لا تحولها إلى عيوب نشطة بالتخمين، ولا تحذفها من سجل التتبع.

## 4. قاعدة تحديث السجل مستقبلاً

عند اكتشاف عيب جديد:
1. امنحه معرفاً ثابتاً جديداً فقط إذا لم يكن له معرف سابق.
2. أضف وصفاً وسبباً جذرياً وأثره ودرجة اليقين.
3. اربطه بفرع الإصلاح وPR والـ commit.
4. سجل اختبار الانحدار ونتيجة CI وSHA الدقيق.
5. حدّث الحالة دون محو التاريخ السابق.
6. حدّث Issue #76 بوصفها الفهرس المركزي، وأضف رابط الوثيقة/التقرير في فرع المراجعات.

**الغرض النهائي:** تبقى قائمة العيوب وخط سيرها محفوظين في GitHub حتى لو انتهت المحادثات أو أُغلقت؛ المحادثة وسيلة تنفيذ، وليست مخزن الحقيقة للمشروع.

---

## سجل تنفيذ الدمج — PR #100 — 31 ديسمبر 2026

بناءً على تفويض مالك المشروع، نُفذ الدمج بعد إعادة التحقق من PR HEAD والاختبارات المكتملة وحالة GitHub.

- PR: [#100](https://github.com/abac332211-droid/PyChess/pull/100) — `MERGED`، أُغلق بعد الدمج.
- طريقة الدمج: `squash`؛ إعداد المستودع رفض merge commits برسالة HTTP 405، لذلك استُخدم squash بعد فشل المحاولة الأولى دون تغيير المستودع.
- PR HEAD المثبت عند الدمج: `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef` (قُدم كـ `expected_head_sha` لمنع دمج رأس متغير).
- Merge commit على `main`: `b1534ed37a1799b46d2f7a8514f8a1432d485add`.
- تحقق GitHub بعد العملية: PR `merged=true`؛ ومقارنة `main` مع Base السابق أظهرت `ahead_by=1`, `behind_by=0`.
- PR #101 كان مدمجاً مسبقاً داخل فرع PR #100، وتضمن إصلاح ترتيب إغلاق المحرك وتصريف HTTP ضمن التغيير الذي دخل `main` عبر squash.

### ما دخل main
- ملفات Android الخمسة المسجلة في وصف PR #100: `MainActivity.java`, `MainActivitySmokeTest.java`, `android_host.py`, `server.py`, و`tests/test_android_embedded_host.py`.
- الأدلة السابقة تظل محددة بنطاق merge candidate الذي اختبرته CI: Python 3.11/3.12 وBrowser، وAndroid instrumentation 3/3، وفحص 16 KiB.
- لا يوجد ادعاء بأن اختبارات ما بعد الدمج قد أُعيد تشغيلها على commit `b1534ed...`؛ لا تُنقل نتائج merge-candidate إلى merge commit دون تشغيل مستقل.

### القرار بعد الدمج
- إصلاحات `AND-PORT-01`, `AND-LIFE-01`, و`AND-HOST-DRAIN-ORDER-01`: `MERGED — VERIFIED ON PRE-MERGE CANDIDATE`.
- `main` يحتوي الآن الدمج. لم يتم إعلان إصدار v1.0 جاهزاً.
- الهاتف الفعلي ما زال `NOT TESTED`، وبوابات الحقوق والتراخيص والتوقيع ومعايرة المستويات والمراجعة البشرية للتفسيرات تبقى مستقلة و`HOLD`.


---

## تحديث حي ثانٍ — 31 ديسمبر 2026، بعد دمج PR #100

### 1. تثبيت الحالة الحالية

- `main`: `b1534ed37a1799b46d2f7a8514f8a1432d485add`.
- هذا يطابق Commit الدمج الذي حدده مالك المشروع، ويتضمن PR #100، وفيه إصلاح PR #101 المتسلسل.
- PR #100: مدمج بـSquash من الرأس `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`.
- PR #101: كان جزءاً من سلسلة فرع #100؛ لا يعامل كدمج مستقل ثانٍ على `main`.
- طلبات Actions وCheck Runs وCheck Suites على SHA الدمج الحالي: **صفر** وفق الاستعلامات الحية. لذلك فحوص ما بعد الدمج على `b1534ed...` = `NOT TESTED`. لا ننقل نتائج merge candidate `ba2038037f4d34f15c858869eb6bb70e28d25ff3` إلى SHA الدمج.
- تعذر تشغيل الاختبارات محلياً في بيئة المراجعة بسبب فشل DNS عند استنساخ GitHub؛ لم يُدّع تنفيذ محلي.

### 2. إصلاحات Android بعد الدمج

| ID | الحالة على `main` | الدليل وحدوده |
|---|---|---|
| AND-PORT-01 | `MERGED — VERIFIED ON PRE-MERGE CANDIDATE` | PR #100، اختيار المنفذ الفعلي واختبار تعارض المنفذ مع health/session. |
| AND-LIFE-01 | `MERGED — VERIFIED ON PRE-MERGE CANDIDATE` | اختبار بقاء الأصول سليمة مع Activity recreation وإعادة التشغيل البارد على محاكي CI. |
| AND-HOST-DRAIN-ORDER-01 | `MERGED — VERIFIED ON PRE-MERGE CANDIDATE` | اختبار ترتيب إغلاق المحرك وتصريف HTTP؛ إصلاح PR #101 موجود ضمن سلسلة #100. |
| AND-DEVICE-01 | `NOT TESTED` | لا يوجد اختبار هاتف Android فعلي. |

نتائج PR #100 السابقة: Python 3.11/3.12 (550 اختباراً لكل بيئة بحسب سجل PR)، Browser، وAndroid instrumentation `OK (3 tests)` على merge candidate فقط. لا تعني هذه النتائج أن SHA الدمج أُعيد اختباره، ولا أنها مراجعة بشرية مستقلة أو اعتماد إصدار.

### 3. HTTP / Content-Length

- `HTTP-CL-01`: الإصلاح موجود بالفعل في `main` ضمن `educational_arrows/server.py`، blob `5790b81441386b53ad40a4d0c687440df4876c0a`.
- التنفيذ يتحقق من صيغة الأرقام، يزيل الأصفار البادئة، ويقارن النص العشري بحد `MAX_REQUEST_BYTES` قبل `int()`؛ فلا يمرر مدخلاً ضخماً إلى التحويل.
- `tests/test_http_handler.py`، blob `27c74171b873ccf280b4a2da7d1a50714eb8e529`، يتضمن اختبار 5,000 رقم واختبار استمرار الخادم بعد الطلب المرفوض، إضافة إلى حدود الحجم وHost/Origin ورمز الجلسة.
- PR #47 لا يحمل إصلاحاً إنتاجياً مفقوداً بالنسبة إلى هذه الحالة. فرعه متأخر 92 التزاماً عن `main`، وفروقه تشمل خمسة Workflows إلى جانب HTTP؛ لا يوصى بدمجه. إعادة اختبار مجموعة HTTP على SHA `b1534ed...` ما زالت `NOT TESTED`.

### 4. FUNC-01 / Syzygy / MultiPV

- التنفيذ الحالي في `pychess_engine/syzygy.py` يستعمل `probe_dtz()` لكل مرشح جذر، ويعالج حالة Rule-50 والادعاء الاختياري والتعادل التلقائي، مع تجاوز root probe عند MultiPV.
- PR #98 كان يعلن اختباراً فقط لكن ملفاته تضمنت README وسياسة التطوير. المقارنة مع `main` أثبتت أن محتوى الوثيقتين موجود أصلاً بنفس Git blob؛ لم تكن هناك حاجة لإعادة إدخالهما.
- أُعيد تأسيس الفرع الحالي للطلب نفسه من SHA `b1534ed...`، مع الاحتفاظ بملف الاختبار فقط:
  - PR #98 HEAD الحالي بعد إعادة التأسيس: `5674a55d3b728b322363c2248ecd6ed65e2e61ea`.
  - Base الحالي: `b1534ed37a1799b46d2f7a8514f8a1432d485add`.
  - الملفات المتغيرة: `tests/test_syzygy.py` فقط.
- متجه DTZ الممرر إلى fake reader اصطناعي عمداً. مرجع Lichess الثابت `66cf731a6cb9e39f039499a2c0aa2b3c05b7b24d` يؤكد فئة الجذر `blessed-loss` وترتيب أول نقلتين `d7d8n` و`b7a5`، لكنه لا ينشر DTZ لكل النقلات العشر. لم يُحتفظ باستجابة API خام سليمة مع SHA-256؛ لذلك لا تصف هذه القيم بأنها بيانات Lichess.
- الاختبار الجديد يزيد تغطية الانتقالات القانونية وعدادات FEN وتحويل Rule-50 ومسار MultiPV، لكنه لا يثبت وحده عيباً إنتاجياً ولا يثبت تكامل 5 قطع بملفات `.rtbw/.rtbz` حقيقية.
- تشغيلات PR #98 بعد إعادة التأسيس: Python/Browser run `52985493659` وAndroid run `52985493656`. عند آخر فحص نجح `unittest discover` على Python 3.11، واجتاز Android build وفحص 16 KiB ورفع APK، بينما كانت Python 3.12 وAndroid instrumentation لا تزالان قيد التنفيذ. لا تعلن اكتمال PASS قبل نتيجة التشغيل النهائية.

### 5. مراجعة Workflows والقياسات

- قواعد القياسات الحالية في `main` لا تشغّل Fastchess أو SPRT أو معايرة الخصوم تلقائياً في فحوص PR العادية.
- `educational-arrows-mvp.yml` الحالي لا يحتوي خطوات TT/SEE benchmark.
- `engine-ab-benchmark.yml` و`opponent-strength-tuning.yml` غير موجودين على `main`.
- `opponent-strength-calibration.yml` يعمل عبر `workflow_dispatch` فقط، ويشترط المالك، ومرجع `main`، وعبارة تفويض صريحة، ونطاقاً وSHA مطابقين، ويرفض إعادة تشغيل المحاولة.
- `search-depth-benchmark.yml` يحتفظ بالتحقق الوظيفي، بينما وظائف القياس داخله مقفلة بـ`if: false`.
- لم تُشغّل مباريات أو Fastchess أو Benchmark أو SPRT أو Elo خلال هذا التحديث.

### 6. Issue #43 — حماية main

Ruleset `30610450` (`Protect main - Issue 43`) نشط على `refs/heads/main` ويحتوي:
- PR-only، وSquash فقط.
- الفحوص المطلوبة بالضبط: `Validate Python 3.11`، `Validate Python 3.12`، `Browser integration and evidence (Python 3.12)`، `Build PyChess APK and test on Android emulator`.
- `strict_required_status_checks_policy=true`، أي اشتراط تحديث الفرع.
- حل تعليقات المراجعة، ومنع حذف الفرع وForce Push.
- صفر موافقات بشرية مطلوبة، ولا يوجد bypass actor، و`current_user_can_bypass=never`.

هذا متوافق مع مشروع يديره مالك واحد ولا يفرض مراجعاً ثانياً غير متاح. لم تُعدّل الحماية أو الصلاحيات. واجهة Branch Protection التقليدية رفضت القراءة بصلاحية 403؛ اعتمد الحكم على قراءة Ruleset النشط نفسه.

### 7. قرارات الفرز لأهم PRs المفتوحة

| PR | المقارنة الحالية/مضمون التغيير | القرار |
|---|---|---|
| #98 | أُعيد تأسيسه على `b1534ed...`، اختبار Syzygy واحد فقط؛ CI قيد التنفيذ عند آخر فحص. | `HOLD` حتى اكتمال كل الفحوص ومراجعة الاختبار؛ لا دمج تلقائي. |
| #47 | إصلاح Content-Length موجود في main؛ الفرع متأخر 92، ويغيّر خمسة Workflows إضافية. | لا يدمج كحزمة؛ الإصلاح متجاوز في main. |
| #50 | متأخر 80؛ تحديث Actions في Android مع حذف Workflows قديمة من فرع تاريخي، بما لا يطابق الوصف المحدود. | `HOLD`؛ يستخرج تحديث Android وحده بعد فحص التوافق، ولا يدمج الفرع الحالي. |
| #66 | اختبار TT/PV مع حذف Workflowين قديمين؛ Base تاريخي. | `HOLD`؛ يُراجع تداخل الاختبارات مع #69 ويُستخرج الاختبار فقط عند الحاجة. |
| #69 | اختبار TT/PV وتعديلات Workflows؛ متأخر 18 عن main، ولا يوجد دليل CI نهائي على HEAD الحالي. | `HOLD`؛ لا يدمج كحزمة. |
| #70 | SEARCH-01 (تمرير `searchmoves=None`) موجود بالفعل في server الحالي؛ حواجز WebView الحالية أوسع من نسخة الفرع؛ تحسين الشرح للترقية/التبييت يحتاج إثبات مخرجات. | `HOLD`؛ لا تُنقل إلا فجوة شرح مثبتة في اختبار مستقل. |
| #73 | يغيّر HCE وثوابت حد التقييم ويضيف أداة/اختبارات قياس؛ لا دليل مستقل على تحسن المنتج ويتداخل مع #52. | `HOLD`؛ لا تغيير قوة أو تشغيل قياس. |
| #74 | حزمة SEARCH-61 واسعة (110 التزامات، 53 ملفاً) تتضمن Fastchess/SPRT وأدلة تشغيل؛ التقرير نفسه يصفها BLOCKED. | `HOLD/BLOCKED`؛ لا تشغيل أو دمج. |
| #81 | حوكمة تشغيل TT/SEE؛ 76 التزاماً و13 ملفاً، Base أقدم من main؛ لا قياس مصرح به. | `HOLD` حتى إعادة تقييم الحاجة والأساس والفحوص. |
| #43 | Issue وليس PR؛ قواعد الحماية النشطة أعلاه تحقق متطلباته العملية. | `PASS` للإعداد الحالي؛ لا تعديل. |

ملاحظات إضافية على قائمة الـ31 PR المفتوحة: #52 يتداخل موضوعياً مع تجربة HCE في #73؛ #10 يتصل بتاريخ التكرار وTT لكن جزءاً من بنية `rep_context` موجود في `main` حالياً؛ #14/#6/#7/#5 فروع مبكرة تشمل أجزاء من قيود UCI وEvalFile وSyzygy وAndroid التي وصلت لاحقاً إلى main، ولا يجوز دمجها بصورتها التاريخية. PR #27 حل دورة إغلاق Android التاريخي متجاوز بإصلاحات #95/#100. بقية الطلبات #13/#24/#31/#49/#62 توثيق أو مراجعة، #29 واجهة إشعارات، #34 قياس/Telemetry، و#35/#37/#38/#45/#46/#60/#68/#71 أعمال قياس/معايرة أو ضبط تفويض؛ جميعها تحتاج فرزاً على محتواها ورؤوسها الحالية، ولا تعتبر معتمدة لمجرد بقائها مفتوحة.

### 8. الخلاصة والقرار

- لم يثبت من فحص الشفرة الحالية عيب إنتاجي جديد يبرر تغييراً في المحرك أو Android أو HTTP ضمن النطاق الذي أُعيد فحصه.
- الإصلاح المؤكد المتبقي من قائمة الأولويات هو أن إصلاح HTTP-CL-01 واصلاحات Android موجودة على main، لكن اختبارات ما بعد الدمج على SHA الحالي لم تُنفذ.
- الفرع الوحيد الذي جرى تحديثه هو فرع PR #98؛ لا تعديل على main، ولا دمج أو إغلاق PR، ولا حذف فروع أو أدلة، ولا تغيير حماية.
- حالة إصدار v1.0 تبقى `HOLD`: جهاز فعلي، تدقيق توزيع/تراخيص، توقيع Release، وفحص الشرح الفعلي على SHA معتمد تبقى بوابات منفصلة.


### تحديث نتائج CI لفرع PR #98 — 31 ديسمبر 2026

تم تحديث الحالة بعد اكتمال تشغيل Python/Browser:
- Run [52985493659](https://github.com/abac332211-droid/PyChess/actions/runs/52985493659) اكتمل `success` على HEAD `5674a55d3b728b322363c2248ecd6ed65e2e61ea`. نجحت وظائف Python 3.11 وPython 3.12 وBrowser integration/evidence. Artifact دليل المتصفح: `18339131070`.
- Run [52985493656](https://github.com/abac332211-droid/PyChess/actions/runs/52985493656) ما زال `in_progress`. APK debug بُني وفحص 16 KiB نجح ورُفع Artifact `18337927287`؛ لكن Android instrumentation ما زال جارياً عند آخر قراءة. لذلك بوابة Android للـPR = `HOLD / NOT COMPLETE`.
- يبقى هذا التحقق متعلقاً بـPR merge candidate على HEAD الحالي للفرع، لا تشغيل `push` على SHA `main` منفرداً. فحوص ما بعد الدمج على `b1534ed...` ما زالت `NOT TESTED`.


### تصحيح نتيجة EXPLAIN-01 بعد فحص المصدر والاختبارات على main

- `educational_arrows/explain.py` في main، blob `096646cd8421e2fb3f481745892a0e264bde5473`، يتضمن بالفعل `castling_rook` و`expected_piece`، ويتابع نقل القلعة بعد التبييت وهوية القطعة الناتجة عن الترقية. كما يضيف أسباباً صريحة للتبييت والترقية.
- `tests/test_educational_arrows.py`، blob `e7b537888773b5874ce649c04c278bea1715bff0`، يحتوي اختبارات مباشرة لتتبّع القلعة والقطعة المرقاة، واختبارات شرح التبييت للألوان والاتجاهات الأربعة.
- النتيجة: لا يوجد عيب EXPLAIN-01 نشط مثبت في هذه الجزئية على main. التحسينات الوظيفية ذات الصلة في PR #70 متجاوزة بالفعل؛ يبقى PR #70 فرعاً تاريخياً مختلط النطاق ولا يوصى بدمجه.


### النتائج الرقمية الخام لتشغيل PR #98

من سجلات الوظائف للـRun `52985493659`، على HEAD `5674a55d3b728b322363c2248ecd6ed65e2e61ea`:

| الأمر/المرحلة | Python 3.11 | Python 3.12 |
|---|---:|---:|
| unittest/selftest log | `Ran 551 tests` | `Ran 551 tests` |
| executed / skipped / failures / errors | `551 / 0 / 0 / 0` | `551 / 0 / 0 / 0` |
| evaluation | `22/22 PASS` | `22/22 PASS` |
| Zobrist | `145 checks PASS` | `145 checks PASS` |
| perft | كل الحالات المسجلة `OK` | كل الحالات المسجلة `OK` |

عينات perft من السجل الخام: البداية `20, 400, 8902, 197281` للأعماق 1–4؛ ومجموعة Kiwipete `48, 2039, 97862` للأعماق 1–3؛ وبقية وضعيات الاختبار المسجلة أيضاً انتهت `OK`.

Browser job `164056463904`: اكتمل `success`؛ أمر التكامل الفعلي شغّل UCI وHTTP وPlaywright، واحتوى الأثر `javascript_errors: []` و`[browser-evidence] integration passed`.

ملاحظة السجل: ظهر تحذير Node `DEP0169 url.parse()` أثناء تثبيت/تشغيل Playwright، لكن الوظيفة اكتملت بنجاح ولا توجد أخطاء JavaScript في دليل المتصفح. لم يُعامل التحذير كعيب منتج مثبت.

Android job `164054858898` لا يزال قيد التنفيذ، والخطوة الوحيدة النشطة هي `Run instrumentation test on Android emulator`. لا ترفع حالة PR #98 إلى PASS الكلي قبل نجاح هذه الخطوة.


### نتيجة المراجعة والدمج — PR #98، 31 ديسمبر 2026

أُعيد فحص PR #98 على الحالة الحية قبل الدمج:
- HEAD الدقيق: `5674a55d3b728b322363c2248ecd6ed65e2e61ea`؛ Base: `b1534ed37a1799b46d2f7a8514f8a1432d485add`.
- PR غير Draft، وGitHub أظهر `mergeable=true` و`mergeable_state=clean`، وملف واحد فقط `tests/test_syzygy.py` (+100 سطر، بلا حذف أو تغيير إنتاجي).
- فحوص Python 3.11 وPython 3.12 وBrowser integration وAndroid emulator كلها انتهت `success` على HEAD نفسه. Android instrumentation وفحص 16 KiB ورفع التقارير كلها نجحت.
- Artifact تقارير Android: `18340275281`؛ APK: `18337927287`.
- وصف PR يصرح بوضوح أن متجه DTZ اصطناعي، وأن مرجع Lichess المثبت يدعم تصنيف الجذر وأول نقلتين فقط. لا ادعاء ببيانات DTZ خارجية كاملة.
- ملاحظة غير حاجبة: تحقق MultiPV=2 يثبت تجاوز root probe ووجود أفضل نقلة قانونية وPV غير فارغ، ولا يثبت عدد خطوط MultiPV أو تطابق بداية PV مع best move. هذا ليس شرطاً معلناً لهذا الاختبار ولا يفرض ترتيب Lichess.

**القرار: MERGED** بطريقة Squash، مع تثبيت الرأس المتوقع لمنع دمج رأس متغير.
- Merge commit: `1859a9f85f437dfb3a51e2f7c5781edabfbbb83e`.
- تحقق GitHub بعد العملية: PR #98 مغلق و`merged=true`، ورأس `main` الحالي يساوي Merge commit أعلاه.
- لم تظهر حتى لحظة التحقق تشغيلات `push` أو Check Runs على Merge commit الجديد؛ لذا تحقق ما بعد الدمج على SHA `1859a9f...` = `NOT TESTED` حتى الآن. نجاح الفحوص الأربعة على رأس PR قبل الدمج مثبت ولا يُعاد وصفه كتشغيل post-merge.
