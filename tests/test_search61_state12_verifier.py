from __future__ import annotations

import hashlib
import json
import random
import tempfile
import unittest
from pathlib import Path

import chess

from tools.verify_search61_state12 import (
    REQUIRED_FILES,
    _canonical_epd,
    _canonical_fen_state,
    _fastchess_opening_order,
    canonical_json,
    git_blob_sha1_bytes,
    sha256_bytes,
    verify_remote_provenance,
    _verify_event_chain,
    _verify_inventory,
    verify_state12,
)


def _opening_suite():
    rng = random.Random(61027)
    lines = []
    seen = set()
    while len(lines) < 640:
        board = chess.Board()
        for _ in range(rng.randint(3, 18)):
            legal = list(board.legal_moves)
            if not legal:
                break
            board.push(rng.choice(legal))
        line = " ".join(board.fen(en_passant="fen").split()[:4])
        if board.is_valid() and line not in seen:
            seen.add(line)
            lines.append(line)
    return lines


def _manifest(directory: Path, experiment_id: str, batch_id: str):
    files = {
        name: {
            "sha256": hashlib.sha256((directory / name).read_bytes()).hexdigest(),
            "size": (directory / name).stat().st_size,
        }
        for name in REQUIRED_FILES
    }
    manifest = {
        "schema_version": 1,
        "experiment_id": experiment_id,
        "batch_id": batch_id,
        "required_files": list(REQUIRED_FILES),
        "files": files,
        "missing_files": [],
        "unexpected_files": [],
        "complete": True,
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def _event_record(sequence, previous, event):
    body = {"sequence": sequence, "previous_sha256": previous, "event": event}
    digest = sha256_bytes(canonical_json(body))
    return {**body, "sha256": digest}


def _test_chain_records(events):
    records = []
    previous = "0" * 64
    for sequence, event in enumerate(events, 1):
        record = _event_record(sequence, previous, event)
        records.append(record)
        previous = record["sha256"]
    return records


def _fixture(root: Path, *, mixed_resources: bool = False):
    root.mkdir()
    lines = _opening_suite()
    (root / "openings.epd").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ordered_lines = _fastchess_opening_order(lines, 20261225)
    opening_order = [sha256_bytes(line.encode("utf-8")) for line in ordered_lines]
    identity = {
        "baseline_sha": "1" * 40,
        "candidate_sha": "2" * 40,
        "harness_sha": "3" * 40,
        "baseline_uci_blob_sha": "4" * 40,
        "candidate_uci_blob_sha": "4" * 40,
        "shared_uci_sha256": "5" * 64,
        "fastchess_version": "Fastchess v1.8.3-alpha",
        "fastchess_binary_sha256": "6" * 64,
        "opening_seed": 20261225,
        "opening_sha256": sha256_bytes(("\n".join(lines) + "\n").encode("utf-8")),
        "opening_order_sha256": sha256_bytes(canonical_json(opening_order)),
        "opening_order": opening_order,
        "opening_count": 640,
        "mode": "fixed_nodes",
        "protocol": {"fixed_nodes_per_move": 100000},
    }
    experiment_id = "7" * 64
    batch_id = "batch-state-12"
    batch = root / "batches" / batch_id
    batch.mkdir(parents=True)

    starts = []
    finishes = []
    pgn_blocks = []
    legs = []
    for game_id in range(1, 25):
        pair_id = (game_id + 1) // 2
        candidate_white = game_id % 2 == 1
        board, _ops = chess.Board.from_epd(ordered_lines[pair_id - 1])
        start_fen = board.fen(en_passant="legal")
        white = "PyChess-candidate" if candidate_white else "PyChess-baseline"
        black = "PyChess-baseline" if candidate_white else "PyChess-candidate"
        result = "1-0"
        starts.append({
            "event": "game_started",
            "game": game_id,
            "round": pair_id,
            "white": white,
            "black": black,
            "start_fen": start_fen,
        })
        finishes.append({
            "event": "game_finished",
            "game": game_id,
            "round": pair_id,
            "result": result,
            "plies": 0,
        })
        pgn_blocks.append(
            f'[Event "SEARCH-61 fixture"]\n'
            f'[Site "unit-test"]\n'
            f'[Round "{pair_id}"]\n'
            f'[GameId "{game_id}"]\n'
            f'[White "{white}"]\n'
            f'[Black "{black}"]\n'
            f'[Result "{result}"]\n'
            f'[FEN "{start_fen}"]\n\n'
            f'{result}\n'
        )
        legs.append({
            "pair_id": pair_id,
            "candidate_color": "candidate_white" if candidate_white else "candidate_black",
            "candidate_result": "W" if candidate_white else "L",
            "canonical_game_id": game_id,
            "fastchess_game_id": game_id,
            "opening_sha256": opening_order[pair_id - 1],
        })
    events = starts + finishes
    (batch / "events.ndjson").write_text(
        "".join(json.dumps(item, sort_keys=True) + "\n" for item in events),
        encoding="utf-8",
    )
    (batch / "games.pgn").write_text("\n".join(pgn_blocks), encoding="utf-8")
    engines = []
    for name in ("PyChess-candidate", "PyChess-baseline"):
        limit = {"nodes": 100000, "plies": 0}
        if mixed_resources:
            limit["tc"] = {"time": 10000, "increment": 1000}
        engines.append({
            "name": name,
            "limit": limit,
            "options": [["Hash", "32"], ["OwnBook", "false"], ["Threads", "1"]],
        })
    config = {"engines": engines, "concurrency": 1}
    (batch / "config.input.json").write_text(json.dumps(config), encoding="utf-8")
    (batch / "config.output.json").write_text(json.dumps(config), encoding="utf-8")
    (batch / "fastchess.log").write_text("synthetic fixture; no process was run\n", encoding="utf-8")
    (batch / "stdout.txt").write_text("", encoding="utf-8")
    (batch / "stderr.txt").write_text("", encoding="utf-8")
    (batch / "command.json").write_text(json.dumps({"argv": ["fastchess"]}), encoding="utf-8")
    (batch / "validation.json").write_text(json.dumps({
        "started_games": 24, "finished_games": 24, "aborted_games": 0,
        "legs": legs, "attempts": [],
    }), encoding="utf-8")
    manifest = _manifest(batch, experiment_id, batch_id)
    manifest_sha = sha256_bytes(canonical_json(manifest))

    evidence = {
        "pgn_sha256": manifest["files"]["games.pgn"]["sha256"],
        "events_sha256": manifest["files"]["events.ndjson"]["sha256"],
        "manifest_sha256": manifest_sha,
    }
    pairs = {}
    for pair_id in range(1, 13):
        pairs[str(pair_id)] = {
            "pair_id": pair_id,
            "opening_sha256": opening_order[pair_id - 1],
            "games": {
                "candidate_white": {
                    "status": "complete", "game_id": 2 * pair_id - 1,
                    "fastchess_game_id": 2 * pair_id - 1,
                    "batch_id": batch_id, "result": "W", "evidence": evidence,
                },
                "candidate_black": {
                    "status": "complete", "game_id": 2 * pair_id,
                    "fastchess_game_id": 2 * pair_id,
                    "batch_id": batch_id, "result": "L", "evidence": evidence,
                },
            },
            "status": "complete",
            "attempts": [],
        }
    batch_event = _event_record(1, "0" * 64, {
        "kind": "batch_committed",
        "batch_id": batch_id,
        "manifest_sha256": manifest_sha,
        "completed_pairs": 12,
    })
    (root / "events.chain.ndjson").write_text(
        json.dumps(batch_event, sort_keys=True) + "\n", encoding="utf-8"
    )
    state = {
        "schema_version": 1,
        "experiment_id": experiment_id,
        "identity": identity,
        "status": "ready",
        "target_pairs": 640,
        "completed_pairs": 12,
        "last_completed_pair_id": 12,
        "pairs": pairs,
        "batches": [{
            "batch_id": batch_id, "run_id": "700001",
            "manifest_sha256": manifest_sha, "complete": True,
        }],
        "event_chain_count": 1,
        "event_chain_tip": batch_event["sha256"],
        "quarantined_pairs": {},
        "state_sha256": "",
    }
    state["state_sha256"] = sha256_bytes(canonical_json({
        key: value for key, value in state.items() if key != "state_sha256"
    }))
    (root / "state.json").write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    provenance = {
        "source_classification": "derived",
        "capture_kind": "reconstructed-from-verified-batches",
        "source_artifact_id": "800001",
        "artifact_ids": ["800001"],
        "run_ids": ["700001"],
        "commit_shas": {
            "baseline_sha": identity["baseline_sha"],
            "candidate_sha": identity["candidate_sha"],
            "harness_sha": identity["harness_sha"],
        },
    }
    (root / "provenance.json").write_text(json.dumps(provenance, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "artifact-manifest.json":
            files[path.relative_to(root).as_posix()] = {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size": path.stat().st_size,
            }
    root_manifest = {"schema_version": 1, "files": files, "file_count": len(files)}
    (root / "artifact-manifest.json").write_text(
        json.dumps(root_manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def _refresh_state_and_root_manifest(root: Path):
    state_path = root / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state.pop("state_sha256", None)
    state["state_sha256"] = sha256_bytes(canonical_json(state))
    state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "artifact-manifest.json":
            files[path.relative_to(root).as_posix()] = {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size": path.stat().st_size,
            }
    root_manifest = {"schema_version": 1, "files": files, "file_count": len(files)}
    (root / "artifact-manifest.json").write_text(
        json.dumps(root_manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def _refresh_batch_manifest_and_state_links(root: Path):
    """Re-hash a synthetic batch and every state/journal reference to it."""
    batch_id = "batch-state-12"
    batch_dir = root / "batches" / batch_id
    manifest_path = batch_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name in REQUIRED_FILES:
        payload = (batch_dir / name).read_bytes()
        manifest["files"][name] = {
            "sha256": hashlib.sha256(payload).hexdigest(),
            "size": len(payload),
        }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest_sha = sha256_bytes(canonical_json(manifest))

    state_path = root / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["batches"][0]["manifest_sha256"] = manifest_sha
    for pair in state["pairs"].values():
        for game in pair["games"].values():
            game["evidence"] = {
                "pgn_sha256": manifest["files"]["games.pgn"]["sha256"],
                "events_sha256": manifest["files"]["events.ndjson"]["sha256"],
                "manifest_sha256": manifest_sha,
            }

    chain_path = root / "events.chain.ndjson"
    prior = json.loads(chain_path.read_text(encoding="utf-8").splitlines()[0])
    event = dict(prior["event"])
    event["manifest_sha256"] = manifest_sha
    record = _event_record(1, "0" * 64, event)
    chain_path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    state["event_chain_count"] = 1
    state["event_chain_tip"] = record["sha256"]
    state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    _refresh_state_and_root_manifest(root)


class State12VerifierTests(unittest.TestCase):
    def test_git_blob_sha1_matches_git_object_header_formula(self):
        payload = b"hello\n"
        expected = hashlib.sha1(b"blob 6\0" + payload).hexdigest()
        self.assertEqual(git_blob_sha1_bytes(payload), expected)

    def test_manifest_recomputes_optional_git_blob_sha1_from_actual_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = b"\x00binary evidence\n"
            (root / "evidence.bin").write_bytes(payload)
            manifest = {
                "schema_version": 1,
                "files": {
                    "evidence.bin": {
                        "size": len(payload),
                        "sha256": hashlib.sha256(payload).hexdigest(),
                        "git_blob_sha1": git_blob_sha1_bytes(payload),
                    }
                },
                "file_count": 1,
            }
            (root / "artifact-manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            _verify_inventory(root, "artifact-manifest.json")
            manifest["files"]["evidence.bin"]["git_blob_sha1"] = "0" * 40
            (root / "artifact-manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "Git blob SHA-1 mismatch"):
                _verify_inventory(root, "artifact-manifest.json")

    def _remote_provenance_fixture(self):
        return {
            "repository": "owner/PyChess",
            "artifact_ids": ["700"],
            "run_ids": ["600"],
            "artifact_run_map": {"700": "600"},
            "commit_shas": {"harness_sha": "b" * 40},
            "artifact_digests": {"700": "a" * 64},
            "run_metadata": {"600": {
                "head_sha": "b" * 40,
                "head_branch": "review",
                "event": "workflow_dispatch",
                "created_at": "2026-12-27T00:00:00Z",
            }},
        }

    def test_remote_provenance_passes_only_when_repository_run_artifact_and_digest_match(self):
        provenance = self._remote_provenance_fixture()
        def fake_get(url):
            if url.endswith("/actions/runs/600"):
                return {
                    "id": 600,
                    "repository": {"full_name": "owner/PyChess"},
                    "head_sha": "b" * 40, "head_branch": "review",
                    "event": "workflow_dispatch", "created_at": "2026-12-27T00:00:00Z",
                }
            return {"artifacts": [{
                "id": 700, "expired": False, "digest": "sha256:" + "a" * 64,
            }]}
        self.assertEqual(verify_remote_provenance(provenance, expected_harness_sha="b" * 40, get_json=fake_get)["status"], "PASS")

    def test_remote_provenance_rejects_wrong_repository_artifact_and_commit(self):
        provenance = self._remote_provenance_fixture()
        def wrong_repo(url):
            return {
                "id": 600, "repository": {"full_name": "other/PyChess"},
                "head_sha": "b" * 40, "head_branch": "review",
                "event": "workflow_dispatch", "created_at": "2026-12-27T00:00:00Z",
            }
        self.assertEqual(verify_remote_provenance(provenance, expected_harness_sha="b" * 40, get_json=wrong_repo)["status"], "FAIL")

        def wrong_artifact(url):
            if url.endswith("/actions/runs/600"):
                return {
                    "id": 600, "repository": {"full_name": "owner/PyChess"},
                    "head_sha": "b" * 40, "head_branch": "review",
                    "event": "workflow_dispatch", "created_at": "2026-12-27T00:00:00Z",
                }
            return {"artifacts": [{"id": 701, "expired": False, "digest": "sha256:" + "a" * 64}]}
        self.assertEqual(verify_remote_provenance(provenance, expected_harness_sha="b" * 40, get_json=wrong_artifact)["status"], "FAIL")

        def wrong_commit(url):
            if url.endswith("/actions/runs/600"):
                return {
                    "id": 600, "repository": {"full_name": "owner/PyChess"},
                    "head_sha": "c" * 40, "head_branch": "review",
                    "event": "workflow_dispatch", "created_at": "2026-12-27T00:00:00Z",
                }
            return {"artifacts": [{"id": 700, "expired": False, "digest": "sha256:" + "a" * 64}]}
        self.assertEqual(verify_remote_provenance(provenance, expected_harness_sha="b" * 40, get_json=wrong_commit)["status"], "FAIL")

    def test_remote_provenance_is_not_tested_without_explicit_mapping(self):
        result = verify_remote_provenance(
            {"artifact_ids": ["700"], "run_ids": ["600"]},
            expected_harness_sha="b" * 40,
            get_json=lambda _url: self.fail("remote API should not be called"),
        )
        self.assertEqual(result["status"], "NOT TESTED")

    def test_full_fen_identity_detects_halfmove_and_fullmove_counter_changes(self):
        a = "8/8/8/8/8/8/4k3/6K1 w - - 0 1"
        b = "8/8/8/8/8/8/4k3/6K1 w - - 99 74"
        self.assertEqual(_canonical_epd(a), _canonical_epd(b))
        self.assertNotEqual(_canonical_fen_state(a), _canonical_fen_state(b))

    def test_full_fen_identity_requires_all_six_fields(self):
        with self.assertRaises(ValueError):
            _canonical_fen_state("8/8/8/8/8/8/4k3/6K1 w - -")

    def test_valid_derived_state12_passes_local_checks_and_is_not_called_original(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            report = verify_state12(root, classification="derived")
            statuses = {item["status"] for item in report["checks"]}
            self.assertNotIn("FAIL", statuses, json.dumps(report, ensure_ascii=False, indent=2))
            self.assertFalse(report["source_is_original"])
            self.assertEqual(report["source_classification"], "derived")
            self.assertIn("NOT TESTED", statuses)
            self.assertEqual(report["overall"], "BLOCKED")

    def test_event_rebuild_rejects_state_result_tampering_after_valid_rehash(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            state_path = root / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["pairs"]["1"]["games"]["candidate_white"]["result"] = "L"
            state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            rebuilt = [item for item in report["checks"] if item["name"] == "event_rebuilt_ledger"]
            self.assertEqual(len(rebuilt), 1)
            self.assertEqual(rebuilt[0]["status"], "FAIL")
            self.assertIn("state.json pair ledger differs", rebuilt[0]["detail"])

    def test_event_rebuild_rejects_duplicate_batch_commit_even_with_valid_chain(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            chain = root / "events.chain.ndjson"
            first = json.loads(chain.read_text(encoding="utf-8").splitlines()[0])
            duplicate = _event_record(2, first["sha256"], first["event"])
            chain.write_text(
                json.dumps(first, sort_keys=True) + "\n"
                + json.dumps(duplicate, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            state_path = root / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["event_chain_count"] = 2
            state["event_chain_tip"] = duplicate["sha256"]
            state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            rebuilt = [item for item in report["checks"] if item["name"] == "event_rebuilt_ledger"]
            self.assertEqual(len(rebuilt), 1)
            self.assertEqual(rebuilt[0]["status"], "FAIL")
            self.assertIn("Duplicate batch_committed", rebuilt[0]["detail"])

    def test_mixed_nodes_and_time_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root, mixed_resources=True)
            report = verify_state12(root, classification="derived")
            failed = [item for item in report["checks"] if item["status"] == "FAIL"]
            self.assertTrue(any("mixed resources" in item["detail"] for item in failed))
            self.assertEqual(report["overall"], "FAIL")

    def test_tampered_pgn_is_rejected_by_manifests_and_evidence_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            pgn = root / "batches" / "batch-state-12" / "games.pgn"
            pgn.write_text(pgn.read_text(encoding="utf-8") + "\n% altered\n", encoding="utf-8")
            report = verify_state12(root, classification="derived")
            failed = [item for item in report["checks"] if item["status"] == "FAIL"]
            self.assertTrue(failed)
            self.assertEqual(report["overall"], "FAIL")

    def test_original_label_cannot_be_claimed_for_derived_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            report = verify_state12(root, classification="original")
            self.assertEqual(report["overall"], "FAIL")
            self.assertFalse(report["source_is_original"])


    def test_event_chain_rejects_middle_record_deletion(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "events.chain.ndjson"
            events = [{"kind": f"test-{i}"} for i in range(3)]
            records = _test_chain_records(events)
            path.write_text(
                json.dumps(records[0], sort_keys=True) + "\n"
                + json.dumps(records[2], sort_keys=True) + "\n",
                encoding="utf-8",
            )
            state = {"event_chain_count": 3, "event_chain_tip": records[-1]["sha256"]}
            with self.assertRaisesRegex(ValueError, "sequence"):
                _verify_event_chain(path, state)

    def test_event_chain_rejects_reordered_records(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "events.chain.ndjson"
            records = _test_chain_records([{"kind": "first"}, {"kind": "second"}])
            path.write_text(
                json.dumps(records[1], sort_keys=True) + "\n"
                + json.dumps(records[0], sort_keys=True) + "\n",
                encoding="utf-8",
            )
            state = {"event_chain_count": 2, "event_chain_tip": records[-1]["sha256"]}
            with self.assertRaisesRegex(ValueError, "sequence"):
                _verify_event_chain(path, state)

    def test_event_chain_rejects_changed_event_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "events.chain.ndjson"
            record = _test_chain_records([{"kind": "batch_committed"}])[0]
            record["event"]["kind"] = "artifact_restored"
            path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
            state = {"event_chain_count": 1, "event_chain_tip": record["sha256"]}
            with self.assertRaisesRegex(ValueError, "hash/link mismatch"):
                _verify_event_chain(path, state)

    def test_event_chain_rejects_changed_previous_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "events.chain.ndjson"
            records = _test_chain_records([{"kind": "first"}, {"kind": "second"}])
            records[1] = _event_record(2, "f" * 64, records[1]["event"])
            path.write_text(
                "\n".join(json.dumps(item, sort_keys=True) for item in records) + "\n",
                encoding="utf-8",
            )
            state = {"event_chain_count": 2, "event_chain_tip": records[-1]["sha256"]}
            with self.assertRaisesRegex(ValueError, "hash/link mismatch"):
                _verify_event_chain(path, state)


    def test_event_chain_rejects_exact_duplicate_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "events.chain.ndjson"
            record = _test_chain_records([{"kind": "batch_committed"}])[0]
            path.write_text(
                json.dumps(record, sort_keys=True) + "\\n"
                + json.dumps(record, sort_keys=True) + "\\n",
                encoding="utf-8",
            )
            state = {"event_chain_count": 2, "event_chain_tip": record["sha256"]}
            with self.assertRaisesRegex(ValueError, "sequence"):
                _verify_event_chain(path, state)

    def test_state_ledger_rejects_pair_not_present_in_committed_events(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            state_path = root / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            extra = json.loads(json.dumps(state["pairs"]["12"]))
            extra["pair_id"] = 13
            state["pairs"]["13"] = extra
            state["target_pairs"] = 640
            state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            check = next(item for item in report["checks"] if item["name"] == "12_pair_24_game_ledger")
            self.assertEqual(check["status"], "FAIL")

    def test_state_ledger_rejects_pair_removed_after_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            state_path = root / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["pairs"].pop("12")
            state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            check = next(item for item in report["checks"] if item["name"] == "12_pair_24_game_ledger")
            self.assertEqual(check["status"], "FAIL")

    def test_rehashed_pgn_with_semantic_result_conflict_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            pgn_path = root / "batches" / "batch-state-12" / "games.pgn"
            pgn = pgn_path.read_text(encoding="utf-8")
            pgn = pgn.replace('[Result "1-0"]', '[Result "0-1"]', 1)
            pgn = pgn.replace("\n\n1-0\n", "\n\n0-1\n", 1)
            pgn_path.write_text(pgn, encoding="utf-8")
            _refresh_batch_manifest_and_state_links(root)
            report = verify_state12(root, classification="derived")
            check = next(item for item in report["checks"] if item["name"] == "event_rebuilt_ledger")
            self.assertEqual(check["status"], "FAIL")
            self.assertIn("PGN", check["detail"])

    def test_pair_ledger_rejects_same_real_game_under_two_distinct_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            state_path = root / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["pairs"]["2"]["games"]["candidate_white"]["fastchess_game_id"] = 1
            state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            check = next(item for item in report["checks"] if item["name"] == "12_pair_24_game_ledger")
            self.assertEqual(check["status"], "FAIL")
            self.assertIn("Duplicate Fastchess game ID", check["detail"])

    def test_committed_batch_cannot_be_relabelled_incomplete(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            manifest_path = root / "batches" / "batch-state-12" / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["complete"] = False
            manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            check = next(item for item in report["checks"] if item["name"] == "batch_manifest:batch-state-12")
            self.assertEqual(check["status"], "FAIL")
            self.assertIn("not complete", check["detail"])

    def test_state_counter_tampering_is_rejected_even_when_state_hash_is_refreshed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "artifact"
            _fixture(root)
            state_path = root / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["completed_pairs"] = 11
            state_path.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _refresh_state_and_root_manifest(root)
            report = verify_state12(root, classification="derived")
            check = next(item for item in report["checks"] if item["name"] == "event_chain_integrity_and_replay")
            self.assertEqual(check["status"], "FAIL")
            self.assertIn("completed_pairs", check["detail"])

    def test_remote_provenance_rejects_declared_harness_sha_mismatch(self):
        provenance = self._remote_provenance_fixture()
        provenance["commit_shas"]["harness_sha"] = "c" * 40
        result = verify_remote_provenance(
            provenance,
            expected_harness_sha="b" * 40,
            get_json=lambda _url: self.fail("remote API must not run for mismatched declared Harness SHA"),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("immutable experiment Harness SHA", result["detail"])

    def test_remote_provenance_rejects_run_metadata_sha_not_equal_to_harness(self):
        provenance = self._remote_provenance_fixture()
        provenance["run_metadata"]["600"]["head_sha"] = "c" * 40
        result = verify_remote_provenance(
            provenance,
            expected_harness_sha="b" * 40,
            get_json=lambda _url: self.fail("remote API must not run for self-declared SHA mismatch"),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("immutable Harness SHA", result["detail"])

    def test_remote_provenance_rejects_live_api_sha_not_equal_to_harness(self):
        provenance = self._remote_provenance_fixture()

        def wrong_live_sha(url):
            if url.endswith("/actions/runs/600"):
                return {
                    "id": 600, "repository": {"full_name": "owner/PyChess"},
                    "head_sha": "c" * 40, "head_branch": "review",
                    "event": "workflow_dispatch", "created_at": "2026-12-27T00:00:00Z",
                }
            return {"artifacts": [{"id": 700, "expired": False, "digest": "sha256:" + "a" * 64}]}

        result = verify_remote_provenance(
            provenance, expected_harness_sha="b" * 40, get_json=wrong_live_sha
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("live head_sha", result["detail"])

if __name__ == "__main__":
    unittest.main()
