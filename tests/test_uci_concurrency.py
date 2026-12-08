import io
import time
import unittest
from contextlib import redirect_stdout

from pychess_engine.position import Position
from pychess_engine.uci import EngineState, handle_go, parse_go, stop_active_search


class TestUCIConcurrency(unittest.TestCase):
    def test_move_overhead_passed_to_parse_go(self):
        pos = Position()
        low = parse_go(pos, "go wtime 1000 btime 1000".split(), move_overhead_ms=10)
        high = parse_go(pos, "go wtime 1000 btime 1000".split(), move_overhead_ms=900)
        self.assertGreater(low["time"], high["time"])

    def test_empty_searchmoves_returns_0000(self):
        engine = EngineState()
        engine.own_book = False
        buf = io.StringIO()
        pos = Position()
        with redirect_stdout(buf):
            for cmd in ("go searchmoves", "go searchmoves e2e5"):
                s = handle_go(engine, pos, parse_go(pos, cmd.split()))
                self.assertTrue(s.done_event.wait(timeout=2.0))
        bestmoves = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]
        self.assertEqual(bestmoves, ["bestmove 0000", "bestmove 0000"])

    def test_rapid_ponder_replacement_guarantees_non_overlap(self):
        engine = EngineState()
        engine.own_book = False
        buf = io.StringIO()
        pos = Position()
        with redirect_stdout(buf):
            for _ in range(5):
                prev = handle_go(engine, pos, parse_go(pos, "go ponder wtime 5000 btime 5000".split()))
                time.sleep(0.02)
                s = handle_go(engine, pos, parse_go(pos, "go nodes 50".split()))
                self.assertFalse(prev.thread.is_alive(), "Previous thread still alive when new search started!")
                self.assertTrue(prev.done_event.is_set())
                self.assertTrue(s.done_event.wait(timeout=2.0), "nodes 50 search timed out")
            stop_active_search(engine, superseded=True)
        bestmoves = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]
        self.assertEqual(len(bestmoves), 5, f"Expected 5 bestmoves, got:\n{buf.getvalue()}")

    def test_ponder_does_not_emit_bestmove_before_ponderhit(self):
        engine = EngineState()
        engine.own_book = False
        buf = io.StringIO()
        pos = Position()
        with redirect_stdout(buf):
            s = handle_go(engine, pos, parse_go(pos, "go ponder depth 1".split()))
            time.sleep(0.15)
            before = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]
            self.assertEqual(len(before), 0, "bestmove emitted before ponderhit!")

            s.ponder_hit_event.set()
            self.assertTrue(s.done_event.wait(timeout=2.0))
            after = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]
            self.assertEqual(len(after), 1)

    def test_go_infinite_waits_for_stop_even_on_mate_in_one(self):
        engine = EngineState()
        engine.own_book = False
        buf = io.StringIO()
        pos = Position("6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1")
        with redirect_stdout(buf):
            s = handle_go(engine, pos, parse_go(pos, "go infinite".split()))
            time.sleep(0.15)
            before = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]
            self.assertEqual(len(before), 0, "go infinite exited before stop!")

            stop_active_search(engine, superseded=False)
            self.assertTrue(s.done_event.wait(timeout=2.0))
            after = [ln for ln in buf.getvalue().splitlines() if ln.startswith("bestmove ")]
            self.assertEqual(len(after), 1)
            self.assertIn("bestmove d1d8", after[0])
