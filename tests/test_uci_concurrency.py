import io
import queue
import os
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from pychess_engine.position import Position
from pychess_engine.position import move_to_uci
from pychess_engine.uci import EngineState, handle_go, handle_setoption, parse_go, parse_position_command, stop_active_search, uci_loop


class _BlockingSyzygyReader:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def probe_wdl(self, b):
        return 0

    def probe_dtz(self, b):
        self.entered.set()
        self.release.wait(timeout=2.0)
        return -4

    def close(self):
        pass


class TestUCIConcurrency(unittest.TestCase):
    def test_opening_book_cannot_override_automatic_draw_positions(self):
        repeated = parse_position_command(
            ("position startpos moves " + " ".join(
                ["g1f3", "g8f6", "f3g1", "f6g8"] * 4
            )).split()
        )
        seventyfive = Position(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 150 76"
        )

        for pos, expected_status in (
            (repeated, "fivefold_repetition"),
            (seventyfive, "seventyfive_moves"),
        ):
            with self.subTest(status=expected_status):
                self.assertEqual(pos.automatic_draw_status(), expected_status)
                self.assertIsNotNone(
                    EngineState().book.probe(pos, deterministic=True),
                    "fixture must collide with a real opening-book position",
                )

                engine = EngineState()
                engine.own_book = True
                engine.deterministic = True
                output = io.StringIO()
                with redirect_stdout(output):
                    searcher = handle_go(
                        engine, pos, parse_go(pos, "go depth 1".split())
                    )
                    self.assertIsNotNone(
                        searcher,
                        "terminal positions must bypass OpeningBook and reach terminal search handling",
                    )
                    self.assertTrue(searcher.done_event.wait(timeout=3.0))

                self.assertNotIn("info string book move", output.getvalue())
                self.assertIn("bestmove 0000", output.getvalue())

    def test_move_overhead_setoption_enforces_advertised_bounds(self):
        engine = EngineState()
        handle_setoption(engine, "setoption name Move Overhead value 9000".split())
        self.assertEqual(engine.move_overhead_ms, 5000)

        handle_setoption(engine, "setoption name Move Overhead value -20".split())
        self.assertEqual(engine.move_overhead_ms, 0)

        handle_setoption(engine, "setoption name Move Overhead value 250".split())
        self.assertEqual(engine.move_overhead_ms, 250)

    def test_time_budget_and_move_overhead_edge_cases(self):
        pos = Position()
        self.assertAlmostEqual(parse_go(pos, "go movetime 500".split(), move_overhead_ms=100)["time"], 0.4, places=3)
        self.assertAlmostEqual(parse_go(pos, "go movetime 10".split(), move_overhead_ms=50)["time"], 0.001, places=4)
        self.assertAlmostEqual(parse_go(pos, "go wtime 0 btime 5000".split(), move_overhead_ms=30)["time"], 0.001, places=4)
        self.assertLessEqual(parse_go(pos, "go wtime 40 btime 5000".split(), move_overhead_ms=30)["time"], 0.010)
        self.assertGreater(parse_go(pos, "go btime 5000".split(), move_overhead_ms=30)["time"], 0.5)
        self.assertEqual(parse_go(pos, "go depth 5".split(), move_overhead_ms=30)["time"], float("inf"))
        # Direct callers cannot bypass the same bound advertised by UCI.
        self.assertEqual(
            parse_go(pos, "go movetime 10000".split(), move_overhead_ms=9000)["time"],
            5.0,
        )
        self.assertEqual(
            parse_go(pos, "go movetime 10000".split(), move_overhead_ms=-50)["time"],
            10.0,
        )

    def test_ponder_option_controls_bestmove_ponder_advertisement(self):
        pos = Position("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3")
        for ponder_flag, expect_ponder in ((False, False), (True, True)):
            engine = EngineState()
            engine.own_book = False
            engine.ponder = ponder_flag
            buf = io.StringIO()
            with redirect_stdout(buf):
                s = handle_go(engine, pos, parse_go(pos, "go depth 2".split()))
                self.assertTrue(s.done_event.wait(timeout=5.0))
            bm = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")][0]
            self.assertEqual(" ponder " in bm, expect_ponder)

    def test_empty_or_illegal_searchmoves_are_rejected(self):
        pos = Position()
        for command in ("go searchmoves", "go searchmoves e2e5", "go depth searchmoves e2e4"):
            with self.subTest(command=command):
                with self.assertRaises(ValueError):
                    parse_go(pos, command.split())

    def test_go_parser_rejects_missing_or_malformed_numeric_arguments(self):
        pos = Position()
        commands = (
            "go depth", "go depth searchmoves e2e4", "go depth abc",
            "go depth 2.5", "go depth -1", "go movetime",
            "go movetime fast", "go wtime btime 3000",
            "go searchmoves e2e4 e2e4",
        )
        for command in commands:
            with self.subTest(command=command):
                with self.assertRaises(ValueError):
                    parse_go(pos, command.split())

    def test_go_parser_enforces_upper_bounds_and_rejects_oversized_decimal_strings(self):
        from pychess_engine.constants import MAX_PLY
        from pychess_engine.uci import (
            MAX_GO_MATE, MAX_GO_MOVESTOGO, MAX_GO_NODES, MAX_GO_TIME_MS,
        )

        pos = Position()
        accepted = (
            f"go depth {MAX_PLY}",
            f"go mate {MAX_GO_MATE}",
            f"go nodes {MAX_GO_NODES}",
            f"go movetime {MAX_GO_TIME_MS}",
            f"go wtime {MAX_GO_TIME_MS} btime 0",
            f"go winc {MAX_GO_TIME_MS} binc 0",
            f"go movestogo {MAX_GO_MOVESTOGO}",
        )
        for command in accepted:
            with self.subTest(command=command):
                parse_go(pos, command.split())

        rejected = (
            f"go depth {MAX_PLY + 1}",
            f"go mate {MAX_GO_MATE + 1}",
            f"go nodes {MAX_GO_NODES + 1}",
            f"go movetime {MAX_GO_TIME_MS + 1}",
            f"go wtime {MAX_GO_TIME_MS + 1}",
            f"go btime {MAX_GO_TIME_MS + 1}",
            f"go winc {MAX_GO_TIME_MS + 1}",
            f"go binc {MAX_GO_TIME_MS + 1}",
            f"go movestogo {MAX_GO_MOVESTOGO + 1}",
            "go depth " + "9" * 400,
            "go movetime " + "9" * 400,
            "go nodes " + "9" * 4500,
        )
        for command in rejected:
            with self.subTest(command=command[:80]):
                with self.assertRaises(ValueError):
                    parse_go(pos, command.split())

    def test_searchmoves_are_validated_and_work_with_depth(self):
        parsed = parse_go(Position(), "go depth 3 searchmoves e2e4 d2d4".split())
        self.assertEqual(parsed["depth"], 3)
        self.assertEqual(
            [move_to_uci(move) for move in parsed["searchmoves"]],
            ["e2e4", "d2d4"],
        )

    def test_position_parser_accepts_startpos_and_fen_sequences(self):
        start = parse_position_command("position startpos moves e2e4 e7e5".split())
        self.assertEqual(
            start.to_fen(),
            "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2",
        )

        fen_position = parse_position_command(
            "position fen 4k3/8/8/8/8/8/3R4/4K3 w - - 0 1 moves d2e2".split()
        )
        self.assertEqual(fen_position.turn, "b")
        self.assertEqual(fen_position.board[52], "R")

    def test_position_parser_rejects_incomplete_or_malformed_commands(self):
        invalid_commands = (
            "position",
            "position unknown",
            "position startpos extra",
            "position startpos moves",
            "position startpos moves e2e5",
            "position fen",
            "position fen 4k3/8/8/8/8/8/3R4/4K3 w - - 0",
            "position fen 4k3/8/8/8/8/8/3R4/4K3 w - - 0 1 extra",
        )
        for command in invalid_commands:
            with self.subTest(command=command):
                with self.assertRaises(ValueError):
                    parse_position_command(command.split())

    def test_unexpected_stdin_eof_stops_and_joins_ponder_search(self):
        engine = EngineState()
        engine.own_book = False
        pos = Position()
        with redirect_stdout(io.StringIO()):
            searcher = handle_go(engine, pos, parse_go(pos, "go ponder depth 1".split()))
            self.assertTrue(searcher.search_completed_event.wait(timeout=3.0))
            self.assertFalse(searcher.done_event.is_set())
            uci_loop(engine, input_stream=io.StringIO(""))
        self.assertTrue(searcher.done_event.is_set())
        self.assertFalse(searcher.thread.is_alive())

    def test_rapid_ponder_replacement_and_natural_completion_non_overlap(self):
        engine = EngineState()
        engine.own_book = False
        buf = io.StringIO()
        pos = Position()
        with redirect_stdout(buf):
            for _ in range(5):
                prev = handle_go(engine, pos, parse_go(pos, "go ponder depth 1".split()))
                self.assertTrue(prev.search_completed_event.wait(timeout=2.0))
                s = handle_go(engine, pos, parse_go(pos, "go nodes 50".split()))
                self.assertFalse(prev.thread.is_alive())
                self.assertTrue(prev.done_event.is_set())
                self.assertTrue(s.done_event.wait(timeout=2.0))
                s2 = handle_go(engine, pos, parse_go(pos, "go depth 1".split()))
                self.assertFalse(s.thread.is_alive())
                self.assertTrue(s2.done_event.wait(timeout=2.0))
            stop_active_search(engine, superseded=True)
        self.assertEqual(len([ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]), 10)

    def test_ponder_and_infinite_wait_without_sleep(self):
        engine = EngineState()
        engine.own_book = False
        buf = io.StringIO()
        pos = Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1")
        with redirect_stdout(buf):
            s = handle_go(engine, pos, parse_go(pos, "go ponder depth 1".split()))
            self.assertTrue(s.search_completed_event.wait(timeout=2.0))
            self.assertFalse(s.done_event.is_set())
            self.assertEqual(len([ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]), 0)
            s.ponder_hit_event.set()
            self.assertTrue(s.done_event.wait(timeout=2.0))

            s_inf = handle_go(engine, pos, parse_go(pos, "go infinite".split()))
            self.assertTrue(s_inf.search_completed_event.wait(timeout=2.0))
            self.assertFalse(s_inf.done_event.is_set())
            stop_active_search(engine, superseded=False)
            self.assertTrue(s_inf.done_event.wait(timeout=2.0))
        self.assertEqual(len([ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]), 2)

    def test_resource_mutations_and_syzygy_abort(self):
        engine = EngineState()
        engine.own_book = False
        pos = Position()
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("PIECE_VALUES_MG = {'P':100,'N':320,'B':330,'R':500,'Q':900,'K':20000}\n")
            f.write("PIECE_VALUES_EG = {'P':120,'N':310,'B':340,'R':550,'Q':950,'K':20000}\n")
            f.write("PST_MG = {p: [0]*64 for p in 'PNBRQK'}\nPST_EG = {p: [0]*64 for p in 'PNBRQK'}\n")
            eval_path = f.name
        try:
            with redirect_stdout(io.StringIO()):
                for action in (
                    lambda: handle_setoption(engine, "setoption name Hash value 2".split()),
                    lambda: handle_setoption(engine, "setoption name SyzygyPath value <empty>".split()),
                    lambda: handle_setoption(engine, f"setoption name EvalFile value {eval_path}".split()),
                ):
                    s = handle_go(engine, pos, parse_go(pos, "go ponder depth 1".split()))
                    self.assertTrue(s.search_completed_event.wait(timeout=2.0))
                    action()
                    self.assertFalse(s.thread.is_alive())
                    self.assertTrue(s.done_event.is_set())

                s_uc = handle_go(engine, pos, parse_go(pos, "go ponder depth 1".split()))
                self.assertTrue(s_uc.search_completed_event.wait(timeout=2.0))
                uci_loop(engine, input_stream=io.StringIO("ucinewgame\nquit\n"))
                self.assertFalse(s_uc.thread.is_alive())

                reader = _BlockingSyzygyReader()
                engine.syzygy.reader = reader
                s_syz = handle_go(engine, Position("4k3/8/8/8/8/8/3R4/4K3 w - - 0 1"), parse_go(pos, "go depth 1".split()))
                self.assertTrue(reader.entered.wait(timeout=2.0))
                reader.release.set()
                stop_active_search(engine, superseded=True)
                self.assertFalse(s_syz.thread.is_alive())
        finally:
            os.remove(eval_path)

    def test_failed_search_worker_returns_safe_bestmove_and_no_fake_score(self):
        engine = EngineState()
        engine.own_book = False
        output, errors = io.StringIO(), io.StringIO()
        with patch("pychess_engine.uci.Searcher.search_with_pv", side_effect=RuntimeError("eval exploded")):
            searcher = handle_go(
                engine,
                Position(),
                parse_go(Position(), "go depth 2".split()),
                output_stream=output,
                error_stream=errors,
            )
            self.assertTrue(searcher.done_event.wait(timeout=3.0))
        lines = output.getvalue().splitlines()
        self.assertIn("bestmove 0000", lines)
        self.assertIn("info string no evaluation is available", lines)
        self.assertFalse(any("score cp" in line or "score mate" in line for line in lines))
        self.assertIn("eval exploded", errors.getvalue())

    def test_ponderhit_text_command_is_consumed_by_live_uci_loop(self):
        commands = queue.Queue()

        class QueueInput:
            def __iter__(self):
                while True:
                    line = commands.get(timeout=5.0)
                    if line is None:
                        return
                    yield line

        engine = EngineState()
        engine.own_book = False
        output, errors = io.StringIO(), io.StringIO()
        loop = threading.Thread(
            target=lambda: uci_loop(
                engine, input_stream=QueueInput(),
                output_stream=output, error_stream=errors,
            ),
            daemon=True,
        )
        loop.start()
        commands.put("setoption name OwnBook value false\n")
        commands.put("position startpos\n")
        commands.put("go ponder depth 1\n")
        searcher = None
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            with engine.lock:
                searcher = engine.active_searcher
            if searcher is not None:
                break
            time.sleep(0.01)
        self.assertIsNotNone(searcher, "UCI go command did not start a search")
        self.assertTrue(searcher.search_completed_event.wait(timeout=3.0))
        self.assertFalse(searcher.done_event.is_set())
        commands.put("ponderhit\n")
        self.assertTrue(searcher.done_event.wait(timeout=3.0))
        commands.put("quit\n")
        loop.join(timeout=3.0)
        self.assertFalse(loop.is_alive())
        self.assertFalse(searcher.thread.is_alive())
        self.assertTrue(any(line.startswith("bestmove ") for line in output.getvalue().splitlines()))
        self.assertEqual(errors.getvalue(), "")
