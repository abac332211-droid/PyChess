# PyChess v5.4.2 — Execution Evidence Report

**Branch:** `review/pychess-v5.4.2`  
**Commit under CI:** `7ca69c70a73032d7afae072e724c9ea20935ae3f`  
**CI workflow:** `.github/workflows/ci.yml`  
**Workflow run:** [Run #7 — 48021176254](https://github.com/abac332211-droid/PyChess/actions/runs/48021176254)  
**Run event:** push  
**Run conclusion:** **failure by design at the source-completeness gate**  
**Run started:** 2026-12-08 08:36:22 UTC

## 1. What actually executed

GitHub Actions checked out the exact commit `7ca69c70a73032d7afae072e724c9ea20935ae3f`, selected CPython **3.12.16**, and executed the `Source completeness gate`.

The source gate exited with code **1** after detecting all eight required v5.4.1 baseline paths were absent:

1. `pychess_engine/__init__.py`
2. `pychess_engine/constants.py`
3. `pychess_engine/eval.py`
4. `pychess_engine/book.py`
5. `pychess_engine/perft.py`
6. `tests/test_zobrist_and_moves.py`
7. `tests/test_perft.py`
8. `tests/test_eval.py`

The log explicitly printed `BLOCKED: exact v5.4.1 baseline is not restored.` and ended with `Process completed with exit code 1.`

## 2. What did not execute

The dependent test matrix job (`Tests (Python ...)`) was **skipped** because `source-completeness` failed. Therefore this run provides no passing or failing runtime result for any of the following:

- `python -m unittest discover -v`
- `python engine.py selftest`
- `python engine.py verify`
- `python engine.py perft`
- UCI smoke tests
- UCI concurrency stress tests
- performance or match testing

No skipped test is being counted as passed. No engine test command was executed in this run.

## 3. Why this is a useful failure

The workflow now prevents an incomplete source snapshot from receiving a misleading green test result. It checked out the requested commit successfully and reached the explicit baseline-file assertion. The failure is the expected guard against running acceptance tests with missing source, not a reproduced chess-engine defect.

## 4. Status

- [x] Workflow YAML was accepted by GitHub Actions and a runner started.
- [x] Exact commit checkout was confirmed in the job log.
- [x] Python 3.12.16 setup completed.
- [x] The source gate identified all eight missing files.
- [ ] Exact v5.4.1 baseline restored from original source.
- [ ] Full unittest/selftest/verify/perft suite executed.
- [ ] UCI protocol and concurrency acceptance suite executed.
- [ ] Performance/strength evaluation completed.
- [ ] Release artifact built and tested.

**Decision:** source-completeness gate remains blocked. Do not merge or release. The next required input is the exact original v5.4.1 source archive or an immutable repository commit/tag that contains all eight files.


## 5. Confirmation on the latest branch head

After the evidence report and PR/README links were committed, GitHub Actions ran again against the then-current branch head:

- Commit: `0ba45c8f0193a4c146d665e52b85fb32b41564ae`
- Run: [Run #13 — 48021376860](https://github.com/abac332211-droid/PyChess/actions/runs/48021376860)
- Python setup: CPython 3.12.16 — success.
- Source completeness gate: **failure, exit code 1**.
- All same eight baseline files: **missing**.
- Dependent test matrix: **skipped**.

The latest-head run confirms the blocker was not resolved by the documentation changes. No engine acceptance test was executed on this commit either.
