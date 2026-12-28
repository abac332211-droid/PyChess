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
    if set(config).intersection(_RESOURCE_TIME_KEYS | {"tc", "st", "depth", "nodes", "plies"}):
        raise ResourcePolicyError("Fastchess top-level config contains an unscoped time limit")
    engines = config.get("engines")
    if not isinstance(engines, list) or len(engines) != 2:
        raise ResourcePolicyError("Fastchess config must contain exactly two engines")
    if any(not isinstance(engine, dict) for engine in engines):
        raise ResourcePolicyError("Fastchess engine entries must be objects")
    names = tuple(engine.get("name") for engine in engines)
    if names != expected_engine_names:
        raise ResourcePolicyError(f"Fastchess engine order/names differ: {names!r}")
    signatures = []
    for engine in engines:
        if set(engine).intersection(_RESOURCE_TIME_KEYS | {"tc", "st", "depth", "nodes", "plies"}):
            raise ResourcePolicyError(f"{engine.get('name')}: unscoped per-engine time limit is forbidden")
        signatures.append(validate_engine_limit(engine.get("limit"), mode, label=str(engine.get("name"))))
    if signatures[0] != signatures[1]:
        raise ResourcePolicyError("Candidate and Baseline resource limits are not identical")
    return signatures[0], signatures[1]


_EXPECTED_UCI_OPTIONS = {"Hash": "32", "OwnBook": "false", "Threads": "1"}


def validate_final_fastchess_config(config: Any) -> str:
    """Validate the last JSON configuration before the Fastchess process is spawned."""
    selected_mode = None
    errors = []
    for mode in ("fixed_nodes", "fixed_time"):
        try:
            validate_fastchess_config(config, mode)
        except ResourcePolicyError as exc:
            errors.append(f"{mode}: {exc}")
            continue
        selected_mode = mode
        break
    if selected_mode is None:
        raise ResourcePolicyError("Final Fastchess config violates both resource modes: " + "; ".join(errors))

    if type(config.get("concurrency")) is not int or config.get("concurrency") != 1:
        raise ResourcePolicyError("Final Fastchess config must enforce integer concurrency=1")
    if "force_concurrency" in config and config["force_concurrency"] is not False:
        raise ResourcePolicyError("Final Fastchess config requires force_concurrency=false")
    engines = config["engines"]
    for engine in engines:
        options = engine.get("options")
        if not isinstance(options, list) or len(options) != len(_EXPECTED_UCI_OPTIONS):
            raise ResourcePolicyError(f"{engine['name']}: UCI resources must be exactly Hash=32, OwnBook=false, Threads=1")
        option_map = {}
        for item in options:
            if not isinstance(item, list) or len(item) != 2 or not isinstance(item[0], str):
                raise ResourcePolicyError(f"{engine['name']}: malformed UCI option entry")
            if item[0] in option_map:
                raise ResourcePolicyError(f"{engine['name']}: duplicate UCI option {item[0]!r}")
            option_map[item[0]] = str(item[1])
        if option_map != _EXPECTED_UCI_OPTIONS:
            raise ResourcePolicyError(f"{engine['name']}: UCI resource options differ from the pinned protocol")
    return selected_mode


