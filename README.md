# PyChess — Educational Arrows MVP

This branch adds a small local educational interface on top of the repository's Python UCI engine.

## Run

CI-tested on Python 3.11 and 3.12. No support claim is made for versions outside this matrix. From the repository root:

~~~bash
python -m educational_arrows.server
~~~

Open http://127.0.0.1:8765. The runtime interface uses only the Python standard library; no web framework or external chess engine is downloaded.

For development validation (Python 3.11–3.12):

~~~bash
python -m pip install --require-hashes -r requirements-test.txt
python -m pip install -r requirements-browser.txt
python -m compileall -q engine.py pychess_engine educational_arrows tests tools
python -m unittest discover -v
python engine.py selftest
python engine.py verify
python engine.py perft
python tools/capture_mvp.py
~~~

The full python engine.py verify run requires the pinned chess==2.0.0 dependency in requirements-test.txt. Running python engine.py verify --partial can skip that reference comparison when the dependency is absent; PARTIAL is not equivalent to full verification and must not be reported as PASS.

The browser runner's dependencies are pinned and hash-locked in requirements-browser.txt for the Ubuntu x86_64 / CPython 3.12 CI evidence job. The CI installs verified wheels with --require-hashes --only-binary=:all:; Chromium is installed separately by Playwright. CI tests Python 3.11 and 3.12; only those versions are declared validated. The Chromium evidence job runs on Python 3.12 after the complete matrix passes.

> **سياسة التطوير والحوكمة (مرجع تشغيلي):** [سياسة التطوير والحوكمة لمشروع PyChess](docs/DEVELOPMENT_POLICY_AR.md). توضح نموذج المالك الواحد والاستعانة بالذكاء الاصطناعي، وترتيب الأولويات، وإدارة Git، والأدلة والاختبارات وبوابات الإصدار.
>
> **سياسة شرح أفضل نقلة (مرجع إلزامي):** [EDUCATIONAL_EXPLANATION_POLICY_AR.md](EDUCATIONAL_EXPLANATION_POLICY_AR.md). تضبط حدود الادعاءات ودقة التفسير واختبارات القبول.
>
> **قرار النطاق:** [قرار ضبط النطاق التعليمي](docs/EDUCATIONAL_SCOPE_DECISION_AR.md). الدروس والمناهج والتمارين والتلميحات المتدرجة وتقييم إجابات الطلاب وتتبع تقدمهم متوقفة؛ المسموح فقط هو شرح أفضل نقلة للموقف الكامل.

## What is included

- Select a piece belonging to the side to move and get its legal moves from Position.legal_moves().
- Keep the full-position Best Move analysis as a separate, non-playing action in both study and live-play modes; the recommendation is shown on the board but is never executed automatically.
- Ask the local PyChess engine over UCI for a same-depth MultiPV search restricted by `searchmoves`, or request a separate full-position Best Move analysis with a validated principal variation.
- Draw arrows only for legal root moves that have an engine score and principal variation.
- Select an arrow to inspect score, PV, observable move facts, and the best other candidate.
- Toggle arrows, reset the position, or switch to white-vs-engine play mode. Play mode uses the independent opponent-level profiles (search depths 2, 3, 3, 4 and 5; educational analysis depth is a separate 2–8 control), stores the full UCI game history in `pychess.game.v2`, migrates replayable `pychess.game.v1` saves without deleting the legacy recovery copy, and revalidates the FEN/history pair on the server after reload. Histories may begin at the standard initial position or a validated custom `startFen`; up to 2048 plies are accepted. Older `{fen, mode, lastMove}` saves keep their board position for study, but cannot be resumed without a complete trusted move history. Threefold repetition and the 50-move rule can be claimed (including by declaring an intended next move); fivefold repetition, the 75-move rule, stalemate, checkmate and engine-recognised insufficient-material positions end automatically. Promotions allow Q/R/B/N selection.

Color bands compare candidates within the current search: first-ranked move green; score loss up to 0.40 pawns blue; up to 1.50 pawns yellow; larger loss red. Mate scores are ordered as mate outcomes rather than treated as ordinary centipawns. Scores are from the current side-to-move perspective. These bands are a presentation rule, not a universal chess-blunder definition.

## Source provenance and limitation

The full engine and test source files were reconstructed from a historical text dump named "شطرنج PyChess v5.4.2.txt". That file was later removed from the current main branch as obsolete; its earlier committed revision remains part of repository history. The dump labels its bundled implementation v5.4.5. It is not evidence of byte-for-byte recovery of the original v5.4.1 files, and this project does not claim v5.4.1 provenance.

The browser evidence workflow performs a real UCI analysis and a native pointer click on an SVG hit target without bypassing hit testing. The click is checked against the selected UCI move and its details. Each artifact includes the tested commit SHA in its evidence JSON and a SHA256SUMS manifest. A screenshot is not considered verified until the workflow for that exact commit succeeds.

See docs/EDUCATIONAL_ARROWS_MVP.md for architecture, checks, and current limitations. The optional educational search-depth behavior and performance gates are documented in docs/SEARCH_DEPTH_8.md.

## Development roadmap

The current engineering priorities, release gates, CI evidence, and staged strength-development plan are documented in [Development Roadmap — December 2026](docs/DEVELOPMENT_ROADMAP_2026-12.md). The roadmap distinguishes completed branch work from changes awaiting review or merge; it does not imply release approval.

## Release acceptance gates

The source-level Android release review and its known limitations are tracked in [docs/RELEASE_ACCEPTANCE.md](docs/RELEASE_ACCEPTANCE.md). An APK built before that gate is completed is experimental only; CI success does not represent human review or stable-release approval.
