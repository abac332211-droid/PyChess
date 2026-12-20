# TT-01 Base / Candidate performance benchmark

This branch is an isolated benchmark workspace. It is based on the frozen Base
revision and does not change PR #63, main, or either measured source tree.

## Pinned source revisions

- A (Base): 95bb9f9b410936c8c9e6b946f543bb3a00e92faf
- B (Candidate): 7b7243f0a6949306ee4e0ece2c7350bbe050ecbb

The workflow checks out both revisions into separate directories and verifies
git rev-parse HEAD before running a single trial. A SHA mismatch or dirty
checkout stops that shard before measurements begin.

## Workload

- Starting Position and Kiwipete (the fixed FENs in the runner).
- Search depths 5, 6, 7, and 8.
- Ten repetitions per source, position, depth, and Python version.
- Python 3.11 and Python 3.12.
- Total expected measurements: 320; expected matched A/B pairs: 160.

## Fixed search conditions

- Hash: 32 MB, with the engine's actual allocated capacity checked from stderr.
- Threads: 1 (the engine advertises a maximum of one).
- MultiPV: 1.
- OwnBook: false.
- A new UCI engine process and therefore a new transposition table for every
  individual measurement.
- The same FEN, depth, runtime version, and settings for both members of each
  pair.
- Odd repetitions run A then B; even repetitions run B then A.
- PYTHONHASHSEED=0 is set for every engine process.

Per-depth timeouts follow the existing benchmark envelope: depths 5 and 6,
120 seconds; depth 7, 600 seconds; depth 8, 1,200 seconds. A timeout is an
incomplete measurement, never a successful run.

## Measurements

The runner records wall time from sending go depth N until bestmove, the
engine's completed-depth nodes/NPS/score/PV, best move, process startup time,
actual Hash allocation evidence, standard error, exact source SHA, and runtime
environment. Search elapsed time excludes process startup and TT allocation;
those are recorded separately so the timing scope is explicit.

The merger reports mean, median, and sample standard deviation for elapsed
time, nodes, and NPS for each source. It also computes paired percentage
changes for Candidate relative to Base and counts BestMove/score/PV matches.

Positive elapsed-time change means Candidate is slower; negative means faster.
A change in nodes or PV is reported as observed and is not silently normalized.

## Reproducibility and completeness

The workflow is started by pushing the benchmark workflow to this branch (or
by manually dispatching it on this branch). Matrix shards are uploaded even
when a benchmark step fails. The aggregation job commits the raw JSONL,
environment details, summary JSON/Markdown, manifest, and SHA-256 checksums
under benchmarks/tt01/results/<workflow-run-id>/.

The summary is COMPLETE only when all 320 expected measurements are present,
valid, use the two exact source SHAs, complete the requested depths, and verify
the required settings. Missing, invalid, and timed-out samples are listed;
they are never imputed or replaced.

This benchmark measures the net performance difference between the two pinned
source trees. It does not, by itself, isolate a single line-level causal effect
or prove an Elo/playing-strength change. It is not a substitute for correctness
tests or independent code review.

## Entry points

- tools/benchmark_tt01_base_candidate.py: source verification and paired
  direct UCI measurements.
- tools/summarize_tt01_base_candidate.py: strict aggregation, pair analysis,
  completeness validation, and evidence checksums.
- .github/workflows/tt01-base-vs-candidate.yml: Python 3.11/3.12 execution
  and publication to this branch.
