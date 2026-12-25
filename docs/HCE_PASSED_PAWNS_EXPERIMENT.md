# HCE experiment: isolated passed-pawn evaluation

**Status:** isolated candidate; no playing-strength or Elo claim.

## Exact source boundary

- Base: `main` at `93b708047d84b58118b005876bbdef5f407c919a`.
- Candidate branch: `strength/hce-passed-pawns-isolated-2026-12-25`.
- Production scope: `pychess_engine/eval.py` and `pychess_engine/constants.py`.
- Verification scope: `tests/test_eval.py` and this document.
- No web/Android assets, user interface, opponent profiles, search policy, move ordering, TT, SEE, UCI, or workflow execution policy is changed by this experiment.

## Feature

Add a white-relative passed-pawn term to the tapered HCE score. A pawn is treated as passed when no opposing pawn is ahead of it on the same or either adjacent file. The implementation uses one 8-bit row mask per file and clamps advancement to the seven configured bands.

| Advancement from the pawn's starting rank | Middlegame | Endgame |
|---:|---:|---:|
| 0 | 0 cp | 0 cp |
| 1 | 4 cp | 8 cp |
| 2 | 8 cp | 16 cp |
| 3 | 16 cp | 32 cp |
| 4 | 28 cp | 55 cp |
| 5 | 48 cp | 90 cp |
| 6 | 80 cp | 150 cp |

The terms are blended by the evaluator's existing phase interpolation. No search parameter or opponent level is changed.

## Regression and reference coverage

- Exercise all seven advancement bands for White and Black.
- Verify that an enemy pawn on the same, left-adjacent, or right-adjacent file ahead blocks the bonus for both colours.
- Verify behind-pawns and both board edges.
- Extend the independent `python-chess` reference comparison to passed-pawn and blocked-pawn FENs.
- Bound an adversarial static evaluation below the mate-score band.

The static-evaluation guard is raised to 98,000 cp. The conservative component bound remains 96,500 cp (87,200 cp material/PST bound plus at most 9,300 cp passed-pawn term), below the 99,000 cp mate threshold.

## Known model limitations

This first isolated term does not yet model the king's distance to the promotion square, blockade by pieces other than pawns, friendly pawn support, connected passers, or pawn races. Those are separate candidate components and must not be bundled into this experiment.

## Acceptance protocol

1. Run the full Python 3.11/3.12 functional suites, engine selftest, evaluation/Zobrist verification, Perft, browser integration, and Android integration on the exact candidate SHA.
2. Compare this exact base SHA with the exact candidate SHA using the repository's Fastchess A/B runner in both Fixed Nodes and Fixed Time modes. Keep Threads=1, Hash=32 MB, identical opening seed and color-swapped openings. Recommended initial sample: 100 paired opening rounds; 20 is the minimum threshold at which the runner permits a strength inference.
3. Candidate is H1 under SPRT (Elo0=0, Elo1=2, alpha=0.05, beta=0.05). Keep raw logs, NDJSON events, PGN, SHA provenance, and both mode summaries.
4. If either mode is inconclusive, report it as inconclusive; do not claim Elo gain or merge on the basis of unit tests or plausible chess logic.

A successful CI run proves implementation integrity, not increased playing strength. The experiment remains unapproved until the paired match evidence is reviewed.
