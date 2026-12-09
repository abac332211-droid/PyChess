import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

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
        }), encoding="utf-8")
    elif command.startswith("go "):
        print("info depth 1 score cp 0 nodes 1 pv b1c3", flush=True)
        print("bestmove b1c3", flush=True)
    elif command == "quit":
        break
"""


class TestHistoryUciSubprocessIntegration(unittest.TestCase):
    def test_bridge_replays_game_history_in_real_child_process_via_uci_parser(self):
        with tempfile.TemporaryDirectory(prefix="pychess-history-uci-") as directory:
            root = Path(directory)
            engine_path = root / "position_probe.py"
            log_path = root / "position.json"
            engine_path.write_text(textwrap.dedent(POSITION_PROBE_ENGINE), encoding="utf-8")
            history = ["g1f3", "g8f6"]
            position = Position()
            for token in history:
                position.make_move(uci_to_move(position, token))
            with patch.dict(os.environ, {"PCHESS_HISTORY_LOG": str(log_path)}):
                bridge = EngineBridge(engine_path)
                try:
                    bestmove = bridge.best_move(position.to_fen(), depth=1, history=history)
                finally:
                    bridge.close()
            self.assertEqual(bestmove, "b1c3")
            evidence = json.loads(log_path.read_text(encoding="utf-8"))
            self.assertEqual(evidence["fen"], position.to_fen())
            self.assertEqual(evidence["history_length"], len(history) + 1)


if __name__ == "__main__":
    unittest.main()
