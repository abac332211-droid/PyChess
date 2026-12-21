import unittest
from unittest.mock import patch

import chess

from tools import benchmark_stockfish_levels as benchmark
from tools.benchmark_stockfish_levels import summarize_search_samples


class TestStockfishBenchmarkTelemetry(unittest.TestCase):
    def test_summary_uses_weighted_nps_and_preserves_search_completeness(self):
        result = summarize_search_samples([
            {
                "nodes": 100, "elapsed_ms": 500, "depth": 4,
                "stop_reason": "depth_reached", "multipv_complete": True,
            },
            {
                "nodes": 200, "elapsed_ms": 1000, "depth": 3,
                "stop_reason": "stopped_before_requested_depth", "multipv_complete": False,
            },
        ])
        self.assertEqual(result["search_count"], 2)
        self.assertEqual(result["total_nodes"], 300)
        self.assertEqual(result["total_elapsed_ms"], 1500)
        self.assertEqual(result["weighted_nps"], 200)
        self.assertEqual(result["depth_counts"], {"4": 1, "3": 1})
        self.assertEqual(result["stop_reason_counts"], {
            "depth_reached": 1,
            "stopped_before_requested_depth": 1,
        })
        self.assertEqual(result["multipv_complete_searches"], 1)
        self.assertEqual(result["multipv_incomplete_searches"], 1)

    def test_summary_does_not_invent_missing_node_or_time_counters(self):
        result = summarize_search_samples([
            {"nodes": None, "elapsed_ms": None, "depth": None},
        ])
        self.assertEqual(result["search_count"], 1)
        self.assertEqual(result["node_count_samples"], 0)
        self.assertIsNone(result["total_nodes"])
        self.assertIsNone(result["weighted_nps"])
        self.assertEqual(result["total_elapsed_ms"], 0)


class TestMatchAdjudication(unittest.TestCase):
    def test_checkmate_score_is_correct_for_both_py_white_assignments(self):
        board = chess.Board("7k/6Q1/5K2/8/8/8/8/8 b - - 0 1")
        outcome = board.outcome(claim_draw=True)
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.winner)
        self.assertEqual(benchmark._score_from_outcome(outcome, py_white=True), 1.0)
        self.assertEqual(benchmark._score_from_outcome(outcome, py_white=False), 0.0)

    def test_stalemate_is_draw_for_both_color_assignments(self):
        board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        outcome = board.outcome(claim_draw=True)
        self.assertIsNotNone(outcome)
        self.assertIsNone(outcome.winner)
        self.assertEqual(benchmark._score_from_outcome(outcome, py_white=True), 0.5)
        self.assertEqual(benchmark._score_from_outcome(outcome, py_white=False), 0.5)

    def test_claimable_threefold_repetition_is_recorded_as_draw(self):
        board = chess.Board()
        for move in ("g1f3", "g8f6", "f3g1", "f6g8") * 2:
            board.push_uci(move)
        outcome = board.outcome(claim_draw=True)
        self.assertIsNotNone(outcome)
        self.assertIsNone(outcome.winner)
        self.assertEqual(benchmark._score_from_outcome(outcome, py_white=True), 0.5)

    def test_claimable_fifty_move_draw_is_recorded_as_draw(self):
        board = chess.Board("k7/8/8/8/8/8/7R/7K w - - 100 51")
        outcome = board.outcome(claim_draw=True)
        self.assertIsNotNone(outcome)
        self.assertIsNone(outcome.winner)
        self.assertEqual(benchmark._score_from_outcome(outcome, py_white=False), 0.5)

    def test_nonterminal_position_cannot_be_scored(self):
        with self.assertRaisesRegex(ValueError, "non-terminal"):
            benchmark._score_from_outcome(chess.Board().outcome(), py_white=True)

    def test_pgn_result_tag_matches_pychess_score_and_color(self):
        cases = [
            (1.0, True, "1-0"),
            (0.0, True, "0-1"),
            (1.0, False, "0-1"),
            (0.0, False, "1-0"),
            (0.5, True, "1/2-1/2"),
            (0.5, False, "1/2-1/2"),
            (None, True, "*"),
            (None, False, "*"),
        ]
        for score, py_white, expected in cases:
            with self.subTest(score=score, py_white=py_white):
                self.assertEqual(benchmark._pgn_result_tag(score, py_white), expected)

    def test_illegal_move_is_rejected_without_mutating_board(self):
        board = chess.Board()
        before = board.fen()
        with self.assertRaisesRegex(RuntimeError, "illegal move"):
            benchmark._push_legal_move(board, chess.Move.from_uci("e2e5"), "Test engine")
        self.assertEqual(board.fen(), before)

    def test_valid_move_is_applied(self):
        board = chess.Board()
        benchmark._push_legal_move(board, chess.Move.from_uci("e2e4"), "Test engine")
        self.assertEqual(board.peek(), chess.Move.from_uci("e2e4"))


