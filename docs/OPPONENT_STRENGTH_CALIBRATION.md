# Opponent strength calibration protocol

## Purpose

The five opponent levels are engine policies, not human skill ratings. The
profiles use different search depths and candidate-selection windows; those
settings alone do not demonstrate that adjacent levels have measurably
different playing strength.

## Reproducible match design

Run one adjacent comparison at a time:

~~~bash
python -m pip install --require-hashes -r requirements-test.txt
python tools/benchmark_opponent_strength.py --pair 1-2 --pairs 20 --seed 20261209 --max-plies 300
~~~

Repeat for `2-3`, `3-4`, and `4-5`. The harness:

- Uses 20 predeclared legal opening lines, validated against the repository's
  own legal-move generator before matches start.
- Plays each opening twice, swapping which level has White.
- Uses two independent `EngineBridge`/UCI processes per game; the competitors
  do not share transposition tables.
- Uses the actual `best_move_for_level()` implementation and real PyChess UCI
  engine, with OwnBook disabled, Hash 32 MB, and one engine thread.
- Records the exact repository commit, environment, opening-set hash, every
  game result, ply count, per-side move count, and search elapsed time.
- Records the full UCI move history, final FEN, halfmove clock, and fullmove
  number so capped games can be replayed and audited.
- Rechecks terminal status immediately after the final permitted ply, so a
  game ending exactly at the configured boundary is not mislabeled as censored.
- Forms one statistical observation from the two color-swapped games for each
  opening. It bootstraps those paired-opening clusters (10,000 resamples) for
  a 95% percentile interval, then transforms the score and interval to an
  indicative Elo difference where finite.

This is a depth-limited comparison, not a fixed wall-clock time-control match.
The profiles intentionally receive different depth budgets; timing is recorded
so the compute-cost difference remains visible.

## Interpretation and fail-closed rules

- A result with fewer than 20 complete opening pairs is `INSUFFICIENT_SAMPLE`.
- If either color game is censored by the ply cap, the pair is incomplete and
  no confidence interval or strength conclusion is emitted.
- `EVIDENCE_HIGHER_LEVEL_STRONGER` requires the 95% score interval for the
  higher-numbered level to be entirely above 0.50.
- `EVIDENCE_ORDERING_REVERSED` requires the interval to be entirely below 0.50.
- Otherwise the result is `INCONCLUSIVE`.
- A boundary score of exactly 0 or 1 has no finite Elo conversion and is
  reported as null rather than as an infinite rating.
- Elo is a sample estimate between two PyChess policies, not human Elo, not a
  stable public rating, and not a release certification.

A useful next stage after these 20-pair comparisons is a larger multi-opening
run (for example 100+ paired openings) and a sequential test with a
pre-registered practical effect size. The current bootstrap interval is a
descriptive first-stage uncertainty estimate; it does not replace SPRT or a
full rating pool.

## Automated execution

The `opponent-strength-calibration` Actions workflow runs a small 1-vs-2
smoke match on pushes to the feature branch. For full comparisons, run the
workflow manually from GitHub Actions, select one adjacent pair, and set
`pairs=20`. Download the JSON artifact and retain it with the tested commit.
