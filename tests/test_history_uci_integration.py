import http.client
import json
import tempfile
import textwrap
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from educational_arrows import server as app
from educational_arrows.server import EngineBridge
from pychess_engine.position import Position, uci_to_move


POSITION_PROBE_ENGINE = r"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from pychess_engine.uci import parse_position_command

log_path = Path(os.environ["PCHESS_HISTORY_LOG"])
for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        print("id name PyChessHistoryProbe", flush=True)
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command.startswith("position "):
        pos = parse_position_command(command.split())
        log_path.write_text(json.dumps({
            "fen": pos.to_fen(),
            "history_length": len(pos.history),
            "history_hashes": pos.history,
        }), encoding="utf-8")
    elif command.startswith("go "):
        print("info depth 1 score cp 0 nodes 1 pv a7a6", flush=True)
        print("bestmove a7a6", flush=True)
    elif command == "quit":
        break
"""


class TestHistoryUciHttpIntegration(unittest.TestCase):
    def test_http_play_replays_history_from_custom_start_fen_inside_real_uci_child_process(self):
        with tempfile.TemporaryDirectory(prefix="pychess-http-custom-origin-") as directory:
            root = Path(directory)
            engine_path = root / "position_probe.py"
            log_path = root / "position.json"
            engine_path.write_text(textwrap.dedent(POSITION_PROBE_ENGINE), encoding="utf-8")

            start_fen = app.START_FEN.rsplit(" ", 2)[0] + " 12 7"
            expected_engine_position = Position(start_fen)
            first = uci_to_move(expected_engine_position, "e2e4")
            self.assertIsNotNone(first)
            expected_engine_position.make_move(first)

            with patch.dict("os.environ", {"PCHESS_HISTORY_LOG": str(log_path)}):
                bridge = EngineBridge(engine_path)
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
                httpd.daemon_threads = True
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch.object(app, "ENGINE", bridge):
                        connection = http.client.HTTPConnection(
                            "127.0.0.1", httpd.server_address[1], timeout=10
                        )
                        payload = json.dumps({
                            "fen": start_fen,
                            "startFen": start_fen,
                            "history": [],
                            "move": "e2e4",
                            "depth": 1,
                        }).encode("utf-8")
                        connection.request(
                            "POST", "/api/play", body=payload,
                            headers={
                                "Content-Type": "application/json; charset=utf-8",
                                "Content-Length": str(len(payload)),
                                "Connection": "close",
                            },
                        )
                        response = connection.getresponse()
                        status = response.status
                        body = response.read()
                        connection.close()
                    self.assertEqual(status, 200, body.decode("utf-8"))
                    result = json.loads(body)
                    self.assertEqual(result["startFen"], start_fen)
                    self.assertEqual(result["history"], ["e2e4", "a7a6"])
                    child_evidence = json.loads(log_path.read_text(encoding="utf-8"))
                    self.assertEqual(child_evidence["fen"], expected_engine_position.to_fen())
                    self.assertEqual(child_evidence["history_length"], 2)
                    self.assertEqual(child_evidence["history_hashes"], expected_engine_position.history)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
                    thread.join(timeout=2)
                    bridge.close()

    def test_http_play_replays_validated_history_inside_real_uci_child_process(self):
        with tempfile.TemporaryDirectory(prefix="pychess-http-history-") as directory:
            root = Path(directory)
            engine_path = root / "position_probe.py"
            log_path = root / "position.json"
            engine_path.write_text(textwrap.dedent(POSITION_PROBE_ENGINE), encoding="utf-8")

            original_history = ["g1f3", "g8f6"]
            game_position = Position(app.START_FEN)
            for token in original_history:
                game_position.make_move(uci_to_move(game_position, token))
            fen = game_position.to_fen()

            expected_engine_position = Position(app.START_FEN)
            for token in original_history + ["b1c3"]:
                move = uci_to_move(expected_engine_position, token)
                self.assertIsNotNone(move, token)
                expected_engine_position.make_move(move)

            with patch.dict("os.environ", {"PCHESS_HISTORY_LOG": str(log_path)}):
                bridge = EngineBridge(engine_path)
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
                httpd.daemon_threads = True
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch.object(app, "ENGINE", bridge):
                        connection = http.client.HTTPConnection(
                            "127.0.0.1", httpd.server_address[1], timeout=10
                        )
                        payload = json.dumps({
                            "fen": fen,
                            "history": original_history,
                            "move": "b1c3",
                            "depth": 1,
                        }).encode("utf-8")
                        connection.request(
                            "POST", "/api/play", body=payload,
                            headers={
                                "Content-Type": "application/json; charset=utf-8",
                                "Content-Length": str(len(payload)),
                                "Connection": "close",
                            },
                        )
                        response = connection.getresponse()
                        status = response.status
                        body = response.read()
                        connection.close()
                    self.assertEqual(status, 200, body.decode("utf-8"))
                    result = json.loads(body)
                    self.assertEqual(
                        result["history"],
                        original_history + ["b1c3", "a7a6"],
                    )
                    child_evidence = json.loads(log_path.read_text(encoding="utf-8"))
                    self.assertEqual(child_evidence["fen"], expected_engine_position.to_fen())
                    self.assertEqual(child_evidence["history_length"], len(original_history) + 2)
                    self.assertEqual(child_evidence["history_hashes"], expected_engine_position.history)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
                    thread.join(timeout=2)
                    bridge.close()


if __name__ == "__main__":
    unittest.main()
