# Educational search depth 2-8

## User-visible behavior

The educational analysis selector offers depths 2, 3, 4, 5, 6, 7 and 8 in both the web UI and the Android-embedded web UI. Depth 3 remains selected by default. Depths 6-8 are optional and are described as slower, deeper analysis levels.

Depth is the UCI search depth measured in plies (half-moves). It is not a count of complete white-plus-black move pairs: depth 8 is eight plies, or four full move pairs.

The server already accepts depths 1-8 and already defaults to 3. This feature must not raise the server maximum, lower its minimum, change the default, change the search algorithm/evaluation, or retune opponent levels. The opponent difficulty selector is independent and remains hidden in play mode. The requested depth is supplied to both selected-piece analysis and full-position best-move analysis by the existing UI code.

The result UI must continue to show the engine-reported completed depth. It must never label a partial MultiPV iteration as a completed requested depth. If depth 8 is requested but the engine returns only a complete depth 7, the result must say depth 7 and retain its incomplete-result warning.

## Timeout and cancellation semantics

- If the UCI engine returns `bestmove` after a stop request, the API reports the last complete depth actually received; it does not claim that the requested depth was reached.
- If the hard server search deadline expires before a usable `bestmove` is returned, the endpoint responds with HTTP 504. It does not promise a partial-depth payload in this case; clients must treat this as a timeout, not as a completed depth-zero search.
- A cancelled or superseded selected-piece analysis responds as stale (HTTP 409). Stale responses are not annotated with a requested/completed-depth warning because no completed result is being presented.

## Desktop UCI performance benchmark

The separate benchmark script measures two workloads independently:

1. best: one full-position principal variation with MultiPV=1 and no root move restriction.
2. multipv: every legal root move of one selected piece, using the UCI searchmoves restriction and MultiPV equal to the legal move count for that piece.

The default corpus contains a low-branching opening pawn and a high-branching middlegame queen. The latter is deliberately included to make the MultiPV workload materially different from a one-line best-move search.

Each trial starts a fresh engine process and hash table. The protocol fixes Hash=32 MB, Threads=1 and OwnBook=false. The report records the commit (when available), runtime/platform, opening position, selected square, number of legal root moves, requested and completed depth, wall-clock search time, engine time, nodes, NPS, score, PV, bestmove, timeout state and errors. Summary medians are computed only from completed trials; incomplete trials remain visible and are not silently folded into successful medians.

Run from the repository root:

~~~bash
python tools/benchmark_search_depth.py \
  --depths 5,6,7,8 \
  --modes best,multipv \
  --repetitions 3 \
  --timeout-seconds 90 \
  --output artifacts/search-depth-benchmark.json
~~~

A timeout or incomplete depth is recorded in the JSON and causes a non-zero exit code. The benchmark is a performance comparison, not a strength/Elo test. Results from different CPUs, thermal conditions, Python versions or devices must not be compared as if they were a controlled experiment.

## Android verification gate

The Android CI workflow validates asset parity, builds the APK and runs emulator instrumentation. That is useful automated coverage, but it is not physical-device performance evidence.

Before release, install the APK produced from the exact reviewed commit on at least one representative physical Android device. For each depth 5, 6, 7 and 8, run both full-position best-move analysis and selected-piece MultiPV analysis, including a high-branching piece. Repeat each scenario at least five times after noting device model, Android version, battery/thermal state and app build SHA.

Record the requested depth, completed depth, elapsed time, whether the result was complete, whether cancellation returned control promptly, peak memory/CPU observations and any ANR/crash. Compare the median and p95 separately for best-move and MultiPV. Do not promote depth 8 to the default, change opponent levels, or declare release readiness on the basis of desktop timings or emulator CI alone.

## Acceptance boundaries

- Both HTML copies expose exactly depths 2-8 and keep 3 selected by default.
- Server behavior remains: default 3, valid depth range 1-8, and rejection of 0 and values above 8.
- Best-move and selected-piece analyses both pass the selected UI depth through unchanged.
- The reported depth is the actual completed depth; partial MultiPV groups are not presented as complete rankings.
- Existing request cancellation and UCI process-reaping guarantees continue to pass.
- Standard Python/browser CI and Android emulator CI pass for the exact PR head.
- Physical Android performance verification is documented separately before release.
