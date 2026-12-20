#!/usr/bin/env python3
"""Merge TT-01 A/B benchmark shards without fabricating missing measurements."""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import json
import statistics
from pathlib import Path

BASE_SHA = "95bb9f9b410936c8c9e6b946f543bb3a00e92faf"
CANDIDATE_SHA = "7b7243f0a6949306ee4e0ece2c7350bbe050ecbb"
PYTHONS = ("3.11", "3.12")
POSITIONS = ("starting", "kiwipete")
DEPTHS = (5, 6, 7, 8)
REPETITIONS = tuple(range(1, 11))
SOURCES = ("A", "B")


def read_shards(directory: Path):
    headers, rows, errors = [], [], []
    files = sorted(directory.glob("*.jsonl"))
    for path in files:
        try:
            with path.open("r", encoding="utf-8") as stream:
                for line_number, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError as exc:
                        errors.append(f"{path.name}:{line_number}: invalid JSON: {exc}")
                        continue
                    kind = item.get("record_type")
                    if kind == "environment":
                        headers.append(item)
                    elif kind == "trial":
                        rows.append(item)
                    else:
                        errors.append(f"{path.name}:{line_number}: unknown record_type")
        except OSError as exc:
            errors.append(f"{path.name}: read failed: {exc}")
    return headers, rows, errors, files


def expected_keys():
    return {
        (py, pos, depth, rep, source)
        for py in PYTHONS for pos in POSITIONS for depth in DEPTHS
        for rep in REPETITIONS for source in SOURCES
    }


def key_of(row):
    return (row.get("runtime_python"), row.get("position"), row.get("depth"),
            row.get("repetition"), row.get("source"))


def values(rows, field):
    return [float(r[field]) for r in rows
            if isinstance(r.get(field), (int, float)) and not isinstance(r.get(field), bool)]


def stats(items):
    if not items:
        return {"count": 0, "mean": None, "median": None, "stdev_sample": None}
    return {
        "count": len(items),
        "mean": statistics.mean(items),
        "median": statistics.median(items),
        "stdev_sample": statistics.stdev(items) if len(items) >= 2 else None,
    }


def pct(base, candidate):
    if base is None or candidate is None or base == 0:
        return None
    return (float(candidate) / float(base) - 1.0) * 100.0


