# PyChess release acceptance gates

## Scope and status

This change set is a source-level remediation gate for any future stable Android
release. It does not promote an APK to stable, alter Android signing status, or
constitute human approval. The human review state remains **blocked / awaiting
a human reviewer**. CI is technical evidence only.

The validation branch is based on `main` and is intended to be reviewed in a
separate pull request. It must not be merged until a human reviewer has examined
the implementation, test results and the remaining limitations below.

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
proof. A later release gate should either implement a complete recognized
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

An APK produced while this gate is under review is experimental. It must not
be relabelled stable solely because Android Gradle tasks or the Python CI
workflow succeed. Any stable release remains blocked until:

1. all CI jobs for the reviewed commit pass and their artifacts/hashes are
   retained;
2. a human reviewer examines the implementation and the known limitations;
3. remaining dead-position and GHI limitations are either accepted explicitly
   or closed with additional proof/tests; and
4. a separately authorized release process signs and publishes the stable
   package.

No human review approval is implied by branch creation, PR creation or CI
success.


## Game persistence and recovery hardening

The persistence follow-up is isolated on hardening/game-persistence-recovery-2026-12-10, based on the then-current integration head of PR #19. It does not modify main or the PR #19 branch.

### Storage keys

| Key | Purpose | Retention policy |
|---|---|---|
| pychess.game.v2 | Active saved game | Current validated game only |
| pychess.game.recovery.v1 | Last independently verified recovery snapshot | One bounded snapshot, replaced only as part of a verified save |
| pychess.game.v1 | Older Android/Web save format | Read-compatible; never deleted by migration |
| pychess.game.corrupt.v1 | Original active raw value that could not be verified | One bounded archive slot; never silently overwritten |
| pychess.game.recovery.corrupt.v1 | Original recovery raw value that could not be verified | One bounded archive slot; never silently overwritten |

The recovery copy is not a JSON copy of arbitrary current memory. It is the previous snapshot that passed server validation and structural checks. A save first verifies the snapshot and its 32 KiB UTF-8 bound, then writes and reads back the recovery value, then writes and reads back the active value. Only full success updates the in-memory last-verified marker. A failed write or read-back never deletes either slot; if the active write reached storage but could not be read back, the previous verified recovery snapshot remains available.

### Restore and trust decisions

1. Read the active v2 value. A storage exception is not treated as an empty key.
2. Parse and structurally inspect it. Keep malformed or structurally invalid raw values; do not remove them.
3. If the active record cannot be trusted, inspect the recovery slot independently. A recovery candidate is not promoted until the server validates its FEN/history/claim/result.
4. If neither game history nor a trustworthy recovery record is available but the FEN is displayable, keep the board available for study and lock play. Do not invent a move history.
5. Read v1 only when no usable v2/recovery record is selected. Full histories are revalidated before migration; position-only legacy saves remain study-only. The v1 key is retained.
6. A recovered older copy is identified to the user. The active raw data is retained in the bounded corruption archive before the recovered copy can replace the active key.

The app distinguishes integrity failures (illegal UCI history, FEN/history mismatch, invalid claim/result, malformed fields) from temporary failures (network disconnect, HTTP 5xx/504, timeout, unavailable engine, or request cancellation). Temporary failures leave FEN, start FEN, move history, claim, result and storage values untouched. A stale request cannot update the current game after a newer request or cancellation.

### Limits and evidence policy

- localStorage remains local to the browser/WebView profile; there is no cloud sync or cross-device copy.
- Browser storage can be cleared externally, and a storage quota/security policy can prevent a write. In that case the game can remain in memory where safe, but the UI must not claim it was saved.
- Corruption archives are deliberately bounded to one raw value per slot. If a slot is occupied by a different corrupt value, or the raw record is too large for the bounded archive, the original active/recovery key is left untouched and automatic overwrite is blocked.
- This mechanism is not an absolute guarantee against browser/device data removal, filesystem damage, or application uninstall.
- Playwright assertions inspect the actual localStorage keys after injected read/write failures and service failures. Android instrumentation separately checks v1 migration, v2/recovery creation, v1 retention, and persistence across WebView reload/renderer recreation.
- CI must retain the tested commit SHA, browser evidence JSON, screenshots, SHA-256 manifest, APK checksum and Android instrumentation reports. A green Python/browser job is not Android evidence; APK assembly is not instrumentation evidence; emulator success is not physical-device acceptance.

The test outcomes for a given revision are recorded by the workflow run and its artifacts. No check is treated as passed merely because it was added to the source.
