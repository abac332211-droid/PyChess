from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest

from tools.benchmark_engine_ab_resume import (
    BASELINE_SHA, CANDIDATE_SHA, UCI_BLOB_SHA, PROTOCOL, REQUIRED_FILES, fastchess_opening_order, build_experiment_identity,
    ResumeError, aggregate_pairs, append_event, atomic_write_json,
    create_batch_manifest, get_experiment_id, hash_manifest, load_state, make_fastchess_stats_config,
    new_state, pentanomial_llr, quarantine_pair, record_pair_game, record_pair_attempt, register_batch, reconcile_event_chain,
    sha256_bytes, verify_batch_manifest, verify_event_chain,
)

A, B, C = "a"*64, "b"*64, "c"*64
FIXTURE_MANIFEST = {
    "schema_version": 1,
    "experiment_id": None,
    "batch_id": "batch-fixture",
    "required_files": [],
    "files": {},
    "missing_files": [],
    "unexpected_files": [],
    "complete": True,
}

def identity(mode="fixed_nodes"):
    order=[sha256_bytes(f"opening-{i}".encode()) for i in range(1,641)]
    order_sha=sha256_bytes(json.dumps(order,sort_keys=True,separators=(",",":")).encode())
    return {
        "baseline_sha":BASELINE_SHA,"candidate_sha":CANDIDATE_SHA,"harness_sha":"1"*40,
        "baseline_uci_blob_sha":UCI_BLOB_SHA,"candidate_uci_blob_sha":UCI_BLOB_SHA,
        "shared_uci_sha256":A,"fastchess_version":"fastchess v1.8.3-alpha",
        "fastchess_binary_sha256":B,"opening_seed":20261225,
        "opening_sha256":C,"opening_order_sha256":order_sha,"opening_order":order,
        "opening_count":640,"mode":mode,"protocol":copy.deepcopy(PROTOCOL),
    }

def ensure_fixture_batch(state):
    if not any(item.get("batch_id") == "batch-fixture" for item in state["batches"]):
        manifest = dict(FIXTURE_MANIFEST)
        manifest["experiment_id"] = state["experiment_id"]
        register_batch(state, "batch-fixture", manifest, "unit-test")


def game(state, gid, result, label):
    manifest = dict(FIXTURE_MANIFEST)
    # The digest is deterministic and matches the manifest registered by ensure_fixture_batch.
    manifest["experiment_id"] = state["experiment_id"]
    # The digest is identical to the manifest registered by ensure_fixture_batch.
    manifest_sha = hash_manifest(manifest)
    return {
        "status":"complete",
        "game_id":gid,
        "fastchess_game_id":gid,
        "batch_id":"batch-fixture",
        "result":result,
        "evidence":{
            "pgn_sha256":sha256_bytes((label+"pgn").encode()),
            "events_sha256":sha256_bytes((label+"events").encode()),
            "manifest_sha256":manifest_sha,
        },
    }


def add_pair(state, pair_id, outcomes):
    ensure_fixture_batch(state)
    opening=state["identity"]["opening_order"][pair_id-1]
    record_pair_game(state,pair_id,opening,"candidate_white",game(state,2*pair_id-1,outcomes[0],f"{pair_id}w"))
    record_pair_game(state,pair_id,opening,"candidate_black",game(state,2*pair_id,outcomes[1],f"{pair_id}b"))

