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

    if move_record.get("mate_transition") in {"delivered_checkmate", "stalemate", "terminal_draw"}:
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


def classify_report(report: dict[str, Any]) -> dict[str, Any]:
    """Return a separately classified copy; preserve the analyzer's raw report."""
    result = copy.deepcopy(report)
    totals: dict[str, int] = {}
    for game in result.get("games", []):
        for move in game.get("moves", []):
            classification = classify_move(move)
            move["classification"] = classification
            category = classification["category"]
            totals[category] = totals.get(category, 0) + 1
    result["classification"] = {
        "schema_version": 1,
        "method": "evidence-first-conservative-v1",
        "category_counts": dict(sorted(totals.items())),
        "causal_claim_policy": "unknown unless recorded move/PV/material evidence supports a narrow label",
    }
    return result


def _atomic_write_json(data: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Raw analyzer JSON report")
    parser.add_argument("--output", type=Path, help="Classified JSON path (defaults beside input)")
    args = parser.parse_args()

    if not args.input.is_file():
        parser.error(f"input report does not exist: {args.input}")
    try:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("games"), list):
            raise ValueError("input is not a supported loss-regression report")
        classified = classify_report(raw)
        output = args.output or args.input.with_name(args.input.stem + ".classified.json")
        _atomic_write_json(classified, output)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        parser.exit(2, f"classification failed: {exc}\n")

    print(json.dumps({
        "status": "completed",
        "output": str(output),
        "category_counts": classified["classification"]["category_counts"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
