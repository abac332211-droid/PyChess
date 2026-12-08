# PyChess — Educational Arrows MVP

This branch adds a small local educational interface on top of the repository's Python UCI engine.

## Run

Requires Python 3.10 or newer. From the repository root:

~~~bash
python -m educational_arrows.server
~~~

Open http://127.0.0.1:8765. The runtime interface uses only the Python standard library; no web framework or external chess engine is downloaded.

For development validation:

~~~bash
python -m pip install --require-hashes -r requirements-test.txt
python -m unittest discover -v
python engine.py selftest
python engine.py verify
python engine.py perft
python tools/capture_mvp.py
~~~

## What is included

- Select a piece belonging to the side to move and get its legal moves from Position.legal_moves().
- Ask the local PyChess engine over UCI for a same-depth MultiPV search restricted by searchmoves.
- Draw arrows only for legal root moves that have an engine score and principal variation.
- Select an arrow to inspect score, PV, observable move facts, and the best other candidate.
- Toggle arrows, reset the position, or switch to a simple white-vs-engine play mode.

Color bands compare candidates within the current search: first-ranked move green; score loss up to 0.40 pawns blue; up to 1.50 pawns yellow; larger loss red. Mate scores are ordered as mate outcomes rather than treated as ordinary centipawns. Scores are from the current side-to-move perspective. These bands are a presentation rule, not a universal chess-blunder definition.

## Source provenance and limitation

The full engine and test source files were reconstructed from the repository's committed text source file "شطرنج PyChess v5.4.2.txt" on main. That file explicitly labels its bundled implementation v5.4.5. It is not evidence of byte-for-byte recovery of the original v5.4.1 files. This branch therefore uses the full v5.4.5 source supplied in the repository and does not claim v5.4.1 provenance.

The browser evidence workflow performs a real UCI analysis before saving its screenshot. The artifact is produced by the educational-arrows-mvp GitHub Actions workflow; it is not a pre-rendered or mock analysis.

See docs/EDUCATIONAL_ARROWS_MVP.md for architecture, checks, and current limitations.
