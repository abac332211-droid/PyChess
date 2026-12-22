"""Focused regression coverage for Gate 3A gaps identified in the review.

These tests exercise reference chess positions and the EngineBridge's line-oriented
UCI protocol without invoking match play or strength benchmarks.
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from educational_arrows.server import EngineBridge
from pychess_engine.perft import PERFT_SUITE, perft
from pychess_engine.position import Position, move_to_uci


class TestExtendedPerftAndMoveLegality(unittest.TestCase):
    @staticmethod
    def _snapshot(position):
        return (
            tuple(position.board),
            position.turn,
            position.castling,
            position.ep,
            position.halfmove,
            position.fullmove,
            position.hash,
            tuple(position.history),
            position.rep_floor,
            position.rep_context,
            position._white_king_sq,
            position._black_king_sq,
        )

    def test_start_position_reference_perft_depth_four(self):
        # Canonical initial-position count; depth 4 is 197281 nodes.
        self.assertEqual(perft(Position(), 4), 197281)

    def test_other_reference_positions_with_depth_four_counts(self):
        for name, fen, counts in PERFT_SUITE:
            if name == "Start" or len(counts) < 4:
                continue
            with self.subTest(position=name, depth=4):
                self.assertEqual(perft(Position(fen), 4), counts[3])

    def test_both_castles_are_legal_when_path_is_clear_and_safe(self):
        position = Position("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        moves = {move_to_uci(move) for move in position.legal_moves()}
        self.assertIn("e1g1", moves)
        self.assertIn("e1c1", moves)

    def test_castling_is_rejected_when_transit_square_is_attacked(self):
        # The black rook attacks f1, so White may not castle king-side.
        position = Position("r3k2r/8/8/8/8/5r2/8/R3K2R w KQkq - 0 1")
        moves = {move_to_uci(move) for move in position.legal_moves()}
        self.assertNotIn("e1g1", moves)
        self.assertIn("e1c1", moves)

    def test_all_four_promotion_choices_are_generated(self):
        position = Position("7k/P7/8/8/8/8/8/7K w - - 0 1")
        moves = {move_to_uci(move) for move in position.legal_moves()}
        self.assertTrue(
            {"a7a8q", "a7a8r", "a7a8b", "a7a8n"}.issubset(moves),
            moves,
        )

    def test_legal_en_passant_is_generated_and_pinned_en_passant_is_rejected(self):
        legal = Position("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        legal_moves = {move_to_uci(move) for move in legal.legal_moves()}
        self.assertIn("e5d6", legal_moves)

        vertical_pin = Position("8/8/8/2k5/2pP4/8/8/2R3K1 b - d3 0 1")
        horizontal_pin = Position("8/8/8/1K1pP2r/8/8/8/4k3 w - d6 0 1")
        self.assertNotIn(
            "c4d3", {move_to_uci(move) for move in vertical_pin.legal_moves()}
        )
        self.assertNotIn(
            "e5d6", {move_to_uci(move) for move in horizontal_pin.legal_moves()}
        )

    def test_double_check_allows_only_king_evasions(self):
        # The king is checked by the e-file rook and the b4-e1 bishop.
        position = Position("k3r3/8/8/8/1b6/8/8/3NK2R w - - 0 1")
        self.assertTrue(position.in_check())
        moves = position.legal_moves()
        self.assertTrue(moves)
        self.assertTrue(
            all(position.board[move[0]] == "K" for move in moves),
            [move_to_uci(move) for move in moves],
        )

    def test_special_move_make_unmake_restores_all_position_state(self):
        fens = (
            "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
            "7k/P7/8/8/8/8/8/7K w - - 0 1",
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
            "k3r3/8/8/8/1b6/8/8/3NK2R w - - 0 1",
        )
        for fen in fens:
            with self.subTest(fen=fen):
                position = Position(fen)
                original = self._snapshot(position)
                for move in position.legal_moves():
                    with self.subTest(move=move_to_uci(move)):
                        undo = position.make_move(move)
                        position.unmake_move(move, undo)
                        self.assertEqual(self._snapshot(position), original)


class TestDeadPositionBoundaries(unittest.TestCase):
    def test_same_colour_bishop_only_position_is_recognized_as_dead(self):
        position = Position("7k/8/8/8/8/8/6b1/1B2K3 w - - 0 1")
        self.assertTrue(position.is_insufficient_material())
        self.assertEqual(position.automatic_draw_status(), "dead_position")

    def test_opposite_colour_bishops_are_not_classified_by_bounded_detector(self):
        # False/None means "not recognized by this detector"; this test does
        # not assert that the FIDE dead-position condition is impossible here.
        position = Position("7k/8/8/8/8/8/6b1/2B1K3 w - - 0 1")
        self.assertFalse(position.is_insufficient_material())
        self.assertIsNone(position.automatic_draw_status())

    def test_bishop_and_knight_combination_remains_unclassified(self):
        # A negative detector result is not proof that mate is possible.
        position = Position("7k/8/8/8/8/8/8/1BN1K3 w - - 0 1")
        self.assertFalse(position.is_insufficient_material())
        self.assertIsNone(position.automatic_draw_status())


MOCK_PROTOCOL_ENGINE = r'''
import os
import sys
import time

mode = os.environ.get("PYCHESS_GATE3A_PROTOCOL_MODE", "fragmented")


def emit_fragments(parts):
    for part in parts:
        sys.stdout.write(part)
        sys.stdout.flush()
        time.sleep(0.003)


# The production bridge redirects stderr to DEVNULL. This diagnostic burst
# must not block its stdout reader or UCI handshake.
sys.stderr.write("mock diagnostic " * 8192)
sys.stderr.flush()

for raw in sys.stdin:
    command = raw.strip()
    if command == "uci":
        emit_fragments(["id name MockProtocolEngine\n", "diagnostic line\n", "uci", "ok\n"])
    elif command == "isready":
        emit_fragments(["ready", "ok\n"])
    elif command.startswith("position "):
        continue
    elif command.startswith("setoption "):
        continue
    elif command.startswith("go "):
        emit_fragments(["info dep", "th 1 score cp 17 pv e2", "e4\n"])
        if mode == "fragmented":
            emit_fragments(["best", "move e2", "e4\n"])
        elif mode == "malformed_bestmove":
            emit_fragments(["bestmove", " ", "\n"])
        elif mode == "exit_before_bestmove":
            sys.exit(0)
        # missing_bestmove deliberately stays alive and ignores stop.
    elif command == "stop":
        continue
    elif command == "quit":
        break
'''


class TestEngineBridgeProtocolEdges(unittest.TestCase):
    def _run_with_mock(self, mode, action):
        with tempfile.TemporaryDirectory(prefix="pychess-gate3a-protocol-") as directory:
            root = Path(directory)
            engine_path = root / "mock_protocol_engine.py"
            engine_path.write_text(MOCK_PROTOCOL_ENGINE, encoding="utf-8")
            with patch.dict(os.environ, {"PYCHESS_GATE3A_PROTOCOL_MODE": mode}):
                bridge = EngineBridge(engine_path)
                bridge.HANDSHAKE_TIMEOUT = 0.5
                bridge.STOP_TIMEOUT = 0.10
                bridge.SEARCH_TIMEOUT = 0.15
                try:
                    action(bridge)
                finally:
                    bridge.close()

    @staticmethod
    def _search(bridge):
        token = bridge._begin_request()
        return bridge._run_search(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            1,
            None,
            1,
            token,
        )

    def test_fragmented_uci_info_bestmove_and_handshake_lines_are_reassembled(self):
        def action(bridge):
            result = self._search(bridge)
            self.assertEqual(result[2], "e2e4")
            self.assertEqual(result[1][1]["depth"], 1)
            self.assertEqual(result[1][1]["pv"], ["e2e4"])
            self.assertTrue(bridge.session["ready"])
            self.assertIsNone(bridge.session["process"].stderr)

        self._run_with_mock("fragmented", action)

    def test_missing_bestmove_times_out_and_reaps_child_and_reader(self):
        def action(bridge):
            session = bridge._ensure_started()
            process = session["process"]
            reader = session["reader_thread"]
            with self.assertRaises(TimeoutError):
                self._search(bridge)
            self.assertIsNotNone(process.poll())
            self.assertTrue(process.stdin.closed)
            self.assertTrue(process.stdout.closed)
            self.assertFalse(reader.is_alive())
            self.assertIsNone(bridge.session)
            self.assertIsNone(bridge.process)
            self.assertFalse(bridge.busy)

        self._run_with_mock("missing_bestmove", action)

    def test_malformed_bestmove_without_move_token_is_rejected_and_reaped(self):
        def action(bridge):
            session = bridge._ensure_started()
            process = session["process"]
            reader = session["reader_thread"]
            with self.assertRaisesRegex(RuntimeError, "malformed bestmove"):
                self._search(bridge)
            self.assertIsNotNone(process.poll())
            self.assertTrue(process.stdin.closed)
            self.assertTrue(process.stdout.closed)
            self.assertFalse(reader.is_alive())
            self.assertIsNone(bridge.session)
            self.assertIsNone(bridge.process)

        self._run_with_mock("malformed_bestmove", action)

    def test_child_exit_before_bestmove_reaps_session_without_leaking_reader(self):
        def action(bridge):
            session = bridge._ensure_started()
            process = session["process"]
            reader = session["reader_thread"]
            with self.assertRaisesRegex(RuntimeError, "stdout closed unexpectedly"):
                self._search(bridge)
            self.assertIsNotNone(process.poll())
            self.assertTrue(process.stdin.closed)
            self.assertTrue(process.stdout.closed)
            self.assertFalse(reader.is_alive())
            self.assertIsNone(bridge.session)
            self.assertIsNone(bridge.process)

        self._run_with_mock("exit_before_bestmove", action)


class TestIndependentLegalMoveDifferential(unittest.TestCase):
    @staticmethod
    def _assert_matches_python_chess(test_case, fen, label):
        import chess

        reference = chess.Board(fen)
        candidate = Position(fen, strict_fen=True)
        expected = {move.uci() for move in reference.legal_moves}
        actual = {move_to_uci(move) for move in candidate.legal_moves()}
        test_case.assertEqual(
            actual,
            expected,
            f"{label}: legal-move disagreement for FEN {fen}",
        )

    def test_reference_positions_match_python_chess(self):
        from pychess_engine.perft import PERFT_SUITE

        cases = [(name, fen) for name, fen, _counts in PERFT_SUITE]
        cases.extend((
            ("clear castling", "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"),
            ("attacked castling transit", "r3k2r/8/8/8/8/5r2/8/R3K2R w KQkq - 0 1"),
            ("legal en passant", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"),
            ("vertical en passant pin", "8/8/8/2k5/2pP4/8/8/2R3K1 b - d3 0 1"),
            ("horizontal en passant pin", "8/8/8/1K1pP2r/8/8/8/4k3 w - d6 0 1"),
            ("promotion", "7k/P7/8/8/8/8/8/7K w - - 0 1"),
            ("double check", "k3r3/8/8/8/1b6/8/8/3NK2R w - - 0 1"),
        ))
        for label, fen in cases:
            with self.subTest(position=label):
                self._assert_matches_python_chess(self, fen, label)


    @staticmethod
    def _python_chess_perft(board, depth):
        if depth == 0:
            return 1
        total = 0
        for move in list(board.legal_moves):
            board.push(move)
            total += TestIndependentLegalMoveDifferential._python_chess_perft(
                board, depth - 1
            )
            board.pop()
        return total

    def test_reference_perft_counts_match_python_chess(self):
        import chess
        from pychess_engine.perft import PERFT_SUITE, perft

        for name, fen, counts in PERFT_SUITE:
            board = chess.Board(fen)
            position = Position(fen, strict_fen=True)
            for depth in range(1, min(3, len(counts)) + 1):
                with self.subTest(position=name, depth=depth):
                    self.assertEqual(
                        perft(position, depth),
                        self._python_chess_perft(board, depth),
                    )

    def test_special_position_perft_depth_two_matches_python_chess(self):
        import chess
        from pychess_engine.perft import perft

        cases = (
            ("clear castling", "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"),
            ("attacked castling transit", "r3k2r/8/8/8/8/5r2/8/R3K2R w KQkq - 0 1"),
            ("legal en passant", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"),
            ("vertical en passant pin", "8/8/8/2k5/2pP4/8/8/2R3K1 b - d3 0 1"),
            ("horizontal en passant pin", "8/8/8/1K1pP2r/8/8/8/4k3 w - d6 0 1"),
            ("promotion", "7k/P7/8/8/8/8/8/7K w - - 0 1"),
            ("double check", "k3r3/8/8/8/1b6/8/8/3NK2R w - - 0 1"),
        )
        for label, fen in cases:
            with self.subTest(position=label, depth=2):
                self.assertEqual(
                    perft(Position(fen, strict_fen=True), 2),
                    self._python_chess_perft(chess.Board(fen), 2),
                )

    def test_deterministic_legal_playouts_match_python_chess(self):
        import chess
        import random

        rng = random.Random(20261222)
        for game_index in range(4):
            reference = chess.Board()
            for ply in range(60):
                fen = reference.fen()
                with self.subTest(game=game_index, ply=ply):
                    self._assert_matches_python_chess(
                        self, fen, f"seed=20261222 game={game_index} ply={ply}"
                    )
                legal = list(reference.legal_moves)
                if not legal:
                    break
                reference.push(rng.choice(legal))




if __name__ == "__main__":
    unittest.main()
