"""Strict SEARCH-61 equal-resource policy shared by producers and verifiers."""

from __future__ import annotations

from typing import Any

FIXED_NODES_PER_MOVE = 100_000
FIXED_TIME_MS = 10_000
FIXED_TIME_INCREMENT_MS = 1_000

_RESOURCE_TIME_KEYS = {"wtime", "btime", "winc", "binc", "movetime", "movestogo", "time"}
_OPTIONAL_TC_KEYS = {"fixed_time", "moves", "timemargin"}


class ResourcePolicyError(ValueError):
    """A Fastchess engine configuration violates its declared resource mode."""


def validate_engine_limit(limit: Any, mode: str, *, label: str = "engine") -> tuple[Any, ...]:
    if not isinstance(limit, dict):
        raise ResourcePolicyError(f"{label}: engine limit must be an object")
    if mode == "fixed_nodes":
        extra = set(limit) - {"nodes", "plies"}
        if extra:
            raise ResourcePolicyError(f"{label}: Fixed Nodes mixed resources or unknown limits: {sorted(extra)}")
        if limit.get("nodes") != FIXED_NODES_PER_MOVE or limit.get("plies", 0) != 0:
            raise ResourcePolicyError(
                f"{label}: Fixed Nodes requires nodes={FIXED_NODES_PER_MOVE}, plies=0 and no clock"
            )
        return (mode, FIXED_NODES_PER_MOVE, 0)
    if mode == "fixed_time":
        extra = set(limit) - {"nodes", "plies", "tc"}
        if extra:
            raise ResourcePolicyError(f"{label}: Fixed Time has competing/unknown limits: {sorted(extra)}")
        if limit.get("nodes", 0) != 0 or limit.get("plies", 0) != 0:
            raise ResourcePolicyError(f"{label}: Fixed Time cannot impose a competing node or ply limit")
        tc = limit.get("tc")
        if not isinstance(tc, dict):
            raise ResourcePolicyError(f"{label}: Fixed Time requires an explicit tc object")
        unknown_tc = set(tc) - ({"time", "increment"} | _OPTIONAL_TC_KEYS)
        if unknown_tc:
            raise ResourcePolicyError(f"{label}: Fixed Time has unknown clock keys: {sorted(unknown_tc)}")
        if tc.get("time") != FIXED_TIME_MS or tc.get("increment") != FIXED_TIME_INCREMENT_MS:
            raise ResourcePolicyError(
                f"{label}: Fixed Time requires {FIXED_TIME_MS}+{FIXED_TIME_INCREMENT_MS} ms"
            )
        for key in _OPTIONAL_TC_KEYS:
            if key in tc and tc[key] != 0:
                raise ResourcePolicyError(f"{label}: unsupported competing tc.{key}={tc[key]!r}")
        return (mode, 0, FIXED_TIME_MS, FIXED_TIME_INCREMENT_MS)
    raise ResourcePolicyError(f"{label}: unsupported resource mode {mode!r}")


def validate_fastchess_config(
    config: Any,
    mode: str,
    *,
    expected_engine_names: tuple[str, str] = ("PyChess-candidate", "PyChess-baseline"),
) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    if not isinstance(config, dict):
        raise ResourcePolicyError("Fastchess config must be an object")
    if set(config).intersection(_RESOURCE_TIME_KEYS | {"tc"}):
        raise ResourcePolicyError("Fastchess top-level config contains an unscoped time limit")
    engines = config.get("engines")
    if not isinstance(engines, list) or len(engines) != 2:
        raise ResourcePolicyError("Fastchess config must contain exactly two engines")
    names = tuple(engine.get("name") if isinstance(engine, dict) else None for engine in engines)
    if len(set(names)) != 2 or set(names) != set(expected_engine_names):
        raise ResourcePolicyError(f"Fastchess engine names differ: {names!r}")
    signatures = []
    for engine in engines:
        if set(engine).intersection(_RESOURCE_TIME_KEYS | {"tc"}):
            raise ResourcePolicyError(f"{engine.get('name')}: unscoped per-engine time limit is forbidden")
        signatures.append(validate_engine_limit(engine.get("limit"), mode, label=str(engine.get("name"))))
    if signatures[0] != signatures[1]:
        raise ResourcePolicyError("Candidate and Baseline resource limits are not identical")
    return signatures[0], signatures[1]
