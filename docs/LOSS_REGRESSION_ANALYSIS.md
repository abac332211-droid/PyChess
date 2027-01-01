# PGN Loss-Regression Analysis

## Scope of this stage

This stage provides two diagnostic tools:

- `tools/analyze_loss_regressions.py` replays standard-chess PGN games, evaluates each position before and after the played move with a selected UCI engine, records mover-perspective scores and engine telemetry, and detects configurable collapse patterns.
- `tools/classify_chess_regressions.py` adds conservative, evidence-linked labels to the raw report. Unsupported causes remain unknown.

The tools do not modify the engine, OPPONENT_PROFILES, production settings, or existing calibration code.

## Existing-tool boundaries

- tools/benchmark_opponent_tuning.py and tools/benchmark_opponent_strength.py remain responsible for opponent-level calibration.
- educational_arrows/server.py remains the application/server integration layer. The analyzer does not import the HTTP server or depend on mutable server state.
- tools/benchmark_engine_ab.py already provides exact-commit PyChess-vs-PyChess Fastchess A/B infrastructure. It is not replaced by this analyzer. It does not, by itself, establish a three-way PyChess-original / PyChess-candidate / Stockfish comparison.
- Cross-game aggregation and proposal generation are deliberately excluded from this first stage and are kept in a separate follow-up branch.
- The benchmark/stockfish-levels branch is a separate, diverged calibration line. It is not the base of this development branch.

## Requirements

Install the repository's pinned test dependency:

    python -m pip install -r requirements-test.txt

The dependency is pinned to chess==2.0.0.

## Run a bounded analysis

The default engine is the UCI engine in the current checkout. The default limits are intentionally bounded to ten PGN games, depth 8, one thread, and 32 MiB hash:

    python tools/analyze_loss_regressions.py \
      --pgn path/to/games.pgn \
      --output artifacts/loss-regression-analysis.json

The tool writes:
- the machine-readable JSON report at the requested path;
- a Markdown summary beside it, using the same basename.

To analyze every game in the PGN, explicitly pass --max-games 0. This removes the game-count cap and may significantly increase runtime. --max-plies can bound each game. The analyzer does not start an analysis until this command is explicitly run.

To use Stockfish or another UCI engine, pass its executable command:

    python tools/analyze_loss_regressions.py \
      --pgn path/to/games.pgn \
      --engine-cmd "/path/to/stockfish" \
      --depth 12 \
      --multipv 3 \
      --output artifacts/stockfish-reference.json

The engine command is split into arguments without invoking a shell. The analyzer records engine identity, supported Threads/Hash options, requested limits, and the PyChess checkout commit SHA separately from the engine source commit. For an external UCI engine, the PyChess checkout SHA is not presented as the external engine's source commit SHA.

## Score semantics

Every before/after score is normalized to the player who made the recorded move. If the before and after scores are both centipawns, the tool calculates:

    cp_loss = max(0, score_before_cp - score_after_cp)

Mate and terminal results are serialized as separate score kinds and never converted into invented centipawn values. The report also records claimable threefold-repetition and fifty-move draws before and after each move, separately from automatic terminal draws. The report also records achieved depth, seldepth, nodes, elapsed search time, NPS, MultiPV lines, PV UCI/SAN, and score perspective.

Depth mismatch, terminal positions, and score-kind mismatch are marked as incomparable. Optional stability verification can be enabled with --stability-depth-offset; it performs an additional deeper search on each analyzed position. A changed best move alone is recorded, but it does not automatically prove score instability.

## JSON report schema and player identity

The analyzer emits report schema version 2. Version 2 adds auditable focus-player metadata without removing the existing report, game, move, score, PV, collapse, or engine-provenance fields:

- `configuration.focus_player`: the requested player name, or null when none was selected;
- `configuration.focus_filter_applied`: true only when a player was explicitly selected;
- `configuration.focus_match_policy`: `trimmed_casefold_exact`;
- `summary.focus_player_games_matched`: the number of successfully analyzed games containing one exact player-name match;
- `game.focus_player_side`: `white`, `black`, or null;
- `move.is_focus_player`: null when no focus player was selected; otherwise true only for that player's moves and false for the opponent's moves.

