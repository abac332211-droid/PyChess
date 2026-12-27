"""Shared SEARCH-61 identity rules for four-field EPD and six-field FEN.

EPD source identity is exactly its first four fields. It intentionally does not
contain the halfmove/fullmove clocks. Comparisons of a complete FEN state must use
canonical_fen_state(), which keeps both counters and therefore cannot silently
collapse states with different draw-clock semantics.
"""
from __future__ import annotations

import chess


def _fields_and_board(value: str) -> tuple[list[str], chess.Board]:
    if not isinstance(value, str):
        raise ValueError("Position identity must be a string")
    fields = value.strip().split()
    if len(fields) not in (4, 6):
        raise ValueError("Position must contain exactly four EPD fields or six FEN fields")
    try:
        if len(fields) == 4:
            board, _operations = chess.Board.from_epd(" ".join(fields))
        else:
            board = chess.Board(" ".join(fields))
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Invalid EPD/FEN position: {exc}") from exc
    if not board.is_valid():
        raise ValueError("Position is not a valid chess position")
    return fields, board


def source_epd_identity(value: str) -> str:
    """Return the exact four-field source identity, retaining the supplied EP field."""
    fields = value.strip().split() if isinstance(value, str) else []
    if len(fields) == 6:
        fields = fields[:4]
    if len(fields) != 4:
        raise ValueError("Source EPD identity requires exactly four fields or a six-field FEN")
    return " ".join(fields)


def canonical_epd_identity(value: str) -> str:
    """Return Fastchess-compatible four-field identity using legal EP availability."""
    _fields, board = _fields_and_board(value)
    return " ".join(board.fen(en_passant="legal").split()[:4])


def canonical_fen_state(value: str) -> str:
    """Return a canonical six-field FEN while preserving halfmove/fullmove counters."""
    fields, board = _fields_and_board(value)
    if len(fields) != 6:
        raise ValueError("Full FEN-state comparison requires all six FEN fields")
    canonical = board.fen(en_passant="legal")
    if len(canonical.split()) != 6:
        raise ValueError("Canonical FEN did not retain all six fields")
    return canonical