class IdentityTests(unittest.TestCase):
    def test_build_experiment_identity_pins_binary_overlay_and_randomized_opening_order(self):
        with tempfile.TemporaryDirectory() as temp:
            binary=Path(temp)/"fastchess"
            binary.write_bytes(b"synthetic-pinned-fastchess")
            lines=[f"synthetic-epd-{i}" for i in range(640)]
            shared=b"shared uci overlay"
            built=build_experiment_identity(
                harness_sha="1"*40,shared_uci_bytes=shared,
                fastchess_version="fastchess v1.8.3-alpha",
                fastchess_binary=binary,opening_epd_lines=lines,mode="fixed_nodes",
            )
            expected=[sha256_bytes(line.encode()) for line in lines]
            expected=fastchess_opening_order(expected,20261225)
            self.assertEqual(built["opening_order"],expected)
            self.assertEqual(built["shared_uci_sha256"],sha256_bytes(shared))
            self.assertEqual(built["fastchess_binary_sha256"],sha256_bytes(binary.read_bytes()))

    def test_fastchess_mt19937_64_matches_reference_and_fisher_yates(self):
        # std::mt19937_64 seed 5489 reference output is 14514284786278117030.
        shuffled = fastchess_opening_order([str(i) for i in range(8)], 5489)
        self.assertEqual(shuffled, ["6", "2", "4", "5", "1", "0", "7", "3"])

    def test_state_checksum_detects_mutation(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"state.json"
            atomic_write_json(path,new_state(identity()))
            stored=json.loads(path.read_text())
            stored["completed_pairs"]=1
            path.write_text(json.dumps(stored))
            with self.assertRaises(ResumeError):
                load_state(path,identity())

    def test_locked_identity_and_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            state=new_state(identity())
            path=Path(temp)/"state.json"
            atomic_write_json(path,state)
            self.assertEqual(load_state(path,identity()),state)
            self.assertEqual(state["target_pairs"],640)
            self.assertEqual(get_experiment_id(identity()),state["experiment_id"])

    def test_mismatch_baseline_candidate_uci_seed_or_protocol_fails(self):
        variants=[]
        for key,value in (
            ("baseline_sha","2"*40),("candidate_sha","3"*40),
            ("candidate_uci_blob_sha","4"*40),("opening_seed",20261214),("opening_order_sha256","f"*64),
            ("protocol",{**PROTOCOL,"hash_mb":64}),
        ):
            changed=identity(); changed[key]=value; variants.append((key,changed))
        for key,changed in variants:
            with self.subTest(key=key), self.assertRaises(ResumeError): new_state(changed)

    def test_identity_mode_and_version_are_pinned(self):
        changed=identity(); changed["mode"]="other"
        with self.assertRaises(ResumeError): new_state(changed)
        changed=identity(); changed["fastchess_version"]="fastchess v1.8.2"
        with self.assertRaises(ResumeError): new_state(changed)
        # Exact version string emitted by the pinned Linux release in CI.
        changed=identity()
        changed["fastchess_version"]="fastchess alpha 1.8.3 compiled for ubuntu-22.04 20261107-d7b47e8 (CI)"
        self.assertEqual(new_state(changed)["identity"]["fastchess_version"], changed["fastchess_version"])
        changed=identity()
        changed["fastchess_version"]="fastchess 1.8.3 compiled for ubuntu-22.04 (stable)"
        with self.assertRaises(ResumeError): new_state(changed)
        self.assertNotEqual(get_experiment_id(identity()),get_experiment_id(identity("fixed_time")))

class EventChainTests(unittest.TestCase):
    def test_append_and_verify_chain(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"events.ndjson"; state=new_state(identity())
            append_event(path,state,{"kind":"batch_started"})
            append_event(path,state,{"kind":"batch_finished"})
            self.assertEqual(len(verify_event_chain(path,state)),2)

    def test_reconcile_batch_commit_after_snapshot_before_final_state_write(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            state=new_state(identity())
            manifest={"schema_version":1,"experiment_id":state["experiment_id"],
                      "batch_id":"batch-journal","files":{},"required_files":[],
                      "missing_files":[],"unexpected_files":[],"complete":True}
            register_batch(state,"batch-journal",manifest,"producer-run")
            path=root/"events.chain.ndjson"
            append_event(path,state,{"kind":"batch_committed","batch_id":"batch-journal",
                                     "manifest_sha256":hash_manifest(manifest),
                                     "completed_pairs":0})
            # Simulate power loss after durable NDJSON append but before the last Snapshot write.
            stale=new_state(identity())
            stale["batches"]=copy.deepcopy(state["batches"])
            entries=reconcile_event_chain(path,stale)
            self.assertEqual(len(entries),1)
            self.assertEqual(stale["event_chain_count"],1)
            atomic_write_json(root/"state.json",stale)
            self.assertEqual(load_state(root/"state.json",identity())["event_chain_count"],1)

    def test_uncommitted_or_foreign_journal_tail_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            state=new_state(identity())
            path=root/"events.chain.ndjson"
            append_event(path,state,{"kind":"batch_committed","batch_id":"missing",
                                     "manifest_sha256":"f"*64,"completed_pairs":0})
            stale=new_state(identity())
            with self.assertRaises(ResumeError):
                reconcile_event_chain(path,stale)

    def test_torn_or_tampered_event_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"events.ndjson"; state=new_state(identity())
            append_event(path,state,{"kind":"checkpoint"})
            path.write_bytes(path.read_bytes()+b'{"sequence":2')
            with self.assertRaises(ResumeError): verify_event_chain(path)
            raw=json.loads(path.read_text().splitlines()[0]); raw["event"]["kind"]="forged"
            path.write_text(json.dumps(raw)+"\\n")
            with self.assertRaises(ResumeError): verify_event_chain(path)

class ManifestTests(unittest.TestCase):
    def write_batch(self,root):
        d=root/"batch-0001"; d.mkdir()
        for name in REQUIRED_FILES: (d/name).write_text("evidence:"+name+"\\n")
        return d

    def test_manifest_and_batch_registration_are_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); state=new_state(identity()); d=self.write_batch(root)
            manifest=create_batch_manifest(d,state["experiment_id"],"batch-0001")
            self.assertTrue(verify_batch_manifest(d,state["experiment_id"])["complete"])
            self.assertTrue(register_batch(state,"batch-0001",manifest,"111"))
            self.assertFalse(register_batch(state,"batch-0001",manifest,"222"))
            self.assertEqual(len(state["batches"]),1)

    def test_manifest_detects_tamper_missing_and_extra_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); state=new_state(identity()); d=self.write_batch(root)
            create_batch_manifest(d,state["experiment_id"],"batch-0001")
            (d/"games.pgn").write_text("tampered")
            with self.assertRaises(ResumeError): verify_batch_manifest(d,state["experiment_id"])
            (d/"games.pgn").write_text("evidence:games.pgn\\n")
            (d/"stderr.txt").unlink()
            with self.assertRaises(ResumeError): verify_batch_manifest(d,state["experiment_id"])
            (d/"stderr.txt").write_text("evidence:stderr.txt\\n")
            (d/"extra.txt").write_text("extra")
            with self.assertRaises(ResumeError): verify_batch_manifest(d,state["experiment_id"])

    def test_manifest_rejects_symlinked_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); state=new_state(identity()); d=self.write_batch(root)
            create_batch_manifest(d,state["experiment_id"],"batch-0001")
            target=root/"outside.txt"; target.write_text("outside")
            (d/"stderr.txt").unlink()
            (d/"stderr.txt").symlink_to(target)
            with self.assertRaises(ResumeError):
                verify_batch_manifest(d,state["experiment_id"])

    def test_import_verified_batch_registers_pair_evidence_once(self):
        from tools.benchmark_engine_ab_resume import import_verified_batch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            state=new_state(identity())
            batch=root/"batch-0001"
            batch.mkdir()
            for name in REQUIRED_FILES:
                (batch/name).write_text("actual evidence fixture: "+name+"\n")
            manifest=create_batch_manifest(batch,state["experiment_id"],"batch-0001")
            leg={
                "pair_id":1,"candidate_color":"candidate_white","candidate_result":"W",
                "canonical_game_id":1,"fastchess_game_id":1,
                "opening_sha256":state["identity"]["opening_order"][0],
            }
            import_verified_batch(state,batch,"batch-0001","producer-run",[leg])
            self.assertEqual(state["completed_pairs"],0)
            self.assertEqual(state["pairs"]["1"]["games"]["candidate_white"]["evidence"]["manifest_sha256"],
                             hash_manifest(manifest))
            import_verified_batch(state,batch,"batch-0001","consumer-run",[leg])
            self.assertEqual(len(state["batches"]),1)
            self.assertEqual(len(state["pairs"]["1"]["games"]),1)

    def test_incomplete_evidence_is_marked_and_not_accepted_as_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)/"batch"; d.mkdir()
            for name in REQUIRED_FILES[:-1]: (d/name).write_text("x")
            manifest=create_batch_manifest(d,"e"*64,"batch")
            self.assertFalse(manifest["complete"])
            verify_batch_manifest(d,"e"*64,require_complete=False)
            with self.assertRaises(ResumeError): verify_batch_manifest(d,"e"*64)

    def test_batch_id_reuse_with_changed_manifest_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); state=new_state(identity()); d=self.write_batch(root)
            first=create_batch_manifest(d,state["experiment_id"],"batch-0001")
            register_batch(state,"batch-0001",first,"1")
            (d/"games.pgn").write_text("changed")
            second=create_batch_manifest(d,state["experiment_id"],"batch-0001")
            with self.assertRaises(ResumeError): register_batch(state,"batch-0001",second,"2")

