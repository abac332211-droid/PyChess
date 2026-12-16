# PyChess — Best Move Explanation MVP

## Scope freeze — 10 December 2026

The active explanatory scope is restricted to explaining the engine's **best move for the full position**. This is not a chess-tutor or lesson product.

All curricula, lesson libraries, interactive exercises, student-answer evaluation, progressive hints, learner profiles, and progress tracking are paused. Do not add these capabilities to this MVP or PR #19.

Permitted explanatory work is limited to verified move facts, the current full-position search result, its actual depth and validated PV, clear uncertainty boundaries, Arabic wording, and tests that establish those claims. Engine correctness, UCI reliability, and Android runtime work remain in scope because they underpin the best-move result.

The binding decision is [EDUCATIONAL_SCOPE_DECISION_AR.md](EDUCATIONAL_SCOPE_DECISION_AR.md). The claim-level contract remains [EDUCATIONAL_EXPLANATION_POLICY_AR.md](../EDUCATIONAL_EXPLANATION_POLICY_AR.md).

## Scope

This first feature is deliberately local and small. It provides a playable chessboard, selects a piece belonging to the side to move, lists that piece's legal moves, analyzes those root moves with the in-repository engine through UCI, and visualizes scored moves as colored arrows. The full-position best-move action remains a separate button in both study and live-play modes; it analyzes the current position and validated game history without executing the recommendation or changing the move record. A new move or undo invalidates the previous recommendation.

It does not add accounts, cloud services, profiles, mobile packaging, coaching curricula, or an external engine.

## Review status

**Human review is currently paused because no human reviewer is available at this time.** This is an availability constraint, not a completed human review, approval, or sign-off. The project owner has authorized merging this change despite the current absence of a human reviewer. The technical limitations listed below remain applicable and are not waived by that authorization.

## Architecture

- pychess_engine/position.py is the source of truth for legal moves. The server filters Position.legal_moves() by the selected source square before any engine command is built.
- educational_arrows/server.py hosts a Python standard-library HTTP server on 127.0.0.1:8765.
- EngineBridge gives every UCI process its own stdout queue, reader thread and process-session ID. Output from an old process is never consumed by a replacement process.
- Search requests are serialized by the lifecycle lock. The lock order is lifecycle/search lock, then write lock, then state lock; the state lock is not held while waiting on output or process exit. Search and client-request IDs bind cancellation to the exact request rather than a generic busy flag.
- Cancellation sends stop only while its target ID remains active, waits for that search's bestmove, then sends isready and waits for readyok. A stop timeout terminates/kills and reaps the old process before the next request starts a new session. An intentional cancellation is stale (HTTP 409); a genuine engine error remains HTTP 502; an engine timeout is HTTP 504.
- MultiPV is buffered by depth and a depth is complete only when exactly line numbers 1..effective_mpv are present at that depth. Only the highest complete depth is classified; partial groups are not final arrow rankings. UCI bestmove is independent for play-mode execution.
- The browser checks requestId, FEN, mode and selected square after asynchronous requests. Cancellation carries client and request IDs, so an old cancellation cannot stop a newer search.

- Play-mode history is stored as a complete UCI sequence in browser local storage. Each server request replays that sequence from the declared game-start FEN and rejects illegal, truncated, or FEN-mismatched histories before playing or claiming a draw.
- The server exposes a game-state endpoint so the browser can restore and revalidate the move list after reload. A claimed draw is stored with its reason and intended move, then independently revalidated on restoration.
- The UI uses plain HTML, CSS, and JavaScript; no frontend package manager is required.
- At tablet and desktop widths, the board and its current analysis panel remain in adjacent columns. At narrow phone widths they stack so the 8×8 board and controls remain usable.


## Game history and draw rules

The white-vs-engine play flow sends the full UCI history on every play, claim, and restore request. The browser stores the starting FEN, current FEN, and move list locally. The server reconstructs the position by replaying each move from the declared start position and confirms the resulting FEN matches; the browser cannot establish a repetition claim by supplying a FEN alone. This is local browser persistence, not a cloud account or cross-device save.

