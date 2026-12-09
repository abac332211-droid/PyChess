# PyChess — five opponent levels

## Scope

This change separates the black opponent's playing policy from the educational analysis-depth selector. The UI exposes the analysis depth in teaching mode and the opponent level in playing mode. The selected level is persisted with the local game state and sent as `opponentLevel` to `/api/play`.

The independent `/api/analyze` route and its MultiPV comparisons are unchanged.

## Level profiles

| Level | Label | Search depth | MultiPV candidates | Maximum CP loss from top line |
|---:|---|---:|---:|---:|
| 1 | Beginner | 2 | 5 | 300 |
| 2 | Easy | 3 | 4 | 160 |
| 3 | Medium | 4 | 3 | 80 |
| 4 | Advanced | 5 | 2 | 30 |
| 5 | Expert | 6 | 1 | 0 |

These are engineering presets, not human-rating claims. Depth and candidate count are independent from the teaching analysis selector.

## Move-selection policy

The engine completes a MultiPV iteration for the configured candidate count. Root moves are checked against the legal move list before selection. Levels 1–4 may choose a deterministic, position-seeded alternative only when its reported evaluation remains within that level's loss window. Lower-ranked eligible candidates receive greater selection weight, but the same FEN, history, and level reproduce the same choice. This avoids unrestricted random moves and avoids a global random state.

Mate scores are never converted to centipawns. A line that changes a non-losing best score into a forced loss is excluded. When the best line is a forced mate, alternatives must preserve the same mate direction and remain within a level-specific mate-distance allowance. If MultiPV is incomplete or does not include a validated top line, selection falls back to the engine's legal UCI `bestmove`.

The expert profile searches at depth 6 and uses the top MultiPV line only. It is the strongest configured mode in this implementation, not a claim that depth 6 is globally optimal.

## Opening book

The web server's `EngineBridge` explicitly sets `OwnBook=false` when it starts the UCI process. Therefore the embedded web-play route does not use the engine's default opening book, and the opening book cannot bypass these five profiles in this route. Direct UCI clients may have a different `OwnBook` setting; this document does not change that behavior.

## Validation and limitations

Tests cover profile monotonicity, level parsing, bounded CP loss, mate safety, deterministic candidate selection, the MultiPV/depth values passed to UCI, API separation from analysis depth, and legal engine replies.

A passing unit or CI suite does not establish that the five levels have measurably different match strength. Before describing them as calibrated strengths or assigning Elo values, run paired-opening match sets between adjacent levels under fixed hardware, engine settings, and time controls, then report confidence intervals or SPRT outcomes. Until then, the Arabic names describe intended relative behavior only.
