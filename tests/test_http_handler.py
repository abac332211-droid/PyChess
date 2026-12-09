import http.client
import json
import socket
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer

from educational_arrows import server as app
from pychess_engine.position import Position, uci_to_move


class TestHttpHandler(unittest.TestCase):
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

    def request(self, method, path, payload=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request_headers = {"Connection": "close"}
        if body is not None:
            request_headers.update({
                "Content-Type": "application/json; charset=utf-8",
                "Content-Length": str(len(body)),
            })
        if headers:
            request_headers.update(headers)
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        result = response.status, response.getheaders(), response.read()
        connection.close()
        return result

    def test_valid_json_legal_endpoint_and_nosniff(self):
        status, headers, body = self.request(
            "POST", "/api/legal",
            {"fen": app.START_FEN, "from": "e2"},
        )
        self.assertEqual(status, 200)
        self.assertEqual([m["uci"] for m in json.loads(body)["moves"]], ["e2e3", "e2e4"])
        self.assertEqual(dict(headers).get("X-Content-Type-Options"), "nosniff")

    def test_malformed_json_returns_400(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        body = b'{"fen":'
        connection.request(
            "POST", "/api/legal", body=body,
            headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
        )
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        connection.close()

    def test_non_json_content_type_is_rejected(self):
        status, _, _ = self.request(
            "POST", "/api/legal", {"fen": app.START_FEN, "from": "e2"},
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)

    def test_host_and_origin_are_parsed_exactly(self):
        valid_host = f"127.0.0.1:{self.port}"
        cases = [
            ({"Host": f"127.0.0.1.evil:{self.port}"}, 403),
            ({"Host": f"localhost.evil:{self.port}"}, 403),
            ({"Origin": f"http://localhost.evil:{self.port}"}, 403),
            ({"Origin": f"https://localhost:{self.port}"}, 403),
            ({"Origin": f"http://localhost:{self.port}/path"}, 403),
            ({"Host": valid_host, "Origin": f"http://localhost:{self.port}"}, 200),
        ]
        for headers, expected in cases:
            with self.subTest(headers=headers):
                status, _, _ = self.request("GET", "/api/health", headers=headers)
                self.assertEqual(status, expected)

    def test_request_body_limit_returns_413_before_reading(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        request = (
            f"POST /api/legal HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {app.MAX_REQUEST_BYTES + 1}\r\n"
            "Connection: close\r\n\r\n"
        )
        sock.sendall(request.encode("ascii"))
        response = sock.recv(4096).decode("latin-1")
        sock.close()
        self.assertIn(" 413 ", response)

    def test_unknown_route_returns_404(self):
        status, _, _ = self.request("POST", "/api/no-such-route", {})
        self.assertEqual(status, 404)

    def test_depth_validation_distinguishes_missing_null_bool_float_and_compounds(self):
        self.assertEqual(app.parse_request_depth({}), app.DEFAULT_DEPTH)
        self.assertEqual(app.parse_request_depth({"depth": 3}), 3)
        self.assertEqual(app.parse_request_depth({"depth": "4"}), 4)
        for value in (None, True, False, 2.5, [], {}, "2.5", "0", "9"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    app.parse_request_depth({"depth": value})

    def test_http_depth_invalid_values_return_400(self):
        for value in (None, True, False, 2.5, [], {}, "bad", 0, 9):
            with self.subTest(value=value):
                status, _, _ = self.request(
                    "POST", "/api/analyze",
                    {"fen": app.START_FEN, "from": "e2", "depth": value},
                )
                self.assertEqual(status, 400)

    def test_stale_engine_request_returns_409_not_502(self):
        with patch.object(app, "analyze_payload", return_value={"stale": True}):
            status, _, body = self.request(
                "POST", "/api/analyze",
                {"fen": app.START_FEN, "from": "e2", "clientId": "browser", "requestId": 5},
            )
        self.assertEqual(status, 409)
        self.assertTrue(json.loads(body)["stale"])

    def test_real_engine_failure_and_timeout_keep_distinct_http_status(self):
        payload = {"fen": app.START_FEN, "from": "e2"}
        with patch.object(app, "analyze_payload", side_effect=RuntimeError("engine exploded")):
            status_502, _, _ = self.request("POST", "/api/analyze", payload)
        with patch.object(app, "analyze_payload", side_effect=TimeoutError("engine timed out")):
            status_504, _, _ = self.request("POST", "/api/analyze", payload)
        self.assertEqual(status_502, 502)
        self.assertEqual(status_504, 504)

    def test_cancel_requires_request_identity(self):
        status, _, _ = self.request("POST", "/api/cancel", {})
        self.assertEqual(status, 400)

    def test_play_uses_opponent_level_instead_of_analysis_depth(self):
        after_white = Position(app.START_FEN)
        after_white.make_move(uci_to_move(after_white, "e2e4"))
        with patch.object(app.ENGINE, "best_move_for_level", return_value="e7e5") as search:
            status, _, body = self.request(
                "POST", "/api/play",
                {
                    "fen": app.START_FEN,
                    "move": "e2e4",
                    "depth": 2,
                    "opponentLevel": 4,
                },
            )
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["engineMove"], "e7e5")
        self.assertEqual(result["opponentLevel"], 4)
        self.assertEqual(search.call_args.args[0], after_white.to_fen())
        self.assertEqual(search.call_args.kwargs["level"], 4)
        self.assertIsNone(search.call_args.kwargs["history"])

    def test_play_rejects_invalid_opponent_level_without_search(self):
        with patch.object(app.ENGINE, "best_move_for_level", side_effect=AssertionError("must not search")):
            status, _, body = self.request(
                "POST", "/api/play",
                {"fen": app.START_FEN, "move": "e2e4", "opponentLevel": 6},
            )
        self.assertEqual(status, 400)
        self.assertIn("opponentLevel", json.loads(body)["error"])


    def test_http_game_status_and_claim_endpoints_use_complete_repetition_history(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2
        pos = Position(app.START_FEN)
        for token in history:
            pos.make_move(uci_to_move(pos, token))
        payload = {"fen": pos.to_fen(), "history": history}

        status, _, body = self.request("POST", "/api/status", payload)
        self.assertEqual(status, 200)
        status_data = json.loads(body)
        self.assertIsNone(status_data["status"])
        self.assertIn(
            {"claim": "threefold_repetition", "move": None},
            status_data["claimOptions"],
        )

        claim_payload = {**payload, "claim": "threefold_repetition", "move": None}
        status, _, body = self.request("POST", "/api/claim", claim_payload)
        self.assertEqual(status, 200)
        claimed = json.loads(body)
        self.assertEqual(claimed["status"], "threefold_repetition")
        self.assertEqual(claimed["history"], history)

    def test_http_claim_by_announced_fifty_move_move_is_validated(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 99 50"
        status, _, body = self.request("POST", "/api/status", {"fen": fen, "history": None})
        self.assertEqual(status, 200)
        options = json.loads(body)["claimOptions"]
        self.assertIn(
            {"claim": "fifty_moves", "move": "d2d3"},
            options,
        )

        status, _, body = self.request(
            "POST", "/api/claim",
            {"fen": fen, "history": None, "claim": "fifty_moves", "move": "d2d3"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["announcedMove"], "d2d3")

        status, _, _ = self.request(
            "POST", "/api/claim",
            {"fen": fen, "history": None, "claim": "fifty_moves", "move": "d2d2"},
        )
        self.assertEqual(status, 409)

    def test_http_game_status_detects_fivefold_and_seventyfive_move_automatic_draws(self):
        history = ["g1f3", "g8f6", "f3g1", "f6g8"] * 4
        pos = Position(app.START_FEN)
        for token in history:
            pos.make_move(uci_to_move(pos, token))
        status, _, body = self.request(
            "POST", "/api/status",
            {"fen": pos.to_fen(), "history": history},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "fivefold_repetition")

        status, _, body = self.request(
            "POST", "/api/status",
            {"fen": "4k3/8/8/8/8/8/3R4/4K3 w - - 150 80", "history": None},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "seventyfive_moves")

    def test_http_history_mismatch_is_rejected_instead_of_losing_repetition_context(self):
        status, _, body = self.request(
            "POST", "/api/status",
            {"fen": app.START_FEN, "history": ["g1f3"]},
        )
        self.assertEqual(status, 400)
        self.assertIn("does not match", json.loads(body)["error"])

    def test_http_undo_restores_last_full_turn_from_validated_history(self):
        history = ["e2e4", "e7e5"]
        current = Position(app.START_FEN, strict_fen=True)
        for token in history:
            current.make_move(uci_to_move(current, token))
        status, _, body = self.request(
            "POST", "/api/undo", {"fen": current.to_fen(), "history": history},
        )
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["fen"], app.START_FEN)
        self.assertEqual(result["history"], [])
        self.assertEqual(result["pliesUndone"], 2)

    def test_http_undo_rewinds_one_ply_when_white_ended_the_game(self):
        history = ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"]
        current = Position(app.START_FEN, strict_fen=True)
        expected = Position(app.START_FEN, strict_fen=True)
        for token in history:
            current.make_move(uci_to_move(current, token))
        for token in history[:-1]:
            expected.make_move(uci_to_move(expected, token))
        status, _, body = self.request(
            "POST", "/api/undo", {"fen": current.to_fen(), "history": history},
        )
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["fen"], expected.to_fen())
        self.assertEqual(result["history"], history[:-1])
        self.assertEqual(result["pliesUndone"], 1)

    def test_http_undo_rejects_positions_without_recoverable_history(self):
        status, _, body = self.request("POST", "/api/undo", {"fen": app.START_FEN, "history": None})
        self.assertEqual(status, 400)
        self.assertIn("history", json.loads(body)["error"])

    def test_http_play_checks_dead_position_before_asking_engine(self):
        payload = {
            "fen": "4k3/8/8/8/8/8/4p3/4K3 w - - 0 1",
            "history": None,
            "move": "e1e2",
            "depth": 2,
        }
        with patch.object(app.ENGINE, "best_move", side_effect=AssertionError("must not search")):
            status, _, body = self.request("POST", "/api/play", payload)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["status"], "dead_position")
        self.assertIsNone(result["engineMove"])
        self.assertIn("history", result)

    def test_http_play_reports_mate_and_stalemate_without_search(self):
        cases = [
            (
                {"fen": "7k/6pp/5KQ1/8/8/8/8/8 w - - 0 1", "history": None, "move": "g6g7"},
                "checkmate",
            ),
            (
                {"fen": "k7/8/2K5/1Q6/8/8/8/8 w - - 0 1", "history": None, "move": "b5b6"},
                "stalemate",
            ),
        ]
        with patch.object(app.ENGINE, "best_move", side_effect=AssertionError("must not search")):
            for payload, expected in cases:
                with self.subTest(expected=expected):
                    status, _, body = self.request("POST", "/api/play", payload)
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(body)["status"], expected)



if __name__ == "__main__":
    unittest.main()
