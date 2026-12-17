import ast
import math
import sys
from .constants import (
    START_FEN, TOTAL_PHASE, PIECE_VALUES_MG, PIECE_VALUES_EG, PST_MG, PST_EG,
    MAX_PIECE_VALUE_CP, MAX_PST_VALUE_CP, MAX_STATIC_EVAL_CP, MAX_KING_VALUE_CP,
)

try:
    import chess
except ImportError:
    chess = None

CURRENT_VALUES_MG = dict(PIECE_VALUES_MG)
CURRENT_VALUES_EG = dict(PIECE_VALUES_EG)
CURRENT_PST_MG = {k: v[:] for k, v in PST_MG.items()}
CURRENT_PST_EG = {k: v[:] for k, v in PST_EG.items()}

# Passed pawns gain value as they approach promotion. The tables are deliberately
# modest and separate for middlegame/endgame; their playing-strength effect must
# still be established by the repository's paired A/B match protocol.
PASSED_PAWN_BONUS_MG_CP = (0, 4, 8, 16, 28, 48, 80)
PASSED_PAWN_BONUS_EG_CP = (0, 8, 16, 32, 55, 90, 150)


def _passed_pawn_bonus(board):
    """Return white-relative MG/EG passed-pawn bonuses in centipawns.

    A pawn is passed only when no opposing pawn is ahead of it on the same or
    an adjacent file. Rows use this engine's a8=0 ... h1=63 board layout.
    File occupancy is represented by one 8-bit row mask per file to keep this
    feature inexpensive in the evaluation hot path.
    """
    white_pawns_by_file = [0] * 8
    black_pawns_by_file = [0] * 8
    for square, piece in enumerate(board):
        if piece == ".":
            continue
        row, file_index = divmod(square, 8)
        if piece == "P":
            white_pawns_by_file[file_index] |= 1 << row
        elif piece == "p":
            black_pawns_by_file[file_index] |= 1 << row

    mg_bonus = 0
    eg_bonus = 0
    for square, piece in enumerate(board):
        if piece not in ("P", "p"):
            continue
        row, file_index = divmod(square, 8)
        if piece == "P":
            enemy_files = black_pawns_by_file
            ahead_rows = (1 << row) - 1
            advancement = 6 - row
            sign = 1
        else:
            enemy_files = white_pawns_by_file
            ahead_rows = 0xFF ^ ((1 << (row + 1)) - 1)
            advancement = row - 1
            sign = -1

        blocked = False
        for enemy_file in range(max(0, file_index - 1), min(7, file_index + 1) + 1):
            if enemy_files[enemy_file] & ahead_rows:
                blocked = True
                break
        if blocked:
            continue

        advancement = max(0, min(6, advancement))
        mg_bonus += sign * PASSED_PAWN_BONUS_MG_CP[advancement]
        eg_bonus += sign * PASSED_PAWN_BONUS_EG_CP[advancement]

    return mg_bonus, eg_bonus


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
        if (
            not math.isfinite(vmg) or not math.isfinite(veg)
            or abs(vmg) > MAX_PIECE_VALUE_CP + MAX_PST_VALUE_CP
            or abs(veg) > MAX_PIECE_VALUE_CP + MAX_PST_VALUE_CP
        ):
            raise ValueError("Evaluation component is non-finite or outside safe bounds")
        if is_w:
            smg += vmg
            seg += veg
        else:
            smg -= vmg
            seg -= veg
    passed_mg, passed_eg = _passed_pawn_bonus(b)
    smg += passed_mg
    seg += passed_eg
    raw_score = mg * smg + eg * seg
    if not math.isfinite(raw_score) or abs(raw_score) > MAX_STATIC_EVAL_CP:
        raise ValueError("Static evaluation is non-finite or outside safe bounds")
    score = int(raw_score)
    return score if pos.turn == "w" else -score


def reset_eval_defaults():
    global CURRENT_VALUES_MG, CURRENT_VALUES_EG, CURRENT_PST_MG, CURRENT_PST_EG
    CURRENT_VALUES_MG = dict(PIECE_VALUES_MG)
    CURRENT_VALUES_EG = dict(PIECE_VALUES_EG)
    CURRENT_PST_MG = {k: v[:] for k, v in PST_MG.items()}
    CURRENT_PST_EG = {k: v[:] for k, v in PST_EG.items()}


