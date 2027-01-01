#!/usr/bin/env python3
"""Analyze PGN move regressions with a selected UCI engine.

Each ply is evaluated before and after the played move from the mover's
perspective. Mate and terminal outcomes are never coerced to centipawns.
This is a diagnostic tool; it does not modify the engine or run tournaments.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import chess
import chess.engine
import chess.pgn

from tools.classify_chess_regressions import classify_move
PIECE_VALUES_CP = {
    chess.PAWN: 100,
    chess.KNIGHT: 300,
    chess.BISHOP: 300,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}
DEFAULT_THRESHOLDS = {"review": 100, "major": 200, "severe": 400}


def score_to_record(
    pov_score: chess.engine.PovScore | None,
    perspective: chess.Color,
) -> dict[str, Any]:
    """Serialize a score from one explicit player perspective."""
    if pov_score is None:
        return {"kind": "unknown", "perspective": chess.COLOR_NAMES[perspective]}

    score = pov_score.pov(perspective)
    mate = score.mate()
    if mate is not None:
        return {
            "kind": "mate",
            "value": int(mate),
            "perspective": chess.COLOR_NAMES[perspective],
        }
    cp = score.score()
    if cp is None:
        return {"kind": "unknown", "perspective": chess.COLOR_NAMES[perspective]}
    return {
        "kind": "cp",
        "value_cp": int(cp),
        "perspective": chess.COLOR_NAMES[perspective],
    }


def compare_scores(
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    """Compute CP loss only for CP/CP pairs; describe mate changes separately."""
    before_kind = before.get("kind")
    after_kind = after.get("kind")
    result: dict[str, Any] = {
        "cp_loss": None,
        "score_delta_cp": None,
        "mate_transition": None,
        "score_transition": None,
    }

    if before_kind == "cp" and after_kind == "cp":
        before_cp = before["value_cp"]
        after_cp = after["value_cp"]
        delta = after_cp - before_cp
        result["score_delta_cp"] = delta
        result["cp_loss"] = max(0, -delta)
        if before_cp >= 100 and after_cp <= -100:
            result["score_transition"] = "advantage_to_disadvantage"
        elif before_cp >= 100 and after_cp <= 0:
            result["score_transition"] = "advantage_to_draw_or_worse"
        return result

    if after_kind == "terminal":
        if after.get("terminal_status") == "checkmate":
            result["mate_transition"] = "delivered_checkmate"
        elif after.get("terminal_status") == "stalemate":
            result["mate_transition"] = "stalemate"
        elif after.get("terminal_status") == "draw":
            result["mate_transition"] = "terminal_draw"
        return result

    if before_kind == "mate" and after_kind == "mate":
        before_mate = before.get("value")
        after_mate = after.get("value")
        if isinstance(before_mate, int) and isinstance(after_mate, int):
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


def move_facts(board: chess.Board, move: chess.Move | None) -> dict[str, Any]:
    """Return direct board facts; no strategic cause is inferred here."""
    if move is None or not board.is_legal(move):
        return {}
    captured = board.piece_at(move.to_square)
    if board.is_en_passant(move):
        captured = chess.Piece(chess.PAWN, not board.turn)
    return {
        "move_uci": move.uci(),
        "san": board.san(move),
        "capture": board.is_capture(move),
        "captured_piece_type": (
            chess.piece_name(captured.piece_type).upper() if captured else None
        ),
        "gives_check": board.gives_check(move),
        "promotion": (
            chess.piece_name(move.promotion).upper() if move.promotion else None
        ),
        "castle": board.is_castling(move),
        "en_passant": board.is_en_passant(move),
    }


def material_balance_cp(board: chess.Board, perspective: chess.Color) -> int:
    white_score = 0
    for piece_type, value in PIECE_VALUES_CP.items():
        white_score += len(board.pieces(piece_type, chess.WHITE)) * value
        white_score -= len(board.pieces(piece_type, chess.BLACK)) * value
    return white_score if perspective == chess.WHITE else -white_score


def _pv_material_loss_after_two_plies(
    board_before: chess.Board,
    played_move: chess.Move,
    after_lines: list[dict[str, Any]],
    perspective: chess.Color,
) -> int | None:
    """Material loss in the engine's two-ply reply line, relative to pre-move."""
    if not after_lines or len(after_lines[0].get("pv_uci", [])) < 2:
        return None
    position = board_before.copy(stack=False)
    initial = material_balance_cp(position, perspective)
    if not position.is_legal(played_move):
        return None
    position.push(played_move)
    for token in after_lines[0]["pv_uci"][:2]:
        try:
            reply = chess.Move.from_uci(token)
        except ValueError:
            return None
        if not position.is_legal(reply):
            return None
        position.push(reply)
    return max(0, initial - material_balance_cp(position, perspective))


def _claimable_draws(board: chess.Board) -> list[str]:
    """Return claim options, including claims available after a legal next move."""
    claims = []
    if board.can_claim_threefold_repetition():
        claims.append("threefold_repetition")
    if board.can_claim_fifty_moves():
        claims.append("fifty_move_rule")
    return claims


def _terminal_record(
    board: chess.Board,
    perspective: chess.Color,
) -> dict[str, Any] | None:
    outcome = board.outcome(claim_draw=False)
    if outcome is None:
        return None
    termination = outcome.termination.name.lower()
    if termination == "checkmate":
        terminal_status = "checkmate"
    elif termination == "stalemate":
        terminal_status = "stalemate"
    else:
        terminal_status = "draw"
    return {
        "score": {
            "kind": "terminal",
            "terminal_status": terminal_status,
            "termination": termination,
            "winner": (
                chess.COLOR_NAMES[outcome.winner]
                if outcome.winner is not None else None
            ),
            "perspective": chess.COLOR_NAMES[perspective],
        },
        "depth": 0,
        "seldepth": None,
        "nodes": 0,
        "time_seconds": 0.0,
        "nps": None,
        "lines": [],
        "terminal": True,
        "claimable_draws": [],
        "stability": {"status": "not_applicable"},
    }