class PairLedgerTests(unittest.TestCase):
    def test_aborted_attempt_is_preserved_but_not_counted(self):
        state=new_state(identity())
        ensure_fixture_batch(state)
        opening=state["identity"]["opening_order"][0]
        self.assertTrue(record_pair_attempt(
            state,1,opening,"candidate_white","batch-fixture","started",
            fastchess_game_id=1,
        ))
        self.assertTrue(record_pair_attempt(
            state,1,opening,"candidate_white","batch-fixture","aborted",
            fastchess_game_id=1,reason="SIGTERM after first complete leg",
        ))
        self.assertEqual(aggregate_pairs(state)["completed_pairs"],0)
        self.assertEqual(aggregate_pairs(state)["games"],0)
        self.assertEqual(len(state["pairs"]["1"]["attempts"]),2)

    def test_single_finished_leg_is_not_a_pair(self):
        state=new_state(identity()); ensure_fixture_batch(state); opening=state["identity"]["opening_order"][0]
        record_pair_game(state,1,opening,"candidate_white",game(state,1,"W","first"))
        result=aggregate_pairs(state)
        self.assertEqual((result["completed_pairs"],result["games"]),(0,0))
        self.assertEqual(sum(result["pentanomial_counts"].values()),0)

    def test_exact_game_replay_is_idempotent_conflict_is_rejected(self):
        state=new_state(identity()); add_pair(state,1,("W","D"))
        opening=state["pairs"]["1"]["opening_sha256"]
        self.assertFalse(record_pair_game(state,1,opening,"candidate_white",
                                           state["pairs"]["1"]["games"]["candidate_white"]))
        with self.assertRaises(ResumeError):
            record_pair_game(state,1,opening,"candidate_white",game(state,1,"L","conflict"))

    def test_duplicate_game_id_and_changed_opening_fail(self):
        state=new_state(identity()); ensure_fixture_batch(state); opening=state["identity"]["opening_order"][0]
        record_pair_game(state,1,opening,"candidate_white",game(state,1,"W","first"))
        with self.assertRaises(ResumeError):
            record_pair_game(state,1,opening,"candidate_black",game(state,1,"D","duplicate"))
        with self.assertRaises(ResumeError):
            record_pair_game(state,1,sha256_bytes(b"other"),"candidate_black",game(state,2,"D","second"))

    def test_quarantined_pair_blocks_all_statistics(self):
        state=new_state(identity()); add_pair(state,1,("W","W"))
        quarantine_pair(state,2,"NDJSON final event truncated",["batch-2"])
        with self.assertRaises(ResumeError): aggregate_pairs(state)

    def test_pair_ids_must_be_a_contiguous_prefix(self):
        state=new_state(identity()); add_pair(state,1,("W","D")); add_pair(state,3,("L","D"))
        with self.assertRaises(ResumeError): aggregate_pairs(state)

