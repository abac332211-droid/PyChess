import importlib.util
import sys
from .constants import START_FEN, TOTAL_PHASE, PIECE_VALUES_MG, PIECE_VALUES_EG, PST_MG, PST_EG

try:
    import chess
except ImportError:
    chess = None

CURRENT_VALUES_MG = dict(PIECE_VALUES_MG)
CURRENT_VALUES_EG = dict(PIECE_VALUES_EG)
CURRENT_PST_MG = {k: v[:] for k, v in PST_MG.items()}
CURRENT_PST_EG = {k: v[:] for k, v in PST_EG.items()}

VERIFY_FENS = [
    START_FEN,
    "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
    "8/8/8/4k3/8/4K3/4P3/8 w - - 0 1",
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "4k3/8/8/8/8/8/8/4K2R w K - 0 1",
    "8/8/8/8/8/8/8/K1k5 w - - 0 1",
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1",
    "4k3/8/8/8/8/8/8/4K3 w - - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    "7k/P7/8/8/8/8/7p/K7 w - - 0 1",
    "7k/8/P6p/8/8/8/8/K7 w - - 0 1",
    "7k/8/8/8/8/p7/P7/K7 w - - 0 1",
    "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
    "7k/8/8/8/8/8/8/7K w - - 0 1",
    "k7/8/8/8/8/8/8/K7 b - - 0 1",
    "8/8/8/4k3/8/4K3/8/8 w - - 0 1",
    "8/8/8/8/8/8/8/K6k w - - 0 1",
]


def evaluate_position(pos):
    b = pos.board
    phase = 0
    for p in b:
        if p in (".", "P", "p", "K", "k"):
            continue
        u = p.upper()
        if u in ("N", "B"):
            phase += 1
        elif u == "R":
            phase += 2
        elif u == "Q":
            phase += 4
    if phase > TOTAL_PHASE:
        phase = TOTAL_PHASE
    mg = phase / float(TOTAL_PHASE)
    eg = 1.0 - mg
    smg = 0.0
    seg = 0.0
    for i, p in enumerate(b):
        if p == ".":
            continue
        u = p.upper()
        is_w = p.isupper()
        idx = i if is_w else (i ^ 56)
        if u == "P":
            vmg = CURRENT_VALUES_MG["P"] + CURRENT_PST_MG["P"][idx]
            veg = CURRENT_VALUES_EG["P"] + CURRENT_PST_EG["P"][idx]
        elif u == "K":
            vmg = CURRENT_PST_MG["K"][idx]
            veg = CURRENT_PST_EG["K"][idx]
        else:
            vmg = CURRENT_VALUES_MG[u] + CURRENT_PST_MG[u][idx]
            veg = CURRENT_VALUES_EG[u] + CURRENT_PST_EG[u][idx]
        if is_w:
            smg += vmg
            seg += veg
        else:
            smg -= vmg
            seg -= veg
    score = int(mg * smg + eg * seg)
    return score if pos.turn == "w" else -score


def reset_eval_defaults():
    global CURRENT_VALUES_MG, CURRENT_VALUES_EG, CURRENT_PST_MG, CURRENT_PST_EG
    CURRENT_VALUES_MG = dict(PIECE_VALUES_MG)
    CURRENT_VALUES_EG = dict(PIECE_VALUES_EG)
    CURRENT_PST_MG = {k: v[:] for k, v in PST_MG.items()}
    CURRENT_PST_EG = {k: v[:] for k, v in PST_EG.items()}


def load_eval_file(path):
    global CURRENT_VALUES_MG, CURRENT_VALUES_EG, CURRENT_PST_MG, CURRENT_PST_EG
    try:
        spec = importlib.util.spec_from_file_location("_tuned_eval", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load {path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name in ("PIECE_VALUES_MG", "PIECE_VALUES_EG", "PST_MG", "PST_EG"):
            if not hasattr(mod, name):
                raise ValueError(f"Missing {name}")
        for pv_name, pv in (("PIECE_VALUES_MG", mod.PIECE_VALUES_MG), ("PIECE_VALUES_EG", mod.PIECE_VALUES_EG)):
            for piece in "PNBRQK":
                if piece not in pv or not isinstance(pv[piece], (int, float)):
                    raise ValueError(f"{pv_name}['{piece}'] invalid")
        for phase_name, pst in (("PST_MG", mod.PST_MG), ("PST_EG", mod.PST_EG)):
            for piece in "PNBRQK":
                if piece not in pst or len(pst[piece]) != 64:
                    raise ValueError(f"{phase_name}['{piece}'] invalid")
        CURRENT_VALUES_MG = dict(mod.PIECE_VALUES_MG)
        CURRENT_VALUES_EG = dict(mod.PIECE_VALUES_EG)
        CURRENT_PST_MG = {k: list(v) for k, v in mod.PST_MG.items()}
        CURRENT_PST_EG = {k: list(v) for k, v in mod.PST_EG.items()}
        print(f"info string loaded eval from {path}", file=sys.stderr)
        return True
    except Exception as e:
        print(f"info string eval load failed: {e}", file=sys.stderr)
        return False


def verify_tapered_eval(pos_cls, fen, tolerance=1.0):
    if chess is None:
        return None, "python-chess missing"
    pos = pos_cls(fen)
    e_white = pos.evaluate() if pos.turn == "w" else -pos.evaluate()
    b = chess.Board(fen)
    phase = 0
    for pt, w in ((chess.KNIGHT, 1), (chess.BISHOP, 1), (chess.ROOK, 2), (chess.QUEEN, 4)):
        phase += len(b.pieces(pt, chess.WHITE)) * w
        phase += len(b.pieces(pt, chess.BLACK)) * w
    phase = min(phase, TOTAL_PHASE)
    mg = phase / float(TOTAL_PHASE)
    eg = 1.0 - mg
    sw = 0.0
    for sq in chess.SQUARES:
        pc = b.piece_at(sq)
        if pc is None:
            continue
        is_w = pc.color == chess.WHITE
        sign = 1.0 if is_w else -1.0
        ch = "PNBRQK"[pc.piece_type - 1]
        rank, file = sq // 8, sq % 8
        idx = ((7 - rank) * 8 + file) if is_w else (rank * 8 + file)
        if ch == "P":
            vmg = CURRENT_VALUES_MG["P"] + CURRENT_PST_MG["P"][idx]
            veg = CURRENT_VALUES_EG["P"] + CURRENT_PST_EG["P"][idx]
        elif ch == "K":
            vmg = CURRENT_PST_MG["K"][idx]
            veg = CURRENT_PST_EG["K"][idx]
        else:
            vmg = CURRENT_VALUES_MG[ch] + CURRENT_PST_MG[ch][idx]
            veg = CURRENT_VALUES_EG[ch] + CURRENT_PST_EG[ch][idx]
        sw += sign * (mg * vmg + eg * veg)
    diff = abs(e_white - sw)
    return diff <= tolerance, (e_white, sw, diff)