def build_details(by_key):
    variant_rows, paired_rows = [], []
    for py in PYTHONS:
        for pos in POSITIONS:
            for depth in DEPTHS:
                valid = {}
                for source in SOURCES:
                    selected = [
                        row for key, row in by_key.items()
                        if key[:3] == (py, pos, depth) and key[4] == source
                        and row.get("trial_valid") is True
                        and row.get("settings_verified") is True
                    ]
                    valid[source] = selected
                    variant_rows.append({
                        "python_version": py, "position": pos, "depth": depth,
                        "source": source, "expected_trials": 10,
                        "valid_trials": len(selected),
                        "elapsed_seconds": stats(values(selected, "elapsed_seconds")),
                        "nodes": stats(values(selected, "nodes")),
                        "nps": stats(values(selected, "nps")),
                        "startup_seconds": stats(values(selected, "startup_seconds")),
                    })

                changes = {"elapsed_seconds": [], "nodes": [], "nps": []}
                matched = bm_equal = score_equal = pv_equal = 0
                pairs = []
                for rep in REPETITIONS:
                    a = by_key.get((py, pos, depth, rep, "A"))
                    b = by_key.get((py, pos, depth, rep, "B"))
                    if not a or not b or a not in valid["A"] or b not in valid["B"]:
                        continue
                    matched += 1
                    bm_equal += int(a.get("bestmove") == b.get("bestmove"))
                    score_equal += int(a.get("score") == b.get("score"))
                    pv_equal += int(a.get("pv") == b.get("pv"))
                    pair = {
                        "repetition": rep,
                        "order": a.get("pair_order"),
                        "bestmove_equal": a.get("bestmove") == b.get("bestmove"),
                        "score_equal": a.get("score") == b.get("score"),
                        "pv_equal": a.get("pv") == b.get("pv"),
                    }
                    for field in changes:
                        change = pct(a.get(field), b.get(field))
                        pair[field + "_change_percent"] = change
                        if change is not None:
                            changes[field].append(change)
                    pairs.append(pair)

                paired_rows.append({
                    "python_version": py, "position": pos, "depth": depth,
                    "expected_pairs": 10, "valid_paired_comparisons": matched,
                    "elapsed_seconds_change_percent": stats(changes["elapsed_seconds"]),
                    "nodes_change_percent": stats(changes["nodes"]),
                    "nps_change_percent": stats(changes["nps"]),
                    "bestmove_equal_pairs": bm_equal,
                    "score_equal_pairs": score_equal,
                    "pv_equal_pairs": pv_equal,
                    "pairs": pairs,
                })
    return variant_rows, paired_rows


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fmt(value, digits=3):
    return "—" if value is None else f"{value:.{digits}f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    headers, rows, errors, shard_files = read_shards(args.input_dir)
    expected = expected_keys()
    by_key, duplicates = {}, []
    for row in rows:
        key = key_of(row)
        if key in by_key:
            duplicates.append(key)
            errors.append(f"duplicate trial key: {key}")
        else:
            by_key[key] = row

    for header in headers:
        errors.extend("preflight: " + e for e in header.get("preflight_errors", []))
        if header.get("expected_sources") != {"A": BASE_SHA, "B": CANDIDATE_SHA}:
            errors.append("environment header has unexpected source SHA declarations")

    for key in sorted(set(by_key) - expected, key=str):
        errors.append(f"unexpected trial key: {key}")
    missing = set(expected) - set(by_key)
    invalid = set()
    for key in sorted(set(by_key) & expected, key=str):
        row = by_key[key]
        expected_sha = BASE_SHA if key[4] == "A" else CANDIDATE_SHA
        if row.get("expected_sha") != expected_sha or row.get("actual_sha") != expected_sha:
            errors.append(f"source SHA mismatch: {key}")
            invalid.add(key)
        if row.get("trial_valid") is not True or row.get("trial_status") != "complete":
            invalid.add(key)
        if row.get("settings_verified") is not True:
            invalid.add(key)

    missing_or_invalid = sorted(missing | invalid, key=str)
    valid_rows = [
        row for key, row in by_key.items()
        if key in expected and key not in invalid
        and row.get("trial_valid") is True and row.get("settings_verified") is True
    ]
    valid_keys = {key_of(row) for row in valid_rows}
    valid_pairs = sum(
        (py, pos, depth, rep, "A") in valid_keys
        and (py, pos, depth, rep, "B") in valid_keys
        for py in PYTHONS for pos in POSITIONS for depth in DEPTHS for rep in REPETITIONS
    )
    complete = (
        len(by_key) == 320 and len(valid_rows) == 320 and valid_pairs == 160
        and not errors and not missing_or_invalid and not duplicates
    )
    overall = {
        "status": "COMPLETE" if complete else "INCOMPLETE",
        "base_sha": BASE_SHA, "candidate_sha": CANDIDATE_SHA,
        "expected_measurements": 320, "measurements_present": len(by_key),
        "valid_measurements": len(valid_rows),
        "expected_paired_comparisons": 160, "valid_paired_comparisons": valid_pairs,
        "environment_shards": len(headers), "raw_shards": len(shard_files),
        "missing_or_invalid_keys": [list(k) for k in missing_or_invalid],
        "errors": errors, "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "run_id": args.run_id,
    }

    variant_rows, paired_rows = build_details(by_key)
    raw_path = args.output_dir / "raw.jsonl"
    with raw_path.open("w", encoding="utf-8") as stream:
        for item in headers + rows:
            stream.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    env_path = args.output_dir / "environment.json"
    env_path.write_text(json.dumps({
        "base_sha": BASE_SHA, "candidate_sha": CANDIDATE_SHA, "shards": headers,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {"overall": overall, "variant_summaries": variant_rows,
               "paired_summaries": paired_rows}
    summary_path = args.output_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")

    md = [
        "# TT-01 Base vs Candidate — direct benchmark",
        "",
        f"**Status: {overall['status']}**",
        "",
        f"- Measurements present: {len(by_key)}/320",
        f"- Valid completed measurements: {len(valid_rows)}/320",
        f"- Valid paired comparisons: {valid_pairs}/160",
        f"- Base SHA: {BASE_SHA}",
        f"- Candidate SHA: {CANDIDATE_SHA}",
        "- Settings: Hash 32 MB; Threads 1; MultiPV 1; OwnBook false; fresh process and TT per trial.",
        "- Order: odd repetitions A→B; even repetitions B→A.",
        "- Positive elapsed-time delta means Candidate is slower; negative means faster.",
        "- Means, medians, and sample standard deviations use valid completed measurements only.",
        "",
        "| Python | Position | Depth | A valid | B valid | A median s | B median s | Median time Δ% | Median nodes Δ% | Median NPS Δ% | BestMove equal | Score equal | PV equal |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    vmap = {(x["python_version"], x["position"], x["depth"], x["source"]): x
            for x in variant_rows}
    pmap = {(x["python_version"], x["position"], x["depth"]): x for x in paired_rows}
    for py in PYTHONS:
        for pos in POSITIONS:
            for depth in DEPTHS:
                a, b = vmap[(py, pos, depth, "A")], vmap[(py, pos, depth, "B")]
                p = pmap[(py, pos, depth)]
                md.append(
                    f"| {py} | {pos} | {depth} | {a['valid_trials']}/10 | "
                    f"{b['valid_trials']}/10 | {fmt(a['elapsed_seconds']['median'])} | "
                    f"{fmt(b['elapsed_seconds']['median'])} | "
                    f"{fmt(p['elapsed_seconds_change_percent']['median'], 2)} | "
                    f"{fmt(p['nodes_change_percent']['median'], 2)} | "
                    f"{fmt(p['nps_change_percent']['median'], 2)} | "
                    f"{p['bestmove_equal_pairs']}/{p['valid_paired_comparisons']} | "
                    f"{p['score_equal_pairs']}/{p['valid_paired_comparisons']} | "
                    f"{p['pv_equal_pairs']}/{p['valid_paired_comparisons']} |"
                )
    md.extend([
        "", "## Interpretation limits", "",
        "- Timed-out, missing, source-mismatched, or settings-unverified trials are not imputed.",
        "- BestMove, score, and PV parity are reported, not used to conceal differing outputs.",
        "- This compares the net difference between the two pinned source trees; it does not isolate one line-level causal effect.",
        "- Consult raw.jsonl, environment.json, and manifest.json for the complete evidence trail.",
    ])
    if errors:
        md.extend(["", "## Validation errors", ""])
        md.extend(f"- {error}" for error in errors)
    if missing_or_invalid:
        md.extend(["", "## Missing or invalid measurement keys", ""])
        md.extend(f"- {key}" for key in missing_or_invalid)
    md_path = args.output_dir / "summary.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    tracked = (raw_path, env_path, summary_path, md_path)
    manifest = {
        "schema_version": 1, "run_id": args.run_id,
        "created_at_utc": overall["created_at_utc"],
        "base_sha": BASE_SHA, "candidate_sha": CANDIDATE_SHA,
        "design": {
            "python_versions": list(PYTHONS), "positions": list(POSITIONS),
            "depths": list(DEPTHS), "repetitions_per_source_per_cell": 10,
            "expected_measurements": 320, "hash_mb": 32, "threads": 1,
            "multipv": 1, "own_book": False, "fresh_process_and_tt_per_measurement": True,
            "alternating_order": "odd A->B; even B->A",
        },
        "outcome": overall,
        "files": {p.name: {"size_bytes": p.stat().st_size, "sha256": sha256(p)}
                  for p in tracked},
    }
    manifest_path = args.output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")

    print(md_path.read_text(encoding="utf-8"))
    print(f"Evidence bundle: {args.output_dir}")
    return 0 if complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
