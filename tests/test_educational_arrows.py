import unittest
import http.client
import json
from http.server import ThreadingHTTPServer
import queue
import subprocess
import tempfile
from pathlib import Path
import threading
import time
from unittest.mock import patch

from educational_arrows.server import (
    EngineBridge,
    classify_candidates,
    legal_moves_for_square,
    parse_info_line,
    score_text,
    parse_depth,
    validate_bind_host,
    Handler,
    move_facts,
    accept_client_request,
    CLIENT_REQUESTS,
)
from pychess_engine.position import Position, move_to_uci, uci_to_move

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


    def test_depth_validation_distinguishes_omitted_and_invalid_values(self):
        self.assertEqual(parse_depth({}, 3), 3)
        self.assertEqual(parse_depth({"depth": 4}, 3), 4)
        self.assertEqual(parse_depth({"depth": "5"}, 3), 5)
        invalid = [None, True, False, 2.5, [], {}, 0, 9, "2.5", "depth"]
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_depth({"depth": value}, 3)

    def test_bind_host_is_localhost_only(self):
        for host in ("127.0.0.1", "localhost"):
            validate_bind_host(host)
        for host in ("0.0.0.0", "::", "192.168.1.10", "*"):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    validate_bind_host(host)

    def test_http_handler_valid_json_and_security_headers(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_port
            body = json.dumps({
                "clientSessionId": "http-test-session-0001",
                "requestId": 1,
                "fen": START,
                "from": "e2",
            }).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/legal", body=body, headers={
                "Host": f"127.0.0.1:{port}",
                "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": "application/json; charset=utf-8",
            })
            response = conn.getresponse()
            data = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 200)
            self.assertEqual({m["uci"] for m in data["moves"]}, {"e2e3", "e2e4"})
            self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
            conn.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_http_rejects_malformed_empty_wrong_type_origin_and_host(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        def send(body, headers):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/legal", body=body, headers=headers)
            response = conn.getresponse()
            response.read()
            status = response.status
            conn.close()
            return status
        base = {"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
        try:
            self.assertEqual(send(b"{", base), 400)
            self.assertEqual(send(b"", base), 400)
            self.assertEqual(send(b"{}", {**base, "Content-Type": "text/plain"}), 415)
            self.assertEqual(send(b"{}", {**base, "Origin": "http://evil.example"}), 403)
            self.assertEqual(send(b"{}", {**base, "Host": f"evil.example:{port}"}), 403)
            self.assertEqual(send(b"{}", {**base, "Transfer-Encoding": "chunked"}), 501)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_http_rejects_oversized_body_and_unknown_path(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        headers = {
            "Host": f"127.0.0.1:{port}",
            "Origin": f"http://127.0.0.1:{port}",
            "Content-Type": "application/json",
        }
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/legal", body=b" " * 32769, headers=headers)
            response = conn.getresponse()
            response.read()
            self.assertEqual(response.status, 413)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/missing", body=b"{}", headers=headers)
            response = conn.getresponse()
            response.read()
            self.assertEqual(response.status, 404)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


    def test_move_facts_special_moves_and_position_restoration(self):
        cases = [
            ("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1", "e4d5", "تلتقط"),
            ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6", "تلتقط"),
            ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7a8q", "ترقية"),
            ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1", "التبييت"),
            ("7k/8/8/8/8/8/4R3/4K3 w - - 0 1", "e2h2", "كش"),
        ]
        for fen, uci, expected in cases:
            with self.subTest(move=uci):
                pos = Position(fen, strict_fen=True)
                before_fen, before_hash = pos.to_fen(), pos.hash
                move = uci_to_move(pos, uci)
                self.assertIsNotNone(move)
                self.assertIn(expected, move_facts(pos, move))
                self.assertEqual(pos.to_fen(), before_fen)
                self.assertEqual(pos.hash, before_hash)
        quiet = Position("4k3/8/8/8/8/8/8/4K3 w - - 0 1", strict_fen=True)
        before_fen, before_hash = quiet.to_fen(), quiet.hash
        self.assertIn("لا توجد سمة تكتيكية مباشرة", move_facts(quiet, uci_to_move(quiet, "e1d1")))
        self.assertEqual(quiet.to_fen(), before_fen)
        self.assertEqual(quiet.hash, before_hash)

    def test_old_client_cancel_cannot_cancel_newer_analysis(self):
        class FakeEngine:
            def __init__(self):
                self.sequence = 0
                self.cancelled = []
            def _begin_request(self):
                self.sequence += 1
                return self.sequence
            def cancel_token(self, token):
                self.cancelled.append(token)
                return True
        fake = FakeEngine()
        session_id = "race-test-session-0001"
        CLIENT_REQUESTS.pop(session_id, None)
        try:
            with patch("educational_arrows.server.ENGINE", fake):
                first = accept_client_request({"clientSessionId": session_id, "requestId": 1}, "analyze")
                second = accept_client_request({"clientSessionId": session_id, "requestId": 2}, "analyze")
                stale = accept_client_request({
                    "clientSessionId": session_id, "requestId": 3, "targetRequestId": 1
                }, "cancel")
                self.assertTrue(first["engineToken"] < second["engineToken"])
                self.assertTrue(stale["stale"])
                self.assertEqual(fake.cancelled, [])
                valid = accept_client_request({
                    "clientSessionId": session_id, "requestId": 4, "targetRequestId": 2
                }, "cancel")
                self.assertTrue(valid["cancelled"])
                self.assertEqual(fake.cancelled, [second["engineToken"]])
        finally:
            CLIENT_REQUESTS.pop(session_id, None)

    def test_bridge_stop_identity_does_not_stop_new_search(self):
        class Sink:
            def __init__(self): self.commands = []
            def write(self, value): self.commands.append(value)
            def flush(self): pass
        class Proc:
            def __init__(self): self.stdin = Sink()
            def poll(self): return None
        bridge = EngineBridge()
        proc = Proc()
        bridge.session = {"id": 1, "process": proc, "dead": False, "active_session_id": 1}
        bridge.active_search_id = "1:2"
        bridge.active_token = 22
        bridge.active_state = "running"
        self.assertFalse(bridge._send_stop_if_current("1:1", 11))
        self.assertEqual(proc.stdin.commands, [])
        self.assertTrue(bridge._send_stop_if_current("1:2", 22))
        self.assertEqual(proc.stdin.commands, ["stop\n"])


    def test_real_uci_engine_analyzes_all_four_promotion_choices(self):
        fen = "4k3/P7/8/8/8/8/8/4K3 w - - 0 1"
        bridge = EngineBridge()
        try:
            _pos, moves = legal_moves_for_square(fen, "a7")
            result = bridge.analyze_moves(fen, moves, 1)
            self.assertTrue(result["complete"], result)
            self.assertEqual(
                {move["uci"] for move in result["moves"]},
                {"a7a8q", "a7a8r", "a7a8b", "a7a8n"},
            )
            self.assertEqual({move["depth"] for move in result["moves"]}, {1})
        finally:
            bridge.close()

    def test_fake_uci_engine_uses_only_complete_depth_groups(self):
        script = """
import sys
for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        print("id name MultiPV fixture", flush=True)
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command.startswith("go "):
        print("info depth 1 multipv 1 score cp 50 nodes 10 pv e2e4", flush=True)
        print("info depth 1 multipv 2 score cp 40 nodes 10 pv e2e3", flush=True)
        print("info depth 2 multipv 1 score cp 90 nodes 20 pv e2e4", flush=True)
        print("bestmove e2e4", flush=True)
    elif command == "quit":
        break
"""
        with tempfile.TemporaryDirectory() as directory:
            engine_path = Path(directory) / "fake_uci.py"
            engine_path.write_text(script, encoding="utf-8")
            bridge = EngineBridge(engine_path)
            try:
                _pos, moves = legal_moves_for_square(START, "e2")
                result = bridge.analyze_moves(START, moves, 2)
                self.assertTrue(result["complete"])
                self.assertEqual(result["depth"], 1)
                self.assertEqual({move["depth"] for move in result["moves"]}, {1})
                self.assertEqual({move["uci"] for move in result["moves"]}, {"e2e3", "e2e4"})
            finally:
                bridge.close()

    def test_engine_handshake_failures_kill_process_and_clear_session(self):
        sources = [
            # uciok never arrives.
            """import sys
for raw in sys.stdin:
    if raw.strip() == "uci":
        print("id name no uciok", flush=True)
""",
            # uciok arrives but readyok never does.
            """import sys
for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        print("uciok", flush=True)
""",
        ]
        real_popen = subprocess.Popen
        for source in sources:
            with self.subTest(source=source[:20]):
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "bad_uci.py"
                    path.write_text(source, encoding="utf-8")
                    spawned = []
                    def capture_popen(*args, **kwargs):
                        process = real_popen(*args, **kwargs)
                        spawned.append(process)
                        return process
                    bridge = EngineBridge(path)
                    bridge.HANDSHAKE_TIMEOUT = 0.15
                    try:
                        with patch("educational_arrows.server.subprocess.Popen", side_effect=capture_popen):
                            with self.assertRaises(TimeoutError):
                                bridge._ensure_started()
                        self.assertIsNone(bridge.session)
                        self.assertEqual(len(spawned), 1)
                        self.assertIsNotNone(spawned[0].poll())
                    finally:
                        bridge.close()

    def test_search_timeout_without_bestmove_kills_session_then_recovers(self):
        broken = """
import sys
for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command == "quit":
        break
    # go and stop deliberately produce no bestmove
"""
        healthy = """
import sys
for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command.startswith("go "):
        print("info depth 1 multipv 1 score cp 25 nodes 3 pv e2e4", flush=True)
        print("bestmove e2e4", flush=True)
    elif command == "quit":
        break
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "recovering_uci.py"
            path.write_text(broken, encoding="utf-8")
            spawned = []
            real_popen = subprocess.Popen
            def capture_popen(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                spawned.append(process)
                return process
            bridge = EngineBridge(path)
            bridge.SEARCH_TIMEOUT = 0.15
            bridge.STOP_TIMEOUT = 0.15
            try:
                with patch("educational_arrows.server.subprocess.Popen", side_effect=capture_popen):
                    with self.assertRaises(TimeoutError):
                        bridge.best_move(START, depth=1)
                    self.assertIsNone(bridge.session)
                    self.assertEqual(len(spawned), 1)
                    self.assertIsNotNone(spawned[0].poll())

                    path.write_text(healthy, encoding="utf-8")
                    self.assertEqual(bridge.best_move(START, depth=1), "e2e4")
                    self.assertEqual(len(spawned), 2)
                    self.assertNotEqual(spawned[0].pid, spawned[1].pid)
                bridge.close()
                bridge.close()
                self.assertIsNotNone(spawned[1].poll())
            finally:
                bridge.close()


    def test_real_uci_mate_win_and_mate_loss_scores_remain_typed(self):
        bridge = EngineBridge()
        try:
            win_fen = "6k1/5ppp/8/8/8/8/8/3Q2K1 w - - 0 1"
            win_pos = Position(win_fen, strict_fen=True)
            win_move = uci_to_move(win_pos, "d1d8")
            self.assertIsNotNone(win_move)
            won = bridge.analyze_moves(win_fen, [win_move], 1)
            self.assertTrue(won["complete"], won)
            self.assertEqual(won["moves"][0]["score"]["kind"], "mate")
            self.assertGreater(won["moves"][0]["score"]["value"], 0)
            self.assertTrue(won["moves"][0]["scoreShort"].startswith("M+"))

            loss_fen = "3q2k1/8/8/8/8/8/P4PPP/6K1 w - - 0 1"
            loss_pos = Position(loss_fen, strict_fen=True)
            loss_move = uci_to_move(loss_pos, "a2a3")
            self.assertIsNotNone(loss_move)
            lost = bridge.analyze_moves(loss_fen, [loss_move], 2)
            self.assertTrue(lost["complete"], lost)
            self.assertEqual(lost["moves"][0]["score"]["kind"], "mate")
            self.assertLess(lost["moves"][0]["score"]["value"], 0)
            self.assertTrue(lost["moves"][0]["scoreShort"].startswith("M-"))
        finally:
            bridge.close()

    def test_early_readyok_does_not_finish_search_before_bestmove(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "go-started"
            script = f"""
import sys
from pathlib import Path
marker = Path({str(marker)!r})
for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command.startswith("go "):
        marker.write_text("started")
        print("readyok", flush=True)
    elif command == "stop":
        print("bestmove e2e4", flush=True)
    elif command == "quit":
        break
"""
            engine_path = Path(directory) / "early_readyok.py"
            engine_path.write_text(script, encoding="utf-8")
            bridge = EngineBridge(engine_path)
            bridge.SEARCH_TIMEOUT = 10.0
            results = []
            worker_errors = []
            def run_search():
                try:
                    results.append(bridge.best_move(START, depth=1))
                except Exception as exc:
                    worker_errors.append(exc)
            worker = threading.Thread(target=run_search)
            worker.start()
            deadline = time.monotonic() + 4.0
            while not marker.exists() and time.monotonic() < deadline:
                threading.Event().wait(0.01)
            self.assertTrue(marker.exists(), "fake UCI engine never received go")
            with bridge.state_lock:
                token = bridge.active_token
            self.assertIsNotNone(token)
            self.assertTrue(bridge.cancel_token(token))
            worker.join(timeout=4.0)
            try:
                self.assertFalse(worker.is_alive(), "search did not finish after stop/bestmove")
                self.assertEqual(worker_errors, [], f"cancelled search raised: {worker_errors!r}")
                self.assertEqual(results, [None], "cancelled search should not publish a best move")
                self.assertIsNotNone(bridge.session)
                self.assertTrue(bridge.session["ready"], "isready/readyok should run after bestmove")
            finally:
                bridge.close()

    def test_http_rejects_invalid_depth_values_with_400(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        try:
            invalid = [None, True, False, 2.5, [], {}, 0, 9, "2.5"]
            for request_id, depth in enumerate(invalid, start=1):
                payload = {
                    "clientSessionId": "depth-http-session-0001",
                    "requestId": request_id,
                    "fen": START,
                    "from": "e2",
                    "depth": depth,
                }
                body = json.dumps(payload).encode("utf-8")
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("POST", "/api/analyze", body=body, headers={
                    "Host": f"127.0.0.1:{port}",
                    "Origin": f"http://127.0.0.1:{port}",
                    "Content-Type": "application/json; charset=utf-8",
                })
                response = conn.getresponse()
                data = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.status, 400, f"depth={depth!r}, response={data}")
                conn.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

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
