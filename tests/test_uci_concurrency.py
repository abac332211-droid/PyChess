import io
import queue
import os
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from pychess_engine.position import Position
from pychess_engine.position import move_to_uci
from pychess_engine.search import Searcher
from pychess_engine.tt import TT_EXACT, TranspositionTable
from pychess_engine.uci import (
    EngineState, SearchStopTimeout, handle_go, handle_setoption, parse_go,
    parse_position_command, stop_active_search, uci_loop,
)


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
    def test_time_budget_and_move_overhead_edge_cases(self):
        pos = Position()
        self.assertAlmostEqual(parse_go(pos, "go movetime 500".split(), move_overhead_ms=100)["time"], 0.4, places=3)
        self.assertAlmostEqual(parse_go(pos, "go movetime 10".split(), move_overhead_ms=50)["time"], 0.001, places=4)
        self.assertAlmostEqual(parse_go(pos, "go wtime 0 btime 5000".split(), move_overhead_ms=30)["time"], 0.001, places=4)
        self.assertLessEqual(parse_go(pos, "go wtime 40 btime 5000".split(), move_overhead_ms=30)["time"], 0.010)
        self.assertGreater(parse_go(pos, "go btime 5000".split(), move_overhead_ms=30)["time"], 0.5)
        self.assertEqual(parse_go(pos, "go depth 5".split(), move_overhead_ms=30)["time"], float("inf"))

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

    def test_completed_search_remains_registered_until_worker_thread_exits(self):
        engine = EngineState()
        engine.own_book = False
        pos = Position()
        search_entered = threading.Event()
        release_search = threading.Event()
        done_set_entered = threading.Event()
        release_done_set = threading.Event()
        replacement_started = threading.Event()
        replacement_returned = threading.Event()
        replacement_holder = {}

        class BlockingDoneEvent:
            def __init__(self):
                self._event = threading.Event()

            def set(self):
                done_set_entered.set()
                if not release_done_set.wait(timeout=3.0):
                    raise TimeoutError("test did not release the worker completion gate")
                self._event.set()

            def wait(self, timeout=None):
                return self._event.wait(timeout)

            def is_set(self):
                return self._event.is_set()

        calls = 0

        def controlled_search(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                search_entered.set()
                if not release_search.wait(timeout=3.0):
                    raise TimeoutError("test did not release the first search")
                return None, []
            replacement_started.set()
            return None, []

        launcher = None
        try:
            with patch("pychess_engine.uci.Searcher.search_with_pv", side_effect=controlled_search):
                searcher = handle_go(
                    engine, pos, parse_go(pos, "go depth 1".split()),
                    output_stream=io.StringIO(),
                )
                self.assertTrue(search_entered.wait(timeout=1.0))
                searcher.done_event = BlockingDoneEvent()
                release_search.set()
                self.assertTrue(done_set_entered.wait(timeout=1.0))
                self.assertTrue(searcher.thread.is_alive())
                self.assertIs(engine.active_searcher, searcher)

                def launch_replacement():
                    replacement_holder["searcher"] = handle_go(
                        engine, pos, parse_go(pos, "go depth 1".split()),
                        output_stream=io.StringIO(),
                    )
                    replacement_returned.set()

                launcher = threading.Thread(target=launch_replacement, daemon=True)
                launcher.start()
                self.assertFalse(replacement_returned.wait(timeout=0.05))
                self.assertFalse(replacement_started.is_set())

                release_done_set.set()
                launcher.join(timeout=2.0)
                self.assertFalse(launcher.is_alive())
                self.assertTrue(replacement_returned.is_set())
                self.assertTrue(replacement_started.is_set())
                self.assertFalse(searcher.thread.is_alive())
                replacement = replacement_holder["searcher"]
                self.assertTrue(replacement.done_event.wait(timeout=2.0))
                self.assertFalse(replacement.thread.is_alive())
                stop_active_search(engine, superseded=True)
        finally:
            release_search.set()
            release_done_set.set()
            if launcher is not None:
                launcher.join(timeout=2.0)
            if engine.active_searcher is not None:
                try:
                    stop_active_search(engine, superseded=True)
                except SearchStopTimeout:
                    pass

    def test_stop_timeout_is_bounded_and_prevents_overlapping_searches(self):
        engine = EngineState()
        engine.own_book = False
        pos = Position()
        output = io.StringIO()
        entered = threading.Event()
        release = threading.Event()

        def blocked_search(*args, **kwargs):
            entered.set()
            release.wait(timeout=2.0)
            return None, []

        try:
            with patch("pychess_engine.uci.Searcher.search_with_pv", side_effect=blocked_search):
                searcher = handle_go(
                    engine, pos, parse_go(pos, "go depth 1".split()),
                    output_stream=output,
                )
                self.assertTrue(entered.wait(timeout=1.0))
                with patch("pychess_engine.uci.UCI_STOP_TIMEOUT_SECONDS", 0.05):
                    started = time.monotonic()
                    with self.assertRaises(SearchStopTimeout):
                        stop_active_search(engine, superseded=True)
                    elapsed = time.monotonic() - started
                    self.assertLess(elapsed, 0.5)
                    self.assertTrue(searcher.thread.is_alive())
                    self.assertTrue(searcher.superseded)
                    self.assertIs(engine.active_searcher, searcher)

                    # A replacement go must fail closed rather than overlap the
                    # worker that ignored cancellation.
                    with self.assertRaises(SearchStopTimeout):
                        handle_go(
                            engine, pos, parse_go(pos, "go depth 1".split()),
                            output_stream=output,
                        )
                    self.assertIs(engine.active_searcher, searcher)
                    self.assertTrue(searcher.thread.is_alive())

                    # A process-local UCI loop must stop accepting commands
                    # after a timeout instead of advertising readiness while
                    # the old worker still owns engine resources.
                    loop_output = io.StringIO()
                    loop_errors = io.StringIO()
                    uci_loop(
                        engine,
                        input_stream=io.StringIO("stop\nisready\n"),
                        output_stream=loop_output,
                        error_stream=loop_errors,
                    )
                    self.assertIn("fatal UCI search stop timeout", loop_output.getvalue())
                    self.assertNotIn("readyok", loop_output.getvalue())
                    self.assertIn("fatal UCI search stop timeout", loop_errors.getvalue())
        finally:
            release.set()
        self.assertTrue(searcher.done_event.wait(timeout=2.0))
        self.assertFalse(searcher.thread.is_alive())
        stop_active_search(engine, superseded=True)
        self.assertIsNone(engine.active_searcher)
        self.assertFalse(any(line.startswith("bestmove ") for line in output.getvalue().splitlines()))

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

    def test_syzygypath_replacement_invalidates_tablebase_dependent_tt_scores_only_on_success(self):
        engine = EngineState()
        cached_key = 0xFEDCBA987654
        engine.tt.store(cached_key, 1, 9876, TT_EXACT, None, 0)

        with patch.object(engine.syzygy, "set_path", return_value=False) as set_path:
            handle_setoption(engine, "setoption name SyzygyPath value /missing/tables".split())
        set_path.assert_called_once_with("/missing/tables")
        self.assertEqual(engine.tt.probe(cached_key, 1, -10000, 10000, 0)[0], 9876)

        replacement_reader = object()

        def successful_set_path(path):
            engine.syzygy.reader = replacement_reader
            engine.syzygy.path = path
            return True

        with patch.object(engine.syzygy, "set_path", side_effect=successful_set_path) as set_path:
            handle_setoption(engine, "setoption name SyzygyPath value /replacement/tables".split())
        set_path.assert_called_once_with("/replacement/tables")
        self.assertIs(engine.syzygy.reader, replacement_reader)
        self.assertIsNone(engine.tt.probe(cached_key, 1, -10000, 10000, 0)[0])

        class ReaderWithCloseFailure:
            def close(self):
                raise OSError("close failed after detach")

        engine.syzygy.reader = ReaderWithCloseFailure()
        engine.syzygy.path = "/old/tables"
        engine.tt.store(cached_key, 1, 2468, TT_EXACT, None, 0)
        with patch("pychess_engine.uci.sys.stderr", io.StringIO()):
            handle_setoption(engine, "setoption name SyzygyPath value <empty>".split())
        self.assertIsNone(engine.syzygy.reader)
        self.assertIsNone(engine.syzygy.path)
        self.assertIsNone(engine.tt.probe(cached_key, 1, -10000, 10000, 0)[0])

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

    def test_node_limit_before_first_depth_emits_fresh_static_score_and_legal_bestmove(self):
        engine = EngineState()
        engine.own_book = False
        position = Position()
        output, errors = io.StringIO(), io.StringIO()

        searcher = handle_go(
            engine,
            position,
            parse_go(position, "go nodes 1".split()),
            output_stream=output,
            error_stream=errors,
        )
        self.assertTrue(searcher.done_event.wait(timeout=5.0))

        lines = output.getvalue().splitlines()
        score_lines = [
            (index, line) for index, line in enumerate(lines)
            if line.startswith("info ") and " score " in line
            and not line.startswith("info string ")
        ]
        bestmoves = [
            (index, line) for index, line in enumerate(lines)
            if line.startswith("bestmove ")
        ]
        self.assertEqual(len(score_lines), 1)
        self.assertTrue(score_lines[0][1].startswith("info depth 0 score cp "))
        self.assertEqual(int(score_lines[0][1].split()[5]), position.evaluate())
        self.assertEqual(len(bestmoves), 1)
        self.assertLess(score_lines[0][0], bestmoves[0][0])
        bestmove = bestmoves[0][1].split()[1]
        self.assertIn(bestmove, [move_to_uci(move) for move in position.legal_moves()])
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(searcher.stop_reason, "node_limit")
        self.assertIn("info string pychess_search_stop_reason=node_limit", lines)

    def test_search_stop_reasons_are_first_writer_wins(self):
        searcher = Searcher(Position(), TranspositionTable(1))
        self.assertEqual(searcher.set_stop_reason("node_limit"), "node_limit")
        self.assertEqual(searcher.set_stop_reason("external_stop"), "node_limit")
        searcher.request_stop(reason="process_shutdown")
        self.assertEqual(searcher.finalize_stop_reason("unknown"), "node_limit")
        self.assertEqual(searcher.stop_reason, "node_limit")

    def test_time_limit_and_node_limit_are_attributed_inside_tick(self):
        node_searcher = Searcher(Position(), TranspositionTable(1), node_limit=1)
        node_searcher._tick()
        self.assertEqual(node_searcher.stop_reason, "node_limit")
        self.assertTrue(node_searcher.stop)

        time_searcher = Searcher(Position(), TranspositionTable(1), movetime=-1.0)
        for _ in range(1024):
            time_searcher._tick()
        self.assertEqual(time_searcher.stop_reason, "time_limit")
        self.assertTrue(time_searcher.stop)


    def test_stop_after_search_return_commit_cannot_overwrite_natural_completion(self):
        engine = EngineState()
        engine.own_book = False
        output = io.StringIO()
        committed = threading.Event()
        release = threading.Event()
        stop_requested = threading.Event()
        original_mark = Searcher.mark_search_returned
        original_request = Searcher.request_stop

        def gated_mark(searcher):
            result = original_mark(searcher)
            committed.set()
            self.assertTrue(release.wait(timeout=2.0))
            return result

        def observed_stop(searcher, *args, **kwargs):
            result = original_request(searcher, *args, **kwargs)
            stop_requested.set()
            return result

        with patch.object(Searcher, "mark_search_returned", gated_mark), patch.object(
            Searcher, "request_stop", observed_stop
        ):
            searcher = handle_go(
                engine, Position(), parse_go(Position(), "go depth 1".split()),
                output_stream=output,
            )
            self.assertTrue(committed.wait(timeout=2.0))
            stopper = threading.Thread(
                target=stop_active_search,
                args=(engine,),
                kwargs={"superseded": True, "reason": "external_stop"},
                daemon=True,
            )
            stopper.start()
            self.assertTrue(stop_requested.wait(timeout=2.0))
            release.set()
            stopper.join(timeout=3.0)
            self.assertFalse(stopper.is_alive())
            self.assertTrue(searcher.done_event.wait(timeout=2.0))

        self.assertEqual(searcher.stop_reason, "natural_completion")
        self.assertFalse(searcher._abort)
        self.assertFalse(searcher.superseded)
        self.assertTrue(any(line.startswith("bestmove ") for line in output.getvalue().splitlines()))

    def test_node_limit_wins_when_node_and_time_limits_become_due_together(self):
        searcher = Searcher(
            Position(), TranspositionTable(1), node_limit=1024, movetime=-1.0
        )
        for _ in range(1024):
            searcher._tick()
        self.assertEqual(searcher.stop_reason, "node_limit")
        self.assertTrue(searcher.stop)

    def test_search_completion_reason_does_not_leak_between_searchers(self):
        first = Searcher(Position(), TranspositionTable(1))
        first.mark_search_returned()
        second = Searcher(Position(), TranspositionTable(1))
        second.request_stop(reason="external_stop")
        second.mark_search_returned()
        self.assertEqual(first.stop_reason, "natural_completion")
        self.assertEqual(second.stop_reason, "external_stop")


    def test_unknown_reason_is_explicit_when_no_cause_can_be_attributed(self):
        searcher = Searcher(Position(), TranspositionTable(1))
        self.assertEqual(searcher.finalize_stop_reason("unknown"), "unknown")
        self.assertEqual(searcher.finalize_stop_reason("natural_completion"), "unknown")

    def test_quit_and_eof_are_recorded_as_process_shutdown(self):
        for command in ("quit\n", ""):
            with self.subTest(command=command):
                engine = EngineState()
                engine.own_book = False
                output = io.StringIO()
                with redirect_stdout(output):
                    searcher = handle_go(
                        engine, Position(), parse_go(Position(), "go ponder depth 1".split()),
                        output_stream=output,
                    )
                    self.assertTrue(searcher.search_completed_event.wait(timeout=2.0))
                    uci_loop(engine, input_stream=io.StringIO(command), output_stream=output)
                self.assertTrue(searcher.done_event.wait(timeout=2.0))
                self.assertEqual(searcher.stop_reason, "process_shutdown")
                self.assertIn("info string pychess_search_stop_reason=process_shutdown", output.getvalue())
                self.assertFalse(any(line.startswith("bestmove ") for line in output.getvalue().splitlines()))

    def test_normal_search_keeps_completed_depth_info_and_emits_one_bestmove(self):
        engine = EngineState()
        engine.own_book = False
        position = Position()
        output = io.StringIO()

        searcher = handle_go(
            engine,
            position,
            parse_go(position, "go depth 1".split()),
            output_stream=output,
        )
        self.assertTrue(searcher.done_event.wait(timeout=5.0))

        lines = output.getvalue().splitlines()
        score_lines = [
            line for line in lines
            if line.startswith("info ") and " score " in line
            and not line.startswith("info string ")
        ]
        bestmoves = [line for line in lines if line.startswith("bestmove ")]
        self.assertTrue(any(line.startswith("info depth 1 score ") for line in score_lines))
        self.assertEqual(len(bestmoves), 1)
        self.assertFalse(any(line.startswith("info depth 0 score ") for line in score_lines))
        self.assertEqual(searcher.stop_reason, "natural_completion")
        self.assertIn("info string pychess_search_stop_reason=natural_completion", output.getvalue())

    def test_existing_completed_depth_score_is_not_replaced_by_fallback(self):
        engine = EngineState()
        engine.own_book = False
        position = Position()
        output = io.StringIO()

        def completed_depth_without_new_iteration(searcher, max_depth=128, silent=False):
            move = searcher.pos.legal_moves()[0]
            print(
                f"info depth 1 score cp 37 nodes 1 nps 1 time 1 pv {move_to_uci(move)}",
                file=searcher.output_stream,
            )
            return move, [move]

        with patch(
            "pychess_engine.uci.Searcher.search_with_pv",
            new=completed_depth_without_new_iteration,
        ):
            searcher = handle_go(
                engine,
                position,
                parse_go(position, "go depth 4".split()),
                output_stream=output,
            )
            self.assertTrue(searcher.done_event.wait(timeout=3.0))

        lines = output.getvalue().splitlines()
        score_lines = [
            line for line in lines
            if line.startswith("info ") and " score " in line
            and not line.startswith("info string ")
        ]
        self.assertEqual(len(score_lines), 1)
        self.assertIn("info depth 1 score cp 37", score_lines[0])
        self.assertFalse(any(line.startswith("info depth 0 score ") for line in score_lines))
        self.assertEqual(len([line for line in lines if line.startswith("bestmove ")]), 1)

    def test_stop_during_unscored_search_emits_one_static_score_and_bestmove(self):
        engine = EngineState()
        engine.own_book = False
        position = Position()
        output = io.StringIO()
        search_entered = threading.Event()

        def wait_until_stopped(searcher, max_depth=128, silent=False):
            search_entered.set()
            while not searcher._abort:
                time.sleep(0.001)
            move = searcher.pos.legal_moves()[0]
            return move, [move]

        with patch(
            "pychess_engine.uci.Searcher.search_with_pv",
            new=wait_until_stopped,
        ):
            searcher = handle_go(
                engine,
                position,
                parse_go(position, "go infinite".split()),
                output_stream=output,
            )
            self.assertTrue(search_entered.wait(timeout=2.0))
            stop_active_search(engine, superseded=False)

        self.assertTrue(searcher.done_event.is_set())
        self.assertFalse(searcher.thread.is_alive())
        lines = output.getvalue().splitlines()
        self.assertEqual(
            len([
                line for line in lines
                if line.startswith("info depth 0 score cp ")
            ]),
            1,
        )
        bestmoves = [line for line in lines if line.startswith("bestmove ")]
        self.assertEqual(len(bestmoves), 1)
        self.assertIn(bestmoves[0].split()[1], [move_to_uci(move) for move in position.legal_moves()])

    def test_terminal_position_without_legal_bestmove_does_not_get_a_fabricated_score(self):
        engine = EngineState()
        engine.own_book = False
        position = Position("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
        output = io.StringIO()

        searcher = handle_go(
            engine,
            position,
            parse_go(position, "go depth 1".split()),
            output_stream=output,
        )
        self.assertTrue(searcher.done_event.wait(timeout=3.0))
        lines = output.getvalue().splitlines()
        self.assertEqual(len([line for line in lines if line.startswith("bestmove ")]), 1)
        self.assertIn("bestmove 0000", lines)
        self.assertFalse(any(
            line.startswith("info ") and " score " in line
            and not line.startswith("info string ")
            for line in lines
        ))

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


    def test_go_parser_enforces_explicit_numeric_upper_bounds(self):
        pos = Position()
        self.assertEqual(parse_go(pos, "go depth 128".split())["depth"], 128)
        self.assertEqual(
            parse_go(pos, "go nodes 9223372036854775807".split())["node_limit"],
            (1 << 63) - 1,
        )
        self.assertAlmostEqual(
            parse_go(pos, "go movetime 86400000".split())["time"],
            86399.97,
            places=2,
        )

        invalid = (
            "go depth 129",
            "go mate 129",
            "go movestogo 129",
            "go nodes 9223372036854775808",
            "go movetime 86400001",
            "go wtime 86400001",
            "go btime 86400001",
            "go winc 86400001",
            "go binc 86400001",
            "go movetime " + ("9" * 5000),
        )
        for command in invalid:
            with self.subTest(command=command[:64]):
                with self.assertRaises(ValueError):
                    parse_go(pos, command.split())

    def test_move_overhead_is_bounded_and_clamped_at_setoption_boundary(self):
        engine = EngineState()
        errors = io.StringIO()
        with redirect_stderr(errors):
            handle_setoption(
                engine,
                "setoption name Move Overhead value 999999999999999999".split(),
                error_stream=errors,
            )
        self.assertEqual(engine.move_overhead_ms, 5000)
        self.assertIn("clamping", errors.getvalue())
        with self.assertRaisesRegex(ValueError, "Move Overhead"):
            parse_go(Position(), "go movetime 1000".split(), move_overhead_ms=5001)
