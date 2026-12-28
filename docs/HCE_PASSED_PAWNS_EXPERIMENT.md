# HCE experiment: passed-pawn evaluation

**Status:** candidate implementation; playing-strength effect not yet established.

## Change

The tapered evaluator adds a side-relative bonus when a pawn has no opposing pawn ahead of it on the same or an adjacent file. The detector uses per-file 8-bit row masks and is evaluated from the existing 64-square board representation.

| Pawn advancement from its starting rank | Middlegame bonus | Endgame bonus |
|---:|---:|---:|
| 0 | 0 CP | 0 CP |
| 1 | 4 CP | 8 CP |
| 2 | 8 CP | 16 CP |
| 3 | 16 CP | 32 CP |
| 4 | 28 CP | 55 CP |
| 5 | 48 CP | 90 CP |
| 6 | 80 CP | 150 CP |

The middlegame/endgame values are blended with the engine's existing phase interpolation. The term is white-relative internally and the existing side-to-move conversion remains unchanged.

## Safety and verification

- Unit tests cover white and black passed pawns, advancement scaling, and an opposing pawn on an adjacent file that prevents the bonus.
- The python-chess reference evaluator independently computes the same pawn condition, so the existing cross-implementation evaluation check now covers the feature.
- The static-evaluation ceiling is raised to 98,000 CP. The conservative worst-case component bound is 96,500 CP, below the engine's 99,000 CP mate threshold.
- No EvalFile syntax, UCI option, opponent level, search pruning, or Android interface behavior changes.

## What this does not prove

A passed-pawn bonus is a standard HCE feature, but a plausible heuristic is not proof of stronger play. The change must pass the full test matrix and then be compared against the exact main baseline with the repository's Fixed Nodes and Fixed Time Fastchess protocol. An inconclusive SPRT result remains inconclusive; the bonus must not be described as an Elo gain or merged on intuition alone.

## Known heuristic limits

This first isolated feature does not yet model king distance to the promotion square, friendly pawn support, blockade by non-pawn pieces, connected passers, or pawn races. Those are deliberately excluded so this experiment measures one HCE component rather than a bundle of interacting changes.