def _line_record(
    info: dict[str, Any],
    board: chess.Board,
    perspective: chess.Color,
    rank: int,
) -> dict[str, Any]:
    pv = list(info.get("pv", []))
    san_line: list[str] = []
    replay = board.copy(stack=False)
    for move in pv:
        if not replay.is_legal(move):
            break
        san_line.append(replay.san(move))
        replay.push(move)
    return {
        "rank": rank,
        "score": score_to_record(info.get("score"), perspective),
        "depth": info.get("depth"),
        "seldepth": info.get("seldepth"),
        "nodes": info.get("nodes"),
        "time_seconds": info.get("time"),
        "pv_uci": [move.uci() for move in pv],
        "pv_san": san_line,
    }


def _analyse_raw(
    engine: chess.engine.SimpleEngine,
    board: chess.Board,
    depth: int,
    multipv: int,
) -> tuple[list[dict[str, Any]], int, str | None]:
    try:
        result = engine.analyse(
            board,
            chess.engine.Limit(depth=depth),
            multipv=multipv,
        )
        actual_multipv = multipv
        fallback_reason = None
    except chess.engine.EngineError as exc:
        if multipv <= 1:
            raise
        result = engine.analyse(
            board,
            chess.engine.Limit(depth=depth),
            multipv=1,
        )
        actual_multipv = 1
        fallback_reason = f"MultiPV {multipv} unsupported; used 1: {exc}"

    infos = result if isinstance(result, list) else [result]
    return infos, actual_multipv, fallback_reason


def analyse_snapshot(
    engine: chess.engine.SimpleEngine,
    board: chess.Board,
    perspective: chess.Color,
    depth: int,
    multipv: int,
    stability_depth_offset: int = 0,
    max_score_drift_cp: int = 150,
) -> dict[str, Any]:
    terminal = _terminal_record(board, perspective)
    if terminal is not None:
        return terminal

    infos, actual_multipv, fallback_reason = _analyse_raw(
        engine, board, depth, multipv
    )
    lines = [
        _line_record(info, board, perspective, index)
        for index, info in enumerate(infos, start=1)
    ]
    if not lines:
        raise RuntimeError("UCI engine returned no principal variation")
    primary = lines[0]
    snapshot: dict[str, Any] = {
        "score": primary["score"],
        "depth": primary.get("depth"),
        "seldepth": primary.get("seldepth"),
        "nodes": primary.get("nodes"),
        "time_seconds": primary.get("time_seconds"),
        "nps": (
            int(primary["nodes"] / primary["time_seconds"])
            if isinstance(primary.get("nodes"), int)
            and isinstance(primary.get("time_seconds"), (int, float))
            and primary["time_seconds"] > 0 else None
        ),
        "lines": lines,
        "terminal": False,
        "claimable_draws": _claimable_draws(board),
        "multipv_requested": multipv,
        "multipv_used": actual_multipv,
        "multipv_fallback_reason": fallback_reason,
    }

    if stability_depth_offset <= 0:
        snapshot["stability"] = {"status": "not_checked"}
        return snapshot

    verification_infos, _, verification_fallback = _analyse_raw(
        engine, board, depth + stability_depth_offset, 1
    )
    verification = _line_record(verification_infos[0], board, perspective, 1)
    base_score = primary["score"]
    verify_score = verification["score"]
    drift = None
    if base_score.get("kind") == verify_score.get("kind") == "cp":
        drift = abs(base_score["value_cp"] - verify_score["value_cp"])
    base_move = primary["pv_uci"][0] if primary["pv_uci"] else None
    verify_move = verification["pv_uci"][0] if verification["pv_uci"] else None
    best_move_changed = base_move != verify_move
    unstable = (
        (drift is not None and drift > max_score_drift_cp)
        or (base_score.get("kind") != verify_score.get("kind"))
    )
    snapshot["stability"] = {
        "status": "unstable" if unstable else "stable",
        "verification_depth": verification.get("depth"),
        "score_drift_cp": drift,
        "best_move_changed": best_move_changed,
        "base_best_move_uci": base_move,
        "verification_best_move_uci": verify_move,
        "verification_fallback_reason": verification_fallback,
        "limit_note": "Best-move change alone is recorded but is not sufficient to label a score unstable.",
    }
    return snapshot


