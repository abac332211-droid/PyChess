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
