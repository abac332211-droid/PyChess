#!/usr/bin/env python3
import os
import sys
import time
import unittest

from pychess_engine.constants import START_FEN, compute_zobrist
from pychess_engine.eval import VERIFY_FENS, load_eval_file, verify_tapered_eval
from pychess_engine.perft import PERFT_SUITE, perft, perft_divide
from pychess_engine.position import Position
from pychess_engine.uci import EngineState, uci_loop

sys.setrecursionlimit(10000)


def run_perft():
    all_ok = True
    for name, fen, expected in PERFT_SUITE:
        print(f"\n=== {name} ===")
        for d, exp in enumerate(expected, 1):
            pos = Position(fen)
            t0 = time.monotonic()
            n = perft(pos, d)
            ok = "OK" if n == exp else f"FAIL (expected {exp})"
            if n != exp:
                all_ok = False
            print(f"  perft({d}) = {n:>9}  {ok}  ({time.monotonic() - t0:.2f}s)")
    return all_ok


def run_verify(allow_partial=False):
    print("=" * 60 + f"\nVerify: Tapered Eval ({len(VERIFY_FENS)} FENs) + Forward/Backward Zobrist\n" + "=" * 60)
    executed = passed = failed = skipped = 0
    for i, fen in enumerate(VERIFY_FENS, 1):
        ok, data = verify_tapered_eval(Position, fen)
        if ok is None:
            print(f"  {i:2d}. SKIP: {data}")
            skipped += 1
            continue
        executed += 1
        e_eng, e_tun, diff = data
        if ok:
            passed += 1
            print(f"  {i:2d}. OK   engine={e_eng:6.1f} tuner={e_tun:8.3f} diff={diff:.4f}")
        else:
            failed += 1
            print(f"  {i:2d}. FAIL engine={e_eng:6.1f} tuner={e_tun:8.3f} diff={diff:.4f}")

    zob_fens = [
        START_FEN, "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    ]
    zob_ok, zob_checks = True, 0
    for fen in zob_fens:
        pos = Position(fen)
        h0, fen0, hist0 = pos.hash, pos.to_fen(), pos.history[:]
        for m in pos.legal_moves():
            zob_checks += 1
            undo = pos.make_move(m)
            if pos.hash != compute_zobrist(pos.board, pos.turn, pos.castling, pos.ep) or pos.history[-1] != pos.hash:
                zob_ok = False
                break
            pos.unmake_move(m, undo)
            if pos.hash != h0 or pos.to_fen() != fen0 or pos.history != hist0:
                zob_ok = False
                break
        if not zob_ok:
            print(f"  Zobrist FAIL on {fen}")
            break

    print(f"Eval summary: executed={executed}, passed={passed}, failed={failed}, skipped={skipped}")
    print(f"Zobrist summary: checks={zob_checks}, status={'PASS' if zob_ok else 'FAIL'}")
    if failed > 0 or not zob_ok:
        print("Verify STATUS: FAIL")
        return False
    if skipped > 0 and not allow_partial:
        print("Verify STATUS: INCOMPLETE (missing dependency; re-run with --partial)")
        return False
    if skipped > 0:
        print(f"Verify STATUS: PARTIAL (eval passed={passed}/{len(VERIFY_FENS)}, executed={executed}, skipped={skipped}; Zobrist checks={zob_checks})")
    else:
        print(f"Verify STATUS: PASS (eval passed={passed}/{len(VERIFY_FENS)}, executed={executed}, failed={failed}, skipped={skipped}; Zobrist checks={zob_checks})")
    return True


def run_selftest():
    tests_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")
    res = unittest.TextTestRunner(verbosity=2).run(unittest.TestLoader().discover(tests_dir))
    skipped = len(res.skipped)
    executed = res.testsRun - skipped
    print(f"Selftest summary: ran={res.testsRun}, executed={executed}, skipped={skipped}, failures={len(res.failures)}, errors={len(res.errors)}")
    return res.wasSuccessful() and executed > 0


if __name__ == "__main__":
    args, evalfile, remaining, i = sys.argv[1:], None, [], 0
    while i < len(args):
        a = args[i]
        if a == "--evalfile":
            if i + 1 >= len(args):
                sys.exit(2)
            evalfile, i = args[i + 1], i + 2
        elif a.startswith("--evalfile="):
            evalfile, i = a.split("=", 1)[1], i + 1
        else:
            remaining.append(a)
            i += 1
    if evalfile and not load_eval_file(evalfile):
        sys.exit(2)
    if remaining:
        cmd = remaining[0]
        if cmd == "perft":
            sys.exit(0 if run_perft() else 1)
        if cmd == "divide":
            depth = int(remaining[1]) if len(remaining) > 1 else 2
            fen = " ".join(remaining[2:]) if len(remaining) > 2 else START_FEN
            res, total = perft_divide(Position(fen), depth)
            for k, v in res.items():
                print(f"{k}: {v}")
            print(f"\nNodes searched: {total}")
            sys.exit(0)
        if cmd == "verify":
            sys.exit(0 if run_verify(allow_partial="--partial" in remaining[1:]) else 1)
        if cmd == "selftest":
            sys.exit(0 if run_selftest() else 1)
        sys.exit(2)
    uci_loop(EngineState())
