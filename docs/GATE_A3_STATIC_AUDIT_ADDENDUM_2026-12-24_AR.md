# ملحق تدقيق ساكن — فروق نسخ Workflows في Gate A3

**التاريخ:** 2026-12-24  
**المستودع:** `abac332211-droid/PyChess`  
**فرع التوثيق:** `review/engineering-plan-v2`  
**HEAD المثبت قبل هذا الملحق:** `e4b8f2f39dbf27f1c7e318333e9a61ee8f847265`  
**النطاق:** مقارنة ملفات Workflow الفعلية على SHA الفروع، وتتبع أوامر benchmark المباشرة في ملفات YAML.  
**القرار:** Gate A3 = HOLD.

## 1. نتيجة إضافية مؤكدة على main

ملف `.github/workflows/educational-arrows-mvp.yml` على رأس main `93b708047d84b58118b005876bbdef5f407c919a` يحتوي على خطوتين تنفذان مباشرة:

- `python tools/benchmark_tt_history.py`
- `python tools/benchmark_see_ordering.py` (على Python 3.12)

لا يظهر شرط `if: false` على أي من هاتين الخطوتين في نسخة main. وهما ضمن Job التحقق الذي يبدأ من Push وPull Request وworkflow_dispatch. لذلك معيار عزل Benchmark في نسخة main **FAIL** بصورة مستقلة عن Workflows Engine A/B والمعايرة وSearch Depth.

## 2. مقارنة نسخ Educational على SHA كل فرع

| الفرع | SHA | الدليل المقروء | الحكم المحدود |
|---|---|---|---|
| feature/educational-arrows-mvp | `ff615faceba1838371b34ced52c6be6bcabbdddc` | لا توجد أوامر TT/SEE benchmark في ملف Educational المقروء | PASS لهذا الملف فقط |
| fix/engineering-remediation | `e6f9c0e3d87876da35f809b892d47216ce836dc8` | ملف Educational لا يعرض أوامر TT/SEE المباشرة في النسخة المقروءة | PASS لهذا الملف فقط |
| hardening/release-acceptance-gates-2026-12-08 | `62f762df07082872f97361a0f6ea107127c4ab9e` | خطوتا TT وSEE تحملان `if: false` | PASS لقفل هاتين الخطوتين فقط |
| hardening/tt-uci-atomic-2026-12-08 | `bb671548debe0c51e1d450dc872378a567eee392` | ملف Educational المقروء لا يتضمن أوامر TT/SEE المباشرة | PASS لهذا الملف فقط |
| research/engine-ab-baseline-2026-12-14 | `1b37cdb5c5a1214463dcb4fa4a7f0adefc451197` | خطوتا TT وSEE تحملان `if: false` | PASS لقفل هاتين الخطوتين فقط |
| main | `93b708047d84b58118b005876bbdef5f407c919a` | خطوتا TT وSEE مباشرتان دون قفل ظاهر | FAIL |

لا تعني نتائج PASS المحدودة أن جميع Workflows أو Actions أو Scripts في الفرع اجتازت التدقيق.

## 3. مسار Stockfish على رأس PR #68

على SHA `04f73a14d5c984581ef3e80037c4120103a7b1a5`:

- ملف `.github/workflows/stockfish-level-benchmark.yml` لا يحتوي إلا على Trigger من نوع `pull_request`، بعد إزالة `workflow_dispatch`.
- خطوة تنزيل Stockfish تحمل `if: false`.
- خطوة تشغيل `tools/benchmark_stockfish_levels.py` تحمل `if: false`.
- ملف `.github/workflows/engine-ab-benchmark.yml` لا يحتوي على Trigger فعلي تحت `on:` في هذه النسخة، كما أن خطوة تنزيل Fastchess وخطوة تشغيل `tools/benchmark_engine_ab.py` تحملان `if: false`.

الحكم: **PASS جزئي لعزل هذين المسارين في هذه النسخة فقط**. هذا لا يحول فشل CI المنسوب إلى تشغيلات أخرى على الرأس إلى PASS، ولا يثبت أن كل Actions وScripts غير المباشرة آمنة.

## 4. ما لم يثبت بعد

- لا يوجد حتى الآن إثبات شامل لكل `workflow_call` و`workflow_run` وComposite Action عبر كل ملفات الفروع الأحد عشر.
- لا يوجد إثبات شامل لتتبع كل Script قابل للوصول من كل Trigger حتى نهاية سلسلة التنفيذ.
- لا يوجد دليل إداري كامل على Branch Protection وEnvironment approvals وbypass.
- لا تزال Workflows الرئيسية النشطة في main مانعاً قائماً لإغلاق Gate A3.

## 5. القرار

**Gate A3 = HOLD.** لا دمج، ولا تشغيل Benchmark أو Stockfish أو Fastchess أو مباراة. لا تعديل على main أو فروع العمل أو الحماية. هذا الملحق توثيقي على فرع المراجعة فقط، ولا يغير أي حكم أوسع من الأدلة المحددة أعلاه.
