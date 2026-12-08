import unittest
import queue
import threading

from educational_arrows.server import (
    EngineBridge,
    classify_candidates,
    legal_moves_for_square,
    parse_info_line,
    score_text,
)
from pychess_engine.position import move_to_uci

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class EducationalArrowsTests(unittest.TestCase):

    def test_real_uci_engine_handshake_and_selected_piece_analysis(self):
        bridge = EngineBridge()
        try:
            _pos, moves = legal_moves_for_square(START, "e2")
            captured = {}
            original_run = bridge._run_search
            def capture_run(*args, **kwargs):
                value = original_run(*args, **kwargs)
                captured["by_depth"] = value[1]
                return value
            bridge._run_search = capture_run
            result = bridge.analyze_moves(START, moves, 2)
            self.assertFalse(result.get("stale"))
            self.assertTrue(result["complete"], f"analysis={result!r}; by_depth={captured.get('by_depth')!r}")
            self.assertEqual(result["legalMoveCount"], 2)
            self.assertEqual({item["uci"] for item in result["moves"]}, {"e2e3", "e2e4"})
            self.assertTrue(all(item["scoreShort"] for item in result["moves"]))
        finally:
            process = bridge.process
            bridge.close()
            if process is not None:
                self.assertIsNotNone(process.poll())

    def test_engine_bridge_per_process_stdout_queue_is_not_reused(self):
        bridge = EngineBridge()
        old_queue = queue.Queue()
        new_queue = queue.Queue()
        class FakeStdout:
            def __iter__(self):
                yield "old-session-line\n"
        proc = type("FakeProc", (), {"stdout": FakeStdout()})()
        reader = threading.Thread(target=bridge._pump_stdout, args=(proc, old_queue, 1))
        reader.start()
        reader.join(timeout=1)
        self.assertEqual(old_queue.get_nowait(), "old-session-line")
        self.assertIsNone(old_queue.get_nowait())
        self.assertTrue(new_queue.empty())

    def test_selected_piece_only_returns_legal_moves_for_side_to_move(self):
        _pos, moves = legal_moves_for_square(START, "e2")
        self.assertEqual({move_to_uci(move) for move in moves}, {"e2e3", "e2e4"})

    def test_wrong_side_piece_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "side to move"):
            legal_moves_for_square(START, "e7")

    def test_empty_square_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "No piece"):
            legal_moves_for_square(START, "e4")

    def test_score_bands_do_not_call_every_alternative_bad(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 30}},
            {"uci": "a2a4", "score": {"kind": "cp", "value": 0}},
            {"uci": "b2b3", "score": {"kind": "cp", "value": -80}},
            {"uci": "b2b4", "score": {"kind": "cp", "value": -220}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["color"] for item in ordered], ["green", "blue", "yellow", "red"])
        self.assertEqual(ordered[1]["gapCp"], 30)

    def test_positive_and_negative_mate_scores_are_labelled(self):
        self.assertIn("لصالحك", score_text({"kind": "mate", "value": 2}))
        self.assertIn("ضدك", score_text({"kind": "mate", "value": -3}))
        self.assertIn("الآن", score_text({"kind": "mate", "value": 0}))

    def test_mate_wins_are_ordered_by_mate_distance_not_centipawns(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "cp", "value": 500}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": 4}},
            {"uci": "b2b3", "score": {"kind": "mate", "value": 1}},
            {"uci": "b2b4", "score": {"kind": "mate", "value": -3}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["uci"] for item in ordered], ["b2b3", "a2a4", "a2a3", "b2b4"])
        self.assertEqual(ordered[1]["gapMate"], 3)
        self.assertIsNone(ordered[1]["gapCp"])
        self.assertIsNone(ordered[2]["gapCp"])
        self.assertIn("لا يثبت المات", ordered[2]["relativeText"])
        self.assertEqual(ordered[3]["color"], "red")

    def test_mate_loss_lines_prefer_longer_resistance_without_cp_gap(self):
        candidates = [
            {"uci": "a2a3", "score": {"kind": "mate", "value": -2}},
            {"uci": "a2a4", "score": {"kind": "mate", "value": -8}},
        ]
        ordered = classify_candidates(candidates)
        self.assertEqual([item["uci"] for item in ordered], ["a2a4", "a2a3"])
        self.assertEqual(ordered[1]["gapMate"], 6)
        self.assertIsNone(ordered[1]["gapCp"])
        self.assertIn("قبل أفضل خط مقاومة", ordered[1]["relativeText"])

    def test_uci_info_line_is_parsed_with_pv_and_multipv(self):
        parsed = parse_info_line("info depth 4 multipv 2 score cp -32 nodes 100 pv e2e4 e7e5")
        self.assertEqual(parsed["depth"], 4)
        self.assertEqual(parsed["multipv"], 2)
        self.assertEqual(parsed["score"], {"kind": "cp", "value": -32})
        self.assertEqual(parsed["pv"], ["e2e4", "e7e5"])

    def test_new_generation_invalidates_old_search_result(self):
        bridge = EngineBridge()
        older = bridge._begin_request()
        newer = bridge._begin_request()
        self.assertFalse(bridge.token_is_current(older))
        self.assertTrue(bridge.token_is_current(newer))


if __name__ == "__main__":
    unittest.main()
