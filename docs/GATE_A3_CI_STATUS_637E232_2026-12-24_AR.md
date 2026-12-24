# لقطة نتائج CI — رأس PR #71: 637e232
**التاريخ:** 2026-12-24
**المستودع:** abac332211-droid/PyChess
**فرع التوثيق:** review/engineering-plan-v2
**رأس الفرع قبل الإضافة:** ebc38fbcf34f2a072ec08177eee32020f7e92fbd
**رأس PR #71:** 637e232c9f4e694d45f5fe50290c10b5bb0adb05
**رأس main:** 93b708047d84b58118b005876bbdef5f407c919a

## 1. ملخص الحالة

PR #71 ما زال مفتوحاً وDraft. حالة GitHub mergeable=true لا تعني اجتياز شروط CI أو قبول أمني. لم يُدمج PR، وmain لم يتغير.

في اللقطة الحالية:
- Python 3.12 في Educational: PASS؛ 496 اختباراً ناجحاً، ومنها اختبار No-op policy الجديد، مع نجاح selftest وperft.
- Python 3.11 في Educational: unittest PASS؛ selftest كان ما يزال in_progress في آخر قراءة، وperft لم يبدأ.
- Search/Quiescence: unittest على Python 3.11 و3.12 PASS؛ selftest في كلتا الوظيفتين كان in_progress وperft pending. وظائف القياس المنفصلة انتهت success على مستوى الوظيفة، لكن خطوات benchmark الفعلية كانت skipped.
- Android: خطوات مطابقة web assets، بناء APK وtest APK، محاذاة 16KiB، حساب checksum، ورفع APK كلها PASS؛ instrumentation كان in_progress، فلا توجد نتيجة Android نهائية.
- Workflows Engine A/B وCalibration وTuning الثلاثة انتهت completed/skipped، ولم تنفذ وظائف المباريات أو القياس.

لا يوجد في هذه اللقطة دليل على Benchmark أو مباراة منفذة.

## 2. الدليل التفصيلي

### 2.1 Educational — Python 3.12

Run: 51500830250
https://github.com/abac332211-droid/PyChess/actions/runs/51500830250

Job: Validate Python 3.12
- Run unittest suite: success.
- Run engine selftest: success.
- Run perft suite: success.
- TT history benchmark: skipped.
- SEE capture-ordering benchmark: skipped.

تم فحص log الوظيفة مباشرة، ويحتوي:
- test_disabled_match_workflows_are_noop_pull_request_checks ... ok
- test_sensitive_workflows_are_not_manually_dispatchable ... ok
- test_all_sensitive_workflow_steps_fail_closed ... ok
- Ran 496 tests
- OK

هذا يثبت أن اختبار السياسة الجديد نجح على Python 3.12 في هذه الوظيفة، وليس مجرد أن job ظهر success.

### 2.2 Educational — Python 3.11

نفس التشغيل 51500830250:
- Run unittest suite: success.
- Run engine selftest: in_progress في آخر قراءة.
- Run perft suite: pending.
- خطوتا TT history وSEE: skipped.

إذن اختبار Python 3.11 الوظيفي ناجح، لكن job كله لم يصدر conclusion نهائياً عند آخر فحص.

### 2.3 Search / Quiescence

Run: 51500830413
https://github.com/abac332211-droid/PyChess/actions/runs/51500830413

- Functional tests (Python 3.11): unittest success؛ selftest in_progress؛ perft pending.
- Functional tests (Python 3.12): unittest success؛ selftest in_progress؛ perft pending.
- وظائف Quiescence generation وQuiescence-only وFull-search depths 5 و6 و7 و8 ظهرت success على مستوى job.

**تمييز ضروري:** سجل الخطوات يظهر أن أوامر تنفيذ القياس الفعلية كانت skipped، ومنها:
- Run paired fixed-depth quiescence generation A/B
- Run fair Quiescence microbenchmark
- Run paired single-PV Legacy versus Reused trials

نجاح job هنا لا يعني أن قياس الأداء نُفذ. بعض وظائف upload/tally نجحت رغم عدم وجود ملفات قياس فعلية؛ لا تُستخدم كدليل أداء أو مقارنة محرك.

### 2.4 Workflows القياس الثلاثة — No-op

- Engine A/B: Run 51500830377 — completed / skipped.
  https://github.com/abac332211-droid/PyChess/actions/runs/51500830377
- Opponent calibration: Run 51500830473 — completed / skipped.
  https://github.com/abac332211-droid/PyChess/actions/runs/51500830473
- Opponent tuning: Run 51500830322 — completed / skipped.
  https://github.com/abac332211-droid/PyChess/actions/runs/51500830322

