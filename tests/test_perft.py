import unittest
from pychess_engine.perft import PERFT_SUITE, perft, perft_divide
from pychess_engine.position import Position


class TestPerft(unittest.TestCase):
    def test_standard_perft_depths_1_to_3_all_six_positions(self):
        for name, fen, expected in PERFT_SUITE:
            for d in range(1, min(3, len(expected)) + 1):
                with self.subTest(pos=name, depth=d):
                    self.assertEqual(perft(Position(fen), d), expected[d - 1])

    def test_perft_divide_sums_to_perft(self):
        res, total = perft_divide(Position(), 2)
        self.assertEqual(len(res), 20)
        self.assertEqual(total, 400)

    def test_perft_depth_boundaries_are_validated(self):
        position = Position()
        self.assertEqual(perft(position, 0), 1)

        original_state = (position.to_fen(), position.hash, tuple(position.history))
        for depth in (-1, -2):
            with self.subTest(function="perft", depth=depth):
                with self.assertRaises(ValueError):
                    perft(position, depth)
            with self.subTest(function="perft_divide", depth=depth):
                with self.assertRaises(ValueError):
                    perft_divide(position, depth)

        with self.assertRaises(ValueError):
            perft_divide(position, 0)

        for depth in (True, 1.5, "1", None):
            with self.subTest(function="perft", invalid_type=depth):
                with self.assertRaises(TypeError):
                    perft(position, depth)
            with self.subTest(function="perft_divide", invalid_type=depth):
                with self.assertRaises(TypeError):
                    perft_divide(position, depth)

        self.assertEqual(perft_divide(position, 1)[1], 20)
        self.assertEqual(
            (position.to_fen(), position.hash, tuple(position.history)),
            original_state,
        )