MAX_EVAL_FILE_BYTES = 256 * 1024
MAX_EVAL_AST_NODES = 20_000
_EVAL_ASSIGNMENTS = {"PIECE_VALUES_MG", "PIECE_VALUES_EG", "PST_MG", "PST_EG"}


def _safe_evalfile_value(node):
    """Evaluate bounded literal containers and sequence repetition only."""
    if isinstance(node, ast.DictComp):
        # Permit only: {p: [literal_number] * 64 for p in "PNBRQK"}.
        # No nested comprehensions or general expressions are evaluated.
        if len(node.generators) != 1:
            raise ValueError("EvalFile dictionary comprehensions must have one generator")
        generator = node.generators[0]
        if (
            generator.is_async
            or generator.ifs
            or not isinstance(generator.target, ast.Name)
            or not isinstance(generator.iter, ast.Constant)
            or generator.iter.value != "PNBRQK"
            or not isinstance(node.key, ast.Name)
            or node.key.id != generator.target.id
        ):
            raise ValueError("EvalFile dictionary comprehension is not the permitted PST pattern")

        sequence, count = _safe_sequence_repetition(node.value)
        return {piece: list(sequence * count) for piece in "PNBRQK"}

    if isinstance(node, ast.Dict):
        result = {}
        for key_node, value_node in zip(node.keys, node.values):
            if key_node is None:
                raise ValueError("EvalFile dictionary unpacking is not permitted")
            key = _safe_evalfile_value(key_node)
            if key in result:
                raise ValueError("EvalFile literal dictionary has duplicate keys")
            result[key] = _safe_evalfile_value(value_node)
        return result
    if isinstance(node, ast.List):
        return [_safe_evalfile_value(item) for item in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_safe_evalfile_value(item) for item in node.elts)
    if isinstance(node, ast.BinOp):
        sequence, count = _safe_sequence_repetition(node)
        return list(sequence * count)

    # literal_eval rejects calls, names, attributes, imports, and all other
    # executable expressions. In particular, it does not evaluate ** or calls.
    return ast.literal_eval(node)


def _safe_sequence_repetition(node):
    """Accept a literal list/tuple repeated only enough to form one PST (<=64)."""
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mult):
        raise ValueError("EvalFile repetition must use a literal list/tuple and multiplication")
    if isinstance(node.left, (ast.List, ast.Tuple)):
        sequence_node, count_node = node.left, node.right
    elif isinstance(node.right, (ast.List, ast.Tuple)):
        sequence_node, count_node = node.right, node.left
    else:
        raise ValueError("EvalFile repetition must use a literal list/tuple")
    if (
        not isinstance(count_node, ast.Constant)
        or type(count_node.value) is not int
        or not 0 <= count_node.value <= 64
    ):
        raise ValueError("EvalFile repetition count must be an integer in [0, 64]")
    # Parse the sequence with literal_eval directly: elements cannot contain
    # comprehensions or nested computations which could expand recursively.
    sequence = ast.literal_eval(sequence_node)
    if not isinstance(sequence, (list, tuple)) or not sequence:
        raise ValueError("EvalFile repetition source must be a non-empty literal list")
    if not all(
        isinstance(value, (int, float)) and not isinstance(value, bool)
        for value in sequence
    ):
        raise ValueError("EvalFile PST repetition source must contain numeric literals only")
    if len(sequence) * count_node.value > 64:
        raise ValueError("EvalFile repetition cannot expand beyond 64 table entries")
    return sequence, count_node.value