قراءة Jobs أكدت أن كل الوظائف ذات الصلة skipped. هذا هو السلوك المقصود من تعديل PR #71، ولا يوجد دليل على تشغيل مباريات أو معايرة.

### 2.5 Android

Run: 51500830338
https://github.com/abac332211-droid/PyChess/actions/runs/51500830338

الخطوات التالية انتهت success:
- Verify embedded Android web assets match the PWA.
- Build debug APK and Android test APK.
- Verify 16 KiB alignment of native Android libraries.
- Calculate APK checksum.
- Upload installable APK.

Artifact الذي ظهر في قائمة artifacts:
- ID: 17732638088
- الاسم: pychess-android-debug-e02da73912ea1e77a49069b3d3358a4f6f65936a
- الحجم: 31,682,302 bytes
- expired=false وقت الفحص.

لكن خطوة Run instrumentation test on Android emulator كانت in_progress، وخطوة رفع تقارير instrumentation pending. لذلك:
- Android APK build/alignment/upload: PASS على رأس PR المحدد.
- Android instrumentation: NOT VERIFIED / IN PROGRESS.
- Android release acceptance: NOT VERIFIED.

لا يجوز مساواة نجاح بناء APK بنجاح تشغيل التطبيق أو اختبار Instrumentation أو الإصدار.

## 3. التغيير البرمجي ذي الصلة

على فرع PR #71 فقط:
1. 31d6baec...: حذف workflow_dispatch من educational-arrows-mvp.yml.
2. 79c681e...: تحويل engine-ab/calibration/tuning إلى pull_request-only no-op jobs مع if:false على كل الوظائف؛ أزيلت حالة on الفارغة.
3. 637e232...: إضافة اختبار ثابت test_disabled_match_workflows_are_noop_pull_request_checks.

التحقق الساكن بعد التعديل أكد:
- Educational بقي فيه push وpull_request، دون workflow_dispatch.
- TT/SEE بقيتا if:false.
- Workflows الثلاثة أصبحت PR-only، بلا push/dispatch، وكل وظائفها if:false.
- اختبار Python 3.12 أكد عمل العقد الجديد، ونجح في سجل 496 اختباراً.

## 4. حالة Gate A3

| الشرط | التصنيف |
|---|---|
| اختبار No-op policy على Python 3.12 | PASS |
| Educational unittest Python 3.12 + selftest + perft | PASS |
| Educational unittest Python 3.11 | PASS؛ job غير نهائي |
| Search unittest Python 3.11 و3.12 | PASS؛ selftest/perft غير نهائيين |
| Workflows القياس الثلاثة | PASS كـNo-op؛ jobs skipped |
| عدم تنفيذ Benchmark/مباراة في هذه الجولة | PASS وفق الخطوات المسجلة skipped |
| Browser integration | NOT VERIFIED / لم تصدر نتيجة نهائية |
| Android APK build + 16KiB + upload | PASS |
| Android instrumentation | IN PROGRESS / NOT VERIFIED |
| حماية مسارات Benchmark في main | FAIL؛ main لم يتغير |
| حماية الفروع الإحدى عشرة وworkflow_dispatch فيها | FAIL / تحتاج PRs منفصلة |
| Branch Protection وEnvironments وصلاحيات bypass | NOT VERIFIED |
| Composite Actions والمصادر الخارجية والاستدعاءات غير المباشرة | NOT VERIFIED |
| Gate A3 | FAIL / HOLD |

## 5. القرار

**Gate A3 = FAIL / HOLD.** لا تغلق البوابة ولا تبدأ Gate B.

السبب ليس تعثر اختبار Python 3.12؛ ذلك المسار اجتاز الاختبارات. الموانع المتبقية هي:
- main لا يزال يحتوي المسارات الحساسة التي لم تُدمج معالجتها.
- نسخ Workflows في الفروع الأخرى لم تُؤمّن بعد.
- Android instrumentation وBrowser integration ونتائج Python 3.11 النهائية لم تكن مكتملة في آخر لقطة.
- الضوابط الإدارية والتدقيق الخارجي غير مكتملين.

## 6. حدود التنفيذ

تمت التغييرات البرمجية على فرع PR #71 فقط، والتوثيق على فرع review فقط. لم يتغير main، ولم يُدمج PR، ولم تتغير الحماية أو الصلاحيات. لم يتم تشغيل Stockfish أو Fastchess أو أي Benchmark أو مباراة أو معايرة. كل نتائج CI أعلاه مقيدة بالرؤوس والتشغيلات المذكورة.
