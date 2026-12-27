from __future__ import annotations

import json
import threading
import unittest
import urllib.error

from tools.search61_durable_claims import (
    DurableClaimError,
    operation_key,
    reserve_durable_claim,
)


class _Response:
    def __init__(self, body, status=201):
        self.status = status
        self._body = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self._body


class _AtomicFakeStore:
    """One shared transactional ledger standing in for the external service."""

    def __init__(self):
        self.lock = threading.Lock()
        self.claims = {}

    def opener(self, request, timeout):
        self.assert_request(request, timeout)
        payload = json.loads(request.data.decode("utf-8"))
        key = payload["operation_key"]
        resume = payload["resume"]
        with self.lock:
            if resume is None:
                if key in self.claims:
                    raise urllib.error.HTTPError(request.full_url, 409, "duplicate", {}, None)
                body = {
                    "status": "CLAIMED",
                    "durability": "persistent-atomic",
                    "claim_id": f"claim-{len(self.claims) + 1}",
                    "operation_key": key,
                    "experiment_id": payload["experiment_id"],
                    "batch_id": payload["batch_id"],
                    "run_id": payload["run"]["id"],
                    "head_sha": payload["run"]["head_sha"],
                    "command_sha256": payload["command_sha256"],
                    "config_sha256": payload["config_sha256"],
                    "lease_epoch": 1,
                }
                self.claims[key] = {
                    "body": body,
                    "state": "running",
                    "checkpoint_sha256": None,
                }
                return _Response(body)
            prior_key = resume["resume_of_operation_key"]
            prior = self.claims.get(prior_key)
            if (
                prior is None
                or prior["state"] != "interrupted"
                or prior["checkpoint_sha256"] != resume["checkpoint_sha256"]
            ):
                raise urllib.error.HTTPError(request.full_url, 409, "resume not authorized", {}, None)
            if key in self.claims:
                raise urllib.error.HTTPError(request.full_url, 409, "duplicate resume", {}, None)
            body = {
                "status": "RESUMED",
                "durability": "persistent-atomic",
                "claim_id": f"claim-{len(self.claims) + 1}",
                "operation_key": key,
                "experiment_id": payload["experiment_id"],
                "batch_id": payload["batch_id"],
                "run_id": payload["run"]["id"],
                "head_sha": payload["run"]["head_sha"],
                "command_sha256": payload["command_sha256"],
                "config_sha256": payload["config_sha256"],
                "lease_epoch": 2,
                "resume_of_operation_key": prior_key,
                "checkpoint_sha256": resume["checkpoint_sha256"],
            }
            self.claims[key] = {"body": body, "state": "running", "checkpoint_sha256": None}
            prior["state"] = "resumed"
            return _Response(body)

    @staticmethod
    def assert_request(request, timeout):
        assert request.full_url.startswith("https://claims.example.test/")
        assert timeout == 10
        assert request.get_header("Authorization") == "Bearer test-token"
        assert request.get_header("Idempotency-key")


def _environment(run_id):
    return {
        "SEARCH61_CLAIM_API_URL": "https://claims.example.test",
        "SEARCH61_CLAIM_API_TOKEN": "test-token",
        "GITHUB_REPOSITORY": "owner/PyChess",
        "GITHUB_RUN_ID": str(run_id),
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW": "SEARCH-61",
        "GITHUB_SHA": "a" * 40,
    }


