#!/usr/bin/env python3
"""Aggregate raw or classified PGN loss-regression reports across independent games.

Policy & scientific boundaries:
- Exact duplicate reports (full analytical payload) and exact duplicate game
  records are deduplicated. Two analyses of the same game with different engine
  or depth settings are retained as distinct records, while sharing one
  logical_game_key so they never inflate independent_games_affected.
- Separates comparable CP losses (supporting finite floats, rejecting bool/
  negative/NaN/inf/overflow), mate transitions, and unstable-search events
  without coercing mate or terminal outcomes into centipawns.
- Tracks independent games, independent 4-field positions, independent openings,
  and concentration shares both per category and per measurement mode (cp/mate/instability).
- Fails closed when --focus-only is requested without focus metadata.
- Uses coordinated unique temporary files with fsync + os.replace + rollback.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import statistics
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import chess

from tools.classify_chess_regressions import classify_move

STANDARD_START_FEN = chess.STARTING_FEN
SEVERE_MATE_TRANSITIONS = frozenset({
    "winning_mate_to_losing_mate",
    "winning_mate_no_longer_proven",
    "winning_mate_lost_or_changed",
    "allowed_forced_mate",
})
SEVERITY_RANK = {
    "below_review": 0,
    "review": 1,
    "major": 2,
    "severe": 3,
}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_valid_nonnegative_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        val = float(value)
    except (OverflowError, ValueError, TypeError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val


def _canonical_sha256(obj: Any) -> str:
    payload = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _board_phase_score(board: chess.Board) -> int:
    """Compute PyChess-compatible 0..24 non-pawn/non-king phase."""
    phase = 0
    for piece_type, weight in (
        (chess.KNIGHT, 1),
        (chess.BISHOP, 1),
        (chess.ROOK, 2),
        (chess.QUEEN, 4),
    ):
        phase += len(board.pieces(piece_type, chess.WHITE)) * weight
        phase += len(board.pieces(piece_type, chess.BLACK)) * weight
    return min(24, phase)


def infer_game_phase(fen_before: str, ply: Any) -> str:
    """Conservative material-and-progress phase estimate; ambiguous positions remain unknown."""
    if not _is_int(ply) or ply < 1:
        return "unknown"
    if not isinstance(fen_before, str) or not fen_before.strip():
        return "unknown"
    try:
        board = chess.Board(fen_before)
    except (ValueError, TypeError):
        return "unknown"
    if not board.is_valid():
        return "unknown"

    phase = _board_phase_score(board)
    queens_present = bool(board.pieces(chess.QUEEN, chess.WHITE) or board.pieces(chess.QUEEN, chess.BLACK))

    # Opening requires both early progress and near-full non-pawn material.
    if ply <= 16 and phase >= 20:
        return "opening"
    # Endgame requires low material, no queens, and enough game progress to
    # avoid classifying an unusually early queen exchange as a proven endgame.
    if ply >= 32 and phase <= 8 and not queens_present:
        return "endgame"
    # The middle-game band is deliberately narrower; transitional material
    # configurations are not forced into a phase label.
    if ply > 16 and phase >= 12:
        return "middlegame"
    return "unknown"


def _normalize_position_key(fen_before: str) -> str:
    """4-field FEN (board, turn, castling, ep) to collapse identical positions across move clocks."""
    if not isinstance(fen_before, str) or not fen_before.strip():
        return "invalid_fen"
    try:
        board = chess.Board(fen_before)
        if not board.is_valid():
            return f"raw_invalid:{fen_before.strip()}"
        # Use legal en-passant availability for position identity. A raw FEN
        # target that cannot be captured legally (for example, because the
        # capturing pawn is pinned) does not distinguish the legal position.
        return " ".join(board.fen(en_passant="legal").split()[:4])
    except (ValueError, TypeError):
        return f"raw_invalid:{fen_before.strip()}"


def _validate_fen_and_uci(fen_before: str, uci: Any) -> tuple[bool, bool, str]:
    """Validate FEN and played UCI move without crashing; returns (fen_ok, uci_ok, piece_name)."""
    if not isinstance(fen_before, str) or not fen_before.strip():
        return False, False, "unknown"
    try:
        board = chess.Board(fen_before)
    except (ValueError, TypeError):
        return False, False, "unknown"
    if not board.is_valid():
        return False, False, "unknown"

    if not isinstance(uci, str) or not uci.strip():
        return True, False, "unknown"
    try:
        move = chess.Move.from_uci(uci.strip())
    except (ValueError, TypeError):
        return True, False, "unknown"
    if move not in board.legal_moves:
        return True, False, "unknown"
    piece = board.piece_at(move.from_square)
    return True, True, (chess.piece_name(piece.piece_type).upper() if piece else "unknown")


def _validate_reported_move_facts(
    board: chess.Board,
    facts: Any,
    *,
    expected_uci: str | None = None,
) -> bool:
    """Verify every supplied move fact against a legal move on the supplied board."""
    if facts is None:
        return True
    if not isinstance(facts, dict):
        return False
    if not facts:
        return True

    token = facts.get("move_uci")
    if not isinstance(token, str) or not token.strip():
        return False
    token = token.strip()
    if expected_uci is not None and token != expected_uci:
        return False
    try:
        move = chess.Move.from_uci(token)
    except (ValueError, TypeError):
        return False
    if move not in board.legal_moves:
        return False

    captured = board.piece_at(move.to_square)
    if board.is_en_passant(move):
        captured = chess.Piece(chess.PAWN, not board.turn)
    expected = {
        "move_uci": move.uci(),
        "san": board.san(move),
        "capture": board.is_capture(move),
        "captured_piece_type": (
            chess.piece_name(captured.piece_type).upper() if captured else None
        ),
        "gives_check": board.gives_check(move),
        "promotion": chess.piece_name(move.promotion).upper() if move.promotion else None,
        "castle": board.is_castling(move),
        "en_passant": board.is_en_passant(move),
    }
    return all(key not in facts or facts[key] == expected[key] for key in expected)


def _finite_score_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError, TypeError):
        return None
    return number if math.isfinite(number) else None


def _valid_score_record(score: Any, expected_side: str) -> bool:
    if not isinstance(score, dict) or score.get("perspective") != expected_side:
        return False
    kind = score.get("kind")
    if kind == "cp":
        return _finite_score_number(score.get("value_cp")) is not None
    if kind == "mate":
        value = score.get("value")
        return _is_int(value)
    if kind == "unknown":
        return True
    if kind == "terminal":
        return (
            score.get("terminal_status") in {"checkmate", "stalemate", "draw"}
            and isinstance(score.get("termination"), str)
            and bool(score.get("termination"))
            and score.get("winner") in {"white", "black", None}
        )
    return False


def _derive_score_metadata(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Recompute comparison fields from the two mover-perspective score records."""
    before_kind = before["kind"]
    after_kind = after["kind"]
    result: dict[str, Any] = {
        "cp_loss": None,
        "score_delta_cp": None,
        "mate_transition": None,
        "score_transition": None,
    }

    if before_kind == "cp" and after_kind == "cp":
        before_cp = _finite_score_number(before["value_cp"])
        after_cp = _finite_score_number(after["value_cp"])
        if before_cp is None or after_cp is None:
            return result
        delta = after_cp - before_cp
        result["score_delta_cp"] = delta
        result["cp_loss"] = max(0.0, -delta)
        if before_cp >= 100 and after_cp <= -100:
            result["score_transition"] = "advantage_to_disadvantage"
        elif before_cp >= 100 and after_cp <= 0:
            result["score_transition"] = "advantage_to_draw_or_worse"
        return result

    if after_kind == "terminal":
        status = after.get("terminal_status")
        if status == "checkmate":
            result["mate_transition"] = "delivered_checkmate"
        elif status == "stalemate":
            result["mate_transition"] = "stalemate"
        elif status == "draw":
            result["mate_transition"] = "terminal_draw"
        return result

    if before_kind == "mate" and after_kind == "mate":
        before_mate = before.get("value")
        after_mate = after.get("value")
        if _is_int(before_mate) and _is_int(after_mate):
            if before_mate > 0 and after_mate < 0:
                result["mate_transition"] = "winning_mate_to_losing_mate"
            elif before_mate > 0 and after_mate <= 0:
                result["mate_transition"] = "winning_mate_lost_or_changed"
            elif before_mate <= 0 and after_mate < 0:
                result["mate_transition"] = "mate_distance_worsened"
        return result

    if before_kind == "mate" and after_kind == "cp" and before.get("value", 0) > 0:
        result["mate_transition"] = "winning_mate_no_longer_proven"
    elif before_kind == "cp" and after_kind == "mate" and after.get("value", 0) < 0:
        result["mate_transition"] = "allowed_forced_mate"
    elif before_kind != after_kind:
        result["mate_transition"] = "score_kind_changed"
    return result