def validate_fastchess_command(command: Any) -> str:
    """Validate resource limits encoded in the direct Fastchess CLI form."""
    if not isinstance(command, (list, tuple)) or not command or any(not isinstance(item, str) for item in command):
        raise ResourcePolicyError("Fastchess command must be a string argv sequence")
    engine_positions = [index for index, token in enumerate(command) if token == "-engine"]
    each_positions = [index for index, token in enumerate(command) if token == "-each"]
    if len(engine_positions) != 2 or len(each_positions) != 1 or each_positions[0] <= engine_positions[-1]:
        raise ResourcePolicyError("Fastchess CLI must declare exactly two engines followed by one -each resource block")
    each_index = each_positions[0]
    segments = []
    for start, end in ((engine_positions[0], engine_positions[1]), (engine_positions[1], each_index)):
        segment = list(command[start + 1:end])
        names = [item.split("=", 1)[1] for item in segment if item.startswith("name=")]
        if len(names) != 1:
            raise ResourcePolicyError("Each Fastchess engine must have exactly one explicit name")
        segments.append((names[0], segment))
    if [item[0] for item in segments] != ["PyChess-candidate", "PyChess-baseline"]:
        raise ResourcePolicyError("Fastchess CLI engine order/names differ from Candidate then Baseline")

    node_values = [[item.split("=", 1)[1] for item in segment if item.startswith("nodes=")] for _, segment in segments]
    for _, segment in segments:
        if any(item.startswith(("tc=", "wtime=", "btime=", "winc=", "binc=", "movetime=", "movestogo=", "st=", "depth=", "plies=")) for item in segment):
            raise ResourcePolicyError("Fastchess CLI contains a competing per-engine clock limit")
    common = list(command[each_index + 1:])
    competing_common = [
        item for item in common
        if item.startswith(("nodes=", "wtime=", "btime=", "winc=", "binc=", "movetime=", "movestogo=", "time=", "st=", "depth=", "plies="))
    ]
    if competing_common:
        raise ResourcePolicyError(f"Fastchess CLI has common competing resource limits: {competing_common}")
    options = [item for item in common if item.startswith("option.")]
    option_map = {}
    for item in options:
        if "=" not in item:
            raise ResourcePolicyError(f"Malformed Fastchess UCI option {item!r}")
        key, value = item[len("option."):].split("=", 1)
        if key in option_map:
            raise ResourcePolicyError(f"Duplicate Fastchess UCI option {key!r}")
        option_map[key] = value
    if option_map != _EXPECTED_UCI_OPTIONS:
        raise ResourcePolicyError("Fastchess CLI UCI resources differ from the pinned protocol")
    concurrency_positions = [index for index, item in enumerate(common) if item == "-concurrency"]
    if len(concurrency_positions) != 1 or concurrency_positions[0] + 1 >= len(common) or common[concurrency_positions[0] + 1] != "1":
        raise ResourcePolicyError("Fastchess CLI must enforce concurrency=1")

    if node_values == [["100000"], ["100000"]]:
        if any(item.startswith("tc=") for item in common):
            raise ResourcePolicyError("Fixed Nodes CLI cannot include a competing clock")
        return "fixed_nodes"
    if node_values == [[], []]:
        clocks = [item for item in common if item.startswith("tc=")]
        if clocks != ["tc=10+1"]:
            raise ResourcePolicyError("Fixed Time CLI must use exactly tc=10+1 and no node limit")
        return "fixed_time"
    raise ResourcePolicyError("Candidate and Baseline Fastchess CLI resource limits are mixed or unequal")


def validate_fastchess_launch(command: Any, *, cwd: Any) -> str | None:
    """Dispatch to the final-boundary validator for config-file or direct CLI launches."""
    if not isinstance(command, (list, tuple)) or not command:
        raise ResourcePolicyError("Fastchess launch command is empty")
    if "-config" in command:
        positions = [index for index, token in enumerate(command) if token == "-config"]
        if len(positions) != 1 or positions[0] + 1 >= len(command):
            raise ResourcePolicyError("Fastchess config-file argument is malformed")
        value = command[positions[0] + 1]
        if not value.startswith("file=") or not value[5:]:
            raise ResourcePolicyError("Fastchess config-file argument must use file=<path>")
        # Do not permit resource or tournament CLI overrides after the JSON config.
        index = 1
        while index < len(command):
            token = command[index]
            if token == "-config":
                if index != positions[0] or index + 1 >= len(command):
                    raise ResourcePolicyError("Fastchess config-file argument is duplicated or malformed")
                index += 2
                continue
            if token == "-events":
                if index + 1 >= len(command) or not command[index + 1].startswith("file="):
                    raise ResourcePolicyError("Fastchess events argument must use file=<path>")
                index += 2
                continue
            if token in {"-strict", "info=true", "interval=250"}:
                index += 1
                continue
            raise ResourcePolicyError(f"Fastchess config launch contains an unapproved CLI override: {token!r}")
        from pathlib import Path
        import json
        path = Path(value[5:])
        if not path.is_absolute():
            path = Path(cwd) / path
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ResourcePolicyError(f"Cannot read final Fastchess config {path}: {exc}") from exc
        return validate_final_fastchess_config(config)
    if "-engine" in command:
        return validate_fastchess_command(command)
    from pathlib import Path
    if Path(command[0]).name.lower() == "fastchess":
        raise ResourcePolicyError("Fastchess executable cannot launch without a validated resource config")
    return None
