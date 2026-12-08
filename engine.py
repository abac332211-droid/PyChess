#!/usr/bin/env python3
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
            t0 = time.time()
            n = perft(pos, d)
            ok = "OK" if n == exp else f"FAIL (expected {exp})"
            if n != exp:
                all_ok = False
            print(f"  perft({d}) = {n:>9}  {ok}  ({time.time() - t0:.2f}s)")
    return all_ok


def run_verify():
    print("=" * 60)
    print("Verify: Tapered Eval (18 FENs) + Forward/Backward Zobrist")
    print("=" * 60)
    all_ok = True
    skipped = 0
    for i, fen in enumerate(VERIFY_FENS, 1):
        ok, data = verify_tapered_eval(Position, fen)
        if ok is None:
            print(f"  {i:2d}. SKIP: {data}")
            skipped += 1
            continue
        e_eng, e_tun, diff = data
        mark = "OK" if ok else "FAIL"
        print(f"  {i:2d}. {mark:4s} engine={e_eng:6.1f} tuner={e_tun:8.3f} diff={diff:.4f}")
        if not ok:
            all_ok = False

    if skipped == len(VERIFY_FENS):
        print("  NOTE: python-chess missing; eval parity skipped.")

    zob_fens = [
        START_FEN,
        "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    ]
    zob_ok = True
    for fen in zob_fens:
        pos = Position(fen)
        h0, fen0, hist0 = pos.hash, pos.to_fen(), pos.history[:]
        for m in pos.legal_moves():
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
    if zob_ok:
        print("  Zobrist forward + restore: PASS")
    return all_ok and zob_ok


def run_selftest():
    loader = unittest.TestLoader()
    suite = loader.discover("tests")
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    return res.wasSuccessful() and res.testsRun > 0


if __name__ == "__main__":
    args = sys.argv[1:]
    evalfile = None
    remaining = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--evalfile":
            if i + 1 >= len(args):
                print("--evalfile needs path", file=sys.stderr)
                sys.exit(2)
            evalfile = args[i + 1]
            i += 2
        elif a.startswith("--evalfile="):
            evalfile = a.split("=", 1)[1]
            i += 1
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
            sys.exit(0 if run_verify() else 1)
        if cmd == "selftest":
            sys.exit(0 if run_selftest() else 1)
        print(f"unknown command: {cmd}", file=sys.stderr)
        sys.exit(2)

    uci_loop(EngineState())
