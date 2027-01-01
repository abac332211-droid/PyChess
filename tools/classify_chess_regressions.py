#!/usr/bin/env python3
"""Evidence-first classification for PyChess move regressions.

This module deliberately prefers "unknown" over an unsupported causal claim.
It consumes records produced by tools/analyze_loss_regressions.py and never
changes engine code, evaluation settings, or opponent profiles.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

KNOWN_CATEGORIES = (
    "piece_hanging",
    "missed_tactic",
    "exchange_calculation",
    "king_safety",
    "position_evaluation",
    "middlegame_plan",
    "converting_advantage",
    "defending_lost_position",
    "endgame",
    "missed_draw",
    "search_depth_or_instability",
    "repetition_or_draw_rules",
    "unknown",
)

DEFAULT_THRESHOLDS = {"review": 100, "major": 200, "severe": 400}


def _is_forcing(facts: dict[str, Any]) -> bool:
    return bool(
        facts.get("capture")
        or facts.get("gives_check")
        or facts.get("promotion")
    )


def classify_move(
    move_record: dict[str, Any],
    thresholds: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Classify one move using only explicit evidence carried by its record."""
    limits = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        limits.update(thresholds)

    loss = move_record.get("cp_loss")
    quality = move_record.get("analysis_quality") or {}
    evidence: list[dict[str, Any]] = []
    mate_transition = move_record.get("mate_transition")

    if mate_transition in {
        "winning_mate_to_losing_mate",
        "winning_mate_no_longer_proven",
        "winning_mate_lost_or_changed",
        "allowed_forced_mate",
        "mate_distance_worsened",
    }:
        return {
            "category": "unknown",
            "confidence": "low",
            "evidence": [{
                "kind": "non_centipawn_mate_transition",
                "transition": mate_transition,
                "score_before": move_record.get("score_before"),
                "score_after": move_record.get("score_after"),
                "reported_cp_loss": loss,
            }],
            "limitation": (
                "Mate transitions are not converted to centipawn loss or assigned "
                "a tactical/search-code cause without independent CP and PV evidence."
            ),
        }

    if mate_transition in {"delivered_checkmate", "stalemate", "terminal_draw"}:
        return {
            "category": "unknown",
            "confidence": "low",
            "evidence": [{
                "kind": "terminal_transition",
                "value": move_record.get("mate_transition"),
            }],
            "limitation": "A terminal result is recorded separately; it is not used as an unsupported cause label.",
        }

    if quality.get("status") == "unstable":
        return {
            "category": "search_depth_or_instability",
            "confidence": "low",
            "evidence": [{
                "kind": "analysis_quality",
                "details": quality,
            }],
            "limitation": "The repeated search moved beyond the configured score-drift limit.",
        }

    if quality.get("status") == "incomparable":
        return {
            "category": "unknown",
            "confidence": "low",
            "evidence": [{
                "kind": "incomparable_analysis",
                "details": quality,
            }],
            "limitation": "Different depths, terminal states, or score kinds prevent a fair centipawn diagnosis.",
        }

    if loss is None:
        transition = move_record.get("mate_transition")
        if transition == "delivered_checkmate":
            return {
                "category": "unknown",
                "confidence": "low",
                "evidence": [{"kind": "terminal_result", "value": transition}],
                "limitation": "A terminal mate result is not, by itself, evidence of the cause of earlier play.",
            }
        return {
            "category": "unknown",
            "confidence": "low",
            "evidence": [{
                "kind": "non_centipawn_score",
                "before": move_record.get("score_before"),
                "after": move_record.get("score_after"),
            }],
            "limitation": "Mate or terminal scores are kept separate from centipawns.",
        }

    if not isinstance(loss, (int, float)) or isinstance(loss, bool) or loss < limits["review"]:
        return {
            "category": "unknown",
            "confidence": "low",
            "evidence": [{"kind": "below_review_threshold", "cp_loss": loss}],
            "limitation": "The move does not meet the configured review threshold.",
        }

    draw_claims = move_record.get("claimable_draws_before") or []
    score_after = move_record.get("score_after") or {}
    missed_draw_position = (
        score_after.get("kind") == "cp" and score_after.get("value_cp", 1) <= 0
    ) or (
        score_after.get("kind") == "mate" and score_after.get("value", 0) < 0
    )
    if draw_claims and missed_draw_position:
        return {
            "category": "missed_draw",
            "confidence": "medium" if score_after.get("kind") == "mate" or score_after.get("value_cp", 0) < 0 else "low",
            "evidence": [
                {"kind": "claimable_draw_before_move", "rules": list(draw_claims)},
                {"kind": "post_move_eval_not_winning", "score_after": score_after},
                {"kind": "measured_cp_loss", "cp_loss": loss},
            ],
            "limitation": "A draw claim was available before the move; the engine evaluation after the played move is no longer winning. Review the full game context before attributing intent or a rules-handling defect.",
        }

    played = move_record.get("played_move_facts") or {}
    best = move_record.get("best_move_facts") or {}
    reply = move_record.get("best_reply_facts") or {}

    material_loss = move_record.get("pv_material_loss_cp_after_two_plies")
    if (
        reply.get("capture")
        and reply.get("captured_piece_type") in {"KNIGHT", "BISHOP", "ROOK", "QUEEN"}
        and isinstance(material_loss, int)
        and material_loss >= 300
    ):
        evidence.extend([
            {
                "kind": "engine_reply_capture",
                "move_uci": reply.get("move_uci"),
                "captured_piece_type": reply.get("captured_piece_type"),
            },
            {
                "kind": "material_not_recovered_in_two_ply_pv",
                "material_loss_cp": material_loss,
            },
        ])
        return {
            "category": "piece_hanging",
            "confidence": "medium",
            "evidence": evidence,
            "limitation": "This is an engine-PV material signal, not proof of a specific source-code defect or a full tactical proof.",
        }

    if _is_forcing(best) and not _is_forcing(played):
        evidence.extend([
            {
                "kind": "forcing_reference_move",
                "move_uci": best.get("move_uci"),
                "capture": bool(best.get("capture")),
                "gives_check": bool(best.get("gives_check")),
                "promotion": best.get("promotion"),
            },
            {
                "kind": "played_move_not_forcing",
                "move_uci": move_record.get("played_move_uci"),
            },
            {"kind": "measured_cp_loss", "cp_loss": loss},
        ])
        confidence = "medium" if loss >= limits["major"] else "low"
        return {
            "category": "missed_tactic",
            "confidence": confidence,
            "evidence": evidence,
            "limitation": "A forcing alternative is evidence of a missed tactical candidate, but its full tactical justification still requires reviewing the recorded PV.",
        }

    return {
        "category": "unknown",
        "confidence": "low",
        "evidence": [{
            "kind": "significant_loss_without_supported_cause",
            "cp_loss": loss,
            "best_move": move_record.get("best_move_uci"),
            "played_move": move_record.get("played_move_uci"),
        }],
        "limitation": "The available record establishes a move-quality loss, not its cause.",
    }


