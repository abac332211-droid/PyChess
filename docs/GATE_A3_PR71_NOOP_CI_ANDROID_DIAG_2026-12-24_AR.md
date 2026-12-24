# تقرير متابعة PR #71 وتشخيص Android — Gate A3
**التاريخ:** 2026-12-24 (UTC)
**المستودع:** abac332211-droid/PyChess
**فرع التقرير:** review/engineering-plan-v2
**رأس التقرير السابق:** 0fd77b60c1c73272e2d964976a9ea341cb0d6ca5
**رأس main المعاد التحقق منه:** 93b708047d84b58118b005876bbdef5f407c919a

## 1. رؤوس الفروع وقرار PR

- PR #71 ما زال open / Draft / mergeable=true عند القراءة الأخيرة.
- فرع PR: security/workflow-execution-hardening-2026-12-23
- الرأس الحالي: 637e232c9f4e694d45f5fe50290c10b5bb0adb05
- main ما زال عند 93b708047d84b58118b005876bbdef5f407c919a.
- لم يُدمج PR #71؛ لا يدل mergeable=true على اجتياز CI أو الموافقة الأمنية.

## 2. تصحيحات PR #71 المنفذة

### 2.1 إزالة المشغّل اليدوي من Educational

Commit: 31d6baec85d1ff28ca151137f0d9c9c698d85185
- حذف workflow_dispatch من .github/workflows/educational-arrows-mvp.yml فقط.
- أبقى push وpull_request.
- أبقى TT history benchmark وSEE capture-ordering benchmark مقفلين بـif: false.
- حافظ على unittest وcompile وselftest وverify وperft وBrowser integration.

### 2.2 تحويل ثلاثة Workflows معطلة إلى No-op PR checks صالحة

Commit: 79c681e089f024e5303d7c624605a7023b1c9a42
- engine-ab-benchmark.yml: pull_request إلى main فقط، وbenchmark job كله if: false.
- opponent-strength-calibration.yml: pull_request إلى main فقط، والوظيفتان calibration وfull-matrix كلتاهما if: false.
- opponent-strength-tuning.yml: pull_request إلى main فقط، والوظائف level-2-exploration وmanual-exploration وindependent-confirmation كلها if: false.

هذا أزال حالة event block الفارغ on: التي تركتها إزالة الأحداث السابقة، والتي ارتبطت بثلاث Push runs فاشلة بلا Jobs. لم يُعد push أو workflow_dispatch إلى هذه الملفات، ولم يُسمح لأي وظيفة Benchmark بالعمل.

### 2.3 إضافة عقد اختبار ثابت

Commit: 637e232c9f4e694d45f5fe50290c10b5bb0adb05
أضيف الاختبار test_disabled_match_workflows_are_noop_pull_request_checks إلى tests/test_workflow_execution_safety.py. يفرض على Workflows الثلاثة:
- وجود pull_request.
- غياب push وworkflow_dispatch.
- وجود وظائف صريحة.
- وجود if: false على كل وظيفة.

الغرض هو جعل التعطيل الآمن شرطاً اختبارياً مستقبلياً، وليس مجرد إعداد قابل للحذف دون فشل الاختبارات.

## 3. CI على الرأس 637e232 — اللقطة المقروءة

| التشغيل | Run ID | الحالة وقت القراءة | التفسير |
|---|---:|---|---|
| Engine A/B | 51500830377 | completed / skipped | Job القياس معطل ولم ينفذ. |
| Opponent calibration | 51500830473 | completed / skipped | الوظيفتان معطلتان ولم تنفذا. |
| Opponent tuning | 51500830322 | completed / skipped | الوظائف الثلاث معطلة ولم تنفذ. |
| Search / Quiescence | 51500830413 | in_progress | وظائف القياس المكتملة حتى اللقطة كانت skipped؛ اختبارات Python كانت قيد التنفيذ. |
| Educational arrows | 51500830250 | in_progress | unittest على Python 3.11 و3.12 قيد التنفيذ؛ خطوة TT-history skipped. |
| Android | 51500830338 | in_progress | وظيفة بناء APK والمحاكي لم تصدر conclusion نهائياً. |

روابط التشغيل:
- https://github.com/abac332211-droid/PyChess/actions/runs/51500830377
- https://github.com/abac332211-droid/PyChess/actions/runs/51500830473
- https://github.com/abac332211-droid/PyChess/actions/runs/51500830322
- https://github.com/abac332211-droid/PyChess/actions/runs/51500830413
- https://github.com/abac332211-droid/PyChess/actions/runs/51500830250
- https://github.com/abac332211-droid/PyChess/actions/runs/51500830338

في لقطة check-runs للرأس 637e232 كان 17 check إجمالاً؛ 6 وظائف قياس انتهت skipped، و6 وظائف قياس/تجهيز انتهت success في Search/Quiescence، بينما اختبارات Python وAndroid كانت قيد التنفيذ. لم تظهر check failures في تلك اللقطة. لا تُحسب skipped على أنها Benchmark ناجح أو قياس منفذ.

## 4. التشخيص الجنائي لفشل Android السابق

تم فحص artifact التشخيصي من التشغيل السابق:
- Run: 51280921783
- Artifact ID: 17641173744
- الاسم: pychess-android-test-reports-1d0e54f3bb9a4aa5e7a751054b295e23e5595059
- SHA-256 الذي أعادته GitHub: 9dd1fae4e5d045c519bbd0ddb3700b1a5b2c99c1b5baa9bc13d9c80bc3c4434f
- الملفات: failure-logcat.log وfailure-device-state.log وrunner.log.

