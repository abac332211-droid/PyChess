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
import shlex
import subprocess
import sys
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
    if before.get("terminal") or after.get("terminal"):
        status = "incomparable"
    elif not isinstance(before_depth, int) or not isinstance(after_depth, int):
        status = "incomparable"
    elif before_depth != after_depth:
        status = "incomparable"
    elif before_kind != after_kind:
        status = "incomparable"
    elif (
        before.get("stability", {}).get("status") == "unstable"
        or after.get("stability", {}).get("status") == "unstable"
    ):
        status = "unstable"
    else:
        status = "not_checked" if (
            before.get("stability", {}).get("status") == "not_checked"
            and after.get("stability", {}).get("status") == "not_checked"
        ) else "stable"
    return {
        "status": status,
        "before_depth": before_depth,
        "after_depth": after_depth,
        "depths_match": before_depth == after_depth,
        "score_kinds_match": before_kind == after_kind,
        "stability_checked": (
            before.get("stability", {}).get("status") != "not_checked"
            and after.get("stability", {}).get("status") != "not_checked"
        ),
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
    return (
        quality.get("status") in {"stable", "not_checked"}
        and quality.get("depths_match") is True
        and before.get("kind") == "cp"
        and after.get("kind") == "cp"
        and isinstance(move.get("cp_loss"), int)
    )


def detect_collapse(
    moves: list[dict[str, Any]],
    color: chess.Color,
    thresholds: dict[str, int] | None = None,
    window: int = 3,
    min_events: int = 2,
) -> dict[str, Any]:
    """Find the earliest severe shock or repeated loss for one player's turns."""
    limits = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        limits.update(thresholds)
    own_moves = [move for move in moves if move.get("side") == chess.COLOR_NAMES[color]]
    candidates: list[dict[str, Any]] = []

    for index, move in enumerate(own_moves):
        loss = move.get("cp_loss")
        transition = move.get("score_transition")
        mate_transition = move.get("mate_transition")

        quality = move.get("analysis_quality") or {}
        cp_usable = _cp_loss_is_comparable(move)
        mate_usable = (
            quality.get("depths_match") is True
            and quality.get("status") != "unstable"
            and mate_transition in {
                "winning_mate_to_losing_mate",
                "winning_mate_no_longer_proven",
                "allowed_forced_mate",
            }
        )
        if (
            (cp_usable and isinstance(loss, int) and loss >= limits["severe"])
            or (cp_usable and transition == "advantage_to_disadvantage")
            or mate_usable
        ):
            candidates.append({
                "kind": "single_shock",
                "start_ply": move.get("ply"),
                "end_ply": move.get("ply"),
                "evidence_plies": [move.get("ply")],
                "cp_loss_sum": loss,
                "trigger": transition or mate_transition or "severe_cp_loss",
            })
            continue

        group = own_moves[index:index + window]
        qualifying = [
            item for item in group
            if _cp_loss_is_comparable(item)
            and item["cp_loss"] >= limits["review"]
        ]
        if len(qualifying) >= min_events:
            loss_sum = sum(item["cp_loss"] for item in qualifying)
            if loss_sum >= limits["major"]:
                first = qualifying[0]
                candidates.append({
                    "kind": "progressive",
                    "start_ply": first.get("ply"),
                    "end_ply": qualifying[-1].get("ply"),
                    "evidence_plies": [item.get("ply") for item in qualifying],
                    "cp_loss_sum": loss_sum,
                    "trigger": "repeated_significant_move_losses",
                })

    if not candidates:
        return {
            "detected": False,
            "side": chess.COLOR_NAMES[color],
            "first_deterioration_ply": None,
            "reason": "No configured collapse pattern was observed in this game.",
        }

    candidates.sort(key=lambda item: (
        item["start_ply"] if isinstance(item.get("start_ply"), int) else 10**9
    ))
    first = candidates[0]
    return {
        "detected": True,
        "side": chess.COLOR_NAMES[color],
        "first_deterioration_ply": first["start_ply"],
        "kind": first["kind"],
        "end_ply": first["end_ply"],
        "evidence_plies": first["evidence_plies"],
        "cp_loss_sum": first["cp_loss_sum"],
        "trigger": first["trigger"],
        "confidence": "low",
        "limitation": "Collapse is a configurable temporal signal, not a proven causal explanation.",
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


def _write_json_atomic(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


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
        "| Game | Side | First deterioration ply | Pattern | Confidence |",
        "|---|---|---:|---|---|",
    ]
    collapse_count = 0
    for game in report.get("games", []):
        for side in ("white", "black"):
            item = (game.get("collapse") or {}).get(side)
            if item and item.get("detected"):
                collapse_count += 1
                rows.append(
                    f"| {game.get('game_id')} | {side} | "
                    f"{item.get('first_deterioration_ply')} | "
                    f"{item.get('kind')} | {item.get('confidence')} |"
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
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(rows), encoding="utf-8")
    temporary.replace(path)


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
                args.focus_player is None
                or args.focus_player.casefold() in str(headers.get("White" if mover else "Black", "")).casefold()
            ),
        }
        move_record["classification"] = classify_move(move_record, args.thresholds)
        record["moves"].append(move_record)
        board.push(move)

    if record["status"] == "running":
        record["status"] = "ply_limit_reached" if args.max_plies and len(mainline) > args.max_plies else "completed"

    for color in (chess.WHITE, chess.BLACK):
        color_name = "White" if color else "Black"
        player_name = str(headers.get(color_name, ""))
        if args.focus_player and args.focus_player.casefold() not in player_name.casefold():
            continue
        record["collapse"][chess.COLOR_NAMES[color]] = detect_collapse(
            record["moves"],
            color,
            args.thresholds,
            window=args.collapse_window,
            min_events=args.collapse_min_events,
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
    parser.add_argument("--focus-player", help="Optional case-insensitive player-name substring for collapse reporting")
    parser.add_argument("--threshold-review", type=int, default=100)
    parser.add_argument("--threshold-major", type=int, default=200)
    parser.add_argument("--threshold-severe", type=int, default=400)
    parser.add_argument("--collapse-window", type=int, default=3)
    parser.add_argument("--collapse-min-events", type=int, default=2)
    parser.add_argument("--stability-depth-offset", type=int, default=0, help="Optional extra verification search; 0 disables it")
    parser.add_argument("--max-score-drift-cp", type=int, default=150)
    args = parser.parse_args()

    if not args.pgn.is_file():
        parser.error(f"PGN file does not exist: {args.pgn}")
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
        "schema_version": 1,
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
            "thresholds": args.thresholds,
            "collapse_window": args.collapse_window,
            "collapse_min_events": args.collapse_min_events,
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