class StatisticsTests(unittest.TestCase):
    def test_all_pentanomial_bins(self):
        cases={
            ("L","L"):"LL",("L","D"):"LD",("D","L"):"LD",
            ("L","W"):"WL_DD",("W","L"):"WL_DD",("D","D"):"WL_DD",
            ("D","W"):"WD",("W","D"):"WD",("W","W"):"WW",
        }
        for outcomes,expected in cases.items():
            with self.subTest(outcomes=outcomes):
                state=new_state(identity()); add_pair(state,1,outcomes)
                self.assertEqual(aggregate_pairs(state)["pentanomial_counts"][expected],1)

    def test_continuous_segmented_and_mid_pair_recovery_are_bit_identical(self):
        outcomes=[
            ("W","W"),("D","W"),("L","D"),("W","L"),("D","D"),("L","L"),
            ("W","D"),("D","L"),("W","W"),("L","W"),("D","D"),("W","L"),
        ]
        continuous=new_state(identity())
        for i,pair in enumerate(outcomes,1): add_pair(continuous,i,pair)
        segmented=new_state(identity())
        for i,pair in enumerate(outcomes[:4],1): add_pair(segmented,i,pair)
        for i,pair in enumerate(outcomes[4:8],5): add_pair(segmented,i,pair)
        for i,pair in enumerate(outcomes[8:],9): add_pair(segmented,i,pair)
        recovered=new_state(identity())
        for i,pair in enumerate(outcomes[:6],1): add_pair(recovered,i,pair)
        opening=recovered["identity"]["opening_order"][6]
        record_pair_game(recovered,7,opening,"candidate_white",game(recovered,13,outcomes[6][0],"saved-first-leg"))
        # Repair the missing color before allowing the scheduler to advance.
        record_pair_game(recovered,7,opening,"candidate_black",game(recovered,14,outcomes[6][1],"recovered-second-leg"))
        for i,pair in enumerate(outcomes[7:],8): add_pair(recovered,i,pair)
        a,b,c=map(aggregate_pairs,(continuous,segmented,recovered))
        keys=("completed_pairs","games","candidate_game_wdl","candidate_color_wdl",
              "pentanomial_counts","decision","finish_reason","stopping_pair")
        for key in keys:
            self.assertEqual(a[key],b[key],key); self.assertEqual(a[key],c[key],key)
        self.assertEqual(a["log_likelihood_hex"],b["log_likelihood_hex"])
        self.assertEqual(a["log_likelihood_hex"],c["log_likelihood_hex"])

    def test_exact_regularization_and_unrounded_llr(self):
        result=pentanomial_llr({"LL":0,"LD":0,"WL_DD":0,"WD":0,"WW":3})
        self.assertEqual(result["effective_counts"],[0.001,0.001,0.001,0.001,3.0])
        self.assertEqual(float.fromhex(result["log_likelihood_hex"]),result["log_likelihood"])
        self.assertNotEqual(result["log_likelihood"],round(result["log_likelihood"],2))

    def test_logistic_pentanomial_decisions_hit_accepted_floors(self):
        from tools.benchmark_engine_ab import minimum_rounds_for_h0, minimum_rounds_for_h1
        h0,h1=minimum_rounds_for_h0(max_rounds=640),minimum_rounds_for_h1(max_rounds=640)
        self.assertEqual((h0,h1),(511,513))
        self.assertEqual(pentanomial_llr({"LL":h0,"LD":0,"WL_DD":0,"WD":0,"WW":0})["decision"],"h0_accepted")
        self.assertEqual(pentanomial_llr({"LL":0,"LD":0,"WL_DD":0,"WD":0,"WW":h1})["decision"],"h1_accepted")

    def test_fastchess_config_is_rebuilt_in_candidate_perspective(self):
        state = new_state(identity())
        add_pair(state, 1, ("W", "D"))
        add_pair(state, 2, ("L", "W"))
        config = make_fastchess_stats_config({
            "engines": [{"name": "PyChess-candidate"}, {"name": "PyChess-baseline"}]
        }, state)
        entry = config["stats"]["PyChess-candidate vs PyChess-baseline"]
        self.assertEqual((entry["wins"], entry["losses"], entry["draws"]), (2, 1, 1))
        self.assertEqual((entry["penta_WW"], entry["penta_WD"]), (0, 1))
        self.assertEqual((entry["penta_WL"], entry["penta_DD"]), (1, 0))
        self.assertEqual((entry["penta_LD"], entry["penta_LL"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
