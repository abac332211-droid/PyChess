# External reviewer checklist — PyChess

Use the exact frozen candidate SHA. Record pass/fail, commands, environment, logs, and evidence links for every item.

## A. Source and integration integrity
- [ ] Confirm current main SHA and PR #9 head SHA; reject a moving target.
- [ ] Verify the selected merge base and inspect all PR overlaps (#5–#10).
- [ ] Port only the needed UCI upper-bound fixes from PR #6 into the unified branch.
- [ ] Confirm that exactly one Android integration path remains.

## B. Chess-state correctness
- [ ] Compare legal move generation against python-chess over randomized positions and playouts.
- [ ] Verify castling, en-passant, promotions, discovered checks, pinned pieces, and king-safety.
- [ ] Verify make/unmake round trips for board, counters, castling, EP, Zobrist hash, history, rep_floor, and repetition context.
- [ ] Run canonical perft positions to at least depth 4 where runtime permits; compare divide output to an independent oracle.
- [ ] Verify strict FEN rejection and safe rollback after failed FEN replacement.

## C. Draw and history correctness
- [ ] Verify threefold claim now and by announced legal move.
- [ ] Verify fivefold automatic draw and 50/75-move boundaries.
- [ ] Verify checkmate precedence over automatic draw conditions.
- [ ] Verify custom-FEN-without-history does not invent earlier repetitions.
- [ ] Test TT separation for same FEN/halfmove with different reversible histories.
- [ ] Repeat GHI tests through PVS, LMR, null move, extensions, MultiPV, interruption, and PV extraction.
- [ ] Verify null-move history floor and signature restoration on every exit path.

## D. Search and UCI robustness
- [ ] Compare alpha-beta results against minimax reference on mate, stalemate, draw, and tactical cases.
- [ ] Test interrupted iterative deepening and confirm incomplete iterations are not published as completed.
- [ ] Reject out-of-range depth, mate, nodes, movetime, clock values, increments, movestogo, and Move Overhead.
- [ ] Test malformed/duplicate UCI parameters, searchmoves, ponderhit, stop, quit, and unexpected stdin EOF.
- [ ] Force worker exceptions and verify no fabricated score/PV and a terminal bestmove response.
- [ ] Confirm Threads is advertised as 1 and no parallelism claim is made.

## E. Syzygy and evaluation
- [ ] Test actual RTBW/RTBZ files, missing files, partial directories, bad paths, replacement, cancellation, and shutdown.
- [ ] Verify WDL preconditions and DTZ root handling at rule-50 boundaries.
- [ ] Keep the five-piece/default-tablebase limitation visible.
- [ ] Verify EvalFile numeric limits and atomic rollback.
- [ ] Treat EvalFile as trusted executable Python; confirm no untrusted surface can set the path.
- [ ] Keep SEE disabled by default unless broader wall-clock and paired-game evidence shows improvement.

## F. HTTP and browser
- [ ] Verify loopback bind, Host/Origin rejection, request-size cap, Content-Type, malformed JSON, and static path allowlist.
- [ ] Test stale request IDs, cancellation, parallel requests, and bounded game history.
- [ ] Verify browser refresh restores the full UCI history, FEN, and claim availability.
- [ ] Test API outcomes for engine failure, timeout, stale response, checkmate, stalemate, and draw claims.

## G. Android acceptance
- [ ] Reproduce the failed smoke test on the exact reviewed SHA.
- [ ] Capture crash stack, Logcat, test XML, and instrumentation process status.
- [ ] Prove activity launch, WebView load, /api/health, and an actual embedded UCI depth-1 analysis.
- [ ] Install and exercise the chosen APK on at least one physical Android device.
- [ ] Verify back navigation, recreation/lifecycle, storage restoration, and clean shutdown.
- [ ] Record ABI coverage, versionCode/versionName, signing certificate fingerprint, and SHA-256.
- [ ] Do not mark a debug/test-signed artifact as a production release.

## H. Playing-strength evidence
- [ ] Verify both source fingerprints differ and both worktrees are clean.
- [ ] Fix opening suite, color pairing, nodes/time, hash, thread count, seed, and engine options before the match.
- [ ] Validate every completed PGN game and both colors for each opening.
- [ ] Use an external reference engine and a predeclared Elo/SPRT or confidence criterion for any strength claim.
- [ ] Publish raw PGN, EPD, stdout/stderr, manifest, commit SHAs, binary hashes, and environment metadata.

## Reviewer conclusion
- [ ] ACCEPT core only
- [ ] ACCEPT WITH CONDITIONS
- [ ] REQUEST CHANGES
- [ ] REJECT

Required final note: state explicitly whether the result applies to the engine core, browser app, Android package, or all three.