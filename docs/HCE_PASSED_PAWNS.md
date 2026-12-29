# HCE: passed-pawn evaluation

**Status:** functional feature candidate; no playing-strength or Elo claim.

## Scope

This change adds only a passed-pawn term to the existing tapered handcrafted evaluation (HCE), its regression tests, and this document. It does not change search, move ordering, transposition tables, UCI behavior, Android code, benchmark tooling, opponent profiles, or CI workflows.

## Definition

A pawn is treated as passed when no opposing pawn is ahead of it on the same file or either adjacent file. The implementation uses per-file row masks and accumulates white-relative middlegame (MG) and endgame (EG) bonuses. The existing phase interpolation blends these terms.

| Advancement index | MG bonus | EG bonus |
|---:|---:|---:|
| 0 | 0 cp | 0 cp |
| 1 | 4 cp | 8 cp |
| 2 | 8 cp | 16 cp |
| 3 | 16 cp | 32 cp |
| 4 | 28 cp | 55 cp |
| 5 | 48 cp | 90 cp |
| 6 | 80 cp | 150 cp |

Index 6 is retained for defensive handling of synthetic board arrays; a legal unpromoted pawn cannot occupy the promotion rank without promoting. The maximum reachable advancement index for a legal passer is 5. The schedule is preserved unchanged.

## Safety bound

`MAX_STATIC_EVAL_CP` is 98,000 cp. The conservative component bound is 96,500 cp: 87,200 cp for the bounded material/PST component plus at most 9,300 cp for 62 passed-pawn bonuses of 150 cp. This remains below `MATE_THRESHOLD = 99,000`. No material values, piece-square tables, or search mate constants are changed.

## Functional coverage

`tests/test_eval.py` covers both colours and all advancement indices, same/adjacent-file blockers, pawns behind the passer, board edges, multiple passers, colour/rank mirror symmetry, independent MG/EG tables, tapered phase isolation, independent python-chess reference comparisons, and the exact static-evaluation boundary including overflow rejection.

## Limitations

This term does not model king distance to promotion, non-pawn blockades, friendly pawn support, connected passers, or pawn races. These are explicitly outside this feature's scope.

Passing functional and integration tests establishes implementation correctness only. It does not establish improved playing strength or Elo. No Fastchess, SPRT, or strength benchmark is part of this change.