def _analysis_quality(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    before_depth = before.get("depth")
    after_depth = after.get("depth")
    before_kind = (before.get("score") or {}).get("kind")
    after_kind = (after.get("score") or {}).get("kind")
    before_stability = before.get("stability", {}).get("status", "not_checked")
    after_stability = after.get("stability", {}).get("status", "not_checked")

    # A verified unstable search must not be hidden by a simultaneous score-kind
    # mismatch. Mate/CP transitions are handled by a separate non-CP path below.
    if "unstable" in {before_stability, after_stability}:
        status = "unstable"
    elif before.get("terminal") or after.get("terminal"):
        status = "incomparable"
    elif not isinstance(before_depth, int) or not isinstance(after_depth, int):
        status = "incomparable"
    elif before_depth != after_depth:
        status = "incomparable"
    elif before_kind != after_kind:
        status = "incomparable"
    elif before_stability == after_stability == "stable":
        status = "stable"
    else:
        # One stable snapshot does not establish stability for the before/after pair.
        status = "not_checked"

    return {
        "status": status,
        "before_depth": before_depth,
        "after_depth": after_depth,
        "depths_match": before_depth == after_depth,
        "score_kinds_match": before_kind == after_kind,
        "stability_checked": (
            before_stability != "not_checked"
            and after_stability != "not_checked"
        ),
        "before_stability": before_stability,
        "after_stability": after_stability,
    }


def _severity(
    cp_loss: int | None,
    thresholds: dict[str, int],
    quality_status: str,
) -> str:
    if quality_status in {"incomparable", "unstable"}:
        return "not_comparable"
    if cp_loss is None or cp_loss < thresholds["review"]:
        return "below_review"
    if cp_loss >= thresholds["severe"]:
        return "severe"
    if cp_loss >= thresholds["major"]:
        return "major"
    return "review"


def _cp_loss_is_comparable(move: dict[str, Any]) -> bool:
    quality = move.get("analysis_quality") or {}
    before = move.get("score_before") or {}
    after = move.get("score_after") or {}
    loss = move.get("cp_loss")
    return (
        quality.get("status") in {"stable", "not_checked"}
        and quality.get("depths_match") is True
        and before.get("kind") == "cp"
        and after.get("kind") == "cp"
        and isinstance(loss, int)
        and not isinstance(loss, bool)
        and loss >= 0
    )


def _mate_transition_is_comparable(move: dict[str, Any]) -> bool:
    """Mate transitions are compared as mate events, never as centipawns."""
    quality = move.get("analysis_quality") or {}
    before_analysis = move.get("analysis_before") or {}
    after_analysis = move.get("analysis_after") or {}
    before_stability = (before_analysis.get("stability") or {}).get(
        "status", quality.get("before_stability", "not_checked")
    )
    after_stability = (after_analysis.get("stability") or {}).get(
        "status", quality.get("after_stability", "not_checked")
    )
    return (
        quality.get("depths_match") is True
        and quality.get("status") != "unstable"
        and before_stability != "unstable"
        and after_stability != "unstable"
        and not before_analysis.get("terminal")
        and not after_analysis.get("terminal")
    )


def _confidence_for_candidate(
    evidence: list[dict[str, Any]],
    kind: str,
    loss_total: int,
    cumulative_target_cp: int,
    net_drop_cp: int | None = None,
) -> dict[str, Any]:
    """Confidence reflects evidence count, search quality, and persistence."""
    count = len(evidence)
    statuses = []
    for item in evidence:
        quality = item.get("analysis_quality") or {}
        before_stability = quality.get(
            "before_stability",
            ((item.get("analysis_before") or {}).get("stability") or {}).get("status", "not_checked"),
        )
        after_stability = quality.get(
            "after_stability",
            ((item.get("analysis_after") or {}).get("stability") or {}).get("status", "not_checked"),
        )
        if quality.get("status") == "unstable" or "unstable" in {before_stability, after_stability}:
            statuses.append("unstable")
        elif quality.get("status") in {"stable", "incomparable"} and before_stability == after_stability == "stable":
            statuses.append("stable")
        elif quality.get("status") in {"not_checked", "incomparable"} and before_stability == after_stability == "not_checked":
            statuses.append("not_checked")
        else:
            statuses.append("partial")

    stable_count = sum(status == "stable" for status in statuses)
    unchecked_count = sum(status == "not_checked" for status in statuses)
    partial_count = sum(status == "partial" for status in statuses)
    quality_count = stable_count + unchecked_count
    all_verified_stable = count > 0 and stable_count == count

    score = 0.25
    count_bonus = min(0.22, max(0, count - 1) * 0.07)
    score += count_bonus

    if count and stable_count == count:
        quality_bonus = 0.25
    elif quality_count == count and stable_count:
        quality_bonus = 0.18
    elif quality_count == count:
        quality_bonus = 0.10
    elif stable_count and not partial_count:
        quality_bonus = 0.08
    else:
        quality_bonus = 0.0
    score += quality_bonus

    loss_ratio = min(1.0, loss_total / max(1, cumulative_target_cp))
    loss_bonus = 0.15 * loss_ratio
    score += loss_bonus

    if kind == "progressive":
        persistence_bonus = 0.18
    elif kind in {"advantage_to_draw_or_worse", "advantage_to_loss"}:
        persistence_bonus = 0.08
    else:
        persistence_bonus = 0.05
    score += persistence_bonus

    net_drop_bonus = 0.0
    if net_drop_cp is not None and kind == "progressive":
        net_drop_bonus = 0.10 if net_drop_cp >= 100 else 0.05 if net_drop_cp >= 50 else 0.0
        score += net_drop_bonus

    score = round(min(0.95, score), 3)
    # High confidence requires all constituent evaluations to have passed an
    # explicit deeper stability check and at least four independent decisions.
    if score >= 0.80 and all_verified_stable and count >= 4:
        label = "high"
    elif score >= 0.50:
        label = "medium"
    else:
        label = "low"

    return {
        "label": label,
        "score": score,
        "factors": {
            "evidence_count": count,
            "stable_analysis_count": stable_count,
            "not_checked_analysis_count": unchecked_count,
            "partial_stability_analysis_count": partial_count,
            "cumulative_cp_loss": loss_total,
            "cumulative_target_cp": cumulative_target_cp,
            "net_position_drop_cp": net_drop_cp,
            "evidence_count_bonus": round(count_bonus, 3),
            "analysis_quality_bonus": quality_bonus,
            "loss_magnitude_bonus": round(loss_bonus, 3),
            "persistence_bonus": persistence_bonus,
            "net_drop_bonus": net_drop_bonus,
            "high_confidence_requires_verified_stability": True,
        },
        "limitation": (
            "Confidence rates the strength of the recorded pattern, not the certainty "
            "of a causal engine-code diagnosis."
        ),
    }


def _make_collapse_candidate(
    kind: str,
    evidence: list[dict[str, Any]],
    trigger: str,
    cumulative_target_cp: int,
    net_drop_cp: int | None = None,
) -> dict[str, Any]:
    plies = [item.get("ply") for item in evidence]
    losses = [
        item.get("cp_loss") for item in evidence
        if isinstance(item.get("cp_loss"), int) and not isinstance(item.get("cp_loss"), bool)
    ]
    loss_total = sum(losses)
    confidence = _confidence_for_candidate(
        evidence,
        kind,
        loss_total,
        cumulative_target_cp,
        net_drop_cp,
    )
    return {
        "kind": kind,
        "start_ply": plies[0],
        "end_ply": plies[-1],
        "evidence_plies": plies,
        "evidence_count": len(evidence),
        "cp_loss_sum": loss_total if losses else None,
        "net_position_drop_cp": net_drop_cp,
        "trigger": trigger,
        "confidence": confidence["label"],
        "confidence_score": confidence["score"],
        "confidence_factors": confidence["factors"],
        "confidence_limitation": confidence["limitation"],
    }


def detect_collapse(
    moves: list[dict[str, Any]],
    color: chess.Color,
    thresholds: dict[str, int] | None = None,
    window: int = 3,
    min_events: int = 2,
    cumulative_window: int = 4,
    cumulative_min_events: int = 2,
    cumulative_min_loss_cp: int = 20,
    cumulative_total_cp: int = 120,
    cumulative_min_net_drop_cp: int = 50,
) -> dict[str, Any]:
    """Detect isolated shocks, advantage transitions, and sustained cumulative decline.

    The cumulative path deliberately accepts losses below the ordinary 100 CP
    review threshold, but requires multiple independent decisions, a minimum
    accumulated loss, and a net deterioration in the same player's evaluation.
    """
    limits = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        limits.update(thresholds)
    if window < 1 or min_events < 1 or min_events > window:
        raise ValueError("window and min_events must satisfy 1 <= min_events <= window")
    if cumulative_window < 2 or cumulative_min_events < 2 or cumulative_min_events > cumulative_window:
        raise ValueError("cumulative settings must satisfy 2 <= min_events <= window")
    if cumulative_min_loss_cp < 1 or cumulative_total_cp < 1 or cumulative_min_net_drop_cp < 0:
        raise ValueError("cumulative loss thresholds are invalid")

    side = chess.COLOR_NAMES[color]
    own_moves = [move for move in moves if move.get("side") == side]
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()

    def add_candidate(candidate: dict[str, Any]) -> None:
        identity = (
            candidate.get("kind"),
            candidate.get("start_ply"),
            candidate.get("end_ply"),
            candidate.get("trigger"),
        )
        if identity not in seen:
            seen.add(identity)
            candidates.append(candidate)

    # First, register discrete transitions and genuinely severe one-move shocks.
    for move in own_moves:
        loss = move.get("cp_loss")
        transition = move.get("score_transition")
        mate_transition = move.get("mate_transition")
        cp_usable = _cp_loss_is_comparable(move)

        if cp_usable and transition == "advantage_to_disadvantage":
            add_candidate(_make_collapse_candidate(
                "advantage_to_loss",
                [move],
                "advantage_to_disadvantage",
                cumulative_total_cp,
            ))
        elif cp_usable and transition == "advantage_to_draw_or_worse":
            add_candidate(_make_collapse_candidate(
                "advantage_to_draw_or_worse",
                [move],
                "advantage_to_draw_or_worse",
                cumulative_total_cp,
            ))
        elif cp_usable and isinstance(loss, int) and loss >= limits["severe"]:
            add_candidate(_make_collapse_candidate(
                "single_shock",
                [move],
                "severe_cp_loss",
                cumulative_total_cp,
            ))

        elif (
            _mate_transition_is_comparable(move)
            and mate_transition in {
                "winning_mate_to_losing_mate",
                "winning_mate_no_longer_proven",
                "winning_mate_lost_or_changed",
                "allowed_forced_mate",
            }
        ):
            add_candidate(_make_collapse_candidate(
                "mate_transition",
                [move],
                mate_transition,
                cumulative_total_cp,
            ))

    # Preserve the original high-threshold repeated-loss path.
    for index in range(len(own_moves)):
        group = own_moves[index:index + window]
        qualifying = [
            item for item in group
            if _cp_loss_is_comparable(item)
            and item["cp_loss"] >= limits["review"]
        ]
        if len(qualifying) >= min_events:
            loss_sum = sum(item["cp_loss"] for item in qualifying)
            if loss_sum >= limits["major"]:
                first_before = (qualifying[0].get("score_before") or {}).get("value_cp")
                last_after = (qualifying[-1].get("score_after") or {}).get("value_cp")
                net_drop = (
                    first_before - last_after
                    if isinstance(first_before, int) and isinstance(last_after, int)
                    else None
                )
                add_candidate(_make_collapse_candidate(
                    "progressive",
                    qualifying,
                    "repeated_significant_move_losses",
                    cumulative_total_cp,
                    net_drop,
                ))

    # New cumulative path: three or more smaller errors can form a collapse
    # even when none reaches the 100 CP per-move review threshold.
    for index in range(len(own_moves)):
        group = own_moves[index:index + cumulative_window]
        qualifying = [
            item for item in group
            if _cp_loss_is_comparable(item)
            and cumulative_min_loss_cp <= item["cp_loss"] < limits["review"]
        ]
        if len(qualifying) < cumulative_min_events:
            continue
        loss_sum = sum(item["cp_loss"] for item in qualifying)
        if loss_sum < cumulative_total_cp:
            continue

        first_before = (qualifying[0].get("score_before") or {}).get("value_cp")
        last_after = (qualifying[-1].get("score_after") or {}).get("value_cp")
        net_drop = (
            first_before - last_after
            if isinstance(first_before, int) and isinstance(last_after, int)
            else None
        )
        if net_drop is None or net_drop < cumulative_min_net_drop_cp:
            continue

        add_candidate(_make_collapse_candidate(
            "progressive",
            qualifying,
            "cumulative_subthreshold_losses",
            cumulative_total_cp,
            net_drop,
        ))

    if not candidates:
        return {
            "detected": False,
            "side": side,
            "first_deterioration_ply": None,
            "confidence": "none",
            "candidates_considered": 0,
            "reason": (
                "No reliable collapse pattern met the configured evidence thresholds. "
                "A single non-severe loss, sub-threshold noise, or unstable/incomparable "
                "searches are not promoted to a progressive collapse."
            ),
        }

    priority = {
        "advantage_to_loss": 0,
        "advantage_to_draw_or_worse": 1,
        "mate_transition": 2,
        "single_shock": 3,
        "progressive": 4,
    }
    candidates.sort(key=lambda item: (
        item["start_ply"] if isinstance(item.get("start_ply"), int) else 10**9,
        priority.get(item.get("kind"), 99),
        -item.get("evidence_count", 0),
        -item.get("confidence_score", 0.0),
    ))
    first = candidates[0]
    return {
        "detected": True,
        "side": side,
        "first_deterioration_ply": first["start_ply"],
        "kind": first["kind"],
        "end_ply": first["end_ply"],
        "evidence_plies": first["evidence_plies"],
        "evidence_count": first["evidence_count"],
        "cp_loss_sum": first["cp_loss_sum"],
        "net_position_drop_cp": first["net_position_drop_cp"],
        "trigger": first["trigger"],
        "confidence": first["confidence"],
        "confidence_score": first["confidence_score"],
        "confidence_factors": first["confidence_factors"],
        "confidence_limitation": first["confidence_limitation"],
        "additional_candidates": candidates[1:],
        "limitation": (
            "The detector identifies a statistically inspectable pattern in evaluation "
            "records; it does not prove the cause lies in a particular engine function."
        ),
    }


def iter_pgn_games(path: Path, max_games: int = 0) -> Iterator[tuple[int, chess.pgn.Game]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        index = 0
        while True:
            game = chess.pgn.read_game(handle)
            if game is None:
                break
            index += 1
            yield index, game
            if max_games and index >= max_games:
                break


def _git_head_sha() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        value = result.stdout.strip()
        return value if len(value) == 40 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _engine_command(raw: str | None) -> list[str]:
    if raw:
        command = shlex.split(raw)
        if not command:
            raise ValueError("--engine-cmd did not contain an executable")
        return command
    return [sys.executable, str(ROOT / "engine.py")]


def _configure_engine(
    engine: chess.engine.SimpleEngine,
    threads: int,
    hash_mb: int,
) -> dict[str, Any]:
    requested = {"Threads": threads, "Hash": hash_mb}
    available = getattr(engine, "options", {})
    applied = {
        name: value for name, value in requested.items()
        if name in available
    }
    if applied:
        engine.configure(applied)
    return {
        "requested": requested,
        "applied": applied,
        "unsupported": sorted(set(requested) - set(applied)),
    }


def _write_atomic_text(content: str, path: Path) -> None:
    """Atomically replace one file using a unique temporary sibling.

    Concurrent writers do not share temporary files. They still race for the
    destination: the last successful os.replace wins; no locking or ordering
    guarantee is provided.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=str(path.parent),
        )
        temporary = Path(temporary_name)
        try:
            stream = os.fdopen(descriptor, "w", encoding="utf-8", newline="\n")
        except Exception:
            os.close(descriptor)
            raise
        with stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # Preserve the primary write/replace exception. The path is
                # unique and will remain visible for manual cleanup if needed.
                pass


def _write_json_atomic(report: dict[str, Any], path: Path) -> None:
    content = json.dumps(
        report, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    _write_atomic_text(content, path)


def _write_markdown(report: dict[str, Any], path: Path) -> None:
    rows = [
        "# PyChess loss-regression analysis",
        "",
        f"- Status: {report.get('status')}",
        f"- Generated: {report.get('generated_at_utc')}",
        f"- PGN: {report.get('input', {}).get('path')}",
        f"- Engine: {report.get('engine', {}).get('id', {})}",
        f"- PyChess checkout commit: {report.get('pychess_checkout_commit_sha') or 'unknown'}",
        f"- Engine source commit: {report.get('engine_source_commit_sha') or 'not declared for external UCI engine'}",
        f"- Games analyzed: {report.get('summary', {}).get('games_analyzed', 0)}",
        f"- Plies analyzed: {report.get('summary', {}).get('plies_analyzed', 0)}",
        "",
        "## First collapse candidates",
        "",
        "| Game | Side | First deterioration ply | End ply | Pattern | Evidence | Confidence | Score |",
        "|---|---|---:|---:|---|---:|---|---:|",
    ]
    collapse_count = 0
    for game in report.get("games", []):
        for side in ("white", "black"):
            item = (game.get("collapse") or {}).get(side)
            if item and item.get("detected"):
                collapse_count += 1
                rows.append(
                    f"| {game.get('game_id')} | {side} | "
                    f"{item.get('first_deterioration_ply')} | {item.get('end_ply')} | "
                    f"{item.get('kind')} | {item.get('evidence_count')} | "
                    f"{item.get('confidence')} | {item.get('confidence_score')} |"
                )
    if not collapse_count:
        rows.append("| — | — | — | No configured pattern found | — |")

    rows.extend([
        "",
        "## Critical move records",
        "",
        "| Game | Ply | Side | Move | Best move | CP loss | Measurement | Before → after | Classification |",
        "|---|---:|---|---|---|---:|---|---|---|",
    ])
    critical_count = 0
    for game in report.get("games", []):
        for move in game.get("moves", []):
            loss = move.get("cp_loss")
            if not isinstance(loss, int) or loss < report["configuration"]["thresholds"]["review"]:
                continue
            critical_count += 1
            before = move.get("score_before", {})
            after = move.get("score_after", {})
            before_text = (
                str(before.get("value_cp")) if before.get("kind") == "cp"
                else f"mate {before.get('value')}" if before.get("kind") == "mate"
                else before.get("terminal_status", before.get("kind", "?"))
            )
            after_text = (
                str(after.get("value_cp")) if after.get("kind") == "cp"
                else f"mate {after.get('value')}" if after.get("kind") == "mate"
                else after.get("terminal_status", after.get("kind", "?"))
            )
            classification = (move.get("classification") or {}).get("category", "unknown")
            rows.append(
                f"| {game.get('game_id')} | {move.get('ply')} | {move.get('side')} | "
                f"{move.get('played_move_uci')} | {move.get('best_move_uci') or '—'} | "
                f"{loss} | {move.get('analysis_quality', {}).get('status')} | "
                f"{before_text} → {after_text} | {classification} |"
            )
    if not critical_count:
        rows.append("| — | — | — | — | — | — | — | No CP loss over threshold |")

    rows.extend([
        "",
        "## Interpretation limits",
        "",
        "- CP loss is calculated only when both evaluations are centipawn scores from the same mover perspective.",
        "- Mate and terminal outcomes remain separate and are not mapped to arbitrary CP values.",
        "- Different achieved depths, score kinds, or unstable verification searches are flagged rather than treated as directly comparable.",
        "- The collapse detector is a review heuristic. A classified move is not proof of a specific engine-code defect.",
        "- No engine strength, Elo, SPRT, or Stockfish comparison is established by this PGN analysis.",
        "",
    ])
    _write_atomic_text("\n".join(rows), path)


def _normalise_player_identity(value: Any) -> str:
    """Canonical comparison key for exact PGN player-name identity."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).casefold()


def _analyze_one_game(
    engine: chess.engine.SimpleEngine,
    game: chess.pgn.Game,
    index: int,
    source_name: str,
    args: argparse.Namespace,
) -> dict[str, Any]:
    headers = dict(game.headers)
    game_id = (
        headers.get("GameId")
        or headers.get("Site")
        or f"{source_name}:{index}"
    )
    record: dict[str, Any] = {
        "game_index": index,
        "game_id": str(game_id),
        "headers": headers,
        "result": headers.get("Result", "*"),
        "event": headers.get("Event"),
        "white": headers.get("White"),
        "black": headers.get("Black"),
        "focus_player_side": None,
        "start_fen": game.board().fen(en_passant="fen"),
        "status": "running",
        "parse_errors": [str(error) for error in game.errors],
        "moves": [],
        "collapse": {},
    }
    if game.errors:
        record["status"] = "invalid_pgn"
        record["error"] = "PGN parser reported one or more errors; game was not analyzed."
        return record

    variant = headers.get("Variant", "Standard").strip().casefold()
    if variant not in {"standard", "chess"}:
        record["status"] = "unsupported_variant"
        record["error"] = f"Unsupported PGN variant: {headers.get('Variant')}"
        return record

    focus_filter_applied = args.focus_player is not None
    focus_player_key = _normalise_player_identity(args.focus_player)
    focus_matches = [
        color
        for color, header_name in (
            (chess.WHITE, headers.get("White")),
            (chess.BLACK, headers.get("Black")),
        )
        if focus_filter_applied
        and focus_player_key
        and _normalise_player_identity(header_name) == focus_player_key
    ]
    if len(focus_matches) > 1:
        record["status"] = "invalid_player_identity"
        record["error"] = (
            f"Focus player {args.focus_player!r} matches both PGN player headers; "
            "the game cannot be isolated unambiguously."
        )
        return record
    focus_color = focus_matches[0] if focus_matches else None
    record["focus_player_side"] = (
        chess.COLOR_NAMES[focus_color] if focus_color is not None else None
    )

    board = game.board()
    mainline = list(game.mainline_moves())
    move_limit = args.max_plies if args.max_plies > 0 else len(mainline)
    for offset, move in enumerate(mainline[:move_limit], start=1):
        if board.is_game_over(claim_draw=False):
            record["status"] = "invalid_game"
            record["error"] = f"PGN continues after a terminal position at ply {offset}."
            break
        if not board.is_legal(move):
            record["status"] = "invalid_game"
            record["error"] = f"Illegal move at ply {offset}: {move.uci()}"
            break

        mover = board.turn
        side = chess.COLOR_NAMES[mover]
        before_fen = board.fen(en_passant="fen")
        san = board.san(move)
        played_facts = move_facts(board, move)
        before = analyse_snapshot(
            engine, board, mover, args.depth, args.multipv,
            args.stability_depth_offset, args.max_score_drift_cp,
        )
        # Preserve the full PGN stack: UCI analysis and draw-claim
        # detection need repetition history, not just the resulting FEN.
        board_after = board.copy(stack=True)
        board_after.push(move)
        after_fen = board_after.fen(en_passant="fen")
        after = analyse_snapshot(
            engine, board_after, mover, args.depth, args.multipv,
            args.stability_depth_offset, args.max_score_drift_cp,
        )
        best_move = (
            chess.Move.from_uci(before["lines"][0]["pv_uci"][0])
            if before.get("lines") and before["lines"][0].get("pv_uci")
            else None
        )
        best_reply = (
            chess.Move.from_uci(after["lines"][0]["pv_uci"][0])
            if after.get("lines") and after["lines"][0].get("pv_uci")
            else None
        )
        best_reply_facts = move_facts(board_after, best_reply)
        comparison = compare_scores(before["score"], after["score"])
        quality = _analysis_quality(before, after)

        move_record: dict[str, Any] = {
            "ply": offset,
            "fullmove_number": board.fullmove_number,
            "side": side,
            "player": headers.get("White" if mover else "Black"),
            "played_move_uci": move.uci(),
            "played_move_san": san,
            "fen_before": before_fen,
            "fen_after": after_fen,
            "played_move_facts": played_facts,
            "best_move_uci": best_move.uci() if best_move else None,
            "best_move_facts": move_facts(board, best_move),
            "best_reply_facts": best_reply_facts,
            "best_lines_before": before.get("lines", []),
            "best_lines_after": after.get("lines", []),
            "analysis_before": before,
            "analysis_after": after,
            "score_before": before["score"],
            "score_after": after["score"],
            "score_perspective": side,
            "claimable_draws_before": before.get("claimable_draws", []),
            "claimable_draws_after": after.get("claimable_draws", []),
            "analysis_quality": quality,
            **comparison,
            "severity": _severity(
                comparison.get("cp_loss"),
                args.thresholds,
                quality.get("status", "incomparable"),
            ),
            "pv_material_loss_cp_after_two_plies": _pv_material_loss_after_two_plies(
                board, move, after.get("lines", []), mover
            ),
            "is_focus_player": (
                None if not focus_filter_applied else mover == focus_color
            ),
        }
        move_record["classification"] = classify_move(move_record, args.thresholds)
        record["moves"].append(move_record)
        board.push(move)

    if record["status"] == "running":
        record["status"] = "ply_limit_reached" if args.max_plies and len(mainline) > args.max_plies else "completed"

    for color in (chess.WHITE, chess.BLACK):
        if focus_filter_applied and color != focus_color:
            continue
        record["collapse"][chess.COLOR_NAMES[color]] = detect_collapse(
            record["moves"],
            color,
            args.thresholds,
            window=args.collapse_window,
            min_events=args.collapse_min_events,
            cumulative_window=args.collapse_cumulative_window,
            cumulative_min_events=args.collapse_cumulative_min_events,
            cumulative_min_loss_cp=args.collapse_cumulative_min_loss_cp,
            cumulative_total_cp=args.collapse_cumulative_total_cp,
            cumulative_min_net_drop_cp=args.collapse_cumulative_min_net_drop_cp,
        )
    record["final_fen"] = board.fen(en_passant="fen")
    return record


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pgn", required=True, type=Path, help="Input PGN file")
    parser.add_argument(
        "--output", type=Path, default=Path("artifacts/loss-regression-analysis.json"),
        help="Output JSON report; a matching Markdown report is written beside it",
    )
    parser.add_argument("--engine-cmd", help="UCI command; defaults to this checkout's engine.py")
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--multipv", type=int, default=2)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--hash-mb", type=int, default=32)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--max-games", type=int, default=10, help="Bounded by default; 0 means all games")
    parser.add_argument("--max-plies", type=int, default=0, help="0 means full games")
    parser.add_argument(
        "--focus-player",
        help="Optional exact player-name identity (case-insensitive, surrounding whitespace ignored)",
    )
    parser.add_argument("--threshold-review", type=int, default=100)
    parser.add_argument("--threshold-major", type=int, default=200)
    parser.add_argument("--threshold-severe", type=int, default=400)
    parser.add_argument("--collapse-window", type=int, default=3)
    parser.add_argument("--collapse-min-events", type=int, default=2)
    parser.add_argument("--collapse-cumulative-window", type=int, default=4)
    parser.add_argument("--collapse-cumulative-min-events", type=int, default=2)
    parser.add_argument("--collapse-cumulative-min-loss-cp", type=int, default=20)
    parser.add_argument("--collapse-cumulative-total-cp", type=int, default=120)
    parser.add_argument("--collapse-cumulative-min-net-drop-cp", type=int, default=50)
    parser.add_argument("--stability-depth-offset", type=int, default=0, help="Optional extra verification search; 0 disables it")
    parser.add_argument("--max-score-drift-cp", type=int, default=150)
    args = parser.parse_args()

    if not args.pgn.is_file():
        parser.error(f"PGN file does not exist: {args.pgn}")
    if args.output.suffix.lower() == ".md":
        parser.error(
            "--output must be a JSON path; the Markdown report is written to its .md sibling"
        )
    input_path = args.pgn.expanduser().resolve()
    output_json_path = args.output.expanduser().resolve()
    output_markdown_path = args.output.with_suffix(".md").expanduser().resolve()
    if output_json_path == output_markdown_path:
        parser.error("JSON and Markdown output paths must be distinct")
    if input_path in {output_json_path, output_markdown_path}:
        parser.error("output paths cannot overwrite the --pgn input file")
    if args.focus_player is not None:
        args.focus_player = args.focus_player.strip()
        if not args.focus_player:
            parser.error("--focus-player cannot be empty or whitespace only")
    if not 1 <= args.depth <= 64:
        parser.error("--depth must be in [1, 64]")
    if not 1 <= args.multipv <= 8:
        parser.error("--multipv must be in [1, 8]")
    if not 1 <= args.threads <= 64 or not 1 <= args.hash_mb <= 4096:
        parser.error("--threads must be in [1, 64] and --hash-mb in [1, 4096]")
    if args.timeout_seconds <= 0 or args.timeout_seconds > 3600:
        parser.error("--timeout-seconds must be in (0, 3600]")
    if args.max_games < 0 or args.max_plies < 0:
        parser.error("--max-games and --max-plies cannot be negative")
    if args.stability_depth_offset < 0 or args.stability_depth_offset > 8:
        parser.error("--stability-depth-offset must be in [0, 8]")
    if args.collapse_window < 1 or args.collapse_window > 20:
        parser.error("--collapse-window must be in [1, 20]")
    if not 1 <= args.collapse_min_events <= args.collapse_window:
        parser.error("--collapse-min-events must be within the collapse window")
    if not 2 <= args.collapse_cumulative_window <= 20:
        parser.error("--collapse-cumulative-window must be in [2, 20]")
    if not 2 <= args.collapse_cumulative_min_events <= args.collapse_cumulative_window:
        parser.error("--collapse-cumulative-min-events must be within the cumulative window")
    if args.collapse_cumulative_min_loss_cp < 1 or args.collapse_cumulative_total_cp < 1:
        parser.error("cumulative CP thresholds must be positive")
    if args.collapse_cumulative_min_net_drop_cp < 0:
        parser.error("--collapse-cumulative-min-net-drop-cp cannot be negative")
    args.thresholds = {
        "review": args.threshold_review,
        "major": args.threshold_major,
        "severe": args.threshold_severe,
    }
    if not (0 < args.threshold_review <= args.threshold_major <= args.threshold_severe):
        parser.error("thresholds must satisfy 0 < review <= major <= severe")
    if args.max_score_drift_cp < 0:
        parser.error("--max-score-drift-cp cannot be negative")
    return args


def main() -> int:
    args = parse_args()
    output_json = args.output
    output_md = args.output.with_suffix(".md")
    command = _engine_command(args.engine_cmd)
    source_bytes = args.pgn.read_bytes()
    checkout_sha = _git_head_sha()
    report: dict[str, Any] = {
        "schema_version": 2,
        "status": "running",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": "abac332211-droid/PyChess",
        "pychess_checkout_commit_sha": checkout_sha,
        "engine_source_commit_sha": checkout_sha if args.engine_cmd is None else None,
        "input": {
            "path": str(args.pgn),
            "sha256": hashlib.sha256(source_bytes).hexdigest(),
            "size_bytes": len(source_bytes),
        },
        "configuration": {
            "engine_command": command,
            "depth": args.depth,
            "multipv": args.multipv,
            "threads": args.threads,
            "hash_mb": args.hash_mb,
            "max_games": args.max_games,
            "max_plies": args.max_plies,
            "focus_player": args.focus_player,
            "focus_filter_applied": args.focus_player is not None,
            "focus_match_policy": "trimmed_casefold_exact",
            "thresholds": args.thresholds,
            "collapse_window": args.collapse_window,
            "collapse_min_events": args.collapse_min_events,
            "collapse_cumulative_window": args.collapse_cumulative_window,
            "collapse_cumulative_min_events": args.collapse_cumulative_min_events,
            "collapse_cumulative_min_loss_cp": args.collapse_cumulative_min_loss_cp,
            "collapse_cumulative_total_cp": args.collapse_cumulative_total_cp,
            "collapse_cumulative_min_net_drop_cp": args.collapse_cumulative_min_net_drop_cp,
            "stability_depth_offset": args.stability_depth_offset,
            "max_score_drift_cp": args.max_score_drift_cp,
            "score_perspective": "player who made the move",
            "note": "Hash tables persist within the single analysis process; this tool is not a tournament-strength measurement.",
        },
        "engine": {"command": command, "id": {}, "options": {}},
        "games": [],
        "summary": {
            "games_seen": 0,
            "games_analyzed": 0,
            "games_invalid": 0,
            "plies_analyzed": 0,
            "critical_moves": 0,
            "cp_loss_observations": 0,
            "collapse_candidates": 0,
            "focus_player_games_matched": 0,
        },
        "errors": [],
    }

    engine: chess.engine.SimpleEngine | None = None
    max_limit_reached = False
    try:
        engine = chess.engine.SimpleEngine.popen_uci(
            command,
            timeout=args.timeout_seconds,
        )
        engine_configuration = _configure_engine(engine, args.threads, args.hash_mb)
        engine.ping()
        report["engine"] = {
            "command": command,
            "id": dict(engine.id),
            "options": engine_configuration,
        }

        for index, game in iter_pgn_games(args.pgn, args.max_games):
            report["summary"]["games_seen"] += 1
            game_record = _analyze_one_game(
                engine, game, index, args.pgn.name, args
            )
            report["games"].append(game_record)
            if (
                args.focus_player is not None
                and game_record.get("focus_player_side") in {"white", "black"}
                and game_record["status"] in {"completed", "ply_limit_reached"}
            ):
                report["summary"]["focus_player_games_matched"] += 1
            if game_record["status"] in {"completed", "ply_limit_reached"}:
                report["summary"]["games_analyzed"] += 1
            else:
                report["summary"]["games_invalid"] += 1
                report["errors"].append({
                    "game_id": game_record.get("game_id"),
                    "status": game_record.get("status"),
                    "error": game_record.get("error"),
                    "parse_errors": game_record.get("parse_errors"),
                })
            report["summary"]["plies_analyzed"] += len(game_record.get("moves", []))
            report["summary"]["cp_loss_observations"] += sum(
                1 for move in game_record.get("moves", [])
                if isinstance(move.get("cp_loss"), int)
                and move["cp_loss"] >= args.thresholds["review"]
            )
            report["summary"]["critical_moves"] += sum(
                1 for move in game_record.get("moves", [])
                if _cp_loss_is_comparable(move)
                and move["cp_loss"] >= args.thresholds["review"]
            )
            report["summary"]["collapse_candidates"] += sum(
                1 for item in game_record.get("collapse", {}).values()
                if item.get("detected")
            )
            _write_json_atomic(report, output_json)
            _write_markdown(report, output_md)

        if args.max_games and report["summary"]["games_seen"] >= args.max_games:
            max_limit_reached = True
            report["errors"].append({
                "kind": "bounded_input",
                "message": "max-games cap was reached; full PGN coverage is not established.",
            })
        if report["summary"]["games_seen"] == 0:
            report["status"] = "failed"
            report["errors"].append({"kind": "input", "message": "No PGN games were found."})
        elif report["summary"]["games_invalid"] or max_limit_reached:
            report["status"] = "completed_with_limits_or_errors"
        else:
            report["status"] = "completed"
    except KeyboardInterrupt:
        report["status"] = "interrupted"
        report["errors"].append({"kind": "interruption", "message": "KeyboardInterrupt; completed-game checkpoints were preserved."})
    except Exception as exc:
        report["status"] = "failed"
        report["errors"].append({
            "kind": "analysis_failure",
            "type": type(exc).__name__,
            "message": str(exc),
        })
    finally:
        if engine is not None:
            try:
                engine.quit()
            except Exception as exc:
                report["errors"].append({
                    "kind": "engine_shutdown",
                    "type": type(exc).__name__,
                    "message": str(exc),
                })
        _write_json_atomic(report, output_json)
        _write_markdown(report, output_md)

    print(json.dumps({
        "status": report["status"],
        "output_json": str(output_json),
        "output_markdown": str(output_md),
        "summary": report["summary"],
        "errors": report["errors"],
    }, ensure_ascii=False))
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
