# P0 — fixed EPD search reference seed

This first reference corpus is deliberately small and project-owned. It reuses
positions and move expectations already asserted in PyChess regression tests;
it does not vendor a third-party chess puzzle collection.

## Contents and protocol

- File: `tests/data/search_reference.epd`
- Six positions covering mate in one, promotion, promotion while a draw claim is
  available, avoiding a losing queen capture, and capturing a checking queen.
- `bm` and `am` use standard SAN EPD operands. `hmvc` and `fmvn` preserve
  half-move and full-move counters for clock-sensitive cases.
- The loader validates EPD syntax, unique IDs, position legality, and legality
  of every reference move using python-chess and PyChess's own `Position`.
- The runner searches every position through the real PyChess UCI bridge at a
  fixed depth and records bestmove, score, PV, nodes, NPS, and bridge elapsed
  time. A result passes only when the requested depth completed, the PV is
  legal, and the engine satisfies the declared `bm` or `am` condition.
- Optional `--depth-ladder` searches depths 1 through the requested maximum
  and reports adjacent-depth bestmove changes, common PV-prefix ratio, and
  absolute centipawn-score changes. Missing depths are not compared across,
  and mate scores are not coerced into centipawns.

Run locally:

~~~bash
python -m pip install --require-hashes -r requirements-test.txt
python tools/benchmark_search_reference.py --depth 2
python tools/benchmark_search_reference.py --depth 6 --depth-ladder --output artifacts/search-reference-depth6.json
~~~

## Interpretation

This is an initial regression gate, not a strength rating, Elo estimate, or
independent tactical benchmark. The expected moves are inherited from
project-owned tests, so this checks that the UCI/bridge route preserves those
known behaviors. Expand the corpus with separately sourced and independently
reviewed tactical, positional, and endgame positions before using its pass
percentage to compare engine strength.
