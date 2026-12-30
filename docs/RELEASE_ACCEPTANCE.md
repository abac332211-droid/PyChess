# PyChess release acceptance gates

## Scope and status

This document records the release-acceptance limits for the Android application
currently in `main`. The source-level remediations described here are already
present in the integrated code; their inclusion does not promote an APK to
stable, change Android signing status, or constitute human approval.

The stable Android release remains **blocked / awaiting independent human
review**. CI is technical evidence only and covers only the jobs and tests
that actually ran. A stable package still requires physical-device validation,
review of the remaining limitations below, and a separately authorized
signing and publication process.

## Artifact provenance — PR #93 exact tested head

The following artifacts belong to Android run [52769242797](https://github.com/abac332211-droid/PyChess/actions/runs/52769242797) and Browser/Python run [52769242853](https://github.com/abac332211-droid/PyChess/actions/runs/52769242853), both for tested head `ed109d9c94aaeebefc490c52042fe0d776a22b1d`.

- Browser evidence archive: artifact ID `18248623908`; size 1,207,950 bytes; GitHub artifact SHA-256 `3d5509a6989310a929e93362b5ca433d971a5d58b5caf71a72563fc1fbf62e06`. The retained inspection report records a valid ZIP with 15 entries and matching hashes for the four entries listed in `SHA256SUMS`.
- Final Android instrumentation reports: artifact ID `18254625392`; size 1,368 bytes; GitHub artifact SHA-256 `c7f8f20f601680b1a4cb59c261ebe24dc586fcc9efb90af52b59317cb867a8d0`. The retained inspection report records valid ZIP contents, `instrumentation.log` and `runner.log`, both ending in `OK (1 test)`. This is the final attempt-2 report, not the earlier attempt-1 report artifact.
- Installable debug APK artifact archive: artifact ID `18252972241`; size 31,693,544 bytes; GitHub artifact SHA-256 `3fd2bc907a4c24d5cacdac3fb41ffa1b58e39df4d1ddc89a27ec4291e2056cf4`. This digest identifies the uploaded artifact ZIP, not the APK file extracted from it.

The artifact IDs, sizes, digests, run associations and non-expired status were rechecked against GitHub Actions artifact metadata. The retained inspection report additionally records local archive integrity checks for the Browser and Android-report ZIPs. **The APK itself was not downloaded and independently re-hashed in that inspection; its internal APK SHA-256 and any internal `SHA256SUMS.txt` match remain NOT TESTED.** Do not present the artifact ZIP digest as the APK digest. All three artifacts are historical evidence for PR #93's tested head, not artifacts produced by this documentation PR.


## Syzygy contract

The public `python-chess` contract for `Tablebase.probe_wdl(board)` assumes the
position was reached immediately after a pawn move or capture. The leaf wrapper
therefore rejects non-zero halfmove clocks before it calls WDL.

Root candidates are not guaranteed to be zeroing moves. `probe_root` now probes
root children through `probe_dtz(board)`, the public DTZ50'' entry point, rather
than calling `probe_wdl` on arbitrary child positions. DTZ probing consumes the
WDL and DTZ tables internally and returns the rule-50-aware DTZ result. The
wrapper checks mate, stalemate, claimable draws, automatic draws and the
halfmove-clock horizon before assigning a root score. Probe failures cause the
root tablebase shortcut to decline the position rather than publish a
misleading score.

The repository includes small real binary fixtures under
`tests/data/syzygy/`:

- `KQvK.rtbw` and `KQvK.rtbz`
- `KPvK.rtbw` and `KPvK.rtbz`

They are copied from the upstream `niklasf/python-chess` test-data directory;
the fixture README records the upstream blob SHA-1 identifiers. Tests open the
actual files through `chess.syzygy.open_tablebase` and exercise WDL and DTZ
reads. FakeReader tests remain useful for cancellation/failure injection, but
are not counted as evidence that real table files work.

These fixtures are tiny test tables, not a complete six- or seven-piece
tablebase distribution. Users still need a compatible, complete tablebase
directory to benefit from full coverage. The Android package does not bundle
Syzygy tables. The feature must not be described as comprehensive endgame
coverage on the strength of these fixtures alone.

## Game history and draw rules

The web game persists the UCI move list and its declared origin in
addition to the FEN. The server reconstructs a game from the standard initial
position or a validated custom `startFen`, validates every move, and checks
that the resulting FEN matches. A mismatched FEN/history pair is rejected.
The API accepts up to 2,048 plies, subject to the 32 KiB HTTP request-body cap.

The HTTP API exposes:

- `POST /api/status`: automatic terminal status and available draw claims.
- `POST /api/claim`: validates and accepts a threefold or fifty-move claim,
  including a claim made by announcing a legal move.
- `POST /api/play`: validates the player's move, checks automatic endings
  before asking the engine, records the move and engine reply, and returns the
  updated history and claim options.

Automatic statuses include checkmate, stalemate, the engine's insufficient-
material/dead-position result, fivefold repetition and the 75-move rule.
Claimable statuses include threefold repetition and the 50-move rule. The
browser UI displays claim options and blocks further moves once an automatic
or claimed terminal result has been accepted.

**Draw-claim responsibility:** UCI's `bestmove` response does not encode a
player's claim action. The game controller / HTTP layer owns the external claim
action through `/api/claim`. For the engine side, however, claim availability
is also represented inside the search tree as an optional zero-score choice;
the controller accepts a black claim only when a completed search at the
requested depth does not prefer continuing over the draw. Incomplete search
scores must not trigger a claim. This is an application policy and search
semantics, not a new UCI protocol command.

When an API caller supplies a custom FEN with `history: null`, historical
repetitions before that FEN cannot be reconstructed. Such a position supports
the halfmove-clock rules and current-position logic, but **cannot** establish
a threefold/fivefold claim from earlier moves. A real game should send the
complete UCI history and its recorded starting FEN.

## Saved-game migration and accepted claims

The current browser schema is `pychess.game.v2`; the prior schema
`pychess.game.v1` stores `fen`, `mode`, `startFen`, `moves`, and an
optional accepted draw claim. Migration must preserve the current FEN and the
claim result. A complete move list is replayable when its recorded origin is a valid
standard or custom FEN and the list fits the server's 2,048-ply request limit.
In that case it is copied into the v2 `history` field together with the
validated `startFen`. The v1 record is kept as a recovery copy and is not
deleted by migration.

When the legacy record lacks a complete replayable history, the current board
is restored for study, the application clearly marks the history as incomplete,
and play continuation is blocked until a new game is started. Syntactically
invalid or FEN-mismatched history is retained as a recovery copy; it is not
rewritten to `null` or silently discarded. The application must not fabricate
moves, silently reset the saved FEN, or claim that repetition history is
complete.

Accepted human or engine draw claims and automatic terminal results are stored
as local state, but localStorage is not authoritative. On reload, the server
must replay the supplied FEN/history and confirm that the accepted claim is
still available, or that the automatic terminal status matches. An unverified
or mismatched result locks the saved game to study-only mode while preserving
the FEN and raw history for recovery; it must not reopen or continue the game.

## Position-ending semantics and known dead-position limitation

Checkmate takes precedence over the 75-move automatic draw. Stalemate,
insufficient material, fivefold repetition and the 75-move rule are returned as
terminal outcomes. The current material detector covers common cases such as
bare kings, king plus a single bishop or knight, and bishops confined to one
square colour.

It is not a formally exhaustive solver for every possible FIDE dead position
(e.g. all exotic blocked configurations in which no legal sequence can ever
produce mate). Do not describe that detector as exhaustive dead-position
proof. Also do not replace the FIDE “any series of legal moves” test with a
“can force mate” test: two knights against a bare king are not automatically
classified as dead solely because mate cannot be forced. The current detector
conservatively leaves that material class outside its insufficient-material
shortcut. A later release gate should either implement a complete recognized
dead-position test or keep this limitation visible.

## EvalFile and UCI failure behavior

External piece values and piece-square-table entries now have explicit finite
numeric bounds. The evaluator independently rejects non-finite or out-of-range
components and static scores, so a mutated runtime table cannot silently
produce an integer score.

EvalFile is treated as data, not executable Python. The loader parses the
source with Python's AST and accepts only four named assignments containing
literal values. It also accepts the bounded static-PST idiom
`{piece: [0] * 64 for piece in "PNBRQK"}`; it rejects imports, function calls,
arbitrary statements, duplicate assignments, unknown names, oversized files,
and oversized syntax trees. Numeric and table validation is staged, and the
live evaluation tables change only after the entire file passes. This keeps
the existing data-only tuning-file format while preventing a supplied
`.py` EvalFile from executing arbitrary code. Sending
`setoption name EvalFile value <empty>` restores all four default tables.

UCI search inputs are also bounded before search starts: depth/mate/movestogo
are capped at MAX_PLY, time and clock fields at 24 hours, nodes at the signed
64-bit limit, and Move Overhead at 5,000 ms. The Move Overhead option clamps
out-of-range values and reports the clamp.

An exception raised inside the asynchronous UCI search worker is caught at the
worker boundary. The client receives an informational failure line and
`bestmove 0000`, with no fabricated score or PV. The worker's completion
events and active-search reference are still finalized. The actual text
`ponderhit` command is covered by a test running the UCI input loop.

Search cancellation inside the UCI loop has a bounded wait. The worker is
asked to stop and joined for at most 1.5 seconds. If it remains alive, the engine
marks it superseded, retains the active-worker reference, rejects replacement
searches and resource mutations, and terminates the UCI command loop. This avoids
both an unbounded wait and overlapping access to the transposition table or
Syzygy reader. Python does not provide a safe way to force-kill an individual
thread.

On desktop, the UCI loop runs in a child process, so `EngineBridge` can reap the
process after its cancellation deadline and then create a replacement session.
Android is materially different: `_InProcessUCIProcess` runs the UCI loop on a
Python thread inside the application process. Its `kill()` method sends a
cooperative stop request and raises `OSError` if the thread is still alive; it
does not claim to have force-killed it. `EngineBridge._shutdown_session()` then
retains the old session, marks it not ready, and refuses to create a replacement
until `poll()` confirms that the worker has exited. This is deliberately
fail-closed, not automatic recovery. One regression test injects a UCI command
loop that ignores `stop` and `quit`, verifying that the adapter remains alive
and the session is retained. A second regression test exercises the more subtle
nested-worker case: the real UCI command loop receives `stop`, reaches its
bounded worker-join timeout, and exits while a deliberately non-cooperative
`Searcher` thread remains blocked. The Android adapter retains the same
`EngineState` and joins that active search thread before setting its finished
event; therefore `poll()` cannot report process exit while the nested worker is
still alive, and `EngineBridge` cannot treat the session as reaped or create a
replacement. These tests verify fail-closed lifecycle behavior, not recovery of
the user experience without restarting the Android application process; that
remains a device-level release question.

## Graph History Interaction and TT context

The TT key combines the board hash and rule-50 clock with an
order-sensitive rolling 64-bit fingerprint of the reversible history, plus
the search-root-relative ply. The signature is updated in constant time during
`make_move`, restored during `unmake_move`, copied when cloning a position,
and reset after pawn moves, captures, castling-right loss, FEN replacement, and
synthetic null moves. This preserves the move-order information that matters
to `is_search_repetition(ply)` without re-hashing the whole reversible history
at every search node.

The regression suite constructs same-board, same-clock histories with the same
multiset but different order, verifies that their search-repetition
classification differs at the tested ply, and confirms that their TT keys do
not alias. It also compares the rolling signature against a test-side full
rebuild after randomized legal moves, irreversible boundaries and unmake.
A benchmark now compares the incremental key with a full ordered-history
recomputation using equivalent key semantics. The signature remains a
64-bit fingerprint and is therefore theoretically collision-prone; the tests
do not prove the elimination of every possible graph-history interaction in
all search heuristics, extensions, null moves and history-dependent pruning.
Continue treating deeper GHI analysis as a review item.

## Static Exchange Evaluation (SEE)

SEE is implemented for capture ordering only and is disabled by default
(`SearchConfig.use_see_ordering=False`). It follows the least valuable legal
attacker on the contested square, recomputes x-rays after each recapture,
rejects recaptures that expose the moving side's king, and accounts for
en-passant and promotion material. It does not prune captures or claim a
complete minimax of all alternative exchange sequences.

Reference tests cover undefended captures, losing exchanges, rook x-rays,
pinned recapturers, en-passant discovered lines, capture promotions, caller
position immutability, the experimental ordering band, and the guarantee that
normal search keeps MVV-LVA without invoking SEE.

The paired CI benchmark compares default MVV-LVA with opt-in selective SEE on
fixed start, Italian and Scandinavian positions at a fixed depth. The first
full-SEE experiment reduced nodes in two middlegame positions but increased
elapsed time; selective SEE also showed a material time regression in the
Italian and Scandinavian samples despite fewer nodes in one position. The
evidence therefore does not justify enabling SEE by default. Node count, NPS,
elapsed time, best move and principal variation are measured separately.
No Elo or playing-strength improvement is claimed from these small fixed
positions; SEE remains experimental until broader paired games demonstrate a
repeatable benefit.

### Paired benchmark results — commit `168fb7e`

Five repeats at depth 5 compared default MVV-LVA with opt-in selective SEE:

| Position | MVV-LVA time / nodes | Selective SEE time / nodes | Best move |
|---|---:|---:|---|
| Start | 0.123 s / 3,591 | 0.125 s / 3,555 | `b1c3` both |
| Italian middlegame | 0.880 s / 18,585 | 1.166 s / 20,630 | `d6d5` both |
| Scandinavian middlegame | 0.662 s / 15,260 | 0.735 s / 14,263 | `b8d7` both |

Selective SEE had lower NPS in all three positions. The best move and score
were unchanged in these samples. This is not enough data to infer Elo, but it
is enough to reject SEE as the default ordering: it remains experimental and
disabled unless broader tests demonstrate a repeatable wall-clock benefit.

## Required validation

The CI workflow runs the current and new Python tests on both supported
interpreter versions:

```bash
python -m compileall -q engine.py pychess_engine educational_arrows tests tools
python -m unittest discover -v
python engine.py selftest
python engine.py verify
python engine.py perft
```

The browser/HTTP integration and evidence capture runs on Python 3.12. It
exercises the local HTTP server, a real UCI search, the Arabic browser UI, draw
claims, automatic draws, move-history persistence, and the absence of a fallback
move when the UCI search starts from an automatically terminal root. This browser job is not
a second Python 3.11 browser matrix entry.

A successful run demonstrates only the cases exercised by the source tests.
It does not prove correctness for all chess positions, complete Syzygy
coverage, or hardware behavior on a physical Android device.

## Android release policy

The latest exact integrated-source Android evidence is [workflow run
52769242797](https://github.com/abac332211-droid/PyChess/actions/runs/52769242797),
triggered for PR #93 at tested head
`ed109d9c94aaeebefc490c52042fe0d776a22b1d` (tree
`b9f5c1f59ba028eedd4d9906160cf81ddb57977e`). This tree is identical to
current `main` at merge commit
`53fb49728cefa907a86299952dbad90ae2986855`. The Android workflow passed on
`run_attempt=2`; AndroidJUnitRunner reported `OK (1 test)`.

Attempt 1 of the same workflow failed before instrumentation. Its log records
repeated `adb: device offline` responses and then
`Can't find service: package` when installing the APK. The build, alignment,
checksum and artifact-upload steps had completed, but the instrumentation
test did not run successfully in that attempt. Attempt 2 passed; keep both
attempts in the evidence history rather than presenting the run as an
unqualified first-attempt success.

The single instrumentation test method covers the integrated scenarios:
Android API session-token denial/acceptance (introduced by PR #92), WebView
main-frame HTTP 404 failure visibility, stale callback isolation, retrying
the same URL in a fresh WebView, one successful renderer replacement, and a
second renderer termination reaching the bounded failure state without
another retry. It also checks that restart status/progress views are visible
above the replacement WebView and report `isClickable=false`. The overlay
assertion does not dispatch a touch event; it is not direct proof that a real
tap cannot be intercepted. The engine API smoke checks include selected-piece
analysis at requested depth 8, legal moves for the e2 pawn, and a separate
depth-1 best-move request.

PR #92's exact tested head was
`76c3f02c47b67531ef40e7a6341d87a9c3fad13e`; its Android run
[52747751547](https://github.com/abac332211-droid/PyChess/actions/runs/52747751547)
succeeded. PR #93's exact tested head is the source-tree proof cited above.
These results are emulator evidence for the executed test only. They do not
establish physical-device compatibility, exhaustive lifecycle behavior on
all devices, or recovery from a deliberately non-cooperative embedded UCI
worker.

An APK produced while this gate is under review is experimental. It must not
be relabelled stable solely because Android Gradle tasks or the Python CI
workflow succeed. Any stable release remains blocked until:

1. all CI jobs for the exact reviewed commit pass and their artifacts/hashes
   are retained, including the APK native-library 16 KiB ZIP/ELF alignment audit;
2. the debug APK is installed and exercised on at least one physical Android
   device, with device model/API level and observed results recorded;
3. a human reviewer examines the implementation and the known limitations;
4. remaining dead-position and GHI limitations are either accepted explicitly
   or closed with additional proof/tests;
5. the project's distribution rights and applicable license obligations for
   first-party, reconstructed, and bundled third-party material are documented
   and approved. The current repository tree contains no `LICENSE`,
   `LICENCE`, `COPYING`, or `NOTICE` file, and the README's historical-source
   provenance note does not itself establish redistribution rights; and
6. a separately authorized release process signs and publishes the stable
   package.

No human review approval is implied by branch creation, PR creation or CI
success.