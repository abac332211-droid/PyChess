import unittest
from unittest.mock import patch

from educational_arrows import server as app
from pychess_engine.position import Position, uci_to_move


class RecordingEngine:
    def __init__(self):
        self.analyze_history = None
        self.play_history = None

    def analyze_moves(self, fen, moves, depth, client_id=None, request_id=None, history=None):
        self.analyze_history = None if history is None else list(history)
        return {"stale": False, "fen": fen, "depth": depth, "moves": []}

    def best_move_for_level(self, fen, level=3, client_id=None, request_id=None, history=None):
        self.play_level = level
        self.play_history = None if history is None else list(history)
        return "a7a6"


class TestGameHistoryPropagation(unittest.TestCase):
    def setUp(self):
        self.history = ["g1f3", "g8f6"]
        self.position = Position(app.START_FEN)
        for token in self.history:
            self.position.make_move(uci_to_move(self.position, token))
        self.fen = self.position.to_fen()
        self.engine = RecordingEngine()

    def test_analyze_payload_passes_the_validated_history_to_engine(self):
        with patch.object(app, "ENGINE", self.engine):
            app.analyze_payload({
                "fen": self.fen, "history": self.history, "from": "b1", "depth": 1,
            })
        self.assertEqual(self.engine.analyze_history, self.history)

    def test_play_payload_includes_human_move_before_engine_search(self):
        with patch.object(app, "ENGINE", self.engine):
            result = app.play_payload({
                "fen": self.fen, "history": self.history, "move": "b1c3", "depth": 1,
            })
        self.assertEqual(self.engine.play_level, 3)
        self.assertEqual(self.engine.play_history, self.history + ["b1c3"])
        self.assertEqual(result["history"], self.history + ["b1c3", "a7a6"])


if __name__ == "__main__":
    unittest.main()
