# سجل عيوب حزمة PyChess Educational Arrows MVP (35 بنداً)

- **المستودع:** https://github.com/abac332211-droid/PyChess (Pull Request #3)
- **الحزمة المفحوصة ساكناً:** Commit \`ff615faceba1838371b34ced52c6be6bcabbdddc\` (33 ملفاً)
- **منهجية الاستخراج:** تدقيق هندسي ساكن (Static Source Audit) للشيفرة المصدرية، ومطابقتها مع الأدلة المرفقة (\`educational-arrows-evidence.json\` ولقطة \`educational-arrows-mvp.png\`).
- **تنبيه نطاق الصلاحية:**
  - لم تُنفَّذ اختبارات التشغيل (\`unittest\`، \`selftest\`، \`verify\`، \`perft\`، \`capture_mvp.py\`) محلياً في بيئة الاستخراج.
  - لم تُفحص محتويات فرع الإصلاح \`fix/educational-arrows-reliability\` بعد؛ لذا تعكس هذه القائمة الحالة المرصودة في \`ff615faceba1838371b34ced52c6be6bcabbdddc\` وما قبله.

---

## أولاً: عيوب الواجهة الرسومية والرقعة والأسهم (\`web/\`)

1. **انقلاب ألوان مربعات الرقعة الـ 64 بالكامل (عالية)**
   - **الموضع:** \`web/app.js\` — \`renderBoard()\`
   - **الوصف:** الصيغة \`(row + file) % 2 === 0 ? "dark" : "light"\` مع \`.board { direction: ltr }\` تجعل \`a1\` و\`h8\` فاتحين، و\`h1\` و\`a8\` داكنين (عكس الشطرنج القياسي، ومؤكد بصرياً في لقطة الشاشة المرفقة).

2. **انطباق أسهم ترقية البيادق الـ 4 فوق بعضها (عالية)**
   - **الموضع:** \`web/app.js\` — \`drawArrows()\`
   - **الوصف:** ترقيات \`q/r/b/n\` تملك نفس \`(from, to)\` فتُرسم المسارات الـ 4 والتسميات الـ 4 في نفس الإحداثيات تماماً، ما يطمس النص ويمنع النقر على الأسهم السفلية.

3. **تداخل الأسهم المتطابقة على نفس الشعاع (عالية / متوسطة)**
   - **الموضع:** \`web/app.js\` — \`drawArrows()\`
   - **الوصف:** رسم أسهم الاتجاه الواحد (مثل \`e2→e3\` و\`e2→e4\` أو حركات الرخ والوزير والفيل) على خط منتصف واحد يغطي الأسهم الأقصر وتسمياتها.

4. **تضخم رؤوس الأسهم SVG (متوسطة)**
   - **الموضع:** \`web/index.html\` — \`<marker id="head-*">\`
   - **الوصف:** غياب \`markerUnits="userSpaceOnUse"\` مع \`markerWidth="8"\` و\`stroke-width: 10/16\` يجعل عرض الرأس \`80–128\` وحدة SVG داخل مربع عرضه \`100\` وحدة.

5. **فيضان نص المات الطويل خارج مربع الرقعة (متوسطة)**
   - **الموضع:** \`web/app.js\` (\`drawArrows\`) + \`educational_arrows/server.py\` (\`score_text\`)
   - **الوصف:** يُطبع النص الكامل \`"مات لصالحك خلال N نقلة"\` داخل \`<text class="arrow-label">\` بحجم \`19px\` في مربع عرضه \`100\` وحدة، فيتعدى مربعين ويُقتطع عند الحواف (\`overflow: hidden\`).

6. **ضيق هدف اللمس والنقر على الأسهم في الجوال (متوسطة)**
   - **الموضع:** \`web/style.css\` — \`.arrow-path\`
   - **الوصف:** \`.arrow-path\` له \`stroke-width: 10\` فقط (\`~4.25px\` فعلياً على هاتف بعرض رقعة \`340px\` و\`~8.8px\` على الحاسوب) بدون مسار لمس شفاف أعرض.

7. **اختلال حالة زر «إخفاء الأسهم / إظهار الأسهم» (متوسطة)**
   - **الموضع:** \`web/app.js\` — \`setMode()\` ومستمع \`#reset-board\`
   - **الوصف:** \`setMode\` يعيد \`state.arrowsVisible = true\` دون تحديث نص الزر إلى \`"إخفاء الأسهم"\`، و\`reset-board\` لا يعيد \`arrowsVisible\` ولا نص الزر.

8. **إخفاء رسالة نهاية المباراة عند كش مات المحرك (متوسطة)**
   - **الموضع:** \`web/app.js\` — \`playMove()\`
   - **الوصف:** فرع \`if (result.engineMove)\` يمنع تنفيذ \`else\` الذي يعرض \`result.message\` عندما تكون نقلة المحرك نفسه هي الكش مات أو الجمود.

9. **فرض الترقية إلى وزير فقط في وضع اللعب (متوسطة)**
   - **الموضع:** \`web/app.js\` — \`selectPlayPiece()\`
   - **الوصف:** \`legalMoves.find(move => move.to === square)\` يختار الوزير تلقائياً دون إتاحة نافذة اختيار لـ \`Q/R/B/N\`.

10. **سباق \`/api/cancel\` غير المنتظر وخطأ \`409\` في الواجهة (متوسطة)**
    - **الموضع:** \`web/app.js\` (\`selectEducationalPiece\`, \`postJson\`) + \`educational_arrows/server.py\` (\`do_POST\`)
    - **الوصف:** النقر على مربع فارغ ثم نقر قطعة أخرى سريعاً قد يؤدي لوصول \`/api/analyze\` قبل \`/api/cancel\` ثم إلغائه، فترد \`409 {"stale": true}\` دون حقل \`error\` ويعرض \`postJson\` خطأ \`"تعذر إكمال الطلب"\`.

11. **سباق \`ABA\` في وضع اللعب (منخفضة / متوسطة)**
    - **الموضع:** \`web/app.js\` — \`selectPlayPiece()\`
    - **الوصف:** التحقق يعتمد على \`square !== state.selected\` بدلاً من التحقق برقم الطلب \`requestId\`.

12. **فرض عمق \`>= 3\` بصمت في وضع اللعب (منخفضة)**
    - **الموضع:** \`web/app.js\` — \`playMove()\`
    - **الوصف:** \`Math.max(3, Number($("depth").value))\` يتجاهل اختيار \`2 — سريع\` دون إخبار المستخدم.

13. **ضعف وضوح نقطة الأخذ القانونية فوق القطع السوداء (منخفضة)**
    - **الموضع:** \`web/style.css\` — \`.legal-dot\`
    - **الوصف:** نقطة خضراء شفافة \`rgba(25, 75, 49, .34)\` وسط القطعة الداكنة تكاد لا تُرى عند أخذ قطعة سوداء.

14. **عيوب Bidi والعربية والخطوط والوصولية (منخفضة)**
    - **الموضع:** \`web/style.css\`، \`web/app.js\`، \`web/index.html\`
    - **الوصف:**
      - \`<small>\` داخل \`.move-option\` يفتقر لـ \`direction: ltr; unicode-bidi: isolate;\` (خطر انقلاب \`−40 CP\` / \`0.20-\`).
      - نص \`"عُثر على " + n + " نقلة قانونية"\` لا يعالج المثنى والجمع في العربية.
      - \`move.depth\` في \`showMove()\` غير ممرّر عبر \`escapeHtml()\`.
      - \`.legend\` يبقى عمودين (\`1fr 1fr\`) في شاشات الجوال \`<540px\`.
      - \`.piece\` يفتقر لـ \`font-variant-emoji: text\` (خطر تحوّل \`♟\` إلى إيموجي في بعض الهواتف).
      - \`role="grid"\` في \`#board\` يضم \`role="gridcell"\` مباشرة بدون \`role="row"\` (ARIA).
      - *(وفي لقطة النسخة الأقدم المرفقة: غياب توضيح تغيّر الترتيب بزيادة العمق، وعبارة «هذه أعلى نتيجة في البحث الحالي» دون تقييدها بالقطعة — وقد عولجتا نصياً لاحقاً في \`ff615faceb...\`).*

---

## ثانياً: عيوب الخادم وجسر UCI والأمان (\`educational_arrows/server.py\`)

15. **سباق \`stop\` المتأخر في \`EngineBridge.invalidate()\` (عالية)**
    - **الموضع:** \`educational_arrows/server.py\` — \`EngineBridge.invalidate()\`
    - **الوصف:** فحص \`self.busy\` داخل \`state_lock\` ثم تحرير القفل قبل \`_write("stop")\` قد يُرسل \`stop\` متأخراً فيقطع بحثاً جديداً بدأ للتو.

16. **تسمم طابور المخرجات \`output_queue\` بعد المهلة (عالية)**
    - **الموضع:** \`educational_arrows/server.py\` — \`EngineBridge._run_search()\`
    - **الوصف:** عند انتهاء مهلة 90 ثانية يُرسل \`stop\` ثم يُرمى \`TimeoutError\` دون انتظار \`bestmove\` أو مزامنة \`isready/readyok\`، ما يترك سطوراً قديمة في \`output_queue\` يلتقطها البحث التالي.

17. **تعليق دائم عند فشل المصافحة في \`_ensure_started()\` (عالية / متوسطة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`EngineBridge._ensure_started()\`
    - **الوصف:** إذا فشلت مصافحة \`uciok\` أو \`readyok\` لا تُنهى \`self.process\`، فتعتبرها الطلبات اللاحقة شغّالة (\`poll() is None\`) وتتعطل باستمرار.

18. **خلط أعماق \`MultiPV\` في \`_run_search()\` و\`analyze_moves()\` (عالية / متوسطة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`EngineBridge._run_search()\` و\`analyze_moves()\`
    - **الوصف:** تخزين \`infos[multipv]\` دون التجميع حسب \`depth\` يخلط تقييمات عمقين عند الانقطاع، وقد يكرر أو يُسقط نقلة عند تبدّل الترتيب.

19. **تعليق الدور بالأسود في \`play_payload()\` (متوسطة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`play_payload()\`
    - **الوصف:** عودة \`ENGINE.best_move()\` بـ \`None\` عند إلغاء متزامن تعيد \`FEN\` بدور الأسود رغم عدم انتهاء المباراة، فيرفض الخادم أي نقلة تالية.

20. **خطأ \`502\` عند \`depth\` غير رقمي وقبول \`bool\` (متوسطة / منخفضة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`analyze_payload()\`, \`play_payload()\`
    - **الوصف:** \`{"depth": null}\` يرمي \`TypeError\` ويعيد \`502\` مع \`detail\` الداخلي بدل \`400\`، و\`{"depth": true}\` يُقبل كعمق \`1\`.

21. **نقص حماية \`localhost\` من طلبات المواقع الأخرى (متوسطة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`Handler.do_POST()\`, \`Handler._send()\`
    - **الوصف:** غياب فحص \`Content-Type: application/json\` و\`Origin\` و\`Host\` يسمح بطلبات \`no-cors\` عبر \`text/plain\`، كما تغيب ترويسة \`X-Content-Type-Options: nosniff\`.

22. **غياب معالجة \`SIGTERM\` لإغلاق المحرك (منخفضة / متوسطة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`main()\`
    - **الوصف:** \`main()\` يعالج \`KeyboardInterrupt\` فقط ولا ينفذ \`ENGINE.close()\` عند تلقي \`SIGTERM\` (مثل إيقاف الاختبار بـ \`terminate()\`).

23. **إهدار أداء وإيضاح طفيف في التحليل ووقائع النقلة (منخفضة)**
    - **الموضع:** \`educational_arrows/server.py\` — \`analyze_moves()\`, \`move_facts()\`
    - **الوصف:** إعادة إنشاء \`Position(fen, strict_fen=True)\` داخل حلقة كل نقلة في \`analyze_moves()\`، وعدم تمييز \`"كش مات"\` عن \`"إعطاء كش"\` داخل \`move_facts()\`.

---

## ثالثاً: عيوب نواة المحرك وUCI (\`pychess_engine/\`)

24. **طباعة \`MultiPV\` ناقصة عند مقاطعة البحث (متوسطة / عالية)**
    - **الموضع:** \`pychess_engine/search.py\` — \`search_with_pv()\`
    - **الوصف:** عند \`effective_mpv > 1\` وتوقف \`self.stop\`، تخرج الحلقة الداخلية ويستمر استدعاء \`_print_info(d, pvs)\` طابعاً سطور \`info\` جزئية للعمق \`d\`.

25. **تشويه فهرس \`LMR\` في \`MultiPV\` وعدم فرز \`pvs\` (متوسطة)**
    - **الموضع:** \`pychess_engine/search.py\` — \`negamax()\`, \`search_with_pv()\`
    - **الوصف:** \`enumerate(moves)\` يحسب النقلات المستبعدة في \`root_excluded\` فيطبّق تخفيض \`R=1/2\` مبكراً (وقد يهبط \`depth 3\` إلى \`quiesce\` بعمق \`0\`)، كما أن \`pvs\` لا يُعاد ترتيبه حسب الدرجة قبل الطباعة.

26. **تقييم قسري \`0\` عند الكش المتبادل في \`MAX_PLY - 2\` (منخفضة)**
    - **الموضع:** \`pychess_engine/search.py\` — \`_eval_best_evasion_leaf()\`
    - **الوصف:** إرجاع \`0\` بدلاً من \`-self.pos.evaluate()\` عند فك الكش بكش مقابل في عمق \`126\`.

27. **تخطي رمزَين في \`parse_go\` عند نقص القيمة الرقمية (منخفضة)**
    - **الموضع:** \`pychess_engine/uci.py\` — \`parse_go()\`
    - **الوصف:** إدخال مشوه مثل \`go depth searchmoves e2e4\` يقفز \`i += 2\` فوق \`searchmoves\` و\`e2e4\` معاً.

28. **عدم استدعاء \`stop_active_search\` عند EOF المفاجئ (منخفضة)**
    - **الموضع:** \`pychess_engine/uci.py\` — \`uci_loop()\`
    - **الوصف:** يعتمد على \`daemon=True\` عند إغلاق \`stdin\` دون \`quit\` بدلاً من إيقاف صريح.

29. **قبول أرقام Unicode في \`load_fen\` وعدم فحص نوع \`s\` في \`uci_to_move\` (منخفضة)**
    - **الموضع:** \`pychess_engine/position.py\` — \`load_fen()\`, \`uci_to_move()\`
    - **الوصف:** \`ch.isdigit()\` يقبل أرقاماً غير قياسية مثل \`٢\`/\`²\`، و\`uci_to_move(pos, None)\` يرمي \`TypeError\`.

30. **ثغرات فحص مدخلات \`load_eval_file()\` (منخفضة)**
    - **الموضع:** \`pychess_engine/eval.py\` — \`load_eval_file()\`
    - **الوصف:** يقبل \`bool\` في \`PIECE_VALUES\` ولا يفحص نوع عناصر قوائم \`PST\` ذات الـ 64 خانة.

31. **حالات شطرنجية نظرية نادرة (منخفضة)**
    - **الموضع:** \`pychess_engine/constants.py\`, \`pychess_engine/position.py\`
    - **الوصف:** إدخال \`Z_EP\` في الـ Hash حتى عند استحالة الأخذ بالتجاوز قانونياً، وعدم اعتبار \`K+B+B\` على نفس اللون (بعد ترقية) مادة غير كافية.

---

## رابعاً: عيوب الأدلة والاختبارات وبوابة CI والوثائق

32. **عدم تطابق الأدلة المرفقة مع Commit الحزمة (عالية تدقيقياً)**
    - **الموضع:** \`educational-arrows-evidence.json\` + \`artifacts/educational-arrows-mvp.png\` مقابل Commit \`ff615faceba1838371b34ced52c6be6bcabbdddc\` و\`63380f6fe81f76750458cfa70e2d559c6e10186e\`
    - **الوصف:** لقطة الشاشة وملف JSON المرفقان يعودان لإصدار أقدم ولا يطابقان شيفرة \`ff615faceb...\`، وشيفرة \`63380f6...\` لم تُسلَّم.

33. **الاعتماد على \`click(force=True)\` ومحدودية \`tools/capture_mvp.py\` (عالية)**
    - **الموضع:** \`tools/capture_mvp.py\`
    - **الوصف:** يتجاوز فحص حجب العنصر بـ \`force=True\`، ولا يتحقق من ألوان الرقعة (\`a1\`/\`h1\`) أو القطع المنزلقة أو الترقيات أو الكش مات أو مقاس الجوال.

34. **ضعف تغطية \`tests/test_educational_arrows.py\` (عالية)**
    - **الموضع:** \`tests/test_educational_arrows.py\`
    - **الوصف:** يقتصر على 9 اختبارات لدوال مساعدة معزولة؛ غياب تام لاختبارات خادم HTTP، و\`EngineBridge\` الحقيقي، و\`move_facts()\`، و\`play_payload()\`، والتعطل والمهلة وإغلاق العملية.

35. **فجوات \`test_search.py\` وCI وتضارب الوثائق (متوسطة / منخفضة)**
    - **الموضع:** \`tests/test_search.py\`، \`.github/workflows/educational-arrows-mvp.yml\`، \`README.md\`، \`docs/EDUCATIONAL_ARROWS_MVP.md\`، \`main/شطرنج PyChess v5.4.2.txt\`
    - **الوصف:**
      - \`test_search.py\` لا يختبر مقاطعة \`MultiPV\` ولا \`MultiPV\` مع \`searchmoves\` عند \`depth >= 3\`.
      - CI يفحص Python \`3.12\` فقط رغم إعلان دعم \`3.10+\`، ويثبت \`playwright==1.49.1\` دون \`--require-hashes\`، و\`unittest\` يتخطى اختبارات المرجع بصمت عند غياب \`chess\`.
      - الوثائق لا توضح ضرورة \`--partial\` لنجاح \`engine.py verify\` عند غياب \`chess\`، مع عبارة لغوية معكوسة في مقدمة \`شطرنج PyChess v5.4.2.txt\` حول \`time.monotonic()\`.

---

## ملاحظة للمراجعين

هذه القائمة تسجل **نتائج تدقيق ساكن تاريخي** للـ commit المحدد أعلاه، وليست تقريراً بأن العيوب ما زالت موجودة في رأس فرع الإصلاح الحالي. ينبغي لكل مراجع إعادة فحص كل بند على commit الذي يراجعه، وربط الحكم باختبار أو دليل قابل لإعادة الإنتاج. لا تُعدّ البنود مغلقة لمجرد وجود تعديل لاحق؛ يلزم التحقق من التعديل ومن اختبار يغطي الحالة.
