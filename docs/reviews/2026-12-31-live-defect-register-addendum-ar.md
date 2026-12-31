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
