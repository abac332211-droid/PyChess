import http.client
import json
import socket
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer

from educational_arrows import server as app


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

    def test_claim_draw_endpoint_rejects_unclaimable_position(self):
        status, _, body = self.request(
            "POST", "/api/claim-draw",
            {"fen": app.START_FEN, "historyBaseFen": app.START_FEN, "history": []},
        )
        self.assertEqual(status, 400)
        self.assertIn("لا يوجد حق", json.loads(body)["error"])

    def test_cancel_requires_request_identity(self):
        status, _, _ = self.request("POST", "/api/cancel", {})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