Matching trims surrounding/repeated whitespace and applies Unicode case-folding, but compares the complete player names. It is not a substring or prefix search. If the requested identity matches both player headers in one game, that game is rejected as `invalid_player_identity` rather than ambiguously assigning its moves.

The classifier accepts schema versions 1 and 2 for ordinary all-move classification. It validates the report structure before consuming nested fields and reports the input filename, game index, and field path for malformed values. The CLI exits with code 2 and a concise error for empty, malformed, or structurally invalid input. The optional `--focus-only` mode is fail-closed: it requires schema version 2, an applied exact-match filter, at least one matched game, and at least one move explicitly marked true. It will not infer player identity from old schema-version-1 reports or from missing flags.

Example:

    python tools/classify_chess_regressions.py \\
      --input artifacts/loss-regression-analysis.json \\
      --focus-only

The classifier's own nested `classification.schema_version` is independent of the top-level analyzer report schema version.

## Collapse detection

Initial thresholds are configurable:

- 100 CP: review;
- 200 CP: major;
- 400 CP: severe.

The detector operates separately for each player's own turns and reports the earliest supported deterioration point. It has three distinct paths:

1. **Advantage transitions:** a comparable centipawn evaluation moving from at least +100 CP before the move to 0 CP or worse is recorded as advantage_to_draw_or_worse; a move to -100 CP or worse is recorded as advantage_to_disadvantage. When a direct transition and a cumulative pattern start on the same ply, the direct transition is shown first and the cumulative candidate remains in additional_candidates.
2. **Large isolated shocks / repeated major losses:** the existing 400 CP single-move severe threshold and repeated 100+ CP losses remain available.
3. **Cumulative small losses:** by default, at least two moves within a four-turn window, each losing 20 to 99 CP, must total at least 120 CP and show at least a 50 CP net drop from the first pre-move score to the last post-move score. This catches repeated smaller mistakes without treating one small error as a collapse.

The cumulative settings can be changed with --collapse-cumulative-window, --collapse-cumulative-min-events, --collapse-cumulative-min-loss-cp, --collapse-cumulative-total-cp, and --collapse-cumulative-min-net-drop-cp. The 100/200/400 CP values remain the separate per-move review/major/severe thresholds.

Confidence is calculated from the number of independent move records, the magnitude of accumulated CP loss, net deterioration, and analysis quality. An analysis marked unstable or incomparable is excluded from CP-collapse evidence. A single non-severe error followed by stable play does not meet the cumulative evidence count. A high confidence label is impossible unless every contributing evaluation passed the explicit deeper-search stability check and at least four decisions contributed. Confidence describes pattern evidence, not a causal engine-code diagnosis.

For the conservative default, --stability-depth-offset is 0, so confidence is normally limited to medium. To permit high confidence, opt into a deeper verification pass (for example, --stability-depth-offset 2). Both the pre-move and post-move analyses for every evidence ply must then be marked stable.

### Cases that remain unexplained

Collapse detection and cause classification are separate outputs. The analyzer may identify a decline while the classifier still returns unknown. This is intentional. Examples that remain unknown or low-confidence include:

- a CP loss without a forcing alternative, direct material loss, or recorded draw-claim evidence;
- positional weaknesses such as king exposure, weak squares, bad plans, or poor endgame technique without a rule-backed tactical/material signal;
- engine evaluation changes across different score kinds or different achieved depths;
- tactical lines that are too short, illegal, incomplete, or unstable to establish the reason;
- losses attributable to opponent strength, opening surprise, or practical clock/resource pressure when that information is absent from the PGN.

The report keeps the FENs, played move, best PVs, scores, comparability status, and available board facts so a reviewer can inspect these unknown cases. It must not relabel them as a search, evaluation, or move-ordering defect without a separate reproducible position-level test.

## Classification policy

