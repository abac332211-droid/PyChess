# إغلاق SEARCH-01 — تقرير الإنجاز والأدلة

**الحالة:** اكتمل التغيير الإنتاجي والاختبارات وقياسات SEARCH-01، وتم دمج PR #61.
**تاريخ التحقق:** 19 ديسمبر 2026.
**المستودع:** abac332211-droid/PyChess.

## 1. مرجع الدمج

- PR: [#61 — perf(search): reduce quiet quiescence move-generation overhead](https://github.com/abac332211-droid/PyChess/pull/61)
- Source head المختبر: 673d60b6a95fc094ff9ea43474b697438b0d952a.
- Base قبل الدمج: 4d6c19a78d00b71edcbed1f3898df10c04a67631.
- GitHub merge ref المستخدم في CI والأدلة: 3bd9296c1c6228fc0f1cff4bd82072b5dd397840؛ وأبواه هما base وsource head أعلاه.
- Squash merge commit على main: **95bb9f9b410936c8c9e6b946f543bb3a00e92faf**.
- تحقق لاحقاً أن رأس main يساوي SHA الدمج، وأن PR أصبح closed / merged.
- شمل التغيير أربعة ملفات: workflow لقياس البحث، pychess_engine/search.py، tests/test_quiescence_generation.py، وtools/benchmark_quiescence_generation_ab.py.

## 2. اختبار ما قبل الإصلاح (Red)

على الالتزام الاختباري 7c5c3aa3fb5adb6d833bf432e0feb76c05b81d33، الذي أضاف اختبارات الانحدار قبل تعديل منطق الإنتاج، فشل التشغيل [50514143291](https://github.com/abac332211-droid/PyChess/actions/runs/50514143291) على Python 3.11 و3.12 في الاختبارين المقصودين:

- test_non_check_quiescence_requests_captures_only
- test_no_capture_position_checks_for_stalemate_without_full_move_list

هذا يثبت أن الاختبارات الجديدة كانت كاشفة للسلوك السابق، لا أنها أضيفت بعد نجاح التنفيذ فقط.

## 3. تحقق ما بعد الإصلاح (Green)

شُغلت فحوص PR على الحدث pull_request بعد تحديث base، وسجّلت artifacts بصمة merge ref 3bd9296c1c6228fc0f1cff4bd82072b5dd397840. اكتملت 12 check-runs بنجاح، وكلها مرتبطة برأس PR 673d60b…:

- Python 3.11 و3.12: 460/460 unittest لكل إصدار.
- Engine selftest: 460 اختباراً منفذاً، دون skipped أو failures.
- Evaluation: 18/18.
- Zobrist: 145 تحققاً ناجحاً.
- Perft: جميع المواضع والأعماق المسجلة اجتازت الأعداد المتوقعة.
- Browser integration: نجاح، مع javascript_errors=[].
- Android APK/emulator: نجاح البناء والـ instrumentation؛ OK (1 test) لاختبار MainActivitySmokeTest#launchesArabicBoardAndRunsEmbeddedEngine.
- Quiescence generation A/B وFull-search A/B للأعماق 5–8: نجاح.

**حد Android:** هذا دليل محاكي فقط (Android SDK 30، generic_x86، WebView 83.0.4103.120)، واختبار instrumentation واحد؛ لا يثبت اختبار جهاز فعلي.

## 4. A/B المباشر لتوليد Quiescence

المرجع: تشغيل [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488)، artifact ID 17319949597. المقارنة Legacy مقابل Selective، Python 3.12، عمق 5، Hash 32MB، ثلاث إعادات لكل وضعية:

| الوضعية | وسيط Legacy (ث) | وسيط Selective (ث) | انخفاض الزمن |
|---|---:|---:|---:|
| Opening start | 0.374728 | 0.178933 | 52.25% |
| Kiwipete middlegame | 33.961718 | 10.354615 | 69.51% |
| Rook/pawn endgame | 1.264843 | 0.564101 | 55.40% |

تطابقت المخرجات في الأزواج التسعة: bestmove وscore وPV وnodes والعمق المكتمل. كما استعيدت حالة الوضعية بعد كل تجربة، وكان pair_errors=[].

هذه microbenchmark لثلاث وضعيات ثابتة عند عمق واحد؛ لا تثبت Elo أو زيادة عامة في قوة اللعب.

## 5. Full-search A/B — قياس منفصل

هذه المقارنة Legacy مقابل Reused في مسار Full-search، وليست قياساً مباشراً لأثر selective generation. لذلك لا تُنسب نتائجها إلى مكسب SEARCH-01 وحده.

| العمق | Opening median (ث) | التحسن | Kiwipete median (ث) | التحسن |
|---:|---:|---:|---:|---:|
| 5 | 0.216387 → 0.205802 | 4.89% | 13.472969 → 11.778390 | 12.58% |
| 6 | 0.919947 → 0.875369 | 4.85% | 35.088523 → 31.788064 | 9.41% |
| 7 | 0.955345 → 0.929039 | 2.75% | 63.489869 → 57.575898 | 9.31% |
| 8 | 3.329187 → 3.164063 | 4.96% | 128.732261 → 117.334852 | 8.85% |

في كل تشغيل، اكتملت المقارنات الزوجية وتطابقت bestmove وscore وPV وnodes والعمق المكتمل. يجب مقارنة Legacy/Reused داخل تشغيل العمق نفسه فقط؛ لا تُقارن الأزمنة المطلقة بين أعماق شُغلت على runners مختلفة.

## 6. ملفات الأدلة الخام

الروابط أدناه تعود إلى GitHub Actions artifacts، وقد تم التحقق من وجودها وأنها لم تكن منتهية عند إعداد هذا السجل:

| الدليل | Run | Artifact ID |
|---|---:|---:|
| Browser evidence، screenshots، evidence JSON وSHA256SUMS | [50514508483](https://github.com/abac332211-droid/PyChess/actions/runs/50514508483) | 17320447547 |
| Quiescence generation Legacy vs Selective | [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488) | 17319949597 |
| Quiescence microbenchmark | [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488) | 17320740355 |
| Full-search A/B depth 5 | [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488) | 17319479982 |
| Full-search A/B depth 6 | [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488) | 17320546406 |
| Full-search A/B depth 7 | [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488) | 17320561716 |
| Full-search A/B depth 8 | [50514508488](https://github.com/abac332211-droid/PyChess/actions/runs/50514508488) | 17320693554 |
| Android instrumentation reports | [50514508521](https://github.com/abac332211-droid/PyChess/actions/runs/50514508521) | 17320229980 |
| Android debug APK | [50514508521](https://github.com/abac332211-droid/PyChess/actions/runs/50514508521) | 17320223670 |

## 7. القرار وحدود النطاق

- SEARCH-01 مدمج على main عند 95bb9f9…
- لا تُجرى تحسينات أو إعادة ضبط إضافية على SEARCH-01 إلا عند ظهور خلل مثبت باختبار قابل لإعادة الإنتاج.
- لا تُعامل نتائج الأداء بوصفها دليلاً على Elo.
- اختبار Android الفعلي على هاتف مستقل يظل بوابة خارج ما أثبته هذا PR.
- هذا التقرير توثيق لنتائج PR #61؛ لا يغيّر حماية main ولا يحل Issue #43.
- يبدأ TT-01 كعمل منفصل مع اختبارات قبل إصلاح الإنتاج، وPR مستقل؛ ولا يبدأ EXPLAIN-01 حتى إغلاق TT-01 وتوثيقه.