def _read_evalfile_data(path):
    with open(path, "rb") as handle:
        payload = handle.read(MAX_EVAL_FILE_BYTES + 1)
    if len(payload) > MAX_EVAL_FILE_BYTES:
        raise ValueError(f"EvalFile exceeds {MAX_EVAL_FILE_BYTES} bytes")
    source = payload.decode("utf-8")
    tree = ast.parse(source, filename=str(path), mode="exec")
    if sum(1 for _ in ast.walk(tree)) > MAX_EVAL_AST_NODES:
        raise ValueError(f"EvalFile exceeds {MAX_EVAL_AST_NODES} syntax nodes")

    staged = {}
    for index, statement in enumerate(tree.body):
        if (
            index == 0
            and isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            continue  # Optional module docstring.
        if (
            not isinstance(statement, ast.Assign)
            or len(statement.targets) != 1
            or not isinstance(statement.targets[0], ast.Name)
        ):
            raise ValueError(
                "EvalFile accepts only literal assignments; imports, calls and executable statements are forbidden"
            )
        name = statement.targets[0].id
        if name not in _EVAL_ASSIGNMENTS:
            raise ValueError(f"Unsupported EvalFile assignment: {name}")
        if name in staged:
            raise ValueError(f"Duplicate EvalFile assignment: {name}")
        staged[name] = _safe_evalfile_value(statement.value)
    missing = _EVAL_ASSIGNMENTS.difference(staged)
    if missing:
        raise ValueError(f"Missing EvalFile assignments: {', '.join(sorted(missing))}")
    return staged


def load_eval_file(path):
    global CURRENT_VALUES_MG, CURRENT_VALUES_EG, CURRENT_PST_MG, CURRENT_PST_EG
    try:
        # Never import/execute a tuning file. Accept only bounded literal data.
        source_data = _read_evalfile_data(path)
        required = "PNBRQK"

        def valid_number(value, minimum, maximum):
            return (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and minimum <= value <= maximum
            )

        staged_values = []
        for name in ("PIECE_VALUES_MG", "PIECE_VALUES_EG"):
            source = source_data[name]
            if not isinstance(source, dict):
                raise ValueError(f"{name} must be a mapping")
            staged = {}
            for piece in required:
                maximum = MAX_KING_VALUE_CP if piece == "K" else MAX_PIECE_VALUE_CP
                if piece not in source or not valid_number(source[piece], 0, maximum):
                    raise ValueError(
                        f"{name}['{piece}'] must be finite and within [0, {maximum}] CP"
                    )
                staged[piece] = source[piece]
            staged_values.append(staged)

        staged_tables = []
        for name in ("PST_MG", "PST_EG"):
            source = source_data[name]
            if not isinstance(source, dict):
                raise ValueError(f"{name} must be a mapping")
            staged = {}
            for piece in required:
                table = source.get(piece)
                if not isinstance(table, (list, tuple)) or len(table) != 64:
                    raise ValueError(f"{name}['{piece}'] must contain 64 values")
                if not all(valid_number(value, -MAX_PST_VALUE_CP, MAX_PST_VALUE_CP) for value in table):
                    raise ValueError(
                        f"{name}['{piece}'] contains a value outside "
                        f"[-{MAX_PST_VALUE_CP}, {MAX_PST_VALUE_CP}] CP"
                    )
                staged[piece] = list(table)
            staged_tables.append(staged)

        # Mutate global evaluation state only after every value and table passed.
        CURRENT_VALUES_MG, CURRENT_VALUES_EG = staged_values
        CURRENT_PST_MG, CURRENT_PST_EG = staged_tables
        print(f"info string loaded EvalFile data from {path}", file=sys.stderr)
        return True
    except Exception as exc:
        print(f"info string eval load failed: {exc}", file=sys.stderr)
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

    # Independent python-chess reference for the passed-pawn feature.
    white_passed_mg = white_passed_eg = 0
    black_passed_mg = black_passed_eg = 0
    black_pawns = tuple(b.pieces(chess.PAWN, chess.BLACK))
    white_pawns = tuple(b.pieces(chess.PAWN, chess.WHITE))
    for square in white_pawns:
        file_index = chess.square_file(square)
        rank_index = chess.square_rank(square)
        challenged = any(
            abs(chess.square_file(enemy)) <= 1 + file_index
            and abs(chess.square_file(enemy) - file_index) <= 1
            and chess.square_rank(enemy) > rank_index
            for enemy in black_pawns
        )
        if not challenged:
            advancement = max(0, min(6, rank_index - 1))
            white_passed_mg += PASSED_PAWN_BONUS_MG_CP[advancement]
            white_passed_eg += PASSED_PAWN_BONUS_EG_CP[advancement]
    for square in black_pawns:
        file_index = chess.square_file(square)
        rank_index = chess.square_rank(square)
        challenged = any(
            abs(chess.square_file(enemy) - file_index) <= 1
            and chess.square_rank(enemy) < rank_index
            for enemy in white_pawns
        )
        if not challenged:
            advancement = max(0, min(6, 6 - rank_index))
            black_passed_mg += PASSED_PAWN_BONUS_MG_CP[advancement]
            black_passed_eg += PASSED_PAWN_BONUS_EG_CP[advancement]
    sw += mg * (white_passed_mg - black_passed_mg)
    sw += eg * (white_passed_eg - black_passed_eg)
    diff = abs(e_white - sw)
    return diff <= tolerance, (e_white, sw, diff)
