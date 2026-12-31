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
**Base/main عند الفحص:** `fd94b9ce69567897514a728f427fea5f2d8b899c`  
**HEAD الفعلي للفرع وPR عند إعادة الجلب:** `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`  
**حالة PR:** مفتوح وغير مدمج.  
**حالة main:** لم يتغير في هذه المتابعة.

> **تنبيه تطابق المصدر:** وصف PR #100 ما زال يذكر `24c9986a5e6e884ac9d623492c7bd86763f45979` بوصفه HEAD نهائياً، بينما GitHub branch ref وبيانات PR الحية يعيدان `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`. يجب تصحيح الوصف أو تفسير هذه الفجوة قبل اعتماد أي ادعاء نهائي. لا تُنسب نتائج SHA 24c إلى e96.

### AND-PORT-01 — المنفذ الثابت مقابل المنفذ الفعلي

- **التصنيف السابق:** عيب تصميم/مصدر مؤكد؛ Java كان يفترض المنفذ الثابت 18765 بينما Python host يعيد منفذ الربط الفعلي.
- **الإصلاح المرشح في PR #100:** الربط بمنفذ يخصصه النظام (`port=0`)، وتمرير عنوان loopback الفعلي إلى WebView وإعادة المحاولة، والتحقق من URL والجلسة، واختبار حجز المنفذ التاريخي وإثبات اختيار منفذ آخر.
- **الحالة:** `FIXED — VALIDATION PENDING` على HEAD `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`.
- **دليل CI الحي:** Workflow `educational-arrows-mvp`، run [52979246696](https://github.com/abac332211-droid/PyChess/actions/runs/52979246696)، نتيجته Success على HEAD الحالي.
- **المتبقي:** توثيق نتيجة Android instrumentation على SHA الحالي نفسه. نجاح Python/Browser وحده لا يغلق اختبار Android.

### AND-LIFE-01 — نشر أصول الويب أثناء إعادة إنشاء Activity

- **التصنيف السابق:** سباق مشروط محتمل بين نسخ الأصول وطلبات WebView أثناء إعادة إنشاء Activity.
- **الإصلاح المرشح في PR #100:** نسخ إلى staging، التحقق من SHA-256 والملفات المطلوبة، نشر مجلد content-addressed ذرياً، تثبيت جذر الأصول طوال الجلسة، واختبارات قراءة متزامنة مع Activity recreation والتحقق من hashes.
- **الحالة:** `FIXED — VALIDATION PENDING` على HEAD `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`.
- **دليل CI الحي:** Workflow `educational-arrows-mvp` run [52979246696](https://github.com/abac332211-droid/PyChess/actions/runs/52979246696) Success.
- **المتبقي:** تقرير Android instrumentation على الرأس نفسه، بما يشمل اختبار اكتمال الأصول أثناء إعادة الإنشاء وإعادة التشغيل البارد.

### AND-HOST-DRAIN-ORDER-01 — ترتيب إغلاق المحرك وتصريف HTTP

- **التصنيف:** عيب مؤكد أعيد كشفه أثناء إصلاح تصريف معالجات HTTP؛ كان إغلاق الخادم ينتظر معالجاً ينتظر بدوره نتيجة UCI لا يحررها إلا إغلاق المحرك.
- **الإصلاح:** PR [#101](https://github.com/abac332211-droid/PyChess/pull/101) غيّر الترتيب إلى إيقاف استقبال الطلبات، ثم إغلاق المحرك لتحرير المعالجات، ثم تصريف المعالجات المقبولة عبر `server_close()`. أُدرج PR #101 في فرع PR #100.
- **اختبار الانحدار:** اختبار ترتيب الأحداث يثبت `engine-close` قبل دخول `server_close`، وأن الإغلاق لا يعود قبل انتهاء المعالج المقبول.
- **الحالة:** الإصلاح موجود في سلسلة PR #100، لكن الإغلاق النهائي مشروط باجتياز CI على HEAD الحالي `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef`.
- **ملاحظة:** فشل SIGTERM السابق في مسار سطح المكتب كان عيب ترتيب إغلاق منفصلاً؛ لا تخلط اختبار سطح المكتب باختبارات Android lifecycle.

### حالة التشغيلات على HEAD الحالي

| Workflow | Run | الحالة عند آخر قراءة | الاستنتاج |
|---|---:|---|---|
| educational-arrows-mvp | [52979246696](https://github.com/abac332211-droid/PyChess/actions/runs/52979246696) | Success | دليل Python/Browser على HEAD الحالي فقط |
| Android APK and emulator validation | [52979246703](https://github.com/abac332211-droid/PyChess/actions/runs/52979246703) | In progress | لا PASS نهائي لـ Android بعد |

**الهاتف الفعلي:** `NOT TESTED`. هذه المتابعة لا تتضمن جهاز Android حقيقياً؛ أي نجاح instrumentation هنا يخص محاكي GitHub Actions فقط.

**قرار PR #100 عند هذه اللقطة:** `HOLD` حتى اكتمال Android workflow على SHA الحالي، ومراجعة تقرير instrumentation وArtifacts، وتصحيح HEAD المعلن في وصف PR ليتطابق مع GitHub.


---

## تحديث الحالة والتحقق النهائي — 31 ديسمبر 2026

هذا القسم يحل محل حالة HOLD السابقة في هذا الملحق بعد إعادة جلب GitHub والتحقق من اكتمال التشغيلين.

- **PR #100:** مفتوح، غير مدمج، غير Draft، وGitHub يعرض `mergeable=true`.
- **PR HEAD:** `e96dd14a6491a9e6fd2b0d8dbbf88c4be6ceedef` على الفرع `fix/android-port-life-2026-12-31`.
- **Base/main عند التشغيل:** `fd94b9ce69567897514a728f427fea5f2d8b899c`.
- **Merge candidate الذي اختبرته CI:** `ba2038037f4d34f15c858869eb6bb70e28d25ff3`، أي دمج PR HEAD أعلاه مع Base المذكور. لا نخلط بين هذا SHA وPR HEAD.

### الأدلة المكتملة

- [Python + Browser run 52979246696](https://github.com/abac332211-droid/PyChess/actions/runs/52979246696): Success. Python 3.11 و3.12؛ 550 اختباراً في كل منهما، دون skipped أو failures أو errors؛ selftest؛ Verify (Eval 22/22 وZobrist 145)؛ Perft؛ Browser/Playwright integration.
- [Android run 52979246703](https://github.com/abac332211-droid/PyChess/actions/runs/52979246703): Success. checkout على merge candidate نفسه؛ بناء APK وAndroid test APK؛ فحص 16 KiB (84 مكتبة native مصطفّة و42 مكتبة 64-bit ذات PT_LOAD متوافق)؛ instrumentation `OK (3 tests)`.
- اختبارات Android الثلاثة: `launchesArabicBoardAndRunsEmbeddedEngine`, `versionedAssetsRemainCompleteDuringActivityRecreation`, `embeddedHostSurvivesBackgroundForegroundAndColdActivityRestart`.
- Artifacts: Android instrumentation report [18337377541](https://github.com/abac332211-droid/PyChess/actions/runs/52979246703)، APK [18336086012](https://github.com/abac332211-droid/PyChess/actions/runs/52979246703)، Browser evidence [18335118366](https://github.com/abac332211-droid/PyChess/actions/runs/52979246696).

### إعادة تصنيف العيوب

| ID | الحالة الحالية | حدود الإثبات |
|---|---|---|
| AND-PORT-01 | `CLOSED — VERIFIED` على PR candidate | اختبار المنفذ المشغول، اختيار منفذ بديل، ومصادقة جلسة health ضمن Android instrumentation. |
| AND-LIFE-01 | `CLOSED — VERIFIED` على PR candidate | اختبار اكتمال الأصول مع Activity recreation وإعادة التشغيل البارد ضمن المحاكي. |
| AND-HOST-DRAIN-ORDER-01 | `CLOSED — VERIFIED` على PR candidate | اختبار ترتيب إغلاق المحرك وتصريف معالجات HTTP ضمن Python suite على merge candidate. |

**حدود مهمة:** الاختبارات تثبت PR candidate/merge candidate في CI، ولا تعني أن التغييرات دخلت `main`. الهاتف الفعلي `NOT TESTED`. ولا تعني هذه النتيجة اكتمال بوابات إصدار v1.0 القانونية أو التوقيع أو معايرة المستويات أو المراجعة البشرية للتفسيرات.

**القرار:** `PASS — READY TO MERGE` لطلب PR #100 من الناحية الفنية، مع بقاء الهاتف الفعلي وبوابات v1.0 خارج نطاق هذا PR. لم يحدث دمج أو تعديل على main ضمن هذا التحديث.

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