class DurableClaimClientTests(unittest.TestCase):
    def _claim(self, store, *, run_id, operation_id="op-1", batch_id="batch-1",
               resume_of_operation_key=None, checkpoint_sha256=None):
        return reserve_durable_claim(
            experiment_id="e" * 64,
            operation_id=operation_id,
            batch_id=batch_id,
            command=["/usr/bin/fastchess", "-rounds", "1"],
            run_key=f"github:owner/PyChess:{run_id}",
            run_attempt="1",
            config_sha256="f" * 64,
            resume_of_operation_key=resume_of_operation_key,
            checkpoint_sha256=checkpoint_sha256,
            environ=_environment(run_id),
            opener=store.opener,
        )

    def test_same_operation_is_rejected_across_independent_runner_ids(self):
        store = _AtomicFakeStore()
        barrier = threading.Barrier(2)
        outcomes = []
        outcome_lock = threading.Lock()

        def worker(run_id):
            barrier.wait(timeout=2)
            try:
                result = self._claim(store, run_id=run_id)
                item = ("accepted", result["claim_id"])
            except DurableClaimError:
                item = ("rejected", None)
            with outcome_lock:
                outcomes.append(item)

        workers = [
            threading.Thread(target=worker, args=(61001,)),
            threading.Thread(target=worker, args=(61002,)),
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=3)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual(sum(item[0] == "accepted" for item in outcomes), 1)
        self.assertEqual(sum(item[0] == "rejected" for item in outcomes), 1)
        self.assertEqual(len(store.claims), 1)

    def test_new_batch_with_new_operation_id_is_accepted(self):
        store = _AtomicFakeStore()
        first = self._claim(store, run_id=61001)
        second = self._claim(
            store, run_id=61002, operation_id="op-2", batch_id="batch-2"
        )
        self.assertNotEqual(first["operation_key"], second["operation_key"])
        self.assertEqual(len(store.claims), 2)

    def test_retry_of_an_already_claimed_operation_is_rejected(self):
        store = _AtomicFakeStore()
        first = self._claim(store, run_id=61001)
        with self.assertRaisesRegex(DurableClaimError, "duplicate launch denied"):
            self._claim(store, run_id=61002)
        self.assertEqual(len(store.claims), 1)
        self.assertTrue(first["claim_id"])

    def test_checkpointed_resume_requires_matching_prior_claim_and_checkpoint(self):
        store = _AtomicFakeStore()
        first = self._claim(store, run_id=61001)
        checkpoint = "c" * 64
        store.claims[first["operation_key"]]["state"] = "interrupted"
        store.claims[first["operation_key"]]["checkpoint_sha256"] = checkpoint
        resumed = self._claim(
            store,
            run_id=61002,
            operation_id="op-resume-1",
            batch_id="batch-repair-1",
            resume_of_operation_key=first["operation_key"],
            checkpoint_sha256=checkpoint,
        )
        self.assertEqual(resumed["status"], "RESUMED")
        self.assertEqual(resumed["resume_of_operation_key"], first["operation_key"])

    def test_resume_without_the_exact_saved_checkpoint_is_rejected(self):
        store = _AtomicFakeStore()
        first = self._claim(store, run_id=61001)
        store.claims[first["operation_key"]]["state"] = "interrupted"
        store.claims[first["operation_key"]]["checkpoint_sha256"] = "c" * 64
        with self.assertRaises(DurableClaimError):
            self._claim(
                store,
                run_id=61002,
                operation_id="op-resume-1",
                batch_id="batch-repair-1",
                resume_of_operation_key=first["operation_key"],
                checkpoint_sha256="d" * 64,
            )

    def test_missing_service_configuration_fails_closed(self):
        with self.assertRaisesRegex(DurableClaimError, "not configured"):
            reserve_durable_claim(
                experiment_id="e" * 64,
                operation_id="op",
                batch_id="batch",
                command=["fastchess"],
                run_key="github:owner/PyChess:1",
                run_attempt="1",
                environ={"GITHUB_REPOSITORY": "owner/PyChess", "GITHUB_RUN_ID": "1"},
                opener=lambda *_args, **_kwargs: self.fail("No external request is allowed"),
            )


    def test_claim_response_is_bound_to_exact_config_digest(self):
        store = _AtomicFakeStore()
        claim = self._claim(store, run_id=61001)
        self.assertEqual(store.claims[claim["operation_key"]]["body"]["config_sha256"], "f" * 64)

    def test_run_key_must_match_repository_and_run_id(self):
        with self.assertRaisesRegex(DurableClaimError, "Run key"):
            reserve_durable_claim(
                experiment_id="e" * 64, operation_id="op", batch_id="batch",
                command=["fastchess"], run_key="github:other/repo:61001", run_attempt="1",
                environ=_environment(61001),
                opener=lambda *_args, **_kwargs: self.fail("network must not be reached"),
            )

    def test_redirect_status_is_rejected(self):
        with self.assertRaisesRegex(DurableClaimError, "unexpected HTTP status"):
            reserve_durable_claim(
                experiment_id="e" * 64, operation_id="op", batch_id="batch",
                command=["fastchess"], run_key="github:owner/PyChess:61001", run_attempt="1",
                environ=_environment(61001), opener=lambda *_args, **_kwargs: _Response({}, 302),
            )

    def test_wrong_service_response_binding_fails_closed(self):
        environment = _environment(61001)
        def bad_opener(_request, timeout):
            return _Response({
                "status": "CLAIMED",
                "durability": "persistent-atomic",
                "claim_id": "claim-1",
                "operation_key": "f" * 64,
                "experiment_id": "e" * 64,
                "batch_id": "batch-1",
                "run_id": "61001",
                "head_sha": "a" * 40,
                "command_sha256": "b" * 64,
                "config_sha256": "f" * 64,
                "lease_epoch": 1,
            })

        with self.assertRaisesRegex(DurableClaimError, "does not bind"):
            reserve_durable_claim(
                experiment_id="e" * 64,
                operation_id="op-1",
                batch_id="batch-1",
                command=["fastchess"],
                run_key="github:owner/PyChess:61001",
                run_attempt="1",
                environ=environment,
                opener=bad_opener,
            )


if __name__ == "__main__":
    unittest.main()