SUPPORTED_REPORT_SCHEMA_VERSIONS = {1, 2}


def _report_error(report_name: str, field_path: str, expected: str, value: Any) -> ValueError:
    return ValueError(
        f"report {report_name!r}: {field_path} must be {expected}; "
        f"got {type(value).__name__}"
    )


def _require_dict(value: Any, report_name: str, field_path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _report_error(report_name, field_path, "an object (dict)", value)
    return value


def _require_list(value: Any, report_name: str, field_path: str) -> list[Any]:
    if not isinstance(value, list):
        raise _report_error(report_name, field_path, "an array (list)", value)
    return value


def _require_nonnegative_int(value: Any, report_name: str, field_path: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise _report_error(report_name, field_path, "a non-negative integer", value)
    return value


def _validate_score_record(
    score: Any,
    report_name: str,
    field_path: str,
) -> None:
    record = _require_dict(score, report_name, field_path)
    kind = record.get("kind")
    if not isinstance(kind, str) or kind not in {"cp", "mate", "terminal", "unknown"}:
        raise ValueError(
            f"report {report_name!r}: {field_path}.kind has unsupported value {kind!r}"
        )
    if kind == "cp":
        value = record.get("value_cp")
        if not isinstance(value, int) or isinstance(value, bool):
            raise _report_error(report_name, f"{field_path}.value_cp", "an integer", value)
    elif kind == "mate":
        value = record.get("value")
        if not isinstance(value, int) or isinstance(value, bool):
            raise _report_error(report_name, f"{field_path}.value", "an integer", value)
    elif kind == "terminal":
        if not isinstance(record.get("terminal_status"), str) or record["terminal_status"] not in {"checkmate", "stalemate", "draw"}:
            raise ValueError(
                f"report {report_name!r}: {field_path}.terminal_status is invalid"
            )
        if record.get("winner") is not None and record.get("winner") not in ("white", "black"):
            raise ValueError(f"report {report_name!r}: {field_path}.winner is invalid")
    if "perspective" in record and (
        not isinstance(record["perspective"], str)
        or record["perspective"] not in {"white", "black"}
    ):
        raise ValueError(
            f"report {report_name!r}: {field_path}.perspective must be 'white' or 'black'"
        )


def _validate_analysis_record(
    analysis: dict[str, Any],
    report_name: str,
    field_path: str,
) -> None:
    for required in ("score", "stability", "lines", "terminal", "claimable_draws", "depth"):
        if required not in analysis:
            raise ValueError(f"report {report_name!r}: missing required field {field_path}.{required}")

    _validate_score_record(analysis["score"], report_name, f"{field_path}.score")
    stability = _require_dict(analysis["stability"], report_name, f"{field_path}.stability")
    if "status" not in stability or not isinstance(stability["status"], str):
        raise _report_error(
            report_name, f"{field_path}.stability.status", "a string", stability.get("status")
        )
    lines = _require_list(analysis["lines"], report_name, f"{field_path}.lines")
    for line_index, line_value in enumerate(lines):
        line_path = f"{field_path}.lines[{line_index}]"
        line = _require_dict(line_value, report_name, line_path)
        for required in ("score", "pv_uci", "pv_san"):
            if required not in line:
                raise ValueError(f"report {report_name!r}: missing required field {line_path}.{required}")
        _validate_score_record(line["score"], report_name, f"{line_path}.score")
        for pv_field in ("pv_uci", "pv_san"):
            pv = _require_list(line[pv_field], report_name, f"{line_path}.{pv_field}")
            for move_index, move_text in enumerate(pv):
                if not isinstance(move_text, str):
                    raise _report_error(
                        report_name, f"{line_path}.{pv_field}[{move_index}]", "a string", move_text
                    )
    claims = _require_list(
        analysis["claimable_draws"], report_name, f"{field_path}.claimable_draws"
    )
    for claim_index, claim in enumerate(claims):
        if not isinstance(claim, str):
            raise _report_error(
                report_name,
                f"{field_path}.claimable_draws[{claim_index}]",
                "a string",
                claim,
            )
    if not isinstance(analysis["terminal"], bool):
        raise _report_error(report_name, f"{field_path}.terminal", "a boolean", analysis["terminal"])
    if analysis["depth"] is not None:
        _require_nonnegative_int(analysis["depth"], report_name, f"{field_path}.depth")


def _normalise_player_identity(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).casefold()


def _validate_move_facts(
    facts: dict[str, Any],
    report_name: str,
    field_path: str,
) -> None:
    for key in ("capture", "gives_check", "castle", "en_passant"):
        if key in facts and not isinstance(facts[key], bool):
            raise _report_error(report_name, f"{field_path}.{key}", "a boolean", facts[key])
    for key in ("move_uci", "san"):
        if key in facts and not isinstance(facts[key], str):
            raise _report_error(report_name, f"{field_path}.{key}", "a string", facts[key])
    piece_types = {"PAWN", "KNIGHT", "BISHOP", "ROOK", "QUEEN", "KING"}
    for key in ("captured_piece_type", "promotion"):
        value = facts.get(key)
        allowed = piece_types if key == "captured_piece_type" else {"KNIGHT", "BISHOP", "ROOK", "QUEEN"}
        if key in facts and value is not None and (
            not isinstance(value, str) or value not in allowed
        ):
            raise ValueError(f"report {report_name!r}: {field_path}.{key} has invalid value {value!r}")


def validate_report_structure(
    report: Any,
    report_name: str = "<memory>",
) -> dict[str, Any]:
    """Validate the analyzer JSON contract before any report field is consumed."""
    root = _require_dict(report, report_name, "$")
    if "schema_version" not in root:
        raise ValueError(f"report {report_name!r}: missing required field schema_version")
    schema_version = root["schema_version"]
    if (
        not isinstance(schema_version, int)
        or isinstance(schema_version, bool)
        or schema_version not in SUPPORTED_REPORT_SCHEMA_VERSIONS
    ):
        raise _report_error(
            report_name,
            "schema_version",
            f"one of {sorted(SUPPORTED_REPORT_SCHEMA_VERSIONS)}",
            schema_version,
        )

    if "games" not in root:
        raise ValueError(f"report {report_name!r}: missing required field games")
    games = _require_list(root["games"], report_name, "games")

    if "configuration" not in root:
        raise ValueError(f"report {report_name!r}: missing required field configuration")
    configuration = _require_dict(root["configuration"], report_name, "configuration")

    if schema_version >= 2 and "thresholds" not in configuration:
        raise ValueError(
            f"report {report_name!r}: missing required field configuration.thresholds"
        )
    if "thresholds" in configuration:
        thresholds = _require_dict(
            configuration["thresholds"], report_name, "configuration.thresholds"
        )
        for key in ("review", "major", "severe"):
            if schema_version >= 2 and key not in thresholds:
                raise ValueError(
                    f"report {report_name!r}: missing required field configuration.thresholds.{key}"
                )
            if key in thresholds:
                value = _require_nonnegative_int(
                    thresholds[key], report_name, f"configuration.thresholds.{key}"
                )
                if value == 0:
                    raise ValueError(
                        f"report {report_name!r}: configuration.thresholds.{key} must be positive"
                    )

    if schema_version >= 2:
        for field in ("focus_player", "focus_filter_applied", "focus_match_policy"):
            if field not in configuration:
                raise ValueError(
                    f"report {report_name!r}: missing required field configuration.{field}"
                )
        focus_player = configuration["focus_player"]
        focus_applied = configuration["focus_filter_applied"]
        if focus_player is not None and (
            not isinstance(focus_player, str) or not focus_player.strip()
        ):
            raise _report_error(
                report_name, "configuration.focus_player", "a non-empty string or null", focus_player
            )
        if not isinstance(focus_applied, bool):
            raise _report_error(
                report_name, "configuration.focus_filter_applied", "a boolean", focus_applied
            )
        if focus_applied and not isinstance(focus_player, str):
            raise ValueError(
                f"report {report_name!r}: configuration.focus_player must identify a player "
                "when focus_filter_applied is true"
            )
        if not focus_applied and focus_player is not None:
            raise ValueError(
                f"report {report_name!r}: configuration.focus_player must be null "
                "when focus_filter_applied is false"
            )
        if configuration["focus_match_policy"] != "trimmed_casefold_exact":
            raise ValueError(
                f"report {report_name!r}: unsupported configuration.focus_match_policy"
            )

    summary = root.get("summary")
    if summary is not None:
        summary = _require_dict(summary, report_name, "summary")
    if schema_version >= 2:
        if summary is None or "focus_player_games_matched" not in summary:
            raise ValueError(
                f"report {report_name!r}: missing required field summary.focus_player_games_matched"
            )
        _require_nonnegative_int(
            summary["focus_player_games_matched"],
            report_name,
            "summary.focus_player_games_matched",
        )

    for top_field in ("input", "engine"):
        if top_field in root:
            _require_dict(root[top_field], report_name, top_field)
    if "errors" in root:
        _require_list(root["errors"], report_name, "errors")

    for game_index, game_value in enumerate(games):
        game_path = f"games[{game_index}]"
        game = _require_dict(game_value, report_name, game_path)
        if schema_version >= 2:
            if "game_id" not in game or not isinstance(game["game_id"], str):
                raise _report_error(report_name, f"{game_path}.game_id", "a string", game.get("game_id"))
            if "status" not in game or not isinstance(game["status"], str):
                raise _report_error(report_name, f"{game_path}.status", "a string", game.get("status"))
        if "moves" not in game:
            raise ValueError(f"report {report_name!r}: missing required field {game_path}.moves")
        moves = _require_list(game["moves"], report_name, f"{game_path}.moves")

        if schema_version >= 2 and "collapse" not in game:
            raise ValueError(f"report {report_name!r}: missing required field {game_path}.collapse")
        if schema_version >= 2 and "headers" not in game:
            raise ValueError(f"report {report_name!r}: missing required field {game_path}.headers")
        headers = _require_dict(game["headers"], report_name, f"{game_path}.headers") if "headers" in game else {}
        if schema_version >= 2:
            for header_name in ("White", "Black"):
                if header_name not in headers:
                    raise ValueError(
                        f"report {report_name!r}: missing required field {game_path}.headers.{header_name}"
                    )
                if not isinstance(headers[header_name], str):
                    raise _report_error(
                        report_name,
                        f"{game_path}.headers.{header_name}",
                        "a string",
                        headers[header_name],
                    )
        if schema_version >= 2 and "focus_player_side" not in game:
            raise ValueError(f"report {report_name!r}: missing required field {game_path}.focus_player_side")
        focus_side = game.get("focus_player_side")
        if schema_version >= 2 and focus_side is not None and (
            not isinstance(focus_side, str) or focus_side not in {"white", "black"}
        ):
            raise ValueError(
                f"report {report_name!r}: {game_path}.focus_player_side must be white, black, or null"
            )
        if "parse_errors" in game:
            _require_list(game["parse_errors"], report_name, f"{game_path}.parse_errors")
        if "collapse" in game:
            collapse = _require_dict(game["collapse"], report_name, f"{game_path}.collapse")
            for side, collapse_record in collapse.items():
                side_path = f"{game_path}.collapse.{side}"
                record = _require_dict(collapse_record, report_name, side_path)
                if "detected" in record and not isinstance(record["detected"], bool):
                    raise _report_error(report_name, f"{side_path}.detected", "a boolean", record["detected"])
                if "evidence_plies" in record:
                    plies = _require_list(record["evidence_plies"], report_name, f"{side_path}.evidence_plies")
                    for ply_index, ply in enumerate(plies):
                        _require_nonnegative_int(ply, report_name, f"{side_path}.evidence_plies[{ply_index}]")
                if "confidence_factors" in record:
                    _require_dict(record["confidence_factors"], report_name, f"{side_path}.confidence_factors")
                if "additional_candidates" in record:
                    candidates = _require_list(record["additional_candidates"], report_name, f"{side_path}.additional_candidates")
                    for candidate_index, candidate in enumerate(candidates):
                        _require_dict(candidate, report_name, f"{side_path}.additional_candidates[{candidate_index}]")

        for move_index, move_value in enumerate(moves):
            move_path = f"{game_path}.moves[{move_index}]"
            move = _require_dict(move_value, report_name, move_path)
            for field in ("analysis_before", "analysis_after"):
                if schema_version >= 2 and field not in move:
                    raise ValueError(f"report {report_name!r}: missing required field {move_path}.{field}")
                if field in move:
                    analysis = _require_dict(move[field], report_name, f"{move_path}.{field}")
                    _validate_analysis_record(analysis, report_name, f"{move_path}.{field}")
            for field in ("analysis_quality", "score_before", "score_after"):
                if schema_version >= 2 and field not in move:
                    raise ValueError(f"report {report_name!r}: missing required field {move_path}.{field}")
                if field in move:
                    if field in {"score_before", "score_after"}:
                        _validate_score_record(move[field], report_name, f"{move_path}.{field}")
                    else:
                        quality = _require_dict(move[field], report_name, f"{move_path}.{field}")
                        if schema_version >= 2:
                            for required in (
                                "status", "before_depth", "after_depth", "depths_match",
                                "score_kinds_match", "stability_checked",
                                "before_stability", "after_stability",
                            ):
                                if required not in quality:
                                    raise ValueError(
                                        f"report {report_name!r}: missing required field "
                                        f"{move_path}.{field}.{required}"
                                    )
                        if "status" not in quality or not isinstance(quality["status"], str):
                            raise _report_error(
                                report_name, f"{move_path}.{field}.status", "a string",
                                quality.get("status"),
                            )
                        for flag_name in ("depths_match", "score_kinds_match", "stability_checked"):
                            if flag_name in quality and not isinstance(quality[flag_name], bool):
                                raise _report_error(
                                    report_name, f"{move_path}.{field}.{flag_name}", "a boolean",
                                    quality[flag_name],
                                )
                        for depth_name in ("before_depth", "after_depth"):
                            depth_value = quality.get(depth_name)
                            if depth_value is not None:
                                _require_nonnegative_int(
                                    depth_value, report_name, f"{move_path}.{field}.{depth_name}"
                                )
                        for stability_name in ("before_stability", "after_stability"):
                            if stability_name in quality and not isinstance(quality[stability_name], str):
                                raise _report_error(
                                    report_name, f"{move_path}.{field}.{stability_name}", "a string",
                                    quality[stability_name],
                                )

            for field in ("played_move_facts", "best_move_facts", "best_reply_facts"):
                if schema_version >= 2 and field not in move:
                    raise ValueError(f"report {report_name!r}: missing required field {move_path}.{field}")
                if field in move:
                    facts_record = _require_dict(move[field], report_name, f"{move_path}.{field}")
                    _validate_move_facts(facts_record, report_name, f"{move_path}.{field}")
            for field in ("best_lines_before", "best_lines_after"):
                if schema_version >= 2 and field not in move:
                    raise ValueError(f"report {report_name!r}: missing required field {move_path}.{field}")
                if field in move:
                    line_values = _require_list(move[field], report_name, f"{move_path}.{field}")
                    for line_index, line in enumerate(line_values):
                        _require_dict(line, report_name, f"{move_path}.{field}[{line_index}]")
            for field in ("claimable_draws_before", "claimable_draws_after"):
                if schema_version >= 2 and field not in move:
                    raise ValueError(f"report {report_name!r}: missing required field {move_path}.{field}")
                if field in move:
                    claims = _require_list(move[field], report_name, f"{move_path}.{field}")
                    for claim_index, claim in enumerate(claims):
                        if not isinstance(claim, str):
                            raise _report_error(
                                report_name, f"{move_path}.{field}[{claim_index}]",
                                "a string", claim,
                            )
            if schema_version >= 2:
                side = move["side"]
                for score_field in ("score_before", "score_after"):
                    perspective = move[score_field].get("perspective")
                    if perspective != side:
                        raise ValueError(
                            f"report {report_name!r}: {move_path}.{score_field}.perspective "
                            "must match the move side"
                        )
            if "cp_loss" in move and move["cp_loss"] is not None:
                if not isinstance(move["cp_loss"], int) or isinstance(move["cp_loss"], bool) or move["cp_loss"] < 0:
                    raise _report_error(report_name, f"{move_path}.cp_loss", "a non-negative integer or null", move["cp_loss"])
            if "ply" in move:
                _require_nonnegative_int(move["ply"], report_name, f"{move_path}.ply")

            if "is_focus_player" in move:
                flag = move["is_focus_player"]
                if flag is not None and not isinstance(flag, bool):
                    raise _report_error(report_name, f"{move_path}.is_focus_player", "a boolean or null", flag)
            if schema_version >= 2:
                side = move.get("side")
                if not isinstance(side, str) or side not in {"white", "black"}:
                    raise ValueError(
                        f"report {report_name!r}: {move_path}.side must be white or black"
                    )
                if "is_focus_player" not in move:
                    raise ValueError(f"report {report_name!r}: missing required field {move_path}.is_focus_player")
                if configuration["focus_filter_applied"] and not isinstance(move["is_focus_player"], bool):
                    raise ValueError(
                        f"report {report_name!r}: {move_path}.is_focus_player must be a boolean "
                        "when a focus filter was applied"
                    )
                if not configuration["focus_filter_applied"] and move["is_focus_player"] is not None:
                    raise ValueError(
                        f"report {report_name!r}: {move_path}.is_focus_player must be null "
                        "when no focus filter was applied"
                    )
                if configuration["focus_filter_applied"]:
                    focus_key = _normalise_player_identity(configuration["focus_player"])
                    white_match = _normalise_player_identity(headers.get("White")) == focus_key
                    black_match = _normalise_player_identity(headers.get("Black")) == focus_key
                    if white_match and black_match:
                        if game.get("status") != "invalid_player_identity" or moves:
                            raise ValueError(
                                f"report {report_name!r}: {game_path} has ambiguous focus-player headers"
                            )
                        expected_flag = False
                    else:
                        expected_side = "white" if white_match else "black" if black_match else None
                        if game.get("status") in {"completed", "ply_limit_reached", "invalid_game"}:
                            if focus_side != expected_side:
                                raise ValueError(
                                    f"report {report_name!r}: {game_path}.focus_player_side "
                                    "does not match the exact player headers"
                                )
                        expected_flag = expected_side is not None and side == expected_side
                    if move["is_focus_player"] is not expected_flag:
                        raise ValueError(
                            f"report {report_name!r}: {move_path}.is_focus_player does not match "
                            "the exact PGN player identity and side"
                        )
                elif focus_side is not None:
                    raise ValueError(
                        f"report {report_name!r}: {game_path}.focus_player_side must be null "
                        "when no focus filter was applied"
                    )

    if schema_version >= 2 and configuration["focus_filter_applied"]:
        matched_games = sum(
            1
            for game in games
            if game.get("status") in {"completed", "ply_limit_reached"}
            and game.get("focus_player_side") in {"white", "black"}
        )
        if summary["focus_player_games_matched"] != matched_games:
            raise ValueError(
                f"report {report_name!r}: summary.focus_player_games_matched does not match "
                "the number of completed games with an exact player-name match"
            )
    return root


def classify_report(
    report: dict[str, Any],
    *,
    focus_only: bool = False,
    report_name: str = "<memory>",
) -> dict[str, Any]:
    """Return a validated, separately classified copy; preserve raw move fields."""
    validate_report_structure(report, report_name)
    configuration = report["configuration"]
    if focus_only:
        if report["schema_version"] < 2:
            raise ValueError(
                f"report {report_name!r}: --focus-only requires schema_version 2 "
                "with verified player identity metadata"
            )
        if configuration["focus_filter_applied"] is not True or not configuration.get("focus_player"):
            raise ValueError(
                f"report {report_name!r}: --focus-only requires a confirmed configuration.focus_player "
                "and focus_filter_applied=true"
            )
        if report["summary"]["focus_player_games_matched"] < 1:
            raise ValueError(
                f"report {report_name!r}: --focus-only found no exact PGN player identity matches"
            )

    result = copy.deepcopy(report)
    totals: dict[str, int] = {}
    focus_moves = 0
    for game_index, game in enumerate(result["games"]):
        for move_index, move in enumerate(game["moves"]):
            if focus_only:
                if move["is_focus_player"] is not True:
                    continue
                focus_moves += 1
            classification = classify_move(move)
            move["classification"] = classification
            category = classification["category"]
            totals[category] = totals.get(category, 0) + 1

    if focus_only and focus_moves == 0:
        raise ValueError(
            f"report {report_name!r}: --focus-only found no moves explicitly marked "
            "for the verified focus player"
        )

    result["classification"] = {
        "schema_version": 1,
        "method": "evidence-first-conservative-v1",
        "scope": "focus_only" if focus_only else "all_moves",
        "focus_player": configuration.get("focus_player") if focus_only else None,
        "category_counts": dict(sorted(totals.items())),
        "classified_moves": sum(totals.values()),
        "causal_claim_policy": "unknown unless recorded move/PV/material evidence supports a narrow label",
    }
    return result


def _write_atomic_text(content: str, path: Path) -> None:
    """Atomically replace one file; concurrent writers are last-replace-wins."""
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
                pass


def _atomic_write_json(data: dict[str, Any], path: Path) -> None:
    content = json.dumps(
        data, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    _write_atomic_text(content, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Raw analyzer JSON report")
    parser.add_argument("--output", type=Path, help="Classified JSON path (defaults beside input)")
    parser.add_argument(
        "--focus-only",
        action="store_true",
        help="Classify only moves with verified exact focus-player identity metadata",
    )
    args = parser.parse_args()

    if not args.input.is_file():
        parser.error(f"input report does not exist: {args.input}")
    output = args.output or args.input.with_name(args.input.stem + ".classified.json")
    if output.expanduser().resolve() == args.input.expanduser().resolve():
        parser.error("output path cannot overwrite the input report")
    try:
        raw_text = args.input.read_text(encoding="utf-8")
        if not raw_text.strip():
            raise ValueError(f"report {str(args.input)!r}: file is empty")
        try:
            raw = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"report {str(args.input)!r}: invalid JSON at line {exc.lineno}, "
                f"column {exc.colno}: {exc.msg}"
            ) from None
        classified = classify_report(
            raw,
            focus_only=args.focus_only,
            report_name=str(args.input),
        )
        _atomic_write_json(classified, output)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(2, f"classification failed: {exc}\n")

    print(json.dumps({
        "status": "completed",
        "output": str(output),
        "category_counts": classified["classification"]["category_counts"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