Threefold repetition and the 50-move rule are claimable. The interface exposes a claim for the current position and, when a legal next move would create the required condition, a claim tied to that declared move. The intended move is not played when that claim succeeds. Fivefold repetition and the 75-move rule are automatic draws. Checkmate is evaluated before automatic draw checks so mate takes precedence; stalemate and the engine's recognised insufficient-material cases also end the game.

 The browser continues using the Android app's existing `pychess.game.v1` storage key. Earlier builds stored only `{fen, mode, lastMove}`; the migration preserves the saved board and play mode, starts a new history segment at that FEN, and warns that pre-upgrade repetitions cannot be reconstructed because those moves were never persisted. The current game-history format uses UCI coordinate moves, not SAN/PGN notation. The insufficient-material detector is the repository engine's conservative implementation; the project does not claim independent exhaustive verification of every theoretically dead position or every FIDE edge case. Before asking the engine for its black reply, the server bridge sends the declared start FEN followed by the complete validated `moves` list in a UCI `position fen ... moves ...` command and verifies that replay produces the same current FEN. The engine therefore receives the reversible move history used by its repetition checks; history-sensitive transposition-table keying and mandatory root-draw behavior are tracked separately in PR #10 and should be integrated together with this change.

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

CI-tested Python versions: 3.11 and 3.12. No support is claimed for versions not included in CI.

~~~bash
python -m educational_arrows.server
~~~

Open http://127.0.0.1:8765.

The MVP runtime uses the Python standard library. The pinned chess==2.0.0 dependency in requirements-test.txt is required for full python engine.py verify reference-evaluation comparisons. The --partial option skips that comparison and is not equivalent to full verification.

## Validate

~~~bash
python -m pip install --require-hashes -r requirements-test.txt
python -m pip install -r requirements-browser.txt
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
3. use a normal pointer click on an SVG CSS-pixel hit target (no forced click), then verify the selected UCI move, PV, depth, score, and alternative;
4. select d2 and assert that the arrow set now contains only d2 moves;
5. hold a completed real-UCI response, switch to play mode, release the response, and assert that no stale arrows or move data return;
6. validate square parity, row/column/diagonal paths, shared-ray separation, Q/R/B/N promotion choices, CSS-pixel touch target dimensions, a real Playwright touch-pointer tap selecting a UCI arrow, toggle/reset consistency, checkmate/stalemate messages and absence of JavaScript page errors;
7. exercise a normal white move and a real engine reply, then reload the browser and verify the full UCI history is restored and revalidated by the server;
8. seed the legacy Android `{fen, mode, lastMove}` storage shape, reload, and verify the board/play mode survive with a repetition-history warning;
9. save teaching/play/mobile screenshots, evidence JSON, tested commit SHA and SHA256SUMS in a commit-named educational-arrows-mvp-evidence artifact.

The workflow runs compileall, unittest, selftest, full verify and perft on Python 3.11 and 3.12. The browser evidence job runs on Python 3.12 only after the matrix succeeds. Browser dependencies are version-pinned and hash-locked in requirements-browser.txt for the Ubuntu x86_64 / CPython 3.12 evidence runner; Chromium remains a separately installed Playwright browser payload. CI installs only verified wheels with --require-hashes --only-binary=:all:. A successful Actions run for the exact tested commit and its commit-named artifact are required before screenshots can be described as verified runtime evidence.

## Source provenance

A historical repository text dump named "شطرنج PyChess v5.4.2.txt" contained the engine source split into file-labelled sections. It was later removed from the current main branch as obsolete; the relevant earlier commit remains available in repository history. The dump's introduction labels its complete 20-file implementation v5.4.5. Reconstructing those sections does not establish that they are the exact original v5.4.1 files, and no v5.4.1 identity claim is made.

## Current MVP limitations

- Play mode is a local human-white vs engine-black flow. Game history is retained in that browser's local storage; it is not synced to another device or browser.
- Educational analysis depth is configurable from 2 to 8; depth 3 remains the default. The server accepts 1–8. Play mode uses the independent opponent difficulty setting and hides analysis-depth controls.
- The depth 6–8 performance protocol and physical-Android release gate are documented in [SEARCH_DEPTH_8.md](SEARCH_DEPTH_8.md).
- MultiPV is limited to the selected piece's legal root moves and to the engine's supported maximum of 64.
- Score bands are a clear comparison heuristic; a deeper search can reorder moves.
- The current explanatory layer reports only observable tactical facts and the engine PV. It is not yet a full natural-language chess tutor.
- At the ply cap, _eval_best_evasion_leaf deliberately keeps a neutral value when the opponent has legal replies but remains in check; static evaluation of a checked side at this boundary is avoided. Mate, draw and ordinary non-check cases are handled separately.
- No executable package or mobile app is created.
