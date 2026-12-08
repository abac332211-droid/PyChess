# PyChess v5.4.2 — Static Source Review Findings

**Reviewed ref:** `review/pychess-v5.4.2`  
**Review scope:** source files present in the branch at the time of inspection.  
**Method:** static inspection of the submitted source; no Python tests were executed.  
**Important:** findings below are source-level findings, not a substitute for runtime reproduction. Algorithm changes are intentionally deferred until the exact v5.4.1 baseline is restored.

## Confirmed source-level defects or gaps

### SR-01 — Transposition-table cutoffs are not keyed by the halfmove clock

- `pychess_engine/search.py`: the TT probe uses `self.tt.probe(self.pos.hash, ...)` (around line 219); stores also use `self.pos.hash` (around line 333).
- `pychess_engine/tt.py`: the table compares only the supplied 64-bit key; no halfmove-clock context is stored separately.
- The position Zobrist key deliberately represents board/side/castling/en-passant state, not the halfmove counter. Identical board states at different halfmove clocks can therefore reuse a score/bound even though the 50-move draw horizon differs.
- Required correction: retain the board hash for repetition and position identity, but include a rule-clock context in TT score validity (or prohibit TT cutoffs in contexts where the stored result is not safe). TT moves may still be used for ordering when only the score is invalid.
- Required regression: same board hash with halfmove 0 and 99, seed a TT score in one context, and prove it cannot cause a false cutoff in the other.

### SR-02 — Null-move search resets the halfmove clock to zero

- `pychess_engine/search.py`: the null-move block sets `self.pos.halfmove = 0` (around line 242) before the recursive search.
- This gives the artificial null position a fresh 50-move horizon and can suppress a draw that should be visible in the real search context.
- Required correction: define explicit null-search draw/repetition semantics. Preserve and restore the real clock and avoid evaluating a null subtree as though a pawn move or capture reset the counter; disable null pruning where a correct rule-aware null subtree cannot be guaranteed.
- Required regression: positions near the 50-move threshold with null move enabled/disabled, including cases where a null cutoff would otherwise conceal a draw.

### SR-03 — TT resize is not atomic and has no 4096 MB upper bound

- `pychess_engine/tt.py`: `resize()` clears the existing five arrays, updates `size`/`mask`, then allocates replacement arrays one at a time (around lines 38–56).
- If an allocation raises `MemoryError`, the object can be left with partially allocated arrays and metadata that no longer agree. The old valid table has already been discarded.
- `resize()` clamps only the lower bound. `pychess_engine/uci.py` similarly applies `max(1, int(value))` (around line 212), while UCI advertises 1–4096 MB (around line 271). Requests greater than 4096 are not clamped/rejected.
- Required correction: validate integer input in the advertised range, allocate all five new arrays into local variables, and atomically swap arrays/size/mask only after all allocations succeed. On failure, preserve the old table.
- Required regression: minimum/maximum and invalid requests, simulated `MemoryError`, equal array lengths, preserved old table after failure, and absence of stale references.

### SR-04 — Maximum-ply exits bypass terminal-position detection

- `pychess_engine/search.py`: both `quiesce()` and `negamax()` return `self.pos.evaluate()` immediately at `ply >= MAX_PLY - 2` (around lines 137–138 and 178–179).
- Those exits do not first establish checkmate/stalemate/draw status. A terminal position reached exactly at the ply guard can therefore receive a static evaluation.
- Required correction: terminal detection must precede the safety evaluation at the maximum ply, including legal-evasion handling when in check.
- Required regression: checkmate and stalemate exactly at the ply guard, both with large material evaluations.

### SR-05 — Quiescence does not check search repetition

- `quiesce()` checks stop, maximum ply, check, legal moves, halfmove count, and insufficient material, but does not call `is_search_repetition()` before stand pat or capture search.
- Repeated positions can therefore be re-explored inside the quiescence tree without the repetition draw logic used by `negamax()`.
- Required correction: apply the engine's search-repetition semantics in quiescence, with tests for reversible capture/check sequences and repetition reached at qsearch nodes.

### SR-06 — Search timing uses wall-clock time

- `pychess_engine/search.py` initializes and checks elapsed time using `time.time()` (around lines 73, 110, 380, 437, and 482).
- `pychess_engine/uci.py` also uses `time.time()` when reporting elapsed time and starting a ponder budget (around lines 176 and 322).
- Wall-clock adjustments can move backward/forward. Search deadlines and elapsed durations should use `time.monotonic()` or `time.perf_counter()`, with wall time reserved for timestamps.
- Required regression: inject a monotonic clock or fake clock to verify deterministic deadline/ponder-budget behavior.

### SR-07 — The advertised UCI Ponder option is not applied to search dispatch

- `EngineState` stores `engine.ponder`, and `handle_setoption()` updates it for the `Ponder` option.
- `handle_go()` derives behavior from the `ponder` token in `go` and does not consult `engine.ponder`. Thus the advertised setting currently does not govern whether ponder mode is enabled.
- Required correction: define and implement the intended UCI option contract, then test both setting values against `go ponder`, `ponderhit`, stop, and replacement behavior.

## Important behavior already present — do not regress

### UCI worker serialization and per-search events

Static inspection shows:
- each `Searcher` creates its own `ponder_hit_event` and `done_event`;
- `stop_active_search()` requests stop, joins the previous thread, waits for its completion event, and clears it only if it is still the active searcher;
- `handle_go()` stops/supersedes the previous worker before installing the next one;
- the search worker suppresses `bestmove` for superseded searches.

This is a meaningful safeguard against overlapping search workers. Preserve it, then stress-test it. The unbounded join can block the UCI input loop if a worker fails to respond; add diagnostics/timeouts only if they retain the no-overlap guarantee.

### Node counting

`Searcher._tick()` increments nodes and sets stop when `nodes >= node_limit`. This suggests a strict node bound at the searcher level, but it is not evidence of end-to-end UCI compliance. The current tests include a direct Searcher node-limit assertion; a protocol-level test must wait for completion and assert the final reported node count.

### Syzygy root fallback

The current root probe returns `(None, None)` if a child probe raises, rather than selecting a move from only the successfully probed subset. It also scores WDL ±1 as zero. Preserve these properties while adding clock-boundary, repetition, and real-tablebase tests.

## Verification status

- Static source review: completed for the files listed in the v5.4.2 branch tree.
- Runtime execution: not run; local runtime could not fetch a clean checkout, and required source files are absent.
- Full test suite / selftest / verify / perft / UCI matrix: blocked until exact baseline restoration.
- No algorithm fix is claimed by this document.
