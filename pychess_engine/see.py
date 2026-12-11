"""Static exchange evaluation for capture ordering.

This is a legal-attacker swap-list SEE: it follows the least valuable legal
attacker on the contested square, updates x-rays after every capture, and
rejects recaptures which expose the attacking side's king. It is used for move
ordering only; it is not a pruning proof or a complete minimax of all
alternative exchange sequences.
"""
from __future__ import annotations

from . import eval as eval_mod
from .constants import (
    BISHOP_DIRS,
    KING_DELTAS,
    KNIGHT_DELTAS,
    ROOK_DIRS,
    _board_square_attacked,
)


def _value(piece: str, values: dict[str, int]) -> int:
    # The king is never a capturable material target. Keep it last in attacker
    # ordering even if a custom EvalFile supplies an unusable K value such as 0.
    if piece.upper() == "K":
        return 1_000_000_000
    return int(values.get(piece.upper(), 0))


def _attackers_to(board: list[str], target: int, white: bool, values: dict[str, int]) -> list[int]:
    """Return pseudo-attackers on target, ordered least valuable first."""
    target_file, target_rank = target % 8, target // 8
    attackers: list[int] = []

    pawn = "P" if white else "p"
    pawn_rank = target_rank + 1 if white else target_rank - 1
    if 0 <= pawn_rank < 8:
        for file_delta in (-1, 1):
            file = target_file + file_delta
            if 0 <= file < 8:
                square = pawn_rank * 8 + file
                if board[square] == pawn:
                    attackers.append(square)

    knight = "N" if white else "n"
    for file_delta, rank_delta in KNIGHT_DELTAS:
        file = target_file + file_delta
        rank = target_rank + rank_delta
        if 0 <= file < 8 and 0 <= rank < 8:
            square = rank * 8 + file
            if board[square] == knight:
                attackers.append(square)

    king = "K" if white else "k"
    for file_delta, rank_delta in KING_DELTAS:
        file = target_file + file_delta
        rank = target_rank + rank_delta
        if 0 <= file < 8 and 0 <= rank < 8:
            square = rank * 8 + file
            if board[square] == king:
                attackers.append(square)

    bishops = ("B", "Q") if white else ("b", "q")
    for file_delta, rank_delta in BISHOP_DIRS:
        file, rank = target_file + file_delta, target_rank + rank_delta
        while 0 <= file < 8 and 0 <= rank < 8:
            square = rank * 8 + file
            piece = board[square]
            if piece != ".":
                if piece in bishops:
                    attackers.append(square)
                break
            file += file_delta
            rank += rank_delta

    rooks = ("R", "Q") if white else ("r", "q")
    for file_delta, rank_delta in ROOK_DIRS:
        file, rank = target_file + file_delta, target_rank + rank_delta
        while 0 <= file < 8 and 0 <= rank < 8:
            square = rank * 8 + file
            piece = board[square]
            if piece != ".":
                if piece in rooks:
                    attackers.append(square)
                break
            file += file_delta
            rank += rank_delta

    attackers.sort(key=lambda square: (_value(board[square], values), square))
    return attackers


def _capture_result(
    board: list[str],
    source: int,
    target: int,
    white: bool,
    values: dict[str, int],
) -> tuple[list[str], str, int] | None:
    """Apply one candidate recapture if it leaves that side's king safe."""
    moving_piece = board[source]
    if moving_piece == "." or moving_piece.isupper() != white:
        return None

    placed_piece = moving_piece
    promotion_gain = 0
    target_rank = target // 8
    if moving_piece.upper() == "P" and target_rank == (0 if white else 7):
        placed_piece = "Q" if white else "q"
        promotion_gain = _value(placed_piece, values) - _value(moving_piece, values)

    next_board = board[:]
    next_board[source] = "."
    next_board[target] = placed_piece
    king_piece = "K" if white else "k"
    try:
        king_square = next_board.index(king_piece)
    except ValueError:
        return None

    if _board_square_attacked(next_board, king_square, not white):
        return None
    return next_board, placed_piece, promotion_gain


def static_exchange_eval(pos, move, values: dict[str, int] | None = None) -> int:
    """Return the approximate material gain for the side making the move.

    Positive values indicate a favorable exchange. En-passant and promotions
    are included. The Position passed by the caller is never mutated.
    """
    if not isinstance(move, (tuple, list)) or len(move) != 3:
        return 0
    source, target, promotion = move
    if not (0 <= source < 64 and 0 <= target < 64):
        return 0

    board = pos.board[:]
    moving_piece = board[source]
    if moving_piece == "." or moving_piece.isupper() != (pos.turn == "w"):
        return 0

    values = values if values is not None else eval_mod.CURRENT_VALUES_MG
    white = pos.turn == "w"
    captured_square = target
    captured_piece = board[target]

    if moving_piece.upper() == "P" and target == pos.ep and captured_piece == ".":
        captured_square = target + (8 if white else -8)
        if not 0 <= captured_square < 64:
            return 0
        captured_piece = board[captured_square]

    if captured_piece != "." and captured_piece.isupper() == white:
        return 0
    if captured_piece.upper() == "K":
        return 0

    placed_piece = promotion if promotion else moving_piece
    if promotion:
        placed_piece = promotion.upper() if white else promotion.lower()
    promotion_gain = (
        _value(placed_piece, values) - _value(moving_piece, values)
        if promotion else 0
    )

    gains = [_value(captured_piece, values) + promotion_gain]
    board[source] = "."
    if captured_square != target:
        board[captured_square] = "."
    board[target] = placed_piece

    occupant = placed_piece
    occupant_value = _value(occupant, values)
    side_to_capture = not white

    # Each recapture removes one physical piece, so this sequence is bounded.
    while len(gains) < 32 and occupant.upper() != "K":
        selected = None
        for attacker_square in _attackers_to(board, target, side_to_capture, values):
            result = _capture_result(
                board, attacker_square, target, side_to_capture, values
            )
            if result is not None:
                selected = result
                break
        if selected is None:
            break

        next_board, next_occupant, next_promotion_gain = selected
        gains.append(occupant_value + next_promotion_gain - gains[-1])
        board = next_board
        occupant = next_occupant
        occupant_value = _value(occupant, values)
        side_to_capture = not side_to_capture

    # Either side may decline the next capture; propagate optimal stop/capture.
    for depth in range(len(gains) - 1, 0, -1):
        gains[depth - 1] = -max(-gains[depth - 1], gains[depth])
    return gains[0]