def _validate_score_evidence(
    move_record: dict[str, Any],
    expected_side: str,
    before_analysis: dict[str, Any],
    after_analysis: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    """Validate score provenance and derive all score-comparison metadata afresh."""
    before = move_record.get("score_before")
    after = move_record.get("score_after")
    if not _valid_score_record(before, expected_side) or not _valid_score_record(after, expected_side):
        return False, {}

    if before_analysis.get("score") != before or after_analysis.get("score") != after:
        return False, {}
    if before_analysis.get("terminal") is not (before.get("kind") == "terminal"):
        return False, {}
    if after_analysis.get("terminal") is not (after.get("kind") == "terminal"):
        return False, {}

    derived = _derive_score_metadata(before, after)
    return True, derived


def _validate_move_evidence(fen_before: str, move_record: dict[str, Any]) -> bool:
    """Anchor played/best/reply fact records to legal moves and the reported FEN."""
    try:
        board = chess.Board(fen_before)
        if not board.is_valid():
            return False
        played_uci = move_record.get("played_move_uci")
        if not isinstance(played_uci, str):
            return False
        side = move_record.get("side")
        expected_side = "white" if board.turn == chess.WHITE else "black"
        if side != expected_side:
            return False
        if "score_perspective" in move_record and move_record.get("score_perspective") != expected_side:
            return False
        played_move = chess.Move.from_uci(played_uci)
        if played_move not in board.legal_moves:
            return False

        if not _validate_reported_move_facts(
            board, move_record.get("played_move_facts"), expected_uci=played_uci
        ):
            return False

        best_uci = move_record.get("best_move_uci")
        best_facts = move_record.get("best_move_facts")
        if best_uci is not None:
            if not isinstance(best_uci, str):
                return False
            try:
                best_move = chess.Move.from_uci(best_uci)
            except (ValueError, TypeError):
                return False
            if best_move not in board.legal_moves:
                return False
            if not _validate_reported_move_facts(
                board, best_facts, expected_uci=best_uci
            ):
                return False

            best_lines = move_record.get("best_lines_before")
            if (
                not isinstance(best_lines, list)
                or not best_lines
                or not isinstance(best_lines[0], dict)
                or not isinstance(best_lines[0].get("pv_uci"), list)
                or not best_lines[0]["pv_uci"]
                or best_lines[0]["pv_uci"][0] != best_uci
            ):
                return False
        elif best_facts:
            return False

        after_play = board.copy(stack=False)
        after_play.push(played_move)
        reply_facts = move_record.get("best_reply_facts")
        if not _validate_reported_move_facts(after_play, reply_facts):
            return False
        reply_lines = move_record.get("best_lines_after")
        reported_material_loss = move_record.get("pv_material_loss_cp_after_two_plies")
        pv_tokens: list[str] | None = None
        if reply_lines is not None:
            if not isinstance(reply_lines, list):
                return False
            if not reply_lines:
                if reply_facts or reported_material_loss is not None:
                    return False
            else:
                if (
                    not isinstance(reply_lines[0], dict)
                    or not isinstance(reply_lines[0].get("pv_uci"), list)
                ):
                    return False
                pv_tokens = reply_lines[0]["pv_uci"]

        if reply_facts:
            reply_token = reply_facts.get("move_uci")
            if (
                pv_tokens is None
                or not pv_tokens
                or pv_tokens[0] != reply_token
            ):
                return False

        # Do not trust the serialized two-ply material-loss number. Recompute
        # it from the pre-move FEN, played move and the first two post-move PV
        # moves using the analyzer's documented piece values.
        if reported_material_loss is not None:
            if pv_tokens is None or len(pv_tokens) < 2:
                return False
            piece_values = {
                chess.PAWN: 100,
                chess.KNIGHT: 300,
                chess.BISHOP: 300,
                chess.ROOK: 500,
                chess.QUEEN: 900,
                chess.KING: 0,
            }

            def material_balance(position: chess.Board) -> int:
                white_score = sum(
                    len(position.pieces(piece_type, chess.WHITE)) * value
                    - len(position.pieces(piece_type, chess.BLACK)) * value
                    for piece_type, value in piece_values.items()
                )
                return white_score if board.turn == chess.WHITE else -white_score

            initial_material = material_balance(board)
            pv_position = board.copy(stack=False)
            pv_position.push(played_move)
            for token in pv_tokens[:2]:
                try:
                    pv_move = chess.Move.from_uci(token)
                except (ValueError, TypeError):
                    return False
                if pv_move not in pv_position.legal_moves:
                    return False
                pv_position.push(pv_move)
            expected_material_loss = max(0, initial_material - material_balance(pv_position))
            if reported_material_loss != expected_material_loss:
                return False
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _side_outcome_score(result: Any, side: str) -> float | None:
    if result == "1-0":
        return 1.0 if side == "white" else 0.0
    if result == "0-1":
        return 1.0 if side == "black" else 0.0
    if result == "1/2-1/2":
        return 0.5
    return None


def _clean_header_tag(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = " ".join(value.split()).strip()
    if cleaned.casefold() in {"", "?", "*", "-", "unknown"}:
        return ""
    return cleaned


def _opening_key(game: dict[str, Any], _moves: list[dict[str, Any]]) -> str:
    """Return a conservative opening-family key from explicit PGN metadata only.

    An initial move prefix or custom start FEN is not sufficient evidence that
    two games belong to independent opening families. Missing tags therefore
    share one explicit unknown bucket and cannot inflate independence counts.
    """
    headers = game.get("headers")
    if not isinstance(headers, dict):
        headers = {}
    eco = _clean_header_tag(headers.get("ECO"))
    if eco:
        return f"eco:{eco.upper()}"
    opening = _clean_header_tag(headers.get("Opening"))
    if opening:
        return f"opening:{opening.casefold()}"
    return "unknown:missing_ECO_or_Opening"


def _eligible_sides_for_game(
    game: dict[str, Any],
    moves: list[dict[str, Any]],
    *,
    focus_only: bool,
    focus_player: str | None,
    report_focus_player: str | None,
) -> tuple[set[str], bool]:
    """Determine eligible sides; fails closed when --focus-only lacks focus metadata."""
    if not focus_only:
        return {"white", "black"}, False

    effective_focus = focus_player if focus_player is not None else report_focus_player
    headers = game.get("headers")
    if not isinstance(headers, dict):
        headers = {}

    if isinstance(effective_focus, str) and effective_focus.strip():
        needle = " ".join(effective_focus.split()).casefold()
        matched: set[str] = set()
        has_any_player_name = False
        for side in ("white", "black"):
            raw_name = game.get(side) or headers.get(side.capitalize()) or ""
            player_name = raw_name if isinstance(raw_name, str) else ""
            normalized_name = " ".join(player_name.split()).casefold()
            if normalized_name:
                has_any_player_name = True
            if needle == normalized_name and normalized_name:
                matched.add(side)
        # A name matching both PGN headers is ambiguous. Never treat both
        # sides as one focus player, even if an upstream report was malformed.
        if len(matched) > 1:
            return set(), True
        return matched, (not has_any_player_name)

    matched: set[str] = set()
    for side in ("white", "black"):
        side_moves = [m for m in moves if m.get("side") == side]
        if not side_moves:
            continue

        raw_flags = [m.get("is_focus_player") for m in side_moves]
        # Focus flags are per-player, not per-move hints. Every move for a
        # side must carry the same explicit boolean; partial, non-boolean or
        # contradictory flags make the whole game's inferred identity unsafe.
        if not all(isinstance(flag, bool) for flag in raw_flags):
            return set(), True
        if any(raw_flags) and not all(raw_flags):
            return set(), True
        if all(raw_flags):
            matched.add(side)

    if len(matched) > 1:
        return set(), True
    return matched, False


def _collapse_evidence_plies(
    game: dict[str, Any],
    eligible_sides: set[str],
    max_ply: int | None = None,
) -> set[tuple[str, int]]:
    evidence: set[tuple[str, int]] = set()
    collapse_map = game.get("collapse")
    if not isinstance(collapse_map, dict):
        return evidence

    for side in eligible_sides:
        entry = collapse_map.get(side)
        if not isinstance(entry, dict) or not entry.get("detected"):
            continue
        raw_plies = entry.get("evidence_plies")
        if isinstance(raw_plies, list):
            for ply in raw_plies:
                if _is_int(ply) and ply >= 1 and (max_ply is None or ply <= max_ply):
                    evidence.add((side, ply))
        raw_candidates = entry.get("additional_candidates")
        if isinstance(raw_candidates, list):
            for cand in raw_candidates:
                if isinstance(cand, dict):
                    candidate_plies = cand.get("evidence_plies")
                    if isinstance(candidate_plies, list):
                        for ply in candidate_plies:
                            if _is_int(ply) and ply >= 1 and (max_ply is None or ply <= max_ply):
                                evidence.add((side, ply))
    return evidence


def _fallback_severity(cp_loss: float) -> str:
    if cp_loss >= 400.0:
        return "severe"
    if cp_loss >= 200.0:
        return "major"
    if cp_loss >= 100.0:
        return "review"
    return "below_review"


def _cp_stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {
            "cp_count": 0,
            "mean_cp": None,
            "std_cp": None,
            "median_cp": None,
            "min_cp": None,
            "max_cp": None,
            "total_cp": 0.0,
        }
    return {
        "cp_count": len(values),
        "mean_cp": round(statistics.mean(values), 2),
        "std_cp": round(statistics.stdev(values), 2) if len(values) >= 2 else None,
        "median_cp": round(statistics.median(values), 2),
        "min_cp": round(min(values), 2),
        "max_cp": round(max(values), 2),
        "total_cp": round(sum(values), 2),
    }


def _bucket_stats(
    cp_values: list[float],
    total_events: int,
    total_plies_in_bucket: int,
    independent_games: int,
    mate_events: int = 0,
    instability_events: int = 0,
) -> dict[str, Any]:
    stats = _cp_stats(cp_values)
    error_rate = (
        round(total_events / total_plies_in_bucket, 4)
        if total_plies_in_bucket > 0 else None
    )
    total_cp_per_ply = (
        round(stats["total_cp"] / total_plies_in_bucket, 2)
        if total_plies_in_bucket > 0 else None
    )
    return {
        "count": total_events,
        "independent_games_affected": independent_games,
        "total_plies_in_bucket": total_plies_in_bucket,
        "error_rate": error_rate,
        "total_cp_per_ply": total_cp_per_ply,
        "mate_transition_count": mate_events,
        "instability_count": instability_events,
        **stats,
    }


def _pattern_confidence(
    *,
    independent_games: int,
    independent_positions: int,
    independent_openings: int,
    occurrences: int,
    single_game_share: float,
    instability_ratio: float,
    corpus_unknown_share: float,
) -> dict[str, Any]:
    """Heuristic triage rule band (NOT a statistical probability or causal proof)."""
    if corpus_unknown_share >= 0.50:
        level = "low"
        capped_reason = f"capped_by_high_corpus_unknown_share={corpus_unknown_share:.2f}"
    elif (
        independent_games >= 5
        and independent_positions >= 4
        and independent_openings >= 2
        and single_game_share <= 0.5
        and instability_ratio < 0.3
    ):
        level = "high"
        capped_reason = None
    elif (
        independent_games >= 3
        and independent_positions >= 2
        and single_game_share <= 0.7
    ):
        level = "medium"
        capped_reason = None
    else:
        level = "low"
        capped_reason = None

    reasons = [
        f"independent_games={independent_games}",
        f"independent_positions={independent_positions}",
        f"independent_openings={independent_openings}",
        f"occurrences={occurrences}",
        f"single_game_concentration={single_game_share:.2f}",
    ]
    if instability_ratio >= 0.3:
        reasons.append(f"elevated_instability_ratio={instability_ratio:.2f}")
    if capped_reason:
        reasons.append(capped_reason)
    return {
        "level": level,
        "calibrated": False,
        "heuristic_rule_band": True,
        "reasons": reasons,
        "limitation": (
            "Heuristic rule band based on uncalibrated thresholds; NOT a statistical "
            "confidence level and NOT causal proof of a code defect."
        ),
    }


def _write_bytes_atomic(target: Path, content: bytes) -> None:
    """Atomically replace one file with already-computed bytes."""
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.rollback.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    temporary = Path(temporary_name)
    try:
        try:
            stream = os.fdopen(descriptor, "wb")
        except Exception:
            os.close(descriptor)
            raise
        with stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _atomic_write_pair(items: list[tuple[str, Path]]) -> None:
    """Stage both outputs and atomically replace each; explicitly report failed rollback."""
    staged: list[tuple[Path, Path, bytes | None]] = []
    replaced: list[tuple[Path, bytes | None]] = []
    try:
        for content, target in items:
            target.parent.mkdir(parents=True, exist_ok=True)
            backup = target.read_bytes() if target.exists() else None
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                staged.append((temporary, target, backup))
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())

        for temporary, target, backup in staged:
            os.replace(temporary, target)
            replaced.append((target, backup))
    except BaseException as write_error:
        cleanup_errors: list[str] = []
        for temporary, _target, _backup in staged:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup_error:
                cleanup_errors.append(f"temporary cleanup {temporary}: {cleanup_error}")

        rollback_errors: list[str] = []
        for target, backup in reversed(replaced):
            try:
                if backup is None:
                    target.unlink(missing_ok=True)
                else:
                    _write_bytes_atomic(target, backup)
            except OSError as rollback_error:
                rollback_errors.append(f"{target}: {rollback_error}")

        if rollback_errors or cleanup_errors:
            details = "; ".join(rollback_errors + cleanup_errors)
            raise RuntimeError(
                f"output write failed ({write_error!r}); rollback/cleanup incomplete: {details}"
            ) from write_error
        raise


def _logical_game_fingerprint(game: dict[str, Any], moves: list[dict[str, Any]]) -> str:
    """Fingerprint normalized chess content, independent of PGN presentation metadata.

    The logical key is the canonical initial position plus the ordered UCI move
    sequence. Player names, result tags, comments, event/site/date/round tags,
    filenames and analyzer-generated IDs are deliberately excluded because
    they may change when the same game is re-imported.

    Two separately played games with exactly the same initial position and
    complete move sequence cannot be distinguished without a trusted external
    event identifier. They are conservatively grouped as one logical sample;
    their source records remain separately traceable by record/game IDs.
    """
    headers = game.get("headers") if isinstance(game.get("headers"), dict) else {}
    raw_start_fen = game.get("start_fen") or headers.get("FEN") or STANDARD_START_FEN
    if isinstance(raw_start_fen, str):
        try:
            start_board = chess.Board(raw_start_fen)
            start_fen_key = (
                start_board.fen(en_passant="fen")
                if start_board.is_valid()
                else "invalid:" + " ".join(raw_start_fen.split())
            )
        except (ValueError, TypeError):
            start_fen_key = "invalid:" + " ".join(raw_start_fen.split())
    else:
        start_fen_key = "invalid:" + repr(raw_start_fen)

    moves_uci = []
    for move in moves:
        token = move.get("played_move_uci")
        if isinstance(token, str):
            normalized = token.strip().lower()
            try:
                normalized = chess.Move.from_uci(normalized).uci()
            except (ValueError, TypeError):
                normalized = "invalid:" + normalized
            moves_uci.append(normalized)
        else:
            moves_uci.append(None)

    return _canonical_sha256({
        "start_fen": start_fen_key,
        "moves_uci": moves_uci,
    })


_ANALYTICAL_MOVE_FINGERPRINT_FIELDS = (
    # Position identity and stored derived labels already used by the old digest.
    "ply",
    "side",
    "fen_before",
    "played_move_uci",
    "best_move_uci",
    "cp_loss",
    "score_delta_cp",
    "score_transition",
    "mate_transition",
    "severity",
    "analysis_quality",
    "classification",
    "is_focus_player",
    # Raw score evidence and the analysis records that must agree with it.
    "score_before",
    "score_after",
    "analysis_before",
    "analysis_after",
    "score_perspective",
    # Move facts and principal-variation evidence validated against the board.
    "played_move_facts",
    "best_move_facts",
    "best_reply_facts",
    "best_lines_before",
    "best_lines_after",
    "pv_material_loss_cp_after_two_plies",
    # Draw-claim evidence consumed by conservative classification.
    "claimable_draws_before",
    "claimable_draws_after",
)


def _analytical_move_evidence(move: dict[str, Any]) -> dict[str, Any]:
    """Return the centrally defined analytical payload, preserving field presence."""
    # Keep absent distinct from explicit null: for example, score_perspective is
    # optional, but when present it is validated and can invalidate the record.
    return {
        field_name: move[field_name]
        for field_name in _ANALYTICAL_MOVE_FINGERPRINT_FIELDS
        if field_name in move
    }


def _analytical_game_fingerprint(
    game: dict[str, Any],
    moves: list[dict[str, Any]],
    analysis_provenance: dict[str, Any],
) -> str:
    """Digest analysis identity plus every raw/derived move field used downstream."""
    return _canonical_sha256({
        "logical": _logical_game_fingerprint(game, moves),
        "analysis_identity": {
            "configuration": analysis_provenance.get("configuration"),
            "engine": analysis_provenance.get("engine"),
            "pychess_checkout_commit_sha": analysis_provenance.get("pychess_checkout_commit_sha"),
            "engine_source_commit_sha": analysis_provenance.get("engine_source_commit_sha"),
        },
        "status": game.get("status"),
        "collapse": game.get("collapse"),
        "moves_analysis": [_analytical_move_evidence(move) for move in moves],
    })


def _report_fingerprint(report: dict[str, Any]) -> str:
    """Full analytical payload digest excluding volatile generated_at_utc timestamps."""
    normalized = {
        key: value
        for key, value in report.items()
        if key != "generated_at_utc"
    }
    return _canonical_sha256(normalized)


def _new_mode_tracker() -> dict[str, Any]:
    return {
        "occurrences": 0,
        "games": set(),
        "positions": set(),
        "openings": set(),
        "per_game": Counter(),
        "per_opening": Counter(),
    }


def _summarize_mode_tracker(tracker: dict[str, Any]) -> dict[str, Any]:
    occ = tracker["occurrences"]
    max_game = max(tracker["per_game"].values(), default=0)
    max_opening = max(tracker["per_opening"].values(), default=0)
    return {
        "occurrences": occ,
        "independent_games_affected": len(tracker["games"]),
        "independent_positions_affected": len(tracker["positions"]),
        "independent_openings_affected": len(tracker["openings"]),
        "single_game_concentration_share": round(max_game / occ, 4) if occ else 0.0,
        "single_opening_concentration_share": round(max_opening / occ, 4) if occ else 0.0,
    }


def aggregate_reports(
    reports: list[dict[str, Any]],
    *,
    report_labels: list[str] | None = None,
    focus_only: bool = False,
    focus_player: str | None = None,
    min_severity: str = "review",
    include_collapse_evidence: bool = True,
) -> dict[str, Any]:
    if min_severity not in SEVERITY_RANK:
        raise ValueError(f"Unsupported min_severity: {min_severity!r}")
    min_rank = SEVERITY_RANK[min_severity]

    if report_labels is not None and len(report_labels) != len(reports):
        raise ValueError("report_labels length must match reports length")

    indexed_reports = []
    for idx, report in enumerate(reports):
        label = report_labels[idx] if report_labels is not None else f"report_{idx + 1}"
        if not isinstance(report, dict) or not isinstance(report.get("games"), list):
            indexed_reports.append(("~invalid", label, report))
        else:
            try:
                digest = _report_fingerprint(report)
            except (TypeError, ValueError, OverflowError, RecursionError):
                indexed_reports.append(("~invalid", label, report))
            else:
                indexed_reports.append((digest, label, report))
    indexed_reports.sort(key=lambda entry: (entry[0], entry[1]))

    seen_report_digests: set[str] = set()
    seen_analytical_game_digests: set[str] = set()
    seen_logical_game_digests: set[str] = set()

    duplicate_reports_skipped = 0
    duplicate_game_records_skipped = 0
    reanalyzed_same_game_count = 0
    malformed_reports_skipped = 0
    malformed_games_skipped = 0
    malformed_moves_skipped = 0
    missing_focus_metadata_games = 0
    invalid_fen_count = 0
    invalid_uci_count = 0
    negative_cp_loss_count = 0
    invalid_cp_loss_count = 0
    missing_cp_loss_count = 0
    invalid_move_fact_count = 0
    invalid_score_record_count = 0
    score_metadata_mismatches = 0
    classification_label_mismatches = 0
    duplicate_move_plies_rejected = 0

    games_seen = 0
    games_valid = 0
    games_unique_records_processed = 0
    total_plies_seen = 0
    eligible_plies_scanned = 0
    critical_events_total = 0
    comparable_cp_events_total = 0
    mate_regression_events_total = 0
    instability_events_total = 0

    category_cp_losses: dict[str, list[float]] = defaultdict(list)
    category_counts: Counter[str] = Counter()
    category_mate_counts: Counter[str] = Counter()
    category_instability_counts: Counter[str] = Counter()
    category_samples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    category_logical_games: dict[str, set[str]] = defaultdict(set)
    category_logical_game_sides: dict[str, set[tuple[str, str]]] = defaultdict(set)
    category_positions: dict[str, set[str]] = defaultdict(set)
    category_openings: dict[str, set[str]] = defaultdict(set)
    category_per_game_counts: dict[str, Counter[str]] = defaultdict(Counter)
    category_per_opening_counts: dict[str, Counter[str]] = defaultdict(Counter)
    category_mode_trackers: dict[str, dict[str, dict[str, Any]]] = defaultdict(
        lambda: {
            "cp": _new_mode_tracker(),
            "mate": _new_mode_tracker(),
            "instability": _new_mode_tracker(),
        }
    )

    phase_plies: Counter[str] = Counter()
    phase_losses: dict[str, list[float]] = defaultdict(list)
    phase_event_counts: Counter[str] = Counter()
    phase_mate_counts: Counter[str] = Counter()
    phase_instability_counts: Counter[str] = Counter()
    phase_categories: dict[str, Counter[str]] = defaultdict(Counter)
    phase_games: dict[str, set[str]] = defaultdict(set)

    side_plies: Counter[str] = Counter()
    side_losses: dict[str, list[float]] = defaultdict(list)
    side_event_counts: Counter[str] = Counter()
    side_mate_counts: Counter[str] = Counter()
    side_instability_counts: Counter[str] = Counter()
    side_categories: dict[str, Counter[str]] = defaultdict(Counter)
    side_games: dict[str, set[str]] = defaultdict(set)

    piece_plies: Counter[str] = Counter()
    piece_losses: dict[str, list[float]] = defaultdict(list)
    piece_event_counts: Counter[str] = Counter()
    piece_games: dict[str, set[str]] = defaultdict(set)

    tactical_tag_losses: dict[str, list[float]] = defaultdict(list)
    tactical_tag_counts: Counter[str] = Counter()

    opening_plies: Counter[str] = Counter()
    opening_losses: dict[str, list[float]] = defaultdict(list)
    opening_event_counts: Counter[str] = Counter()
    opening_games: dict[str, set[str]] = defaultdict(set)
    position_fen_counts: Counter[str] = Counter()
    mate_transitions_summary: Counter[str] = Counter()

    logical_game_side_outcomes: dict[tuple[str, str], float] = {}
    logical_game_result_candidates: dict[tuple[str, str], set[float]] = defaultdict(set)
    conflicting_logical_game_outcomes: set[tuple[str, str]] = set()
    collapse_games_by_side: dict[str, set[str]] = defaultdict(set)
    eligible_logical_games: set[str] = set()

    for report_digest, source_label, report in indexed_reports:
        if report_digest == "~invalid":
            malformed_reports_skipped += 1
            continue
        if report_digest in seen_report_digests:
            duplicate_reports_skipped += 1
            continue
        seen_report_digests.add(report_digest)

        configuration = report.get("configuration")
        if configuration is None:
            configuration = {}
        elif not isinstance(configuration, dict):
            malformed_reports_skipped += 1
            continue
        report_focus = configuration.get("focus_player")
        if report_focus is not None and not isinstance(report_focus, str):
            malformed_reports_skipped += 1
            continue
        raw_games = report.get("games") or []
        report_input = report.get("input") if isinstance(report.get("input"), dict) else {}
        report_engine = report.get("engine") if isinstance(report.get("engine"), dict) else {}
        analysis_provenance = {
            "configuration": configuration,
            "engine": report_engine,
            "pychess_checkout_commit_sha": report.get("pychess_checkout_commit_sha"),
            "engine_source_commit_sha": report.get("engine_source_commit_sha"),
            "input_sha256": report_input.get("sha256"),
        }

        prepared_games: list[tuple[str, str, int, dict[str, Any], list[dict[str, Any]]]] = []
        for game_pos, game in enumerate(raw_games):
            if not isinstance(game, dict):
                malformed_games_skipped += 1
                continue
            if not isinstance(game.get("status"), str):
                malformed_games_skipped += 1
                continue
            raw_moves = game.get("moves")
            if raw_moves is None:
                moves = []
            elif isinstance(raw_moves, list):
                moves = []
                for m in raw_moves:
                    if isinstance(m, dict):
                        moves.append(m)
                    else:
                        malformed_moves_skipped += 1
            else:
                malformed_games_skipped += 1
                continue
            seen_game_plies: set[int] = set()
            duplicate_ply = False
            for move_record in moves:
                move_ply = move_record.get("ply")
                if _is_int(move_ply) and move_ply >= 1:
                    if move_ply in seen_game_plies:
                        duplicate_ply = True
                        break
                    seen_game_plies.add(move_ply)
            if duplicate_ply:
                # A legal game has exactly one played move at each ply.
                # Reject the whole game rather than silently counting either
                # of two conflicting records for the same move number.
                duplicate_move_plies_rejected += 1
                malformed_games_skipped += 1
                continue

            a_digest = _analytical_game_fingerprint(game, moves, analysis_provenance)
            l_digest = _logical_game_fingerprint(game, moves)
            prepared_games.append((a_digest, l_digest, game_pos, game, moves))

        prepared_games.sort(key=lambda item: (item[0], item[2]))

        for a_digest, l_digest, game_pos, game, moves in prepared_games:
            games_seen += 1
            if game.get("status") not in {"completed", "ply_limit_reached"}:
                continue
            games_valid += 1

            # Collect outcome metadata before analytical deduplication. A PGN
            # re-import with altered headers must not duplicate move evidence,
            # but contradictory results must invalidate outcome associations.
            result_str = game.get("result")
            if result_str is None and isinstance(game.get("headers"), dict):
                result_str = game["headers"].get("Result")
            for outcome_side in ("white", "black"):
                outcome_score = _side_outcome_score(result_str, outcome_side)
                if outcome_score is not None:
                    outcome_key = (l_digest, outcome_side)
                    logical_game_result_candidates[outcome_key].add(outcome_score)
                    if len(logical_game_result_candidates[outcome_key]) > 1:
                        conflicting_logical_game_outcomes.add(outcome_key)
                        logical_game_side_outcomes.pop(outcome_key, None)

            if a_digest in seen_analytical_game_digests:
                duplicate_game_records_skipped += 1
                continue
            seen_analytical_game_digests.add(a_digest)
            games_unique_records_processed += 1

            if l_digest in seen_logical_game_digests:
                reanalyzed_same_game_count += 1
            seen_logical_game_digests.add(l_digest)

            raw_game_id = str(game.get("game_id") or f"idx{game_pos + 1}")
            unique_record_id = f"{report_digest[:10]}:{game_pos + 1}:{raw_game_id}:{a_digest[:10]}"
            logical_game_key = l_digest
            opening_key = _opening_key(game, moves)

            eligible_sides, missing_focus_meta = _eligible_sides_for_game(
                game,
                moves,
                focus_only=focus_only,
                focus_player=focus_player,
                report_focus_player=report_focus if isinstance(report_focus, str) else None,
            )
            if missing_focus_meta:
                missing_focus_metadata_games += 1
            if eligible_sides:
                eligible_logical_games.add(logical_game_key)

            collapse_plies = (
                _collapse_evidence_plies(game, eligible_sides, max_ply=len(moves))
                if include_collapse_evidence else set()
            )

            for side in eligible_sides:
                score = _side_outcome_score(result_str, side)
                if score is not None:
                    outcome_key = (logical_game_key, side)
                    if outcome_key in conflicting_logical_game_outcomes:
                        pass
                    elif (
                        outcome_key in logical_game_side_outcomes
                        and logical_game_side_outcomes[outcome_key] != score
                    ):
                        # Conflicting PGN result metadata for one identical
                        # chess-content key is not a trustworthy outcome.
                        logical_game_side_outcomes.pop(outcome_key, None)
                        conflicting_logical_game_outcomes.add(outcome_key)
                    else:
                        logical_game_side_outcomes[outcome_key] = score
                collapse_map = game.get("collapse")
                if isinstance(collapse_map, dict):
                    collapse = collapse_map.get(side)
                    if isinstance(collapse, dict) and collapse.get("detected"):
                        collapse_games_by_side[side].add(logical_game_key)

            for move in moves:
                total_plies_seen += 1
                side = str(move.get("side") or "unknown")
                if side not in {"white", "black"}:
                    malformed_moves_skipped += 1
                    continue
                if focus_only:
                    if side not in eligible_sides:
                        continue
                    if focus_player is None and not isinstance(report_focus, str):
                        if move.get("is_focus_player") is not True:
                            continue

                ply = move.get("ply")
                if not _is_int(ply) or ply < 1:
                    malformed_moves_skipped += 1
                    continue
                ply_int = ply
                fen_before = move.get("fen_before")
                fen_str = fen_before if isinstance(fen_before, str) else ""
                played_uci = move.get("played_move_uci")

                fen_ok, uci_ok, piece = _validate_fen_and_uci(fen_str, played_uci)
                if not fen_ok:
                    invalid_fen_count += 1
                elif not uci_ok and played_uci is not None:
                    invalid_uci_count += 1

                phase = infer_game_phase(fen_str, ply_int)
                pos_key = _normalize_position_key(fen_str)

                eligible_plies_scanned += 1
                phase_plies[phase] += 1
                side_plies[side] += 1
                piece_plies[piece] += 1
                opening_plies[opening_key] += 1

                quality_obj = move.get("analysis_quality")
                if quality_obj is not None and not isinstance(quality_obj, dict):
                    malformed_moves_skipped += 1
                    continue
                quality_obj = quality_obj or {}
                quality = quality_obj.get("status")
                if quality is not None and not isinstance(quality, str):
                    malformed_moves_skipped += 1
                    continue
                if "depths_match" in quality_obj and not isinstance(quality_obj["depths_match"], bool):
                    malformed_moves_skipped += 1
                    continue
                before_obj = move.get("analysis_before")
                after_obj = move.get("analysis_after")
                if (before_obj is not None and not isinstance(before_obj, dict)) or (
                    after_obj is not None and not isinstance(after_obj, dict)
                ):
                    malformed_moves_skipped += 1
                    continue
                if (
                    isinstance(before_obj, dict)
                    and "terminal" in before_obj
                    and not isinstance(before_obj["terminal"], bool)
                ) or (
                    isinstance(after_obj, dict)
                    and "terminal" in after_obj
                    and not isinstance(after_obj["terminal"], bool)
                ):
                    malformed_moves_skipped += 1
                    continue
                before_terminal = (before_obj or {}).get("terminal", False)
                after_terminal = (after_obj or {}).get("terminal", False)
                depths_match = quality_obj.get("depths_match")

                malformed_evidence_shape = False
                for field_name in (
                    "score_before", "score_after",
                    "played_move_facts", "best_move_facts", "best_reply_facts",
                ):
                    field_value = move.get(field_name)
                    if field_value is not None and not isinstance(field_value, dict):
                        malformed_evidence_shape = True
                        break
                for field_name in ("claimable_draws_before", "claimable_draws_after"):
                    field_value = move.get(field_name)
                    if field_value is not None and (
                        not isinstance(field_value, list)
                        or any(not isinstance(item, str) for item in field_value)
                    ):
                        malformed_evidence_shape = True
                        break
                material_loss_value = move.get("pv_material_loss_cp_after_two_plies")
                if material_loss_value is not None and (
                    not _is_int(material_loss_value) or material_loss_value < 0
                ):
                    malformed_evidence_shape = True
                if malformed_evidence_shape:
                    malformed_moves_skipped += 1
                    continue

                if not _validate_move_evidence(fen_str, move):
                    invalid_move_fact_count += 1
                    malformed_moves_skipped += 1
                    continue

                score_valid, derived_scores = _validate_score_evidence(
                    move, side, before_obj or {}, after_obj or {}
                )
                if not score_valid:
                    invalid_score_record_count += 1
                    malformed_moves_skipped += 1
                    continue

                # Use scores as the source of truth. cp_loss, score_delta_cp,
                # score_transition and mate_transition are derived fields and
                # must never be able to override the paired score records.
                expected_loss = derived_scores["cp_loss"]
                raw_loss = move.get("cp_loss")
                # Derived CP values are recomputed from score_before/after.
                # Keep the recomputed value for classification/statistics while
                # separately counting a missing, malformed or spoofed field.
                loss = expected_loss
                if expected_loss is not None:
                    if raw_loss is None:
                        missing_cp_loss_count += 1
                        score_metadata_mismatches += 1
                    else:
                        reported_loss = _as_valid_nonnegative_number(raw_loss)
                        if reported_loss is None:
                            if not isinstance(raw_loss, bool) and isinstance(raw_loss, (int, float)):
                                try:
                                    if math.isfinite(float(raw_loss)) and float(raw_loss) < 0:
                                        negative_cp_loss_count += 1
                                    else:
                                        invalid_cp_loss_count += 1
                                except OverflowError:
                                    invalid_cp_loss_count += 1
                            else:
                                invalid_cp_loss_count += 1
                            score_metadata_mismatches += 1
                        elif not math.isclose(
                            reported_loss, expected_loss, rel_tol=0.0, abs_tol=1e-9
                        ):
                            invalid_cp_loss_count += 1
                            score_metadata_mismatches += 1
                elif raw_loss is not None:
                    invalid_cp_loss_count += 1
                    score_metadata_mismatches += 1

                raw_mate_transition = move.get("mate_transition")
                if raw_mate_transition is not None and not isinstance(raw_mate_transition, str):
                    malformed_moves_skipped += 1
                    continue

                for key in ("score_delta_cp", "score_transition", "mate_transition"):
                    expected_value = derived_scores[key]
                    reported_value = move.get(key)
                    if key == "score_delta_cp" and expected_value is not None:
                        reported_number = _finite_score_number(reported_value)
                        if reported_number is None or not math.isclose(
                            reported_number, expected_value, rel_tol=0.0, abs_tol=1e-9
                        ):
                            score_metadata_mismatches += 1
                    elif reported_value != expected_value:
                        score_metadata_mismatches += 1

                mate_transition = derived_scores["mate_transition"]
                classification_move = dict(move)
                classification_move.update(derived_scores)
                classification_move["cp_loss"] = loss
                if mate_transition is not None and not isinstance(mate_transition, str):
                    malformed_moves_skipped += 1
                    continue
                is_collapse_ply = (side, ply_int) in collapse_plies
                is_unstable_event = quality == "unstable"
                is_mate_event = (
                    not is_unstable_event
                    and mate_transition in SEVERE_MATE_TRANSITIONS
                    and not before_terminal
                    and not after_terminal
                    and (depths_match is True or "depths_match" not in quality_obj)
                )

                sev = _fallback_severity(loss) if loss is not None else "not_comparable"

                is_cp_event = (
                    not is_unstable_event
                    and quality != "incomparable"
                    and loss is not None
                    and (SEVERITY_RANK.get(sev, -1) >= min_rank or is_collapse_ply)
                )

                if not (is_unstable_event or is_mate_event or is_cp_event):
                    continue

                critical_events_total += 1
                stored_classification = move.get("classification")
                classification = classify_move(classification_move)
                recomputed_category = classification["category"]
                if stored_classification is not None:
                    stored_category = (
                        stored_classification.get("category")
                        if isinstance(stored_classification, dict) else None
                    )
                    if stored_category != recomputed_category:
                        classification_label_mismatches += 1
                # Never trust a serialized category label as evidence. Recompute
                # from the move facts so a modified/legacy label cannot steer
                # cross-game patterns or hypothesis generation.
                category = recomputed_category

                category_counts[category] += 1
                category_logical_games[category].add(logical_game_key)
                category_logical_game_sides[category].add((logical_game_key, side))
                category_positions[category].add(pos_key)
                category_openings[category].add(opening_key)
                category_per_game_counts[category][logical_game_key] += 1
                category_per_opening_counts[category][opening_key] += 1

                phase_event_counts[phase] += 1
                phase_categories[phase][category] += 1
                phase_games[phase].add(logical_game_key)

                side_event_counts[side] += 1
                side_categories[side][category] += 1
                side_games[side].add(logical_game_key)

                piece_event_counts[piece] += 1
                piece_games[piece].add(logical_game_key)

                opening_event_counts[opening_key] += 1
                opening_games[opening_key].add(logical_game_key)

                if is_unstable_event:
                    event_mode = "instability"
                    instability_events_total += 1
                    category_instability_counts[category] += 1
                    phase_instability_counts[phase] += 1
                    side_instability_counts[side] += 1
                elif is_mate_event:
                    event_mode = "mate"
                    mate_regression_events_total += 1
                    category_mate_counts[category] += 1
                    phase_mate_counts[phase] += 1
                    side_mate_counts[side] += 1
                    mate_transitions_summary[str(mate_transition)] += 1
                else:
                    event_mode = "cp"
                    comparable_cp_events_total += 1
                    if loss is not None:
                        category_cp_losses[category].append(loss)
                        phase_losses[phase].append(loss)
                        side_losses[side].append(loss)
                        piece_losses[piece].append(loss)
                        opening_losses[opening_key].append(loss)

                tracker = category_mode_trackers[category][event_mode]
                tracker["occurrences"] += 1
                tracker["games"].add(logical_game_key)
                tracker["positions"].add(pos_key)
                tracker["openings"].add(opening_key)
                tracker["per_game"][logical_game_key] += 1
                tracker["per_opening"][opening_key] += 1

                category_samples[category].append({
                    "source_report": source_label,
                    "analysis_provenance": analysis_provenance,
                    "unique_record_id": unique_record_id,
                    "logical_game_key": logical_game_key,
                    "game_id": raw_game_id,
                    "opening_key": opening_key,
                    "ply": ply_int,
                    "side": side,
                    "fen_before": fen_str,
                    "position_key": pos_key,
                    "played_move_uci": played_uci,
                    "best_move_uci": move.get("best_move_uci"),
                    "event_mode": event_mode,
                    "cp_loss": loss if is_cp_event else None,
                    "mate_transition": mate_transition if is_mate_event else None,
                    "analysis_quality": quality,
                    "confidence": classification.get("confidence"),
                })

                best_facts = move.get("best_move_facts")
                played_facts = move.get("played_move_facts")
                for tag_source, prefix in ((best_facts, "missed_best"), (played_facts, "played")):
                    if not isinstance(tag_source, dict):
                        continue
                    for key in ("capture", "gives_check", "promotion", "castle", "en_passant"):
                        if tag_source.get(key):
                            tag = f"{prefix}_{key}"
                            tactical_tag_counts[tag] += 1
                            if is_cp_event and loss is not None:
                                tactical_tag_losses[tag].append(loss)

                if pos_key != "invalid_fen":
                    position_fen_counts[pos_key] += 1

    unknown_events = category_counts.get("unknown", 0)
    unknown_share = (
        round(unknown_events / critical_events_total, 4)
        if critical_events_total else 0.0
    )

    all_decided = list(logical_game_side_outcomes.values())
    baseline_score = statistics.mean(all_decided) if all_decided else None
    total_eligible_games = len(eligible_logical_games)

    ranked_categories = []
    for category, count in category_counts.most_common():
        cp_vals = category_cp_losses[category]
        cp_stats = _cp_stats(cp_vals)
        mate_cnt = category_mate_counts[category]
        instab_cnt = category_instability_counts[category]

        ind_games = len(category_logical_games[category])
        ind_sides = len(category_logical_game_sides[category])
        ind_positions = len(category_positions[category])
        ind_openings = len(category_openings[category])
        max_in_one_game = max(category_per_game_counts[category].values(), default=0)
        max_in_one_opening = max(category_per_opening_counts[category].values(), default=0)
        single_game_share = round(max_in_one_game / count, 4) if count else 0.0
        single_opening_share = round(max_in_one_opening / count, 4) if count else 0.0
        instab_ratio = round(instab_cnt / count, 4) if count else 0.0
        prevalence = round(ind_games / total_eligible_games, 4) if total_eligible_games else 0.0

        affected_pairs = category_logical_game_sides[category]
        affected_scores = [
            logical_game_side_outcomes[pair] for pair in affected_pairs if pair in logical_game_side_outcomes
        ]
        unaffected_scores = [
            score for pair, score in logical_game_side_outcomes.items() if pair not in affected_pairs
        ]
        mean_with = statistics.mean(affected_scores) if affected_scores else None
        mean_without = statistics.mean(unaffected_scores) if unaffected_scores else None
        outcome_delta = (
            round(mean_with - mean_without, 4)
            if mean_with is not None and mean_without is not None else None
        )

        heuristic_score = round(
            (cp_stats["total_cp"] + mate_cnt * 400.0 + instab_cnt * 100.0)
            * (1.0 + max(0.0, -(outcome_delta or 0.0)))
            * (min(1.0, ind_games / 3.0)),
            2,
        )
        confidence = _pattern_confidence(
            independent_games=ind_games,
            independent_positions=ind_positions,
            independent_openings=ind_openings,
            occurrences=count,
            single_game_share=single_game_share,
            instability_ratio=instab_ratio,
            corpus_unknown_share=unknown_share,
        )

        sorted_samples = sorted(
            category_samples[category],
            key=lambda s: (
                -(s["cp_loss"] if isinstance(s.get("cp_loss"), (int, float)) else 0.0),
                s["unique_record_id"],
                s["ply"],
            ),
        )[:10]

        by_mode = {
            m: _summarize_mode_tracker(category_mode_trackers[category][m])
            for m in ("cp", "mate", "instability")
        }

        ranked_categories.append({
            "category": category,
            "occurrences": count,
            "share_of_critical_events": (
                round(count / critical_events_total, 4)
                if critical_events_total else 0.0
            ),
            "independent_games_affected": ind_games,
            "independent_game_sides_affected": ind_sides,
            "independent_positions_affected": ind_positions,
            "independent_openings_affected": ind_openings,
            "game_prevalence_rate": prevalence,
            "max_events_in_single_game": max_in_one_game,
            "single_game_concentration_share": single_game_share,
            "single_opening_concentration_share": single_opening_share,
            "mate_transition_count": mate_cnt,
            "instability_count": instab_cnt,
            "by_mode": by_mode,
            "outcome_association_descriptive": {
                "decided_game_sides_affected": len(affected_scores),
                "mean_outcome_score_when_present": round(mean_with, 4) if mean_with is not None else None,
                "mean_outcome_score_when_absent": round(mean_without, 4) if mean_without is not None else None,
                "outcome_score_delta": outcome_delta,
                "note": (
                    "Descriptive unadjusted association only; confounded by opponent strength, "
                    "color, opening, and game length. Not a controlled comparison."
                ),
            },
            "pattern_confidence": confidence,
            "heuristic_triage_rank_score": heuristic_score,
            **cp_stats,
            "sample_positions": sorted_samples,
        })

    ranked_categories.sort(
        key=lambda item: (
            -item["heuristic_triage_rank_score"],
            -item["independent_games_affected"],
            -item["occurrences"],
            item["category"],
        )
    )

    repeated_positions = [
        {"position_key": pos, "occurrences": cnt}
        for pos, cnt in position_fen_counts.most_common(15)
        if cnt > 1
    ]
    opening_concentration = sorted(
        (
            {
                "opening_or_start": key,
                **_bucket_stats(
                    opening_losses[key],
                    opening_event_counts[key],
                    opening_plies[key],
                    len(opening_games[key]),
                ),
            }
            for key in opening_plies
            if opening_event_counts[key] > 0
        ),
        key=lambda item: (item["total_cp"], item["count"], item["opening_or_start"]),
        reverse=True,
    )
    top_opening_share = (
        round(opening_concentration[0]["count"] / critical_events_total, 4)
        if opening_concentration and critical_events_total else 0.0
    )

    return {
        "schema_version": 5,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "configuration": {
            "focus_only": focus_only,
            "focus_player": focus_player,
            "min_severity": min_severity,
            "include_collapse_evidence": include_collapse_evidence,
            "deduplication_policy": (
                "Exact duplicate reports and exact duplicate analytical game records are skipped. "
                "Logical game identity is canonical initial FEN plus ordered UCI moves; player/result/"
                "source metadata is excluded. Metadata-only re-imports do not duplicate move evidence. "
                "Different analysis configurations/engine identities remain distinct analysis records but "
                "share one logical_game_key for independence counts. Conflicting result metadata is detected "
                "before analytical deduplication and removes that side outcome from outcome associations. "
                "Exact-content replays cannot be distinguished without a trusted external game ID and are "
                "conservatively grouped as one independent sample."
            ),
            "phase_heuristic": (
                "opening if ply <= 16 and non-king phase >= 20; "
                "endgame if ply >= 32, phase <= 8 and no queens; "
                "middlegame if ply > 16 and phase >= 12; otherwise unknown"
            ),
            "phase_heuristic_limitations": [
                "Phase labels are conservative material/progress heuristics, not authoritative chess annotations.",
                "Transitional material bands and early queen exchanges may remain unknown rather than being forced into a phase.",
                "A valid FEN is required; invalid or impossible positions are classified as unknown.",
            ],
            "triage_ranking_disclaimer": (
                "heuristic_triage_rank_score is a non-statistical sorting index. "
                "It is NOT a statistical significance value or causal proof."
            ),
        },
        "raw_metrics": {
            "reports_input": len(reports),
            "duplicate_reports_skipped": duplicate_reports_skipped,
            "malformed_reports_skipped": malformed_reports_skipped,
            "games_seen": games_seen,
            "games_valid": games_valid,
            "duplicate_game_records_skipped": duplicate_game_records_skipped,
            "duplicate_move_plies_rejected": duplicate_move_plies_rejected,
            "conflicting_logical_game_outcome_records": len(conflicting_logical_game_outcomes),
            "reanalyzed_same_game_records": reanalyzed_same_game_count,
            "games_unique_records_processed": games_unique_records_processed,
            "eligible_logical_games_count": total_eligible_games,
            "malformed_games_skipped": malformed_games_skipped,
            "missing_focus_metadata_games": missing_focus_metadata_games,
            "classification_label_mismatches": classification_label_mismatches,
            "invalid_move_fact_count": invalid_move_fact_count,
            "invalid_score_record_count": invalid_score_record_count,
            "score_metadata_mismatches": score_metadata_mismatches,
            "plies_seen": total_plies_seen,
            "eligible_plies_scanned": eligible_plies_scanned,
            "critical_events_total": critical_events_total,
            "comparable_cp_events": comparable_cp_events_total,
            "mate_regression_events": mate_regression_events_total,
            "instability_events": instability_events_total,
            "unknown_events": unknown_events,
            "unknown_share_of_critical_events": unknown_share,
            "data_quality": {
                "malformed_moves_skipped": malformed_moves_skipped,
                "duplicate_move_plies_rejected": duplicate_move_plies_rejected,
                "conflicting_logical_game_outcome_records": len(conflicting_logical_game_outcomes),
                "invalid_fen_count": invalid_fen_count,
                "invalid_uci_count": invalid_uci_count,
                "negative_cp_loss_count": negative_cp_loss_count,
                "invalid_cp_loss_count": invalid_cp_loss_count,
                "missing_cp_loss_count": missing_cp_loss_count,
                "classification_label_mismatches": classification_label_mismatches,
                "invalid_move_fact_count": invalid_move_fact_count,
                "invalid_score_record_count": invalid_score_record_count,
                "score_metadata_mismatches": score_metadata_mismatches,
            },
        },
        "derived_metrics": {
            "baseline_side_outcome_score": round(baseline_score, 4) if baseline_score is not None else None,
            "collapse_games_by_side": {side: len(keys) for side, keys in sorted(collapse_games_by_side.items())},
            "mate_transitions_by_type": dict(mate_transitions_summary),
            "ranked_categories": ranked_categories,
            "by_phase": {
                phase: {
                    **_bucket_stats(
                        phase_losses[phase],
                        phase_event_counts[phase],
                        phase_plies[phase],
                        len(phase_games[phase]),
                        phase_mate_counts[phase],
                        phase_instability_counts[phase],
                    ),
                    "categories": dict(phase_categories[phase].most_common()),
                }
                for phase in ("opening", "middlegame", "endgame", "unknown")
                if phase_plies[phase] > 0
            },
            "by_side": {
                side: {
                    **_bucket_stats(
                        side_losses[side],
                        side_event_counts[side],
                        side_plies[side],
                        len(side_games[side]),
                        side_mate_counts[side],
                        side_instability_counts[side],
                    ),
                    "categories": dict(side_categories[side].most_common()),
                }
                for side in sorted(side_plies)
            },
            "by_moved_piece": {
                piece: _bucket_stats(
                    piece_losses[piece],
                    piece_event_counts[piece],
                    piece_plies[piece],
                    len(piece_games[piece]),
                )
                for piece in sorted(
                    piece_plies, key=lambda p: (piece_event_counts[p], piece_plies[p], p), reverse=True
                )
                if piece_event_counts[piece] > 0
            },
            "by_tactical_pattern": {
                tag: {
                    "count": tactical_tag_counts[tag],
                    **_cp_stats(tactical_tag_losses[tag]),
                }
                for tag in sorted(
                    tactical_tag_counts, key=lambda t: (tactical_tag_counts[t], t), reverse=True
                )
            },
            "position_specificity": {
                "unique_openings_with_errors": len(opening_concentration),
                "top_opening_share_of_events": top_opening_share,
                "repeated_critical_positions": repeated_positions,
                "by_opening_or_start": opening_concentration[:20],
                "independence_note": (
                    "4-field position deduplication removes exact move-clock duplicates; "
                    "transpositions or related opening families are not automatically independent."
                ),
            },
        },
        "conclusions_and_limits": {
            "causal_limitation": (
                "Aggregated recurrence, CP magnitude, and descriptive outcome associations are triage "
                "signals only. They do NOT prove an engine source defect without isolated position "
                "reproduction and independent Holdout A/B testing."
            ),
            "unknown_share_warning": (
                f"High unknown share ({unknown_share:.1%}): heuristic pattern confidence capped at low."
                if unknown_share >= 0.5 else None
            ),
        },
    }


def _render_markdown(agg: dict[str, Any]) -> str:
    raw = agg["raw_metrics"]
    der = agg["derived_metrics"]
    lines = [
        "# PyChess Cross-Game Loss Regression Summary",
        "",
        f"- Generated: {agg['generated_at_utc']}",
        f"- Unique game records: {raw['games_unique_records_processed']} "
        f"(logical games: {raw['eligible_logical_games_count']}, "
        f"duplicate records skipped: {raw['duplicate_game_records_skipped']}, "
        f"duplicate reports skipped: {raw['duplicate_reports_skipped']})",
        f"- Eligible plies scanned: {raw['eligible_plies_scanned']} (total seen: {raw['plies_seen']})",
        f"- Critical events: {raw['critical_events_total']} "
        f"(CP={raw['comparable_cp_events']}, mate={raw['mate_regression_events']}, "
        f"unstable={raw['instability_events']}, unknown={raw['unknown_share_of_critical_events']:.1%})",
        f"- Collapse games by side: {der['collapse_games_by_side']}",
        "",
        "## Ranked error categories",
        "",
        "| Category | Events | Ind. Games | Ind. Pos | Ind. Openings | Single-Game Max | Mean±Std CP | Mate | Unstable | Assoc. Outcome Delta | Rule Band |",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---|",
    ]
    for item in der["ranked_categories"]:
        assoc = item["outcome_association_descriptive"]
        delta = "—" if assoc["outcome_score_delta"] is None else assoc["outcome_score_delta"]
        mean_cp = "—" if item["mean_cp"] is None else f"{item['mean_cp']}±{item['std_cp'] or 0.0}"
        lines.append(
            f"| {item['category']} | {item['occurrences']} | "
            f"{item['independent_games_affected']} | {item['independent_positions_affected']} | "
            f"{item['independent_openings_affected']} | "
            f"{item['single_game_concentration_share']:.1%} | {mean_cp} | "
            f"{item['mate_transition_count']} | {item['instability_count']} | "
            f"{delta} | {item['pattern_confidence']['level']} |"
        )
    if not der["ranked_categories"]:
        lines.append("| — | 0 | 0 | 0 | 0 | 0% | — | 0 | 0 | — | low |")

    lines.extend([
        "",
        "## By game phase (heuristic; normalized by plies)",
        "",
        "| Phase | Events | Ind. Games | Plies | Error rate | Mean CP | Total CP |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for phase, stats in der["by_phase"].items():
        mean_cp = "—" if stats["mean_cp"] is None else stats["mean_cp"]
        rate = "—" if stats["error_rate"] is None else f"{stats['error_rate']:.2%}"
        lines.append(
            f"| {phase} | {stats['count']} | {stats['independent_games_affected']} | "
            f"{stats['total_plies_in_bucket']} | {rate} | {mean_cp} | {stats['total_cp']} |"
        )

    lines.extend([
        "",
        "## Limits & causal caution",
        "",
        f"- {agg['conclusions_and_limits']['causal_limitation']}",
        f"- {agg['configuration']['triage_ranking_disclaimer']}",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        required=True,
        nargs="+",
        type=Path,
        help="One or more analyzer/classified JSON files",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/loss-regression-aggregated.json"),
        help="Output JSON path (must not end with .md)",
    )
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=None,
        help="Optional Markdown summary path (defaults to --output with .md suffix)",
    )
    parser.add_argument(
        "--focus-only",
        action="store_true",
        help="Include only moves and outcomes belonging to the focus player",
    )
    parser.add_argument(
        "--focus-player",
        help="Optional case-insensitive player-name filter used with --focus-only",
    )
    parser.add_argument(
        "--min-severity",
        choices=("below_review", "review", "major", "severe"),
        default="review",
    )
    parser.add_argument(
        "--no-collapse-evidence",
        action="store_true",
        help="Do not include sub-threshold moves referenced in collapse evidence",
    )
    args = parser.parse_args()

    if args.output.suffix.lower() == ".md":
        parser.error("--output must be a JSON file path (not .md); use --markdown-output for Markdown")
    md_output = args.markdown_output if args.markdown_output is not None else args.output.with_suffix(".md")
    if args.output.resolve() == md_output.resolve():
        parser.error("JSON --output and --markdown-output paths must be distinct")

    resolved_inputs = {p.resolve() for p in args.input}
    if args.output.resolve() in resolved_inputs or md_output.resolve() in resolved_inputs:
        parser.error("Output paths cannot overwrite any --input file")

    reports = []
    labels = []
    for path in args.input:
        if not path.is_file():
            parser.error(f"Input file does not exist: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parser.exit(2, f"Failed to read {path}: {exc}\n")
        if not isinstance(data, dict) or not isinstance(data.get("games"), list):
            parser.error(f"Invalid loss-regression JSON structure: {path}")
        reports.append(data)
        labels.append(str(path))

    aggregated = aggregate_reports(
        reports,
        report_labels=labels,
        focus_only=args.focus_only,
        focus_player=args.focus_player,
        min_severity=args.min_severity,
        include_collapse_evidence=not args.no_collapse_evidence,
    )
    _atomic_write_pair([
        (json.dumps(aggregated, ensure_ascii=False, indent=2, sort_keys=True) + "\n", args.output),
        (_render_markdown(aggregated), md_output),
    ])
    print(json.dumps({
        "status": "completed",
        "output_json": str(args.output),
        "output_markdown": str(md_output),
        "critical_events_total": aggregated["raw_metrics"]["critical_events_total"],
        "games_unique_records_processed": aggregated["raw_metrics"]["games_unique_records_processed"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())