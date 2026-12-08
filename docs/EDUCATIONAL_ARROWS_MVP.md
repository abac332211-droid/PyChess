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

## Evaluation, scope, and colors

The arrows compare **only the legal root moves of the selected piece**. Green means **“أفضل نقلة لهذه القطعة ضمن التحليل الحالي”** (best move for this piece in the current search), not the best move in the whole position. The displayed conclusion can change when search depth increases.

UCI score cp is interpreted from the current side-to-move perspective: positive favors that side and negative favors its opponent. CP candidates are compared using the exact centipawn gap.

UCI score mate remains a separate outcome type. A forced mate for the side to move ranks above a non-mate score; a non-mate score ranks above a forced mate against the side to move. Within winning mate lines, a shorter mate is better; within losing mate lines, longer resistance is better. Mate distances are never converted into CP, and no CP gap is displayed for mixed CP/mate comparisons.

| Color | Rule |
|---|---|
| Green | Highest ranked result among this piece's legal moves in the current search |
| Blue | CP gap up to 40, or a mate-distance gap up to one move |
| Yellow | CP gap 41–150, a mate-distance gap of two or three moves, or a different result class that does not establish the same mate outcome |
| Red | CP gap over 150, a mate-distance gap over three moves, or a line that allows a forced mate against the mover |

The color is **relative** to the set of legal moves for the selected piece. The displayed engine score is the **absolute evaluation** of the resulting position from the side-to-move perspective. The highest-ranked move remains green even when every available move is objectively poor. The color bands are display categories, not claims about human playing strength or Elo loss.

The side panel shows score type/value, search depth, the engine PV, and the best alternative among the same selected-piece candidates. Explanations state only verifiable properties available from the position (capture, promotion, castling, or check); otherwise they defer to the engine evaluation and PV. No speculative strategic narrative is generated.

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
3. click an SVG arrow path itself and verify the selected move, PV, depth, score, and alternative;
4. select d2 and assert that the arrow set now contains only d2 moves;
5. hold a completed real-UCI response, switch to play mode, release the response, and assert that no stale arrows or move data return;
6. exercise a normal white move and a real engine reply;
7. save a current screenshot plus evidence JSON as the educational-arrows-mvp-evidence artifact.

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
