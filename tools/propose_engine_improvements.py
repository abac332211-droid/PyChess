#!/usr/bin/env python3
"""Generate verifiable, evidence-gated engine improvement hypotheses.

Hardening & statistical controls:
- Strictly validates aggregated schema, threshold parameters, counter consistency
  (cp_count + mate_transition_count + instability_count == occurrences),
  std_cp/median_cp/total_cp validity, concentration bounds [0, 1],
  unknown_share consistency with counts, and pattern_confidence enum.
- Never coerces missing independent_openings_affected to independent_positions_affected.
- Evaluates spread & concentration gates on the qualifying measurement mode's
  events (by_mode["cp" | "mate" | "instability"]), not on mixed category totals.
- Confines code target paths strictly inside repo_root.resolve() and verifies
  symbol existence via AST without claiming semantic or causal proof.
- Discloses exact gap between target acceptance criteria and currently wired tools.
- Uses coordinated two-file staging + fsync + rollback on write failure.
- Never modifies engine source files (auto_apply=False).
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

VALID_CONFIDENCE_LEVELS = frozenset({"low", "medium", "high"})

CATEGORY_MEASUREMENT_MODE: dict[str, str] = {
    "search_depth_or_instability": "instability_only",
    "missed_tactic": "cp_or_mate",
    "missed_draw": "cp_or_mate",
    "converting_advantage": "cp_or_mate",
    "defending_lost_position": "cp_or_mate",
    "endgame": "cp_or_mate",
    "repetition_or_draw_rules": "cp_or_mate",
    "piece_hanging": "cp_only",
    "exchange_calculation": "cp_only",
    "king_safety": "cp_only",
    "position_evaluation": "cp_only",
    "middlegame_plan": "cp_only",
}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        val = float(value)
    except (OverflowError, ValueError, TypeError):
        return None
    return val if math.isfinite(val) else None


def _collect_ast_symbols(tree: ast.Module) -> set[str]:
    """Collect module-level symbols, nested functions/classes, and class members."""
    symbols: set[str] = set()

    def visit_body(nodes: list[ast.stmt], prefix: str = "") -> None:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                full_name = f"{prefix}.{node.name}" if prefix else node.name
                symbols.add(full_name)
                visit_body(node.body, full_name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        symbols.add(f"{prefix}.{target.id}" if prefix else target.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                symbols.add(f"{prefix}.{node.target.id}" if prefix else node.target.id)
            elif isinstance(node, ast.ClassDef):
                full_name = f"{prefix}.{node.name}" if prefix else node.name
                symbols.add(full_name)
                visit_body(node.body, full_name)

    visit_body(tree.body)
    return symbols


def verify_code_targets(
    targets: Any,
    repo_root: Path,
) -> dict[str, Any]:
    """Verify files resolve strictly inside repo_root and symbols exist in AST."""
    if not isinstance(targets, list) or not targets:
        return {
            "all_symbols_exist": False,
            "ast_symbol_checks": [],
            "missing_targets": [{"file": None, "reason": "invalid_targets_list", "missing_symbols": []}],
            "limitation": "Invalid candidate_targets container.",
        }

    resolved_root = repo_root.resolve()
    checks: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    for entry in targets:
        if not isinstance(entry, dict):
            missing.append({"file": None, "reason": "invalid_target_entry", "missing_symbols": []})
            continue
        raw_path = entry.get("file")
        raw_symbols = entry.get("symbols")
        if not isinstance(raw_path, str) or not raw_path.strip():
            missing.append({"file": repr(raw_path), "reason": "invalid_file_path", "missing_symbols": []})
            continue
        if not isinstance(raw_symbols, list) or not raw_symbols or not all(
            isinstance(s, str) and s.strip() for s in raw_symbols
        ):
            missing.append({"file": raw_path, "reason": "invalid_symbols_list", "missing_symbols": []})
            continue

        rel_path = raw_path.strip()
        requested_symbols = [s.strip() for s in raw_symbols]
        if Path(rel_path).is_absolute():
            missing.append({
                "file": rel_path,
                "reason": "invalid_or_absolute_path",
                "missing_symbols": requested_symbols,
            })
            continue
        candidate_path = (resolved_root / rel_path).resolve()
        if not candidate_path.is_relative_to(resolved_root):
            missing.append({
                "file": rel_path,
                "reason": "path_escapes_repo_root",
                "missing_symbols": requested_symbols,
            })
            continue
        if not candidate_path.is_file():
            missing.append({
                "file": rel_path,
                "reason": "file_not_found",
                "missing_symbols": requested_symbols,
            })
            continue
        try:
            source_text = candidate_path.read_text(encoding="utf-8")
            tree = ast.parse(source_text, filename=str(candidate_path))
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            missing.append({
                "file": rel_path,
                "reason": f"ast_parse_failed:{type(exc).__name__}",
                "missing_symbols": requested_symbols,
            })
            continue

        present = _collect_ast_symbols(tree)
        absent = [sym for sym in requested_symbols if sym not in present]
        found = [sym for sym in requested_symbols if sym in present]
        if absent:
            missing.append({
                "file": rel_path,
                "reason": "symbols_not_found",
                "missing_symbols": absent,
            })
        if found:
            checks.append({
                "file": rel_path,
                "symbols": found,
                "symbol_exists": True,
                "ast_symbol_verified": True,
                "semantic_verified": False,
            })

    return {
        "all_symbols_exist": len(missing) == 0 and len(checks) > 0,
        "ast_symbol_checks": checks,
        "missing_targets": missing,
        "limitation": (
            "AST checks confirm file containment and symbol presence only. "
            "They do NOT verify runtime defaults, execution paths, imports/aliases, or causal mechanism."
        ),
    }


def _standard_acceptance_block(metric_note: str) -> dict[str, Any]:
    return {
        "acceptance_gate_executable_now": False,
        "measurement_unit": (
            "One two-game color-swapped opening pair: "
            "pair_score = (white_game_score + black_game_score) / 2.0 in {0.0, 0.25, 0.5, 0.75, 1.0}."
        ),
        "required_match_comparisons": [
            "1) Original PyChess vs Candidate PyChess (Fixed Nodes AND Fixed Time, equal Threads=1 and Hash=32MB).",
            "2) Original PyChess vs Stockfish (baseline reference, equal wall-clock budget/threads/hash).",
            "3) Candidate PyChess vs Stockfish (candidate reference, equal wall-clock budget/threads/hash).",
        ],
        "dataset_isolation": (
            "Holdout opening families and 4-field EPD positions must be strictly disjoint "
            "from Discovery and Dev datasets, verified by SHA-256 and family overlap checks."
        ),
        "sample_size_bounds": {
            "minimum_pairs": 20,
            "maximum_pairs": 320,
            "games_per_pair": 2,
        },
        "error_control_and_stopping": {
            "option_a_sequential_sprt": (
                "Fastchess logistic SPRT (elo0=0.0, elo1=2.0, alpha=0.05, beta=0.05) up to "
                "max 320 rounds, evaluated only at Fastchess stopping boundaries (sprt_h0 / sprt_h1)."
            ),
            "option_b_fixed_sample_holdout": (
                "Single pre-registered fixed-N Holdout evaluation (no intermediate peeking) using "
                "10,000-resample pair-cluster percentile bootstrap 95% CI and two-sided exact paired sign test."
            ),
        },
        "current_implementation_verification_status": {
            "tools/benchmark_engine_ab.py": (
                "VERIFIED_IN_REPO_FOR_TWO_WAY_PYCHESS_ONLY: runs Fastchess SPRT between two PyChess "
                "SHAs in Fixed Nodes and Fixed Time; does NOT run Stockfish, does NOT enforce "
                "Discovery/Dev/Holdout splits, and does NOT compute pair-cluster bootstrap."
            ),
            "tools/benchmark_opponent_strength.py": (
                "VERIFIED_IN_REPO_FOR_LEVEL_CALIBRATION_ONLY: implements pair-cluster bootstrap "
                "(10000 resamples) and exact_paired_sign_test on color-swapped pairs for OPPONENT_PROFILES 1-5; "
                "NOT wired for engine commits or Stockfish."
            ),
            "tools/benchmark_engine_improvements.py": (
                "NOT_YET_IMPLEMENTED: required to execute 3-way equal-resource matchups "
                "(Original PyChess, Candidate PyChess, Stockfish) on isolated Holdout openings."
            ),
        },
        "minimum_practical_effect": (
            f"ALL OF: (1) Non-regression / superiority in BOTH Fixed Nodes AND Fixed Time "
            f"(fixed-N Holdout pair mean >= 0.53 with 95% pair-cluster CI > 0.50 and exact sign p < 0.05, "
            f"OR SPRT h1_accepted in both modes); (2) non-inferiority against Stockfish baseline; "
            f"AND (3) {metric_note}."
        ),
        "rejection_criteria": [
            "Any failure in compileall, unittest, perft, selftest, or engine.py verify.",
            "measurement_valid == False (forfeits, aborted games, illegal moves, PGN/NDJSON mismatch).",
            "Fixed-time statistical regression (upper 95% CI < 0.50 or SPRT h0_accepted).",
            "Inconclusive result at the maximum pre-registered sample size.",
        ],
    }


HYPOTHESIS_TEMPLATES: dict[str, dict[str, Any]] = {
    "piece_hanging": {
        "proposal_id": "HYP-SEE-QUIESCE-01",
        "observed_problem": "Repeated blunders leaving non-pawn pieces hanging after a 2-ply opponent reply.",
        "candidate_targets": [
            {
                "file": "pychess_engine/search.py",
                "symbols": ["SearchConfig.use_see_ordering", "Searcher._score_move", "Searcher.quiesce"],
            },
            {"file": "pychess_engine/see.py", "symbols": ["static_exchange_eval"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis from source inspection: SearchConfig.use_see_ordering is False, "
            "_score_move orders captures via MVV-LVA ahead of killers/history, and quiesce searches "
            "negative-SEE captures without SEE pruning. Requires position-level reproduction to verify."
        ),
        "proposed_hypothesis": (
            "Ordering captures or filtering strictly negative SEE captures in quiescence reduces "
            "hanging-piece blunders if CPU overhead does not reduce fixed-time search strength."
        ),
        "competing_explanations": [
            "Horizon effect at shallow search depth rather than move ordering.",
            "Opponent tactical strength or forced zugzwang in already-lost positions.",
        ],
        "risks_and_side_effects": [
            "Known wall-clock NPS regression (documented in commit 168fb7e benchmark).",
            "Unsafe SEE pruning in quiescence can prune real sacrifices, pins, or discovered checks.",
        ],
        "verification_experiment": (
            "1) Build fixed-depth reproduction tests from sample hanging FENs; "
            "2) Screen selective SEE/quiesce variants on Dev set; "
            "3) Validate winner on disjoint Holdout pairs under equal Nodes and Fixed Time."
        ),
        "acceptance_criteria": _standard_acceptance_block("reduced hanging-piece rate on Dev reproduction suite"),
    },
    "exchange_calculation": {
        "proposal_id": "HYP-SEE-ORDER-02",
        "observed_problem": "Repeated centipawn losses in multi-capture tactical exchanges.",
        "candidate_targets": [
            {"file": "pychess_engine/search.py", "symbols": ["Searcher._score_move", "Searcher.quiesce"]},
            {"file": "pychess_engine/see.py", "symbols": ["static_exchange_eval"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis from source inspection: without SEE-based capture ordering, "
            "losing trades on defended squares may be searched ahead of sound defensive or intermediate moves."
        ),
        "proposed_hypothesis": (
            "Targeted capture ordering using static_exchange_eval on attacker > victim captures "
            "improves exchange accuracy without unacceptable NPS loss."
        ),
        "competing_explanations": [
            "Missing intermediate-move extension or LMR over-reduction on recaptures.",
        ],
        "risks_and_side_effects": ["Evaluation overhead per capture node lowering fixed-time depth."],
        "verification_experiment": (
            "1) Reproduce exchange errors at fixed depth; 2) Compare MVV-LVA vs SEE on Dev; 3) Confirm on Holdout."
        ),
        "acceptance_criteria": _standard_acceptance_block("net wall-clock gain in Fixed Time mode"),
    },
    "missed_tactic": {
        "proposal_id": "HYP-SEARCH-LMR-01",
        "observed_problem": "Missed forcing moves (captures, checks, promotions) found by reference depth.",
        "candidate_targets": [
            {"file": "pychess_engine/search.py", "symbols": ["Searcher.negamax", "Searcher._score_move"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis from source inspection: LMR in Searcher.negamax reduces quiet moves "
            "at depth >= 3 and index >= 3 without exempting checking quiet moves or killers."
        ),
        "proposed_hypothesis": (
            "Exempting checking quiet moves and/or killer moves from LMR improves tactical recall "
            "at equal practical time budgets."
        ),
        "competing_explanations": [
            "Insufficient quiescence depth for non-capture checks.",
            "Time management allocating too little budget in sharp middlegame positions.",
        ],
        "risks_and_side_effects": ["Branching factor expansion reducing overall search depth in fixed time."],
        "verification_experiment": (
            "1) Verify whether missed_tactic sample FENs were reduced by LMR at the search depth; "
            "2) Benchmark LMR exemption on Dev, then Holdout."
        ),
        "acceptance_criteria": _standard_acceptance_block("higher tactical solve rate on reproduced FENs"),
    },
    "search_depth_or_instability": {
        "proposal_id": "HYP-TT-REPLACE-01",
        "observed_problem": "Large score drift across adjacent search depths or unstable PV selection.",
        "candidate_targets": [
            {"file": "pychess_engine/tt.py", "symbols": ["TranspositionTable.store", "TranspositionTable.probe"]},
            {"file": "pychess_engine/search.py", "symbols": ["Searcher._aspiration", "Searcher.negamax"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis from source inspection: TranspositionTable.store uses direct-mapped indexing "
            "that overwrites deeper entries on hash collision whenever keys differ."
        ),
        "proposed_hypothesis": (
            "Two-slot or depth/age-aware TT replacement preserves deep subtrees across iterations and stabilizes "
            "aspiration windows and PV continuity."
        ),
        "competing_explanations": [
            "Inherent tactical sharpness of sampled positions rather than TT collisions.",
            "Coarse static evaluation causing narrow window flips.",
        ],
        "risks_and_side_effects": ["Added Python lookup/memory cost per TT probe/store."],
        "verification_experiment": (
            "1) Measure TT collision rate on reproduced unstable FENs; 2) Test replacement policies on Dev & Holdout."
        ),
        "acceptance_criteria": _standard_acceptance_block("all tests/test_tt.py and test_tt_pv.py invariants pass"),
    },
    "missed_draw": {
        "proposal_id": "HYP-DRAW-SCORE-01",
        "observed_problem": "Failure to preserve or claim available draw in non-winning positions.",
        "candidate_targets": [
            {"file": "pychess_engine/search.py", "symbols": ["Searcher._draw_claim_state", "transposition_key"]},
            {"file": "pychess_engine/position.py", "symbols": ["Position.has_draw_claim_option", "Position.is_search_repetition"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis: draw-claim floors or repetition-context keys interacting with TT cutoffs "
            "or Null-Move probes could cause the engine to overlook a saving draw."
        ),
        "proposed_hypothesis": (
            "Reproducing full game move histories from missed-draw games will isolate whether search evaluation "
            "or controller draw-claim policy needs adjustment."
        ),
        "competing_explanations": [
            "Engine evaluation misjudged the position as slightly better than 0 CP at shallow depth.",
            "PGN opponent/controller rules differed from UCI bestmove semantics.",
        ],
        "risks_and_side_effects": ["Excessive draw-seeking in slightly better positions."],
        "verification_experiment": "Replay full UCI history of sample missed_draw games in unit tests.",
        "acceptance_criteria": _standard_acceptance_block("zero regression in winning conversion games"),
    },
    "repetition_or_draw_rules": {
        "proposal_id": "HYP-REP-HISTORY-01",
        "observed_problem": "Errors occurring near repetition cycles or rule-50 thresholds.",
        "candidate_targets": [
            {"file": "pychess_engine/search.py", "symbols": ["transposition_key", "Searcher.negamax"]},
            {"file": "pychess_engine/position.py", "symbols": ["Position.is_search_repetition", "Position.repetition_count", "repetition_context_step"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis: TT cutoff guards at halfmove >= 90 and rolling 64-bit rep_context "
            "signatures govern repetition visibility inside deep searches."
        ),
        "proposed_hypothesis": (
            "Reproducing sample games with full move history will confirm whether repetition detection or "
            "evaluation bias caused the regression."
        ),
        "competing_explanations": ["Horizon blindness in long maneuvering endgames."],
        "risks_and_side_effects": ["Reduced TT cutoff efficiency if history guards are broadened."],
        "verification_experiment": "Full-history UCI reproduction test + Dev/Holdout verification.",
        "acceptance_criteria": _standard_acceptance_block("all tests/test_rules_and_draws.py & test_search.py pass"),
    },
    "king_safety": {
        "proposal_id": "HYP-HCE-KING-01",
        "observed_problem": "Losses associated with king exposure and unpenalized attacks.",
        "candidate_targets": [
            {"file": "pychess_engine/eval.py", "symbols": ["evaluate_position"]},
            {"file": "pychess_engine/constants.py", "symbols": ["MAX_STATIC_EVAL_CP"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis from source inspection: eval.py includes material, PST, and passed pawns only; "
            "it has no pawn-shield or attacker-zone penalty."
        ),
        "proposed_hypothesis": (
            "Adding an isolated middlegame king-safety term (bounded strictly under MAX_STATIC_EVAL_CP) "
            "will improve defensive and attacking judgment."
        ),
        "competing_explanations": ["Tactical misses on checking moves rather than missing static king safety."],
        "risks_and_side_effects": ["Static eval slowdown lowering NPS in pure Python; weight overfitting."],
        "verification_experiment": "Add isolated term, verify symmetry/bounds, test Dev then Holdout A/B.",
        "acceptance_criteria": _standard_acceptance_block("eval bounds & colour-mirror symmetry verified"),
    },
    "position_evaluation": {
        "proposal_id": "HYP-HCE-EVAL-01",
        "observed_problem": "Positional CP losses without direct tactical refutation.",
        "candidate_targets": [
            {"file": "pychess_engine/eval.py", "symbols": ["evaluate_position", "_passed_pawn_bonus"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis from source inspection: evaluate_position lacks pawn-structure, mobility, "
            "bishop-pair, and rook-file terms."
        ),
        "proposed_hypothesis": (
            "Introducing one isolated HCE feature at a time improves positional accuracy on Holdout games."
        ),
        "competing_explanations": ["Search depth limitation causing gradual positional drift."],
        "risks_and_side_effects": ["NPS cost in pure Python evaluation loop."],
        "verification_experiment": "Isolated feature flag + eval symmetry tests + Holdout Fixed-Time A/B.",
        "acceptance_criteria": _standard_acceptance_block("NPS impact compensated by Fixed-Time Elo gain"),
    },
    "middlegame_plan": {
        "proposal_id": "HYP-HCE-PLAN-01",
        "observed_problem": "Gradual evaluation decline in quiet middlegame positions.",
        "candidate_targets": [
            {"file": "pychess_engine/eval.py", "symbols": ["evaluate_position"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis: static PSTs alone do not reward rook open-file activity or piece mobility."
        ),
        "proposed_hypothesis": "Adding an isolated piece-activity/open-file bonus improves middlegame play.",
        "competing_explanations": ["Quiet-move pruning or horizon limits in closed middlegames."],
        "risks_and_side_effects": ["Evaluation speed penalty and interaction with existing PST weights."],
        "verification_experiment": "Reproduce middlegame drift FENs, tune on Dev, confirm on Holdout.",
        "acceptance_criteria": _standard_acceptance_block("eval symmetry and bounds preserved"),
    },
    "converting_advantage": {
        "proposal_id": "HYP-CONVERT-01",
        "observed_problem": "Losses or draws from previously winning positions.",
        "candidate_targets": [
            {"file": "pychess_engine/eval.py", "symbols": ["evaluate_position", "_passed_pawn_bonus"]},
            {"file": "pychess_engine/search.py", "symbols": ["Searcher.negamax", "Searcher.quiesce"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis: missing king-proximity/blockade terms in _passed_pawn_bonus or tactical "
            "oversight while ahead may prevent converting advantages."
        ),
        "proposed_hypothesis": (
            "Isolating whether conversion drops stem from tactical blunders or endgame eval scaling "
            "will guide targeted search or HCE fixes."
        ),
        "competing_explanations": ["Time trouble in late game phases."],
        "risks_and_side_effects": ["Overvaluing passed pawns at the expense of king safety."],
        "verification_experiment": "Position reproduction of advantage-to-draw/loss transitions + Holdout A/B.",
        "acceptance_criteria": _standard_acceptance_block("higher conversion on Dev & positive Holdout CI"),
    },
    "defending_lost_position": {
        "proposal_id": "HYP-DEFENSE-01",
        "observed_problem": "Rapid collapses in passive or worse defensive positions.",
        "candidate_targets": [
            {"file": "pychess_engine/search.py", "symbols": ["Searcher._eval_best_evasion_leaf", "Searcher.negamax", "Searcher.quiesce"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis: aggressive LMR/null-move reductions or neutral leaf scoring under check "
            "at ply cap may understate defensive resources."
        ),
        "proposed_hypothesis": (
            "Testing defensive search extensions or safer pruning margins improves resistance."
        ),
        "competing_explanations": ["Positions were already objectively lost prior to the flagged move."],
        "risks_and_side_effects": ["Wider trees slowing down normal positions."],
        "verification_experiment": "Defensive position suite + Holdout A/B benchmark.",
        "acceptance_criteria": _standard_acceptance_block("no fixed-time regression across normal openings"),
    },
    "endgame": {
        "proposal_id": "HYP-HCE-ENDGAME-01",
        "observed_problem": "Elevated regression rate or CP loss during endgame play.",
        "candidate_targets": [
            {"file": "pychess_engine/eval.py", "symbols": ["_passed_pawn_bonus", "evaluate_position"]},
            {"file": "pychess_engine/syzygy.py", "symbols": ["SyzygyManager.probe_root", "SyzygyManager.probe_wdl_leaf"]},
        ],
        "mechanism_explanation": (
            "Engineering hypothesis: _passed_pawn_bonus omits king distance, support, and blockades; "
            "endgame king activity relies only on PST_EG."
        ),
        "proposed_hypothesis": (
            "Adding isolated king-to-passer / connected-passer endgame terms improves endgame accuracy."
        ),
        "competing_explanations": ["Lack of Syzygy tables during match play or insufficient search depth."],
        "risks_and_side_effects": ["Over-weighting pawns in complex R+P endgames."],
        "verification_experiment": "Endgame reproduction suite + Dev tuning + independent Holdout A/B.",
        "acceptance_criteria": _standard_acceptance_block("endgame symmetry & bounds tests pass"),
    },
}


def _validate_parameters(
    *,
    min_occurrences: int,
    min_independent_games: int,
    min_independent_positions: int,
    min_independent_openings: int,
    min_mean_loss_cp: float,
    max_single_game_concentration: float,
    max_single_opening_concentration: float,
    max_unknown_share: float,
    hard_block_unknown_share: float,
    unknown_gate_policy: str,
) -> float:
    for name, val in (
        ("min_occurrences", min_occurrences),
        ("min_independent_games", min_independent_games),
        ("min_independent_positions", min_independent_positions),
        ("min_independent_openings", min_independent_openings),
    ):
        if not _is_int(val) or val < 1:
            raise ValueError(f"{name} must be an integer >= 1")

    mean_cp = _as_finite_float(min_mean_loss_cp)
    if mean_cp is None or mean_cp < 0.0:
        raise ValueError("min_mean_loss_cp must be a finite number >= 0")

    for name, val in (
        ("max_single_game_concentration", max_single_game_concentration),
        ("max_single_opening_concentration", max_single_opening_concentration),
    ):
        fval = _as_finite_float(val)
        if fval is None or not (0.0 < fval <= 1.0):
            raise ValueError(f"{name} must be a finite number in (0, 1]")

    max_unk = _as_finite_float(max_unknown_share)
    hard_unk = _as_finite_float(hard_block_unknown_share)
    if max_unk is None or hard_unk is None or not (0.0 <= max_unk <= hard_unk <= 1.0):
        raise ValueError(
            "Unknown share thresholds must satisfy 0 <= max_unknown_share <= hard_block_unknown_share <= 1"
        )

    if not isinstance(unknown_gate_policy, str) or unknown_gate_policy not in {
        "downgrade_then_block", "block_at_max", "downgrade_only"
    }:
        raise ValueError(f"Unsupported unknown_gate_policy: {unknown_gate_policy!r}")
    return mean_cp


def _extract_and_validate_input(aggregated: dict[str, Any]) -> tuple[list[dict[str, Any]], int, int, float]:
    if not isinstance(aggregated, dict):
        raise ValueError("aggregated report must be a JSON object")

    derived = aggregated.get("derived_metrics")
    if derived is not None:
        if not isinstance(derived, dict):
            raise ValueError("derived_metrics must be a dict")
        ranked = derived.get("ranked_categories")
    else:
        ranked = aggregated.get("ranked_categories")

    if not isinstance(ranked, list):
        raise ValueError("ranked_categories must be a list")
    seen_categories: set[str] = set()
    category_total = 0
    ranked_unknown_total = 0
    for idx, entry in enumerate(ranked):
        if not isinstance(entry, dict):
            raise ValueError(f"ranked_categories[{idx}] must be a dict")
        raw_category = entry.get("category")
        if not isinstance(raw_category, str) or not raw_category.strip():
            raise ValueError(f"ranked_categories[{idx}].category must be a non-empty string")
        category = raw_category.strip()
        if category in seen_categories:
            raise ValueError(f"ranked_categories contains duplicate category {category!r}")
        seen_categories.add(category)
        occurrences = entry.get("occurrences")
        if not _is_int(occurrences) or occurrences < 0:
            raise ValueError(f"ranked_categories[{idx}].occurrences must be a non-negative integer")
        category_total += occurrences
        if category == "unknown":
            ranked_unknown_total += occurrences
        p_conf = entry.get("pattern_confidence")
        if p_conf is not None:
            if not isinstance(p_conf, dict):
                raise ValueError(f"ranked_categories[{idx}].pattern_confidence must be a dict")
            level = p_conf.get("level")
            if not isinstance(level, str) or level not in VALID_CONFIDENCE_LEVELS:
                raise ValueError(
                    f"ranked_categories[{idx}].pattern_confidence.level must be one of "
                    f"{sorted(VALID_CONFIDENCE_LEVELS)}, got {level!r}"
                )
        samples = entry.get("sample_positions")
        if samples is not None and not isinstance(samples, list):
            raise ValueError(f"ranked_categories[{idx}].sample_positions must be a list")

    raw_metrics = aggregated.get("raw_metrics")
    if raw_metrics is not None and not isinstance(raw_metrics, dict):
        raise ValueError("raw_metrics must be a dict")

    has_critical_total = isinstance(raw_metrics, dict) and "critical_events_total" in raw_metrics
    has_unknown_events = isinstance(raw_metrics, dict) and "unknown_events" in raw_metrics
    if has_critical_total != has_unknown_events:
        raise ValueError("raw_metrics must include both critical_events_total and unknown_events")
    if isinstance(raw_metrics, dict) and "unknown_share_of_critical_events" in raw_metrics and not has_critical_total:
        raise ValueError("raw_metrics.unknown_share_of_critical_events requires event counters")

    if isinstance(raw_metrics, dict) and has_critical_total:
        critical_total = raw_metrics.get("critical_events_total")
        unknown_events = raw_metrics.get("unknown_events")
        if not _is_int(critical_total) or critical_total < 0:
            raise ValueError("raw_metrics.critical_events_total must be a non-negative integer")
        if not _is_int(unknown_events) or unknown_events < 0:
            raise ValueError("raw_metrics.unknown_events must be a non-negative integer")
        if unknown_events > critical_total:
            raise ValueError("raw_metrics.unknown_events cannot exceed critical_events_total")

        expected_share = (unknown_events / critical_total) if critical_total > 0 else 0.0
        raw_share = raw_metrics.get("unknown_share_of_critical_events")
        if raw_share is not None:
            reported_share = _as_finite_float(raw_share)
            if reported_share is None or not (0.0 <= reported_share <= 1.0):
                raise ValueError("raw_metrics.unknown_share_of_critical_events must be in [0, 1]")
            if abs(reported_share - expected_share) > 0.001:
                raise ValueError(
                    f"Inconsistent raw_metrics: unknown_share_of_critical_events ({reported_share}) "
                    f"does not match unknown_events/critical_events_total ({expected_share:.4f})"
                )
        unknown_share = expected_share
        if category_total != critical_total:
            raise ValueError(
                f"Inconsistent raw_metrics: ranked category occurrences sum to {category_total}, "
                f"but critical_events_total is {critical_total}"
            )
        if ranked_unknown_total != unknown_events:
            raise ValueError(
                f"Inconsistent raw_metrics: ranked unknown occurrences total {ranked_unknown_total}, "
                f"but unknown_events is {unknown_events}"
            )
    else:
        critical_total = 0
        unknown_events = 0
        for entry in ranked:
            occ = entry.get("occurrences")
            if not _is_int(occ) or occ < 0:
                raise ValueError("Each category entry must have a non-negative integer occurrences")
            critical_total += occ
            if entry.get("category") == "unknown":
                unknown_events += occ
        unknown_share = (unknown_events / critical_total) if critical_total > 0 else 0.0

    return ranked, critical_total, unknown_events, unknown_share


def _validate_mode_slice(category: str, mode_name: str, slice_obj: Any, expected_occ: int) -> dict[str, Any]:
    if not isinstance(slice_obj, dict):
        raise ValueError(f"Category {category!r} by_mode[{mode_name!r}] must be a dict")
    occ = slice_obj.get("occurrences")
    if not _is_int(occ) or occ != expected_occ:
        raise ValueError(
            f"Category {category!r} by_mode[{mode_name!r}].occurrences ({occ!r}) != {expected_occ}"
        )
    games = slice_obj.get("independent_games_affected")
    positions = slice_obj.get("independent_positions_affected")
    openings = slice_obj.get("independent_openings_affected")
    for field, val in (
        ("independent_games_affected", games),
        ("independent_positions_affected", positions),
        ("independent_openings_affected", openings),
    ):
        if not _is_int(val) or val < 0 or val > occ:
            raise ValueError(f"Category {category!r} by_mode[{mode_name!r}].{field} invalid: {val!r}")

    g_share = _as_finite_float(slice_obj.get("single_game_concentration_share"))
    o_share = _as_finite_float(slice_obj.get("single_opening_concentration_share"))
    if g_share is None or not (0.0 <= g_share <= 1.0):
        raise ValueError(f"Category {category!r} by_mode[{mode_name!r}].single_game_concentration_share invalid")
    if o_share is None or not (0.0 <= o_share <= 1.0):
        raise ValueError(f"Category {category!r} by_mode[{mode_name!r}].single_opening_concentration_share invalid")
    return {
        "occurrences": occ,
        "independent_games_affected": games,
        "independent_positions_affected": positions,
        "independent_openings_affected": openings,
        "single_game_concentration_share": g_share,
        "single_opening_concentration_share": o_share,
    }


def _validate_category_entry(item: dict[str, Any]) -> dict[str, Any]:
    raw_category = item.get("category")
    if not isinstance(raw_category, str) or not raw_category.strip():
        raise ValueError(f"Category name must be a non-empty string, got {raw_category!r}")
    category = raw_category.strip()

    count = item.get("occurrences")
    if not _is_int(count) or count < 0:
        raise ValueError(f"Category {category!r} has invalid occurrences: {count!r}")

    ind_games = item.get("independent_games_affected")
    ind_positions = item.get("independent_positions_affected")
    ind_openings = item.get("independent_openings_affected")

    if not _is_int(ind_games) or ind_games < 0 or ind_games > count:
        raise ValueError(
            f"Category {category!r} has invalid independent_games_affected: {ind_games!r} (occurrences={count})"
        )
    if not _is_int(ind_positions) or ind_positions < 0 or ind_positions > count:
        raise ValueError(
            f"Category {category!r} has invalid independent_positions_affected: {ind_positions!r} (occurrences={count})"
        )
    if ind_openings is not None:
        if not _is_int(ind_openings) or ind_openings < 0 or ind_openings > count:
            raise ValueError(
                f"Category {category!r} has invalid independent_openings_affected: {ind_openings!r} (occurrences={count})"
            )

    raw_single_share = item.get("single_game_concentration_share")
    single_share: float | None = None
    if raw_single_share is not None:
        single_share = _as_finite_float(raw_single_share)
        if single_share is None or not (0.0 <= single_share <= 1.0):
            raise ValueError(
                f"Category {category!r} single_game_concentration_share must be in [0, 1], got {raw_single_share!r}"
            )

    raw_opening_share = item.get("single_opening_concentration_share")
    opening_share: float | None = None
    if raw_opening_share is not None:
        opening_share = _as_finite_float(raw_opening_share)
        if opening_share is None or not (0.0 <= opening_share <= 1.0):
            raise ValueError(
                f"Category {category!r} single_opening_concentration_share must be in [0, 1], got {raw_opening_share!r}"
            )

    cp_count = item.get("cp_count")
    if not _is_int(cp_count) or cp_count < 0 or cp_count > count:
        raise ValueError(f"Category {category!r} has invalid cp_count: {cp_count!r} (occurrences={count})")

    mate_count = item.get("mate_transition_count", 0)
    if not _is_int(mate_count) or mate_count < 0 or mate_count > count:
        raise ValueError(f"Category {category!r} has invalid mate_transition_count: {mate_count!r}")

    instability_count = item.get("instability_count", 0)
    if not _is_int(instability_count) or instability_count < 0 or instability_count > count:
        raise ValueError(f"Category {category!r} has invalid instability_count: {instability_count!r}")

    if cp_count + mate_count + instability_count != count:
        raise ValueError(
            f"Category {category!r} counter mismatch: cp_count({cp_count}) + mate_transition_count({mate_count}) "
            f"+ instability_count({instability_count}) != occurrences({count})"
        )

    raw_mean_cp = item.get("mean_cp")
    mean_cp: float | None = None
    if raw_mean_cp is not None:
        mean_cp = _as_finite_float(raw_mean_cp)
        if mean_cp is None or mean_cp < 0.0:
            raise ValueError(f"Category {category!r} mean_cp must be finite >= 0, got {raw_mean_cp!r}")

    raw_std_cp = item.get("std_cp")
    std_cp: float | None = None
    if raw_std_cp is not None:
        std_cp = _as_finite_float(raw_std_cp)
        if std_cp is None or std_cp < 0.0:
            raise ValueError(f"Category {category!r} std_cp must be finite >= 0, got {raw_std_cp!r}")
        if cp_count < 2:
            raise ValueError(f"Category {category!r} cannot have std_cp={std_cp} when cp_count={cp_count} < 2")

    raw_median_cp = item.get("median_cp")
    median_cp: float | None = None
    if raw_median_cp is not None:
        median_cp = _as_finite_float(raw_median_cp)
        if median_cp is None or median_cp < 0.0:
            raise ValueError(f"Category {category!r} median_cp must be finite >= 0, got {raw_median_cp!r}")

    raw_total_cp = item.get("total_cp")
    total_cp: float | None = None
    if raw_total_cp is not None:
        total_cp = _as_finite_float(raw_total_cp)
        if total_cp is None or total_cp < 0.0:
            raise ValueError(f"Category {category!r} total_cp must be finite >= 0, got {raw_total_cp!r}")

    if cp_count == 0 and any(v is not None for v in (mean_cp, std_cp, median_cp)):
        raise ValueError(f"Category {category!r} has cp_count=0 but non-null CP statistics")
    if cp_count == 0 and total_cp not in (None, 0.0):
        raise ValueError(f"Category {category!r} has cp_count=0 but total_cp={total_cp!r}")
    if cp_count > 0 and mean_cp is None:
        raise ValueError(f"Category {category!r} has cp_count={cp_count} but mean_cp=None")
    if cp_count > 0 and median_cp is None:
        raise ValueError(f"Category {category!r} has cp_count={cp_count} but median_cp=None")
    if cp_count > 0 and total_cp is None:
        raise ValueError(f"Category {category!r} has cp_count={cp_count} but total_cp=None")
    if cp_count >= 2 and std_cp is None:
        raise ValueError(f"Category {category!r} has cp_count={cp_count} but std_cp=None")

    raw_by_mode = item.get("by_mode")
    by_mode: dict[str, dict[str, Any]] | None = None
    if raw_by_mode is not None:
        if not isinstance(raw_by_mode, dict):
            raise ValueError(f"Category {category!r} by_mode must be a dict")
        by_mode = {
            "cp": _validate_mode_slice(category, "cp", raw_by_mode.get("cp"), cp_count),
            "mate": _validate_mode_slice(category, "mate", raw_by_mode.get("mate"), mate_count),
            "instability": _validate_mode_slice(category, "instability", raw_by_mode.get("instability"), instability_count),
        }

    return {
        "category": category,
        "count": count,
        "ind_games": ind_games,
        "ind_positions": ind_positions,
        "ind_openings": ind_openings,
        "single_share": single_share,
        "opening_share": opening_share,
        "cp_count": cp_count,
        "mate_count": mate_count,
        "instability_count": instability_count,
        "mean_cp": mean_cp,
        "std_cp": std_cp,
        "median_cp": median_cp,
        "total_cp": total_cp,
        "by_mode": by_mode,
    }


def _check_slice_thresholds(
    *,
    slice_label: str,
    occ: int,
    ind_games: int,
    ind_positions: int,
    ind_openings: int | None,
    single_share: float | None,
    opening_share: float | None,
    min_occurrences: int,
    min_independent_games: int,
    min_independent_positions: int,
    min_independent_openings: int,
    max_single_game_concentration: float,
    max_single_opening_concentration: float,
) -> list[str]:
    reasons: list[str] = []
    if occ < min_occurrences:
        reasons.append(f"{slice_label}.occurrences {occ} < {min_occurrences}")
    if ind_games < min_independent_games:
        reasons.append(f"{slice_label}.independent_games {ind_games} < {min_independent_games}")
    if ind_positions < min_independent_positions:
        reasons.append(f"{slice_label}.independent_positions {ind_positions} < {min_independent_positions}")
    if ind_openings is None:
        reasons.append("missing independent_openings_affected")
    elif ind_openings < min_independent_openings:
        reasons.append(f"{slice_label}.independent_openings {ind_openings} < {min_independent_openings}")
    if single_share is None:
        reasons.append("missing single_game_concentration_share")
    elif min_independent_games >= 2 and single_share > max_single_game_concentration:
        reasons.append(
            f"{slice_label}.single_game_concentration {single_share:.2f} > {max_single_game_concentration:.2f}"
        )
    if opening_share is None:
        reasons.append("missing single_opening_concentration_share")
    elif min_independent_openings >= 2 and opening_share > max_single_opening_concentration:
        reasons.append(
            f"{slice_label}.single_opening_concentration {opening_share:.2f} > {max_single_opening_concentration:.2f}"
        )
    return reasons


def generate_proposals(
    aggregated: dict[str, Any],
    *,
    repo_root: Path = ROOT,
    min_occurrences: int = 3,
    min_independent_games: int = 3,
    min_independent_positions: int = 2,
    min_independent_openings: int = 2,
    min_mean_loss_cp: float = 80.0,
    max_single_game_concentration: float = 0.70,
    max_single_opening_concentration: float = 0.80,
    max_unknown_share: float = 0.60,
    hard_block_unknown_share: float = 0.85,
    unknown_gate_policy: str = "downgrade_then_block",
) -> dict[str, Any]:
    min_mean_loss_cp = _validate_parameters(
        min_occurrences=min_occurrences,
        min_independent_games=min_independent_games,
        min_independent_positions=min_independent_positions,
        min_independent_openings=min_independent_openings,
        min_mean_loss_cp=min_mean_loss_cp,
        max_single_game_concentration=max_single_game_concentration,
        max_single_opening_concentration=max_single_opening_concentration,
        max_unknown_share=max_unknown_share,
        hard_block_unknown_share=hard_block_unknown_share,
        unknown_gate_policy=unknown_gate_policy,
    )
    ranked, critical_total, unknown_events, unknown_share = _extract_and_validate_input(aggregated)

    if critical_total == 0:
        gate_status = "insufficient_data"
        gate_blocks_all = True
        gate_downgrades = True
    elif unknown_gate_policy == "block_at_max" and unknown_share > max_unknown_share:
        gate_status = "blocked_high_unknown_share"
        gate_blocks_all = True
        gate_downgrades = True
    elif unknown_gate_policy == "downgrade_then_block" and unknown_share > hard_block_unknown_share:
        gate_status = "blocked_extreme_unknown_share"
        gate_blocks_all = True
        gate_downgrades = True
    elif unknown_share > max_unknown_share:
        gate_status = "degraded_high_unknown_share"
        gate_blocks_all = False
        gate_downgrades = True
    else:
        gate_status = "passed"
        gate_blocks_all = False
        gate_downgrades = False

    proposals: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for item in ranked:
        v = _validate_category_entry(item)
        category = v["category"]
        count = v["count"]
        ind_games = v["ind_games"]
        ind_positions = v["ind_positions"]
        ind_openings = v["ind_openings"]
        single_share = v["single_share"]
        opening_share = v["opening_share"]
        cp_count = v["cp_count"]
        mate_count = v["mate_count"]
        instability_count = v["instability_count"]
        mean_cp = v["mean_cp"]
        std_cp = v["std_cp"]
        by_mode = v["by_mode"]

        if category == "unknown":
            skipped.append({
                "category": category,
                "occurrences": count,
                "independent_games_affected": ind_games,
                "independent_positions_affected": ind_positions,
                "independent_openings_affected": ind_openings,
                "epistemic_status": "insufficient_evidence",
                "reason": "Unknown cases lack causal evidence; manual position triage required.",
            })
            continue

        if gate_blocks_all:
            skipped.append({
                "category": category,
                "occurrences": count,
                "independent_games_affected": ind_games,
                "independent_positions_affected": ind_positions,
                "independent_openings_affected": ind_openings,
                "epistemic_status": "insufficient_evidence",
                "reason": (
                    f"Classification quality gate blocked proposals: unknown share "
                    f"{unknown_share:.1%} exceeds limit ({gate_status})."
                ),
            })
            continue

        # Select qualifying mode slice so spread/concentration are verified on the
        # events that actually passed the mode gate (not masked by mixed events).
        mode = CATEGORY_MEASUREMENT_MODE.get(category)
        failure_reasons: list[str] = []
        qualifying_slice: dict[str, Any] | None = None
        qualifying_mode_used: str | None = None

        def _get_mode_slice(mode_key: str, expected_occ: int) -> dict[str, Any] | None:
            if by_mode is not None:
                return by_mode[mode_key]
            # Pure single-mode category without by_mode dict matches category totals.
            if expected_occ == count:
                return {
                    "occurrences": count,
                    "independent_games_affected": ind_games,
                    "independent_positions_affected": ind_positions,
                    "independent_openings_affected": ind_openings,
                    "single_game_concentration_share": single_share,
                    "single_opening_concentration_share": opening_share,
                }
            return None

        if mode is None:
            failure_reasons.append("unsupported_category_no_measurement_mode")
        elif mode == "instability_only":
            if instability_count < min_occurrences:
                failure_reasons.append(f"instability_count {instability_count} < {min_occurrences}")
            else:
                ms = _get_mode_slice("instability", instability_count)
                if ms is None:
                    failure_reasons.append("mixed category missing by_mode['instability'] spread metrics")
                else:
                    reasons = _check_slice_thresholds(
                        slice_label="instability",
                        occ=ms["occurrences"],
                        ind_games=ms["independent_games_affected"],
                        ind_positions=ms["independent_positions_affected"],
                        ind_openings=ms["independent_openings_affected"],
                        single_share=ms["single_game_concentration_share"],
                        opening_share=ms["single_opening_concentration_share"],
                        min_occurrences=min_occurrences,
                        min_independent_games=min_independent_games,
                        min_independent_positions=min_independent_positions,
                        min_independent_openings=min_independent_openings,
                        max_single_game_concentration=max_single_game_concentration,
                        max_single_opening_concentration=max_single_opening_concentration,
                    )
                    if reasons:
                        failure_reasons.extend(reasons)
                    else:
                        qualifying_slice = ms
                        qualifying_mode_used = "instability"
        elif mode == "cp_only":
            if cp_count < min_occurrences or mean_cp is None or mean_cp < min_mean_loss_cp:
                failure_reasons.append(
                    f"cp_only category requires cp_count ({cp_count}) >= {min_occurrences} "
                    f"and mean_cp ({mean_cp}) >= {min_mean_loss_cp}"
                )
            else:
                ms = _get_mode_slice("cp", cp_count)
                if ms is None:
                    failure_reasons.append("mixed category missing by_mode['cp'] spread metrics")
                else:
                    reasons = _check_slice_thresholds(
                        slice_label="cp",
                        occ=ms["occurrences"],
                        ind_games=ms["independent_games_affected"],
                        ind_positions=ms["independent_positions_affected"],
                        ind_openings=ms["independent_openings_affected"],
                        single_share=ms["single_game_concentration_share"],
                        opening_share=ms["single_opening_concentration_share"],
                        min_occurrences=min_occurrences,
                        min_independent_games=min_independent_games,
                        min_independent_positions=min_independent_positions,
                        min_independent_openings=min_independent_openings,
                        max_single_game_concentration=max_single_game_concentration,
                        max_single_opening_concentration=max_single_opening_concentration,
                    )
                    if reasons:
                        failure_reasons.extend(reasons)
                    else:
                        qualifying_slice = ms
                        qualifying_mode_used = "cp"
        elif mode == "cp_or_mate":
            cp_candidate_ok = False
            mate_candidate_ok = False
            local_reasons: list[str] = []

            if cp_count >= min_occurrences and mean_cp is not None and mean_cp >= min_mean_loss_cp:
                ms_cp = _get_mode_slice("cp", cp_count)
                if ms_cp is None:
                    local_reasons.append("mixed category missing by_mode['cp'] spread metrics")
                else:
                    cp_reasons = _check_slice_thresholds(
                        slice_label="cp",
                        occ=ms_cp["occurrences"],
                        ind_games=ms_cp["independent_games_affected"],
                        ind_positions=ms_cp["independent_positions_affected"],
                        ind_openings=ms_cp["independent_openings_affected"],
                        single_share=ms_cp["single_game_concentration_share"],
                        opening_share=ms_cp["single_opening_concentration_share"],
                        min_occurrences=min_occurrences,
                        min_independent_games=min_independent_games,
                        min_independent_positions=min_independent_positions,
                        min_independent_openings=min_independent_openings,
                        max_single_game_concentration=max_single_game_concentration,
                        max_single_opening_concentration=max_single_opening_concentration,
                    )
                    if not cp_reasons:
                        cp_candidate_ok = True
                        qualifying_slice = ms_cp
                        qualifying_mode_used = "cp"
                    else:
                        local_reasons.extend(cp_reasons)
            else:
                local_reasons.append(
                    f"cp gate unmet (cp_count={cp_count}/{min_occurrences}, mean_cp={mean_cp}/{min_mean_loss_cp})"
                )

            if not cp_candidate_ok and mate_count >= min_occurrences:
                ms_mate = _get_mode_slice("mate", mate_count)
                if ms_mate is None:
                    local_reasons.append("mixed category missing by_mode['mate'] spread metrics")
                else:
                    mate_reasons = _check_slice_thresholds(
                        slice_label="mate",
                        occ=ms_mate["occurrences"],
                        ind_games=ms_mate["independent_games_affected"],
                        ind_positions=ms_mate["independent_positions_affected"],
                        ind_openings=ms_mate["independent_openings_affected"],
                        single_share=ms_mate["single_game_concentration_share"],
                        opening_share=ms_mate["single_opening_concentration_share"],
                        min_occurrences=min_occurrences,
                        min_independent_games=min_independent_games,
                        min_independent_positions=min_independent_positions,
                        min_independent_openings=min_independent_openings,
                        max_single_game_concentration=max_single_game_concentration,
                        max_single_opening_concentration=max_single_opening_concentration,
                    )
                    if not mate_reasons:
                        mate_candidate_ok = True
                        qualifying_slice = ms_mate
                        qualifying_mode_used = "mate"
                    else:
                        local_reasons.extend(mate_reasons)

            if not (cp_candidate_ok or mate_candidate_ok):
                failure_reasons.extend(local_reasons)

        if failure_reasons or qualifying_slice is None:
            skipped.append({
                "category": category,
                "occurrences": count,
                "independent_games_affected": ind_games,
                "independent_positions_affected": ind_positions,
                "independent_openings_affected": ind_openings,
                "cp_count": cp_count,
                "mate_transition_count": mate_count,
                "instability_count": instability_count,
                "epistemic_status": "insufficient_evidence",
                "reason": "; ".join(failure_reasons),
            })
            continue

        template = HYPOTHESIS_TEMPLATES.get(category)
        if template is None:
            skipped.append({
                "category": category,
                "occurrences": count,
                "independent_games_affected": ind_games,
                "epistemic_status": "insufficient_evidence",
                "reason": "Unsupported category: no verified repository code-mapping template.",
            })
            continue

        code_check = verify_code_targets(template["candidate_targets"], repo_root)
        if not code_check["all_symbols_exist"]:
            skipped.append({
                "category": category,
                "occurrences": count,
                "independent_games_affected": ind_games,
                "epistemic_status": "insufficient_evidence",
                "reason": "Referenced repository file or symbol missing or outside repo_root.",
                "missing_code_targets": code_check["missing_targets"],
            })
            continue

        samples = [s for s in (item.get("sample_positions") or []) if isinstance(s, dict)]
        traceability = [
            {
                "source_report": s.get("source_report"),
                "analysis_provenance": s.get("analysis_provenance"),
                "unique_record_id": s.get("unique_record_id"),
                "logical_game_key": s.get("logical_game_key"),
                "game_id": s.get("game_id"),
                "opening_key": s.get("opening_key"),
                "ply": s.get("ply"),
                "side": s.get("side"),
                "fen_before": s.get("fen_before"),
                "played_move_uci": s.get("played_move_uci"),
                "best_move_uci": s.get("best_move_uci"),
                "event_mode": s.get("event_mode"),
                "cp_loss": s.get("cp_loss"),
                "mate_transition": s.get("mate_transition"),
            }
            for s in samples[:10]
        ]

        q_games = qualifying_slice["independent_games_affected"]
        q_positions = qualifying_slice["independent_positions_affected"]
        q_openings = qualifying_slice["independent_openings_affected"]
        pattern_conf = (item.get("pattern_confidence") or {}).get("level", "low")

        if gate_downgrades:
            conf_level = "low"
            epistemic_status = "plausible_hypothesis_needs_verification"
            conf_justification = (
                f"Downgraded to low by classification quality gate (unknown share {unknown_share:.1%} > "
                f"{max_unknown_share:.1%})."
            )
        elif pattern_conf == "high" and q_games >= 5 and q_positions >= 4 and q_openings >= 2:
            conf_level = "medium"
            epistemic_status = "observed_cross_game_pattern"
            conf_justification = (
                f"Observed across {q_games} independent games, {q_positions} positions, and "
                f"{q_openings} openings in mode '{qualifying_mode_used}'. Capped at 'medium' because "
                "evidence is observational (non-causal and not yet verified via position reproduction or Holdout A/B)."
            )
        else:
            conf_level = "low" if pattern_conf == "low" else "medium"
            epistemic_status = "plausible_hypothesis_needs_verification"
            conf_justification = (
                f"Backed by {q_games} independent games, {q_positions} positions, and "
                f"{q_openings} openings in mode '{qualifying_mode_used}'; requires position reproduction."
            )

        assoc = item.get("outcome_association_descriptive") or {}
        outcome_delta = assoc.get("outcome_score_delta") if isinstance(assoc, dict) else item.get("outcome_score_delta")

        proposals.append({
            "proposal_id": template["proposal_id"],
            "source_category": category,
            "measurement_mode": mode,
            "qualifying_mode_used": qualifying_mode_used,
            "status": "proposed_requires_reproduction_and_ab",
            "epistemic_status": epistemic_status,
            "auto_apply": False,
            "observed_problem": template["observed_problem"],
            "quantitative_evidence": {
                "occurrences": count,
                "qualifying_mode_slice": qualifying_slice,
                "share_of_critical_events": item.get("share_of_critical_events"),
                "independent_games_affected": ind_games,
                "independent_game_sides_affected": item.get("independent_game_sides_affected"),
                "independent_positions_affected": ind_positions,
                "independent_openings_affected": ind_openings,
                "game_prevalence_rate": item.get("game_prevalence_rate"),
                "single_game_concentration_share": single_share,
                "single_opening_concentration_share": opening_share,
                "cp_count": cp_count,
                "mean_cp_loss": mean_cp,
                "std_cp_loss": std_cp,
                "median_cp_loss": v["median_cp"],
                "total_cp_loss": v["total_cp"],
                "mate_transition_count": mate_count,
                "instability_count": instability_count,
                "outcome_score_delta_associational": outcome_delta,
            },
            "traceability": traceability,
            "ast_symbol_checks": code_check,
            "mechanism_explanation": template["mechanism_explanation"],
            "mechanism_explanation_status": "unverified_hypothesis_requires_reproduction",
            "proposed_hypothesis": template["proposed_hypothesis"],
            "competing_explanations_and_alternatives": template["competing_explanations"],
            "risks_and_side_effects": template["risks_and_side_effects"],
            "verification_experiment": template["verification_experiment"],
            "acceptance_and_rejection_criteria": template["acceptance_criteria"],
            "confidence": {
                "level": conf_level,
                "justification": conf_justification,
                "limitations": (
                    "Observational PGN correlation and AST symbol existence do NOT prove "
                    "a causal mechanism or code defect. Position reproduction and independent "
                    "Holdout A/B confirmation are mandatory."
                ),
            },
        })

    proposals.sort(
        key=lambda p: (
            -p["quantitative_evidence"]["qualifying_mode_slice"]["independent_games_affected"],
            -p["quantitative_evidence"]["qualifying_mode_slice"]["occurrences"],
            p["proposal_id"],
        )
    )

    return {
        "schema_version": 5,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "auto_apply_permitted": False,
        "repo_root_path": str(repo_root.resolve()),
        "schema_contract": (
            "Each category requires cp_count + mate_transition_count + instability_count == occurrences, "
            "valid std_cp/median_cp/total_cp, explicit independent_openings_affected, concentration shares "
            "in [0, 1], and mode-specific spread verification."
        ),
        "thresholds": {
            "min_occurrences": min_occurrences,
            "min_independent_games": min_independent_games,
            "min_independent_positions": min_independent_positions,
            "min_independent_openings": min_independent_openings,
            "min_mean_loss_cp": min_mean_loss_cp,
            "max_single_game_concentration": max_single_game_concentration,
            "max_single_opening_concentration": max_single_opening_concentration,
            "max_unknown_share": max_unknown_share,
            "hard_block_unknown_share": hard_block_unknown_share,
            "unknown_gate_policy": unknown_gate_policy,
        },
        "classification_quality_gate": {
            "status": gate_status,
            "critical_events_total": critical_total,
            "unknown_events": unknown_events,
            "unknown_share": round(unknown_share, 4),
            "proposals_blocked": gate_blocks_all,
            "confidence_downgraded": gate_downgrades,
        },
        "proposals": proposals,
        "skipped_or_unmapped": skipped,
        "governance_note": (
            "auto_apply is permanently False. Do not modify production engine files "
            "without position-level reproduction, Dev validation, and independent Holdout A/B."
        ),
    }


def _render_markdown(report: dict[str, Any]) -> str:
    gate = report["classification_quality_gate"]
    lines = [
        "# PyChess Engine Improvement Proposals",
        "",
        f"- Generated: {report['generated_at_utc']}",
        f"- Auto-apply permitted: {report['auto_apply_permitted']}",
        f"- Classification quality gate: **{gate['status']}** "
        f"(unknown share: {gate['unknown_share']:.1%}, unknown={gate['unknown_events']}/{gate['critical_events_total']})",
        f"- Proposals generated: {len(report['proposals'])} | Skipped/unmapped: {len(report['skipped_or_unmapped'])}",
        "",
    ]
    for p in report["proposals"]:
        ev = p["quantitative_evidence"]
        qm = ev["qualifying_mode_slice"]
        lines.extend([
            f"## {p['proposal_id']} — {p['source_category']}",
            "",
            f"- **Epistemic status:** `{p['epistemic_status']}`",
            f"- **Confidence:** `{p['confidence']['level']}` — {p['confidence']['justification']}",
            f"- **Observed problem:** {p['observed_problem']}",
            f"- **Qualifying mode (`{p['qualifying_mode_used']}`):** occurrences={qm['occurrences']}, "
            f"independent_games={qm['independent_games_affected']}, independent_positions={qm['independent_positions_affected']}, "
            f"independent_openings={qm['independent_openings_affected']}",
            f"- **CP / Mate / Instability:** cp_count={ev['cp_count']}, mean_cp={ev['mean_cp_loss']}, "
            f"std_cp={ev['std_cp_loss']}, mate={ev['mate_transition_count']}, unstable={ev['instability_count']}",
            f"- **AST symbol checks (existence only, not semantic):** `{p['ast_symbol_checks']['ast_symbol_checks']}`",
            f"- **Mechanism ({p['mechanism_explanation_status']}):** {p['mechanism_explanation']}",
            f"- **Hypothesis:** {p['proposed_hypothesis']}",
            f"- **Competing explanations:** {'; '.join(p['competing_explanations_and_alternatives'])}",
            f"- **Risks:** {'; '.join(p['risks_and_side_effects'])}",
            f"- **Verification experiment:** {p['verification_experiment']}",
            f"- **Acceptance criteria (executable_now={p['acceptance_and_rejection_criteria']['acceptance_gate_executable_now']}):** "
            f"{p['acceptance_and_rejection_criteria']['minimum_practical_effect']}",
            "",
        ])
    if report["skipped_or_unmapped"]:
        lines.extend(["## Skipped or unmapped categories", ""])
        for item in report["skipped_or_unmapped"]:
            lines.append(
                f"- `{item.get('category')}` ({item.get('epistemic_status')}): {item.get('reason')}"
            )
    lines.append("")
    return "\n".join(lines)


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Aggregated report JSON from aggregate_loss_regressions.py",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/improvement-proposals.json"),
        help="Output JSON path (must not end with .md)",
    )
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=None,
        help="Optional Markdown summary path (defaults to --output with .md suffix)",
    )
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--min-occurrences", type=int, default=3)
    parser.add_argument("--min-independent-games", type=int, default=3)
    parser.add_argument("--min-independent-positions", type=int, default=2)
    parser.add_argument("--min-independent-openings", type=int, default=2)
    parser.add_argument("--min-mean-loss-cp", type=float, default=80.0)
    parser.add_argument("--max-single-game-concentration", type=float, default=0.70)
    parser.add_argument("--max-single-opening-concentration", type=float, default=0.80)
    parser.add_argument("--max-unknown-share", type=float, default=0.60)
    parser.add_argument("--hard-block-unknown-share", type=float, default=0.85)
    parser.add_argument(
        "--unknown-gate-policy",
        choices=("downgrade_then_block", "block_at_max", "downgrade_only"),
        default="downgrade_then_block",
    )
    args = parser.parse_args()

    if args.output.suffix.lower() == ".md":
        parser.error("--output must be a JSON file path (not .md); use --markdown-output for Markdown")
    md_output = args.markdown_output if args.markdown_output is not None else args.output.with_suffix(".md")
    if args.output.resolve() == md_output.resolve():
        parser.error("JSON --output and --markdown-output paths must be distinct")
    if args.output.resolve() == args.input.resolve() or md_output.resolve() == args.input.resolve():
        parser.error("Output paths cannot overwrite the --input file")
    if not args.input.is_file():
        parser.error(f"Input file does not exist: {args.input}")

    try:
        aggregated = json.loads(args.input.read_text(encoding="utf-8"))
        result = generate_proposals(
            aggregated,
            repo_root=args.repo_root,
            min_occurrences=args.min_occurrences,
            min_independent_games=args.min_independent_games,
            min_independent_positions=args.min_independent_positions,
            min_independent_openings=args.min_independent_openings,
            min_mean_loss_cp=args.min_mean_loss_cp,
            max_single_game_concentration=args.max_single_game_concentration,
            max_single_opening_concentration=args.max_single_opening_concentration,
            max_unknown_share=args.max_unknown_share,
            hard_block_unknown_share=args.hard_block_unknown_share,
            unknown_gate_policy=args.unknown_gate_policy,
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        parser.exit(2, f"Proposal generation failed: {exc}\n")

    _atomic_write_pair([
        (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", args.output),
        (_render_markdown(result), md_output),
    ])
    print(json.dumps({
        "status": "completed",
        "output_json": str(args.output),
        "output_markdown": str(md_output),
        "gate_status": result["classification_quality_gate"]["status"],
        "proposal_count": len(result["proposals"]),
        "skipped_count": len(result["skipped_or_unmapped"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())