The classifier currently emits a narrow label only when the report contains direct evidence:
- `piece_hanging` requires an engine reply capture of a non-pawn piece and a material deficit still present after the two-ply PV fragment;
- `missed_tactic` requires a forcing best-move candidate, a non-forcing played move, and a measured CP loss;
- `missed_draw` requires a recorded legal draw claim before the move and a non-winning post-move evaluation;
- unstable or incomparable analysis is not misreported as a strategic cause;
- non-terminal Mate transitions remain separate non-CP evidence and classify as `unknown`; they are never converted into invented centipawn losses;
- all other unsupported cases remain unknown.

These labels do not prove that a specific engine function is defective. Code attribution requires a separate reproducible position-level test and source review.

## Phase boundary

This first stage ends with a single-game analyzer and conservative classifier. Cross-game aggregation, pattern ranking, hypothesis/proposal generation, and code-target mapping are separate follow-up work. They must not be treated as delivered by this stage or as evidence of a production-engine defect. The separate implementation is preserved outside this PR until its independent review and validation are complete.

## Checkpoint and failure behavior

The analyzer, classifier, aggregator and proposal generator stage JSON/Markdown outputs through uniquely named temporary files in the destination directory, flush and sync completed contents, and then replace the destination. The proposal writer stages both outputs and attempts rollback if a later replacement fails. A two-file write is best-effort rollback, not a crash-proof multi-file transaction. A failed write before replacement leaves the prior destination untouched; temporary files are cleaned up where possible. This protects readers from partial individual files.

Temporary-file uniqueness prevents concurrent writers from colliding on a shared `.tmp` filename; it does not serialize writes to the final destination. If two processes write the same output path, the last successful `os.replace` wins. There is no lock, merge, or ordering guarantee; callers needing deterministic ownership must use distinct output paths or coordinate externally.

The analyzer saves a checkpoint after each completed game and writes a final interrupted or failed status when it can handle the interruption or exception. An interrupted in-progress game may not have a completed-game record; the last completed games remain intact.

A completed_with_limits_or_errors report is not a full-dataset PASS. In particular, reaching a non-zero --max-games cap means full PGN coverage has not been established.

## Tests

Focused unit tests are in:

    python -m unittest tests.test_loss_regression_analysis

The focused suite covers analyzer/classifier behavior, focus-player identity, malformed report validation, mate-transition safety, atomic output handling, and known-result PGN fixtures.

The suite includes a small known-result PGN fixture at tests/data/loss_regression_reference.pgn: Fool's Mate (black checkmate win), Scholar's Mate (white checkmate win), and a threefold-repetition draw claim. These are canonical legal test sequences with deterministic rule outcomes, not archival tournament-game records. The fixture is replayed for legality and result validation and is also analyzed end-to-end by the bundled PyChess UCI engine at depth 2.

A separate Stockfish cross-check is enabled only when a stockfish executable is present on PATH. It compares evaluations at depth 4 on two fixture-derived positions using one thread and a 16 MiB hash. It records/validates that both engines return usable scores; it deliberately does not require score equality and is not a strength test. In CI environments without Stockfish, that one test is explicitly skipped.

The remaining unit tests use a deterministic fake analysis engine. No tournament games, SPRT, Elo, or strength claim are part of this stage.

## Not yet delivered by this stage

Work intentionally excluded from this stage:

1. Cross-game aggregation and pattern ranking.
2. Hypothesis/proposal generation and candidate code-target mapping.
3. Broader tactical/positional diagnosis beyond the conservative labels implemented here.
4. Verified causal attribution from replicated PGN patterns to engine source code.
5. Automated acceptance tracking and executable acceptance gates.
6. A three-way equal-resource benchmark harness for original PyChess, candidate PyChess and Stockfish.
7. An independent Holdout design/execution with opening-family/EPD isolation and paired statistical analysis.
8. Any production-engine change or evidence of increased playing strength.

No Fastchess, SPRT, Elo, Stockfish tournament, independent Holdout experiment or large PGN batch was run in this stage.
