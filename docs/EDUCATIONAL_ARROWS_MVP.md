# PyChess Educational Arrows MVP

## Scope

This first feature is deliberately local and small. It provides a playable chessboard, selects a piece belonging to the side to move, lists that piece's legal moves, analyzes those root moves with the in-repository engine through UCI, and visualizes scored moves as colored arrows.

It does not add accounts, cloud services, profiles, mobile packaging, coaching curricula, or an external engine.

## Architecture

- pychess_engine/position.py is the source of truth for legal moves. The server filters Position.legal_moves() by the selected source square before any engine command is built.
- educational_arrows/server.py hosts a Python standard-library HTTP server on 127.0.0.1:8765.
- EngineBridge starts one engine.py UCI process, negotiates uci/isready, disables OwnBook, sets MultiPV to the number of selected-piece legal moves, and issues position fen followed by go depth N searchmoves.
- Search requests are serialized by a lock. Each request receives a generation token. A newer request invalidates the older token and sends UCI stop; queued stale requests are discarded before search. The browser independently checks its request id, FEN, and selected square before rendering a response.
- The UI uses plain HTML, CSS, and JavaScript; no frontend package manager is required.

## Evaluation and colors

UCI score cp is interpreted from the current side-to-move perspective. Positive is favorable to that side; negative is unfavorable. UCI score mate is kept as a mate outcome and ordered above/below ordinary centipawn scores according to whether the side to move can force mate or is being mated.

After sorting the engine results:

| Color | Rule |
|---|---|
| Green | Highest result in this search |
| Blue | Up to 40 centipawns below the best |
| Yellow | 41–150 centipawns below the best |
| Red | More than 150 centipawns below the best |

The top-ranked move remains green even when every available move is bad. Other moves are not automatically red. The thresholds are explicit MVP display bands, not claims about human classification or Elo loss.

The side panel shows the engine score and returned PV for the selected move. The alternative is the highest-scoring other candidate. Explanations only state verifiable properties available from the position (capture, promotion, castling, or check), and otherwise say that no direct tactical fact was detected. No speculative strategic narrative is generated.

A candidate arrow is drawn only when its root move belongs to the selected piece's legal-move set and the engine returned a score and PV for it. If MultiPV results are incomplete, the server warns and omits unscored moves rather than inventing evaluations.

## Run locally

Python 3.10+:

~~~bash
python -m educational_arrows.server
~~~

Open http://127.0.0.1:8765.

The MVP runtime uses the Python standard library. The optional pinned chess==2.0.0 test dependency supports the engine's reference-evaluation checks; it is not required by the web server.

## Validate

~~~bash
python -m pip install --require-hashes -r requirements-test.txt
python -m compileall -q engine.py pychess_engine educational_arrows tests
python -m unittest discover -v
python engine.py selftest
python engine.py verify
python engine.py perft
python tools/capture_mvp.py
~~~

The educational-arrows-mvp GitHub Actions workflow runs these checks and uses Playwright to:
1. start the local server and actual PyChess UCI process;
2. select e2 in the initial position and assert that the two legal pawn moves receive arrows and PVs;
3. select d2 and assert that the arrow set now contains only d2 moves;
4. exercise a normal white move and a real engine reply;
5. save a screenshot plus evidence JSON as the educational-arrows-mvp-evidence artifact.

A green CI run and its artifact are required before describing the screenshot as runtime evidence.

## Source provenance

The repository's committed file "شطرنج PyChess v5.4.2.txt" contains the engine source split into file-labelled sections. The file's own introduction says that its complete 20-file implementation is v5.4.5. This branch reconstructs those sections; it does not establish that they are the exact original v5.4.1 files. No v5.4.1 identity claim is made.

## Current MVP limitations

- Play mode is a simple human-white vs engine-black flow.
- Search depth is configurable from 2 to 5 in the UI (server accepts 1–8).
- MultiPV is limited to the selected piece's legal root moves and to the engine's supported maximum of 64.
- Score bands are a clear comparison heuristic; a deeper search can reorder moves.
- The current explanatory layer reports only observable tactical facts and the engine PV. It is not yet a full natural-language chess tutor.
- No executable package or mobile app is created.
