import http.client
import json
import socket
import threading
import unittest
from unittest.mock import patch

from educational_arrows import server as app
from pychess_engine.position import Position, uci_to_move


class TestHttpHandler(unittest.TestCase):
    def setUp(self):
        self.httpd = app.BoundedThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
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
    def raw_post(self, content_length=None, body=b""):
        """Send a raw POST so malformed and oversized length headers reach Handler."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        headers = [
            "POST /api/legal HTTP/1.1",
            f"Host: 127.0.0.1:{self.port}",
            "Content-Type: application/json",
        ]
        if content_length is not None:
            headers.append(f"Content-Length: {content_length}")
        headers.append("Connection: close")
        request = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body
        try:
            sock.sendall(request)
            response = bytearray()
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response.extend(chunk)
        finally:
            sock.close()
        response_header, response_body = bytes(response).split(b"\r\n\r\n", 1)
        status_line = response_header.split(b"\r\n", 1)[0]
        return int(status_line.split()[1]), response_body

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
        status, response_body = self.raw_post(str(app.MAX_REQUEST_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertEqual(
            json.loads(response_body),
            {"error": "Request body is too large"},
        )

    def test_request_body_exactly_at_limit_is_accepted(self):
        body = json.dumps({"fen": app.START_FEN, "from": "e2"}).encode("utf-8")
        body += b" " * (app.MAX_REQUEST_BYTES - len(body))
        status, response_body = self.raw_post(str(app.MAX_REQUEST_BYTES), body)
        self.assertEqual(status, 200, response_body.decode("utf-8"))
        self.assertEqual(
            [move["uci"] for move in json.loads(response_body)["moves"]],
            ["e2e3", "e2e4"],
        )

    def test_many_leading_zeroes_are_normalized_for_a_valid_request(self):
        body = json.dumps({"fen": app.START_FEN, "from": "e2"}).encode("utf-8")
        content_length = "0" * 5000 + str(len(body))
        status, response_body = self.raw_post(content_length, body)
        self.assertEqual(status, 200, response_body.decode("utf-8"))
        self.assertEqual(
            [move["uci"] for move in json.loads(response_body)["moves"]],
            ["e2e3", "e2e4"],
        )

    def test_invalid_content_length_syntax_is_rejected_over_http(self):
        for value in ("not-a-number", "-1", "+1", "1 0", "1.0"):
            with self.subTest(content_length=value):
                status, response_body = self.raw_post(value)
                self.assertEqual(status, 400, response_body.decode("utf-8"))
                self.assertEqual(
                    json.loads(response_body),
                    {"error": "Invalid request size"},
                )

    def test_missing_content_length_preserves_http_400_behavior(self):
        status, response_body = self.raw_post()
        self.assertEqual(status, 400)
        self.assertEqual(
            json.loads(response_body),
            {"error": "Invalid request size"},
        )

    def test_extremely_long_content_length_is_rejected_and_server_remains_usable(self):
        status, response_body = self.raw_post("9" * 5000)
        self.assertEqual(status, 413, response_body.decode("utf-8"))
        self.assertEqual(
            json.loads(response_body),
            {"error": "Request body is too large"},
        )

        # A rejected oversized header must not poison the local HTTP server.
        status, _, body = self.request(
            "POST", "/api/legal",
            {"fen": app.START_FEN, "from": "e2"},
        )
        self.assertEqual(status, 200, body.decode("utf-8"))
        self.assertEqual(
            [move["uci"] for move in json.loads(body)["moves"]],
            ["e2e3", "e2e4"],
        )

    def test_partial_request_body_times_out_with_408(self):
        sock = None
        try:
            # Patch before connect so the accepted handler always sees the short timeout.
            with patch.object(app.Handler, "REQUEST_BODY_READ_TIMEOUT_SECONDS", 0.1):
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
                sock.settimeout(3)
                request = (
                    "POST /api/legal HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{self.port}\r\n"
                    "Content-Type: application/json\r\n"
                    "Content-Length: 12\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii") + b'{"'
                sock.sendall(request)
                response = bytearray()
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    response.extend(chunk)
                    if b"\r\n\r\n" in response:
                        header, body = bytes(response).split(b"\r\n\r\n", 1)
                        length_line = next(
                            line for line in header.split(b"\r\n")
                            if line.lower().startswith(b"content-length:")
                        )
                        expected = int(length_line.split(b":", 1)[1].strip())
                        if len(body) >= expected:
                            break
                header, body = bytes(response).split(b"\r\n\r\n", 1)
                self.assertIn(b" 408 ", header.split(b"\r\n", 1)[0])
                self.assertEqual(
                    json.loads(body),
                    {"error": "Timed out while reading request body"},
                )
        finally:
            if sock is not None:
                sock.close()

    def test_http_server_rejects_connections_above_admission_limit(self):
        request_started = threading.Event()
        release_first = threading.Event()

        class TrackingHandler(app.Handler):
            def do_POST(self):
                request_started.set()
                release_first.wait(3)

        class OneSlotServer(app.BoundedThreadingHTTPServer):
            MAX_ACTIVE_REQUESTS = 1

        httpd = OneSlotServer(("127.0.0.1", 0), TrackingHandler)
        httpd.daemon_threads = True
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        first = None
        second = None
        try:
            port = httpd.server_address[1]
            first = socket.create_connection(("127.0.0.1", port), timeout=3)
            first.sendall((
                "POST /api/legal HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                "Content-Length: 0\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii"))
            self.assertTrue(
                request_started.wait(2),
                "The first connection did not reach its handler",
            )
            second = socket.create_connection(("127.0.0.1", port), timeout=3)
            second.sendall((
                "GET /api/health HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii"))
            response = second.recv(4096)
            self.assertIn(b" 503 ", response.split(b"\r\n", 1)[0])
            self.assertIn(b"Server is busy", response)
        finally:
            release_first.set()
            if second is not None:
                second.close()
            if first is not None:
                first.close()
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def test_android_session_auth_protects_api_but_not_static_assets(self):
        token = "A" * 43
        self.httpd.require_session_token = True
        self.httpd.session_token = token

        for method, path, payload in (
            ("GET", "/api/health", None),
            ("POST", "/api/legal", {"fen": app.START_FEN, "from": "e2"}),
        ):
            with self.subTest(method=method, path=path, case="missing"):
                status, _, _ = self.request(method, path, payload)
                self.assertEqual(status, 403)
            with self.subTest(method=method, path=path, case="wrong"):
                status, _, _ = self.request(
                    method, path, payload, {"X-PyChess-Token": "B" * 43}
                )
                self.assertEqual(status, 403)
            with self.subTest(method=method, path=path, case="correct"):
                status, _, body = self.request(
                    method, path, payload, {"X-PyChess-Token": token}
                )
                self.assertEqual(status, 200, body.decode("utf-8"))

        previous_web_root = app.WEB_ROOT
        app.WEB_ROOT = app.ROOT / "web"
        try:
            for path in ("/", "/app.js", "/style.css"):
                with self.subTest(path=path):
                    status, _, _ = self.request("GET", path)
                    self.assertEqual(status, 200)
        finally:
            app.WEB_ROOT = previous_web_root

    def test_invalid_session_token_is_rejected_before_endpoint_execution(self):
        self.httpd.require_session_token = True
        self.httpd.session_token = "A" * 43
        with patch.object(app, "legal_payload", side_effect=AssertionError(
            "unauthorized requests must not execute API handlers"
        )):
            status, _, body = self.request(
                "POST", "/api/legal", {"fen": app.START_FEN, "from": "e2"}
            )
        self.assertEqual(status, 403, body.decode("utf-8"))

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

    def test_real_engine_failure_redacts_details_but_logs_traceback_and_timeout_keeps_status(self):
        payload = {"fen": app.START_FEN, "from": "e2"}
        with self.assertLogs(app.LOGGER, level="ERROR") as failure_log:
            with patch.object(app, "analyze_payload", side_effect=RuntimeError("private engine path")):
                status_502, _, body_502 = self.request("POST", "/api/analyze", payload)
        with patch.object(app, "analyze_payload", side_effect=TimeoutError("engine timed out")):
            status_504, _, body_504 = self.request("POST", "/api/analyze", payload)
        self.assertEqual(status_502, 502)
        self.assertEqual(json.loads(body_502), {"error": "Engine/API failure"})
        self.assertNotIn(b"private engine path", body_502)
        logged = "\\n".join(failure_log.output)
        self.assertIn("Unhandled PyChess HTTP request failure", logged)
        self.assertIn("RuntimeError: private engine path", logged)
        self.assertEqual(status_504, 504)
        self.assertEqual(json.loads(body_504), {"error": "Engine request timed out"})
        self.assertNotIn(b"engine timed out", body_504)

    def test_http_best_move_uses_real_engine_and_returns_verified_multipv_comparison(self):
        status, _, body = self.request(
            "POST", "/api/best-move",
            {"fen": app.START_FEN, "depth": 2},
        )
        self.assertEqual(status, 200, body.decode("utf-8"))
        result = json.loads(body)
        self.assertTrue(result["uci"])
        self.assertGreater(result["depth"], 0)
        self.assertTrue(result["comparison"]["available"])
        self.assertEqual(result["comparison"]["method"], "MultiPV")
        self.assertEqual(result["comparison"]["depth"], result["depth"])
        self.assertEqual(result["comparison"]["alternative"]["rank"], 2)

    def test_cancel_requires_request_identity(self):
        status, _, _ = self.request("POST", "/api/cancel", {})
        self.assertEqual(status, 400)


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



    def test_http_claim_rejects_a_draw_that_is_not_available(self):
        status, _, body = self.request(
            "POST",
            "/api/claim",
            {
                "fen": app.START_FEN,
                "history": [],
                "claim": "threefold_repetition",
                "move": None,
            },
        )
        self.assertEqual(status, 409)
        self.assertTrue(json.loads(body).get("error"))

    def test_http_history_rejects_illegal_and_over_limit_move_lists(self):
        for history in (["e2e5"], ["e2e4"] * (app.MAX_GAME_HISTORY_PLY + 1)):
            with self.subTest(history_length=len(history)):
                status, _, body = self.request(
                    "POST",
                    "/api/status",
                    {"fen": app.START_FEN, "history": history},
                )
                self.assertEqual(status, 400)
                self.assertTrue(json.loads(body).get("error"))

    def test_non_string_draw_claim_kinds_return_400_not_502(self):
        invalid_values = ([], {}, None)
        for value in invalid_values:
            with self.subTest(endpoint="/api/claim", value=value):
                status, _, body = self.request(
                    "POST", "/api/claim", {"claim": value},
                )
                self.assertEqual(status, 400, body.decode("utf-8"))

            with self.subTest(endpoint="/api/claim nested", value=value):
                status, _, body = self.request(
                    "POST", "/api/claim", {"claim": {"claim": value}},
                )
                self.assertEqual(status, 400, body.decode("utf-8"))
            with self.subTest(endpoint="/api/claim legacy kind", value=value):
                status, _, body = self.request(
                    "POST", "/api/claim", {"kind": value},
                )
                self.assertEqual(status, 400, body.decode("utf-8"))

            with self.subTest(endpoint="/api/game-state", value=value):
                status, _, body = self.request(
                    "POST", "/api/game-state", {"claim": {"kind": value}},
                )
                self.assertEqual(status, 400, body.decode("utf-8"))

            with self.subTest(endpoint="/api/play", value=value):
                status, _, body = self.request(
                    "POST", "/api/play",
                    {"fen": app.START_FEN, "move": "e2e4", "claim": {"kind": value}},
                )
                self.assertEqual(status, 400, body.decode("utf-8"))


    def test_best_move_unverified_engine_result_never_becomes_a_recommendation(self):
        invalid_infos = {
            "missing_info": None,
            "empty_pv": {
                "depth": 2, "score": {"kind": "cp", "value": 25},
                "pv": [], "multipv": 1,
            },
            "bestmove_pv_mismatch": {
                "depth": 2, "score": {"kind": "cp", "value": 25},
                "pv": ["d2d4"], "multipv": 1,
            },
            "illegal_pv": {
                "depth": 2, "score": {"kind": "cp", "value": 25},
                "pv": ["e2e5"], "multipv": 1,
            },
            "ambiguous_mate_zero": {
                "depth": 2, "score": {"kind": "mate", "value": 0},
                "pv": ["e2e4"], "multipv": 1,
            },
            "unmarked_depth_zero": {
                "depth": 0, "score": {"kind": "cp", "value": 25},
                "pv": ["e2e4"], "multipv": 1,
            },
            "depth_exceeds_requested": {
                "depth": 3, "score": {"kind": "cp", "value": 25},
                "pv": ["e2e4"], "multipv": 1,
            },
        }
        for case, info in invalid_infos.items():
            with self.subTest(case=case):
                fake_search = {
                    "bestmove": "e2e4",
                    "info": info,
                    "infos": {1: info} if info else {},
                    "nodes": 0,
                    "nps": 0,
                    "elapsedMs": 0,
                    "stopReason": "no_completed_iteration",
                }
                with patch.object(app.ENGINE, "best_move_analysis", return_value=fake_search):
                    status, _, body = self.request(
                        "POST", "/api/best-move",
                        {"fen": app.START_FEN, "depth": 2},
                    )
                self.assertEqual(status, 200, body.decode("utf-8"))
                result = json.loads(body)
                self.assertTrue(result.get("noRecommendation"), result)
                self.assertIsNone(result["bestMove"])
                self.assertIsNone(result["uci"])
                self.assertIsNone(result["from"])
                self.assertIsNone(result["to"])
                self.assertIsNone(result["score"])
                self.assertEqual(result["pv"], [])
                self.assertEqual(result["requestedDepth"], 2)
                self.assertEqual(result["depth"], 0)
                self.assertFalse(result["depthReached"])
                self.assertIn("آخر عمق مكتمل هو 0", result["warning"])

    def test_best_move_accepts_only_explicit_root_syzygy_depth_zero(self):
        single_move_fen = "k7/8/2K5/Q7/8/8/8/8 b - - 0 1"
        position = app.Position(single_move_fen, strict_fen=True)
        legal_uci = [app.move_to_uci(move) for move in position.legal_moves()]
        self.assertEqual(legal_uci, ["a8b8"])
        self.assertIsNotNone(uci_to_move(position, "a8b8"))
        tablebase_info = {
            "depth": 0,
            "score": {"kind": "cp", "value": -25},
            "pv": ["a8b8"],
            "multipv": 1,
            "source": "syzygy_root",
        }
        fake_search = {
            "bestmove": "a8b8",
            "info": tablebase_info,
            "infos": {1: tablebase_info},
            "nodes": None,
            "nps": None,
            "elapsedMs": 1,
            "stopReason": "depth_zero_result",
        }
        with patch.object(app.ENGINE, "best_move_analysis", return_value=fake_search) as mock_search:
            status, _, body = self.request(
                "POST", "/api/best-move",
                {"fen": single_move_fen, "depth": 2},
            )
        self.assertEqual(mock_search.call_args.kwargs["multipv"], 1)
        self.assertEqual(status, 200, body.decode("utf-8"))
        result = json.loads(body)
        self.assertFalse(result.get("noRecommendation", False), result)
        self.assertEqual(result["bestMove"], "a8b8")
        self.assertEqual(result["depth"], 0)
        self.assertFalse(result["depthReached"])
        self.assertEqual(result["source"], "Syzygy tablebase")
        self.assertIsNone(result["warning"])

    def test_best_move_reports_last_completed_nonzero_depth(self):
        partial_info = {
            "depth": 1,
            "score": {"kind": "cp", "value": 25},
            "pv": ["e2e4"],
            "multipv": 1,
        }
        fake_search = {
            "bestmove": "e2e4",
            "info": partial_info,
            "infos": {1: partial_info},
            "nodes": 100,
            "nps": 1000,
            "elapsedMs": 100,
            "stopReason": "stopped_before_requested_depth",
        }
        with patch.object(app.ENGINE, "best_move_analysis", return_value=fake_search):
            status, _, body = self.request(
                "POST", "/api/best-move",
                {"fen": app.START_FEN, "depth": 2},
            )
        self.assertEqual(status, 200, body.decode("utf-8"))
        result = json.loads(body)
        self.assertEqual(result["bestMove"], "e2e4")
        self.assertEqual(result["depth"], 1)
        self.assertFalse(result["depthReached"])
        self.assertIn("آخر عمق مكتمل هو 1", result["warning"])


    def test_best_move_unverified_result_with_claim_options_never_leaks_fallback(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 99 50"
        fake_search = {
            "bestmove": "d2d3",
            "info": None,
            "infos": {},
            "nodes": 0,
            "nps": 0,
            "elapsedMs": 0,
            "stopReason": "no_completed_iteration",
        }
        with patch.object(app.ENGINE, "best_move_analysis", return_value=fake_search):
            status, _, body = self.request(
                "POST", "/api/best-move", {"fen": fen, "depth": 2}
            )
        self.assertEqual(status, 200, body.decode("utf-8"))
        result = json.loads(body)
        self.assertTrue(result.get("noRecommendation"), result)
        self.assertIsNone(result["bestMove"])
        self.assertIsNone(result["uci"])
        self.assertIsNone(result["score"])
        self.assertTrue(result["claimOptions"])
        self.assertIn("بيانات البحث لم تجتز", result["message"])


    def test_claim_api_announced_move_restores_state_and_blocks_play(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 99 50"
        status, _, body = self.request(
            "POST", "/api/claim",
            {"fen": fen, "claim": "fifty_moves", "move": "d2d3"},
        )
        self.assertEqual(status, 200, body.decode("utf-8"))
        claim = json.loads(body)
        self.assertEqual(claim["claim"], "fifty_moves")
        self.assertEqual(claim["announcedMove"], "d2d3")
        self.assertEqual(claim["fen"], fen)

        status, _, body = self.request(
            "POST", "/api/game-state",
            {
                "fen": claim["fen"],
                "claim": claim["claim"],
                "announcedMove": claim["announcedMove"],
            },
        )
        self.assertEqual(status, 200, body.decode("utf-8"))
        restored = json.loads(body)
        self.assertEqual(restored["status"], "fifty_moves_claim")
        self.assertEqual(restored["announcedMove"], "d2d3")
        self.assertEqual(restored["fen"], fen)

        status, _, body = self.request(
            "POST", "/api/play",
            {
                "fen": fen,
                "move": "e1d1",
                "claim": claim["claim"],
                "announcedMove": claim["announcedMove"],
            },
        )
        self.assertEqual(status, 400, body.decode("utf-8"))
        self.assertIn("previously claimed draw", json.loads(body)["error"])

    def test_claim_api_rejects_illegal_announced_move_and_unavailable_claim(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 w - - 99 50"
        status, _, body = self.request(
            "POST", "/api/claim",
            {"fen": fen, "claim": "fifty_moves", "move": "d2d9"},
        )
        self.assertEqual(status, 409, body.decode("utf-8"))
        self.assertIn("not legal", json.loads(body)["error"])

        status, _, body = self.request(
            "POST", "/api/claim",
            {"fen": app.START_FEN, "claim": "threefold_repetition"},
        )
        self.assertEqual(status, 409, body.decode("utf-8"))
        self.assertIn("not available", json.loads(body)["error"])

    def test_game_state_api_rejects_human_claim_on_black_turn(self):
        position = Position()
        move = uci_to_move(position, "e2e4")
        position.make_move(move)
        status, _, body = self.request(
            "POST", "/api/game-state",
            {"fen": position.to_fen(), "claim": "threefold_repetition"},
        )
        self.assertEqual(status, 400, body.decode("utf-8"))
        self.assertIn("White's turn", json.loads(body)["error"])



    def test_best_move_api_rejects_verified_terminal_game_with_http_409(self):
        terminal_fen = "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1"
        client_id = "http-terminal-best-move-test"
        base = {
            "fen": terminal_fen,
            "startFen": terminal_fen,
            "history": [],
            "clientId": client_id,
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        status, _, body = self.request("POST", "/api/status", base)
        self.assertEqual(status, 200, body.decode("utf-8"))
        self.assertEqual(json.loads(body)["status"], "checkmate")

        request = {
            "fen": terminal_fen,
            "startFen": terminal_fen,
            "history": [],
            "clientId": client_id,
            "requestId": "http-best-move-after-checkmate",
            "gameContext": True,
            # A missing client terminal flag must not override the server session.
        }
        with patch.object(app.ENGINE, "best_move_analysis") as search:
            status, _, body = self.request("POST", "/api/best-move", request)
        payload = json.loads(body)
        self.assertEqual(status, 409, payload)
        self.assertTrue(payload["finished"], payload)
        self.assertEqual(payload["status"], "checkmate")
        self.assertIn("لا توجد نقلة تالية للتحليل", payload["error"])
        search.assert_not_called()

        # Only the explicit new-game endpoint reopens this client session.
        status, _, body = self.request("POST", "/api/new-game", {
            "clientId": client_id,
            "gameContext": True,
            "startFen": app.START_FEN,
        })
        self.assertEqual(status, 200, body.decode("utf-8"))
        self.assertEqual(json.loads(body)["fen"], app.START_FEN)
        self.assertEqual(json.loads(body)["history"], [])

    def test_status_api_rejects_forged_engine_draw_claim_over_live_session(self):
        fen = "4k3/8/8/8/8/8/3R4/4K3 b - - 100 50"
        client_id = "http-forged-draw-claim-test"
        base = {
            "fen": fen,
            "startFen": fen,
            "history": [],
            "clientId": client_id,
            "gameContext": True,
            "gameStatus": None,
            "gameClaim": None,
        }
        status, _, body = self.request("POST", "/api/status", base)
        self.assertEqual(status, 200, body.decode("utf-8"))
        self.assertIsNone(json.loads(body)["status"])

        forged = {
            **base,
            "gameStatus": "draw_claimed_by_engine",
            "gameClaim": {"claim": "fifty_moves", "move": None},
        }
        status, _, body = self.request("POST", "/api/status", forged)
        payload = json.loads(body)
        self.assertEqual(status, 409, payload)
        self.assertTrue(payload["sessionInvalid"], payload)
        self.assertIn("مطالبة تعادل", payload["error"])


if __name__ == "__main__":
    unittest.main()