### 4.1 التسلسل الذي تثبته السجلات

1. runner سجل أربع probes متتالية ناجحة لخدمات Android الأساسية قبل بدء التثبيت.
2. عند 08:07:29.218Z ظهر في logcat أن Watchdog اكتشف خيط android.fg محجوباً.
3. عند 08:08:05.803Z:
   Watchdog: WATCHDOG KILLING SYSTEM PROCESS: Blocked in handler on foreground thread (android.fg)
4. stack trace للخيط المحجوب يبين:
   - PackageManagerService.getInstantAppPackageName عند السطر 7125.
   - الخيط كان ينتظر القفل 0x0f0b1ab3.
   - المسار تضمن ActivityManagerService.broadcastIntentLocked وDropBoxManagerService.
   - الخيط كان يحتفظ بقفل ActivityManagerService.
5. عند 08:08:06.091Z سجل Watchdog: GOODBYE، ثم أرسل system_server الإشارة SIGKILL إلى PID 535.
6. عقب موت system_server ظهرت DeadSystemException في عمليات Android أخرى، وانقطعت وصلة lmkd، وأصبح package_native غير متاح.
7. فشل adb install برسالة Failure calling service package: Broken pipe (32).
8. diagnostics اللاحقة لم تستطع الاستعلام عن خدمات activity وdropbox وmeminfo وpackage وwebviewupdate.

### 4.2 الاستنتاج وحدود اليقين

- **سبب الفشل المباشر المثبت:** Android Watchdog أنهى system_server بعد انسداد خيط android.fg أثناء انتظار قفل في مسار PackageManagerService.
- **Broken pipe عند تثبيت APK:** أثر تالٍ لفقد خدمة Package Manager وتعطل خدمات النظام في المحاكي، وليس دليلاً مستقلاً على فساد APK.
- **نسبة الفشل إلى كود PyChess:** لا يدعمها هذا artifact؛ تعطل النظام وقع أثناء تثبيت APK قبل بدء instrumentation على التطبيق.
- **مالك القفل 0x0f0b1ab3 والسبب الأعمق لاحتجازه:** NOT VERIFIED. السجل يثبت انتظار القفل وتدخل Watchdog، لكنه لا يحدد بصورة حاسمة أي thread أو subsystem مسؤول عن إمساكه.

لذلك يصنف إخفاق Android السابق كفشل Emulator/System Server، لا كعيب تطبيق مثبت. ويجب الحكم على تشغيل Android الجديد 51500830338 من نتيجته المستقلة.

## 5. التصنيف الحالي للبوابة

| البند | التصنيف |
|---|---|
| إزالة workflow_dispatch من Educational على PR #71 | PASS للتغيير الساكن؛ CI النهائي للرأس الجديد مطلوب |
| ثلاثة Workflows قياس: PR-only + جميع الوظائف if:false | PASS للتكوين المقروء؛ التشغيلات ظهرت skipped |
| الاختبار الثابت الذي يفرض No-op policy | NOT VERIFIED حتى اكتمال unittest على الرأس 637e232 |
| اختبارات Python على الرأس 637e232 | IN PROGRESS في آخر لقطة |
| Browser integration | IN PROGRESS / NOT VERIFIED |
| Android instrumentation على الرأس 637e232 | IN PROGRESS / NOT VERIFIED |
| Android السابق | FAIL بسبب تعطل Emulator System Server؛ السبب الأعمق NOT VERIFIED |
| مخاطر main قبل دمج PR | FAIL؛ main لم يتغير |
| الفروع الإحدى عشرة القديمة/المؤرخة ومشغلاتها | تحتاج معالجة ومراجعة مستقلة |
| Branch Protection وEnvironments وصلاحيات bypass | NOT VERIFIED |
| Composite Actions والمصادر الخارجية والاستدعاءات غير المباشرة | NOT VERIFIED |
| Gate A3 | FAIL / HOLD |

## 6. الخطوات التالية

1. انتظار conclusion النهائي لتشغيلات 51500830250 و51500830413 و51500830338؛ لا تُعاد أي تشغيلات يدوياً.
2. إذا نجح Python وBrowser، يبقى Android منفصلاً حتى تكتمل instrumentation.
3. إذا تعطل Android مجدداً، قارن logcat وrunner diagnostics للرأس الجديد مع نمط Watchdog السابق؛ لا تُعدل التطبيق قبل دليل يربط الفشل بكوده.
4. راجع الفروع الإحدى عشرة المستهدفة وحالة الحماية على نحو مستقل؛ نجاح PR #71 لا يؤمّن نسخ Workflow الموجودة على فروع أخرى.
5. لا دمج قبل إغلاق جميع موانع Gate A3، بما فيها مخاطر main والحماية والتدقيق غير المكتمل.

## 7. حدود التنفيذ

التغييرات البرمجية كانت على فرع PR #71 فقط، والتوثيق على فرع review/engineering-plan-v2 فقط. لم يُعدل main، ولم يُدمج PR، ولم تتغير Branch Protection أو Environments أو الصلاحيات. لم يتم تشغيل Stockfish أو Fastchess أو أي Benchmark أو مباراة أو معايرة.
