# PyChess v5.4.2 — Engineering Audit and Review Gates

**Branch:** `review/pychess-v5.4.2`  
**Pull request:** [#1](https://github.com/abac332211-droid/PyChess/pull/1)  
**Status:** Review snapshot only — not approved as a complete or tested release.

## 1. Scope and evidence

This document consolidates the engineering concerns and acceptance requirements discussed during the PyChess review. It is a review specification and test plan; it is **not** a claim that every issue below is currently present in the implementation, nor evidence that a fix or test has passed.

The branch currently contains the v5.4.2 patch files listed in the pull request. The repository's `main` branch was inspected and contains only its initial README. Eight required v5.4.1 baseline files are absent from this branch; see [V5.4.2_BASELINE_GAPS.md](../V5.4.2_BASELINE_GAPS.md).

The missing modules are direct imports of files already submitted:
- `pychess_engine/position.py` imports `constants.py` and `eval.py`.
- `pychess_engine/search.py` imports `eval.py` and `constants.py`.
- `pychess_engine/uci.py` imports `book.py`, `constants.py`, and `eval.py`.
- `engine.py` imports `constants.py`, `eval.py`, and `perft.py`.

Consequently, the current branch is not self-contained and the test suite cannot be treated as runnable from this snapshot. No test execution is claimed here.

## 2. Required engineering review

### 2.1 Incremental Zobrist hashing

A make/unmake round trip returning to the original hash is necessary but not sufficient. Verify the hash independently from the complete position state after **every** make and every unmake:

`compute_zobrist(board, turn, castling, ep)`

At each transition, compare the independently recomputed value with:
- `pos.hash`;
- the current history entry, when history stores hashes;
- the saved pre-move hash and complete position state after unmake.

Required coverage:
- ordinary quiet moves and captures;
- en passant, including creation and expiration of the en-passant square;
- promotions and capture-promotions;
- short and long castling;
- loss of castling rights by king/rook movement and rook capture;
- side-to-move changes;
- multi-ply sequences, followed by complete reverse unmake.

The existing `engine.py verify` implementation contains a useful forward-hash check and restoration check over selected FENs and legal one-ply moves. Extend coverage to multi-ply sequences and the special transitions above; do not rely only on a round-trip assertion.

### 2.2 Quiescence search and terminal positions

Review terminal-state ordering in quiescence:
- Detect checkmate and stalemate before stand-pat evaluation or a beta cutoff.
- A stalemate must score as a draw even when the static evaluation is winning for one side.
- Checkmate must take precedence over the 50-move draw check when the side to move has no legal moves and is checkmated.
- Never use stand pat while in check. Generate and search legal check evasions; if none exist, return the mate score.
- Keep repetition and applicable move-count draw handling consistent with the engine's rules and search ply.

Tests should cover stalemate with a materially winning side, checkmate at halfmove counters 100 and 150, check-evasion positions, and positions where at least one legal evasion exists.

### 2.3 Exact node limits and stop behavior

For `go nodes N`, stop at the requested node limit rather than merely checking the limit between completed iterative-deepening depths. The completed search must report the final node count and must not silently exceed the limit.

A test that sends `quit` immediately after `go nodes N` is not proof of compliance. Wait for search completion, capture the final `info nodes`/searcher node count, and assert the exact bound. Retain a direct unit test such as the submitted `node_limit=100` case and add protocol-level coverage.

### 2.4 Syzygy WDL/DTZ and rule-aware root probing

- Treat WDL `+1` (cursed win) and `-1` (blessed loss) as draws under the 50-move rule where appropriate; do not report them as unconditional wins/losses.
- Respect the halfmove clock and DTZ when determining whether a nominal tablebase win can be realized before the claimable 50-move draw.
- If any required root child probe fails, abort the tablebase root choice and fall back to the normal search. Never select a best move from only the subset of children that happened to probe successfully.
- Preserve checkmate precedence and avoid choices that cause a draw by repetition when a winning alternative exists.

Add cases near the 50-move boundary, including cursed/blessed outcomes and a partial-probe failure. The submitted fake-reader tests are useful regression scaffolding but do not replace testing against real tablebases when available.

### 2.5 Transposition-table memory allocation and resizing

The nominal bytes-per-entry calculation is not sufficient evidence of safe allocation. Exercise:
- minimum and maximum supported hash sizes;
- invalid, zero, and out-of-range sizes;
- resize up and down;
- replacement of all backing arrays together;
- clearing or invalidating old entries after resize;
- release of old arrays and absence of stale references;
- reported allocated memory versus the configured cap.

Check that all parallel arrays have matching lengths after every resize and that allocation failures are handled without leaving a partially replaced table.

### 2.6 Ponder and UCI search-thread lifecycle — release blocker

Ponder replacement must have a per-search lifecycle. A shared hit event that can be cleared before the old search reaches its wait point can leave that search waiting indefinitely. A stop request alone does not prove that the worker has exited.

Required behavior:
- Each search owns its own `ponder_hit_event`, `done_event`, stop state, and thread reference.
- When a search is superseded, signal its stop condition and wait for that exact worker to finish before starting a replacement search.
- After joining, verify `thread.is_alive()` is false; a timed join by itself is not proof of termination.
- Do not allow two search workers to overlap on state that is not designed for concurrent use. If the TT is shared, document and verify its concurrency model.
- Check stop and node/time limits frequently enough, including inside the main node-search path.
- Emit exactly one `bestmove` for a completed non-ponder search, and do not emit it before `ponderhit` for a ponder search.

Stress-test rapid ponder replacement repeatedly, not just once. The submitted `test_uci_concurrency.py` contains a repeated replacement regression case; it still needs to be executed after the baseline is restored.

### 2.7 Test validity and coverage

The pull request currently contains tests for rules/draws, search, Syzygy, TT, and UCI concurrency. The test files are proposed coverage, not test results.

The previously recorded baseline issue in `tests/test_eval.py` must be reviewed before accepting a green self-test:
- one FEN places a white pawn on h1, which strict FEN validation rejects;
- an expected evaluation was recorded as conflicting with the configured endgame pawn value of 120 when the temporary PST arrays are zero.

Restore the original baseline test, verify the exact assertion and position, then correct the test fixture or expectation based on the intended evaluation semantics. Do not weaken strict FEN validation merely to make an invalid test position pass.

### 2.8 Strength testing and SPRT claims

Self-play or playing the engine against itself is not an Elo measurement by itself. A defensible strength test must pin:
- the exact engine commits and build flags;
- hardware, operating system, thread count, hash size, time control, and opening suite;
- opening/game pair methodology and adjudication rules;
- engine options and any tablebase/book configuration;
- SPRT hypotheses, bounds, and stopping criteria before games begin.

Do not report a claimed Elo gain or an SPRT conclusion from a game count alone. Reaching a preselected maximum number of games does not automatically accept either hypothesis.

### 2.9 Release packaging

This branch is source code only. No EXE, APK, installer, signed binary, or reproducible release artifact is included. Packaging must be a separate release gate after source completeness, tests, and UCI smoke tests pass.

## 3. Minimum verification sequence after restoring the baseline

Run from the repository root and preserve complete output with the tested commit SHA:

1. `python engine.py selftest`
2. `python engine.py verify`
3. `python engine.py perft`
4. UCI smoke tests covering `uci`, `isready`, `position`, `go depth`, `go nodes`, `stop`, `ponder`, `ponderhit`, and `quit`.
5. Repeated ponder-replacement/concurrency regression runs.
6. Independent make/unmake hash checks over special moves and multi-ply sequences.
7. Only after correctness gates pass: controlled strength testing and separately reproducible packaging.

The three `engine.py` commands are present in the submitted launcher, but currently depend on the missing baseline modules.

## 4. Current decision

**Do not merge, tag, or publish this branch as a complete v5.4.2 release yet.** First restore the exact eight baseline files, resolve the known evaluation-test fixture issue, run and record the verification sequence, and obtain expert review of the concurrency, hashing, quiescence, Syzygy, and TT behavior.

No Elo, test-pass, packaging, or release-readiness claim is made by this audit.