class FakeEngine:
    def __init__(self, options=None, configure_error=None):
        self.options = set(options or {"Threads", "Hash", "UCI_LimitStrength", "UCI_Elo"})
        self.configure_error = configure_error
        self.configurations = []
        self.ping_count = 0
        self.quit_count = 0

    def configure(self, values):
        self.configurations.append(dict(values))
        if self.configure_error:
            raise self.configure_error

    def ping(self):
        self.ping_count += 1

    def quit(self):
        self.quit_count += 1


class TestStockfishUciConfiguration(unittest.TestCase):
    def test_full_strength_explicitly_disables_limit_strength(self):
        engine = FakeEngine()
        with patch.object(benchmark.chess.engine.SimpleEngine, "popen_uci", return_value=engine):
            result = benchmark.open_stockfish("stockfish", None)
        self.assertIs(result, engine)
        self.assertEqual(engine.configurations, [{
            "Threads": 1, "Hash": 32, "UCI_LimitStrength": False,
        }])
        self.assertEqual(engine.ping_count, 1)
        self.assertEqual(engine.quit_count, 0)

    def test_limited_strength_sets_both_required_options(self):
        engine = FakeEngine()
        with patch.object(benchmark.chess.engine.SimpleEngine, "popen_uci", return_value=engine):
            benchmark.open_stockfish("stockfish", 1600)
        self.assertEqual(engine.configurations, [{
            "Threads": 1, "Hash": 32, "UCI_LimitStrength": True, "UCI_Elo": 1600,
        }])
        self.assertEqual(engine.ping_count, 1)

    def test_missing_uci_option_fails_closed_and_quits_engine(self):
        engine = FakeEngine(options={"Threads", "Hash", "UCI_LimitStrength"})
        with patch.object(benchmark.chess.engine.SimpleEngine, "popen_uci", return_value=engine):
            with self.assertRaisesRegex(RuntimeError, "UCI_Elo"):
                benchmark.open_stockfish("stockfish", 1600)
        self.assertEqual(engine.quit_count, 1)
        self.assertEqual(engine.ping_count, 0)

    def test_configuration_failure_quits_engine(self):
        engine = FakeEngine(configure_error=RuntimeError("setoption failed"))
        with patch.object(benchmark.chess.engine.SimpleEngine, "popen_uci", return_value=engine):
            with self.assertRaisesRegex(RuntimeError, "setoption failed"):
                benchmark.open_stockfish("stockfish", None)
        self.assertEqual(engine.quit_count, 1)
        self.assertEqual(engine.ping_count, 0)


class TestEngineCleanup(unittest.TestCase):
    def test_stockfish_is_closed_even_if_pychess_close_raises(self):
        class PyEngine:
            def close(self):
                raise RuntimeError("PyChess close failed")

        class SfEngine:
            def __init__(self):
                self.quit_count = 0

            def quit(self):
                self.quit_count += 1

        sf = SfEngine()
        with self.assertRaisesRegex(RuntimeError, "PyChess close failed"):
            benchmark._close_engines(PyEngine(), sf)
        self.assertEqual(sf.quit_count, 1)


if __name__ == "__main__":
    unittest.main()
