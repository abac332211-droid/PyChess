import random
from .position import Position, uci_to_move

OPENING_LINES = [
    "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6", "e2e4 e7e5 g1f3 b8c6 f1c4 f8c5",
    "e2e4 e7e5 g1f3 b8c6 d2d4 e5d4", "e2e4 e7e5 g1f3 g8f6 f3e5 d7d6",
    "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6", "e2e4 c7c5 g1f3 b8c6 d2d4 c5d4 f3d4",
    "e2e4 c7c5 c2c3 d7d5 e4d5 d8d5", "e2e4 e7e6 d2d4 d7d5 b1c3 g8f6",
    "e2e4 c7c6 d2d4 d7d5 b1c3 d5e4", "d2d4 d7d5 c2c4 e7e6 b1c3 g8f6",
    "d2d4 d7d5 c2c4 c7c6 g1f3 g8f6", "d2d4 d7d5 c2c4 d5c4 g1f3 g8f6",
    "d2d4 d7d5 g1f3 g8f6 c1f4 e7e6", "d2d4 g8f6 c2c4 g7g6 b1c3 f8g7",
    "d2d4 g8f6 c2c4 e7e6 b1c3 f8b4", "d2d4 g8f6 c2c4 g7g6 b1c3 d7d5",
    "c2c4 e7e5 b1c3 g8f6", "c2c4 g8f6 b1c3 e7e6",
    "g1f3 d7d5 g2g3 g8f6", "g1f3 g8f6 c2c4 e7e6",
]


class OpeningBook:
    def __init__(self, lines=OPENING_LINES):
        self.entries = {}
        for line in lines:
            pos = Position()
            for mv in line.split():
                m = uci_to_move(pos, mv)
                if m is None:
                    raise ValueError(f"Invalid book move '{mv}' in line: {line}")
                self.entries.setdefault(pos.hash, set()).add(mv)
                pos.make_move(m)

    def probe(self, pos, deterministic=False):
        opts = self.entries.get(pos.hash)
        if not opts:
            return None
        options = sorted(opts) if deterministic else list(opts)
        if not deterministic:
            random.shuffle(options)
        for s in options:
            m = uci_to_move(pos, s)
            if m is not None:
                return m
        return None
