import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer

from educational_arrows import server as app
from pychess_engine.position import Position, uci_to_move


class TestUndoEndpoint(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def request(self, payload):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        body = json.dumps(payload).encode("utf-8")
        connection.request(
            "POST", "/api/undo", body=body,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Connection": "close",
            },
        )
        response = connection.getresponse()
        result = (response.status, json.loads(response.read()))
        connection.close()
        return result

    @staticmethod
    def play(start_fen, moves):
        position = Position(start_fen, strict_fen=True)
        for index, token in enumerate(moves):
            move = uci_to_move(position, token)
            if move is None:
                raise AssertionError(f"Invalid test move at {index}: {token}")
            position.make_move(move)
        return position

    def test_full_turn_undo_replays_custom_start_fen_not_standard_startpos(self):
        start_fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 12 7"
        history = ["d2d3", "e8f8"]
        current = self.play(start_fen, history)
        status, result = self.request({
            "fen": current.to_fen(), "startFen": start_fen, "history": history,
            "gameClaim": {"claim": "threefold_repetition"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(result["pliesUndone"], 2)
        self.assertEqual(result["fen"], Position(start_fen, strict_fen=True).to_fen())
        self.assertEqual(result["startFen"], start_fen)
        self.assertEqual(result["history"], [])
        self.assertIsNone(result["gameClaim"])

    def test_checkmate_after_human_move_undoes_only_one_ply(self):
        history = ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"]
        current = self.play(app.START_FEN, history)
        self.assertTrue(current.in_check())
        self.assertFalse(current.has_legal_move())
        expected = self.play(app.START_FEN, history[:-1])
        status, result = self.request({
            "fen": current.to_fen(), "startFen": app.START_FEN, "history": history,
        })
        self.assertEqual(status, 200)
        self.assertEqual(result["pliesUndone"], 1)
        self.assertEqual(result["fen"], expected.to_fen())
        self.assertEqual(result["history"], history[:-1])

    def test_undo_clears_claim_and_recomputes_draw_options_from_restored_record(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2
        current = self.play(app.START_FEN, history)
        self.assertTrue(any(
            item["claim"] == "threefold_repetition"
            for item in current.draw_claim_options()
        ))
        status, result = self.request({
            "fen": current.to_fen(), "startFen": app.START_FEN, "history": history,
        })
        self.assertEqual(status, 200)
        self.assertIsNone(result["gameClaim"])
        self.assertEqual(result["history"], history[:-2])
        self.assertFalse(any(
            item["claim"] == "threefold_repetition"
            for item in result["claimOptions"]
        ))

    def test_unknown_history_and_fen_mismatch_are_rejected(self):
        status, result = self.request({"fen": app.START_FEN, "history": None})
        self.assertEqual(status, 400)
        self.assertIn("history", result["error"])

        status, result = self.request({
            "fen": app.START_FEN, "startFen": app.START_FEN, "history": ["e2e4"],
        })
        self.assertEqual(status, 400)
        self.assertIn("does not match", result["error"])


if __name__ == "__main__":
    unittest.main()
