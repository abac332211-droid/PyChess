# Opponent strength calibration protocol

## Purpose and current status

The five opponent levels are engine policies, not human skill ratings. The
profiles use different search depths and candidate-selection windows; those
settings alone do not establish that adjacent levels have suitably spaced
playing strength.

The full unbounded 20-pair calibration on commit
`f32e80765fa106ce1891908dd1c67cf8dc406752` completed successfully. It found
that levels 2 and 3 were separated by a ceiling result (the higher level scored
100%), while level 5 scored 93.75% against level 4. These results are evidence
that the original profile settings are not a balanced five-step ladder; they
are not a reason to publish those settings as final Elo levels.

## Reproducible match design

Each opening is played twice, swapping which level has White. Every game uses
two independent `EngineBridge`/UCI processes, so the competitors do not share
transposition tables. The harness uses the real `best_move_for_level()`
implementation and PyChess engine, OwnBook disabled, Hash 32 MB, and one
engine thread. The profile budgets are depth-limited rather than wall-clock
equal; search time is recorded so this cost difference remains visible.

The full calibration continues until an automatic chess termination:
checkmate, stalemate, dead position, fivefold repetition, or the 75-move rule.
Threefold and 50-move claims are not automatically adjudicated. The workflow
timeout is an interruption safeguard only; checkpointed games remain
`in_progress` and are never converted into draws.

Every report records the commit, effective profiles, environment, seed,
opening names and SHA-256, per-game UCI history, terminal FEN, ply count,
move counts, search elapsed time, start time, and completion time. Reports
checkpoint atomically after opening setup and every eight plies.

## Statistical interpretation

The independent sampling unit is the two-game color-swapped opening pair.
The headline score and percentile bootstrap interval resample those opening
pairs, never the individual games. The report additionally includes a paired
opening-level sign test: pairs on which the higher level scores more than 0.5
are wins, those below 0.5 are losses, and exact 0.5 pairs are ties excluded
from the sign-test denominator. Its Wilson interval and exact two-sided
binomial p-value are reported as a robustness check.

A percentile bootstrap interval can degenerate at a boundary when all sampled
opening-pair scores are identical (for example, 20/20 pair wins). Such an
interval must not be described as zero uncertainty. It is flagged and shown
alongside the non-degenerate opening-level sign interval. Elo is converted
from the observed mean score only when it is strictly between zero and one;
it is a sample estimate between configured PyChess policies, not human Elo,
not a stable public rating, and not release certification.

Exploratory runs with fewer than 20 complete pairs are explicitly
`INSUFFICIENT_SAMPLE`; they select candidate settings only. They cannot
establish a final ordering or be used as confirmation.

## Sequential tuning plan

Levels 3 and 4 remain frozen as reference profiles during tuning.

1. **Tune level 2 against frozen level 3.** Explore progressively stronger
   level-2 candidate profiles and seek a level-2 score around 35–40% (thus
   level 3 around 60–65%). Keep the current level-2 depth and MultiPV fixed
   during the first grid, varying only `max_loss_cp`.
2. **Freeze the selected level 2, then tune level 1 against it.** Seek a
   level-1 score around 35–40%. Do not weaken level 2 to make level 1 appear
   more competitive.
3. **Tune level 5 against frozen level 4.** Seek a level-5 score around
   60–65%, varying its search budget/candidate policy as predeclared.
4. Freeze all five effective profiles and run all four adjacent comparisons
   on the independent holdout set with 20 paired openings per comparison.

The 20 original opening lines form the exploration dataset. A separate,
predeclared 20-opening set is reserved for confirmation; these sets are
validated and checked for disjoint names before a run. Confirmation requires
all five complete profile snapshots in the experiment input, and always runs
the four adjacent comparisons with the same frozen profile set.

The target bands are engineering goals, not hard acceptance laws. A candidate
is chosen from exploration only; final acceptance depends on the independent
holdout results and the uncertainty intervals. If an interval is inconclusive
or the target band is not reached, expand the holdout sample rather than
selecting a result from the exploration set.

## Commands

Baseline full comparison:

~~~bash
python tools/benchmark_opponent_strength.py --pair 2-3 --pairs 20 --seed 20261209 --output artifacts/base-2-3.json
~~~

Exploratory candidate (example level 2 window):

~~~bash
python tools/benchmark_opponent_tuning.py \
  --stage explore-l2 --pair 2-3 --candidate-id l2-loss-60 \
  --overrides-json '{"2":{"max_loss_cp":60}}' \
  --pairs 8 --seed 20261216 --output artifacts/l2-loss-60.json
~~~

Level-1 exploration must include the already selected level-2 profile in
`--overrides-json`; level-5 exploration changes only level 5 while level 4
remains frozen. Confirmation requires an exact snapshot of all five profiles,
with all four fields (`depth`, `multipv`, `max_loss_cp`, `mate_slack`) per
level, and runs 20 holdout pairs for each adjacent comparison.

No tuning candidate is written into production profile constants by the
benchmark harness. Final profile edits require a separate, reviewed change
after the independent confirmation succeeds.


## Reconfirmation after an earlier holdout has been inspected

The original 20-opening confirmation set is no longer an untouched holdout after it has
been used to inspect the original production ladder. A later candidate selected from
exploration must therefore not be declared independently confirmed by reusing that
same set. The tuning harness provides a third, disjoint 20-opening set,
`FINAL_CONFIRMATION_OPENINGS`, for a preselected candidate's final confirmation.

For the current level-2 candidate, the full frozen snapshot is:
- Level 1: depth 2, MultiPV 5, max-loss 300 cp, mate slack 4.
- Level 2 candidate: depth 3, MultiPV 4, max-loss 15 cp, mate slack 3.
- Level 3: depth 3, MultiPV 1, max-loss 0 cp, mate slack 0.
- Level 4: depth 4, MultiPV 2, max-loss 30 cp, mate slack 1.
- Level 5: depth 5, MultiPV 1, max-loss 0 cp, mate slack 0.

The final confirmation runs all four adjacent comparisons on the same new 20 opening
pairs, with colors swapped inside each pair. The result for 2-3 is the direct test of
the selected level-2 candidate against frozen level 3; the other three comparisons
check that the proposed frozen ladder has not introduced a different adjacent-level
ordering problem. A successful workflow means the experiment completed and produced
auditable reports. It does not itself mean that the target band was achieved or that
the profile is approved for production. The score interval and opening-pair sign
interval must be reviewed separately against the target; inconclusive results require
more untouched openings, not repeated tuning on this final set.
