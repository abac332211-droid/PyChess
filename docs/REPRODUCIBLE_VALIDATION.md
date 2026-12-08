# Reproducible validation environment — PyChess v5.4.2

## Scope

The engine modules visible in this review snapshot use the Python standard library. The optional `chess` distribution supplies the `chess` namespace used by `pychess_engine/syzygy.py` and enables the Syzygy adapter tests. CI pins this wheel and verifies its SHA-256 digest through `requirements-test.txt`.

## Python matrix

CI runs the test job on Python 3.11, 3.12, and 3.13. Python 3.11+ is required by the pinned `chess==2.0.0` dependency. The matrix is a compatibility target, not a claim that the current incomplete branch has passed on those interpreters.

## Local setup

From a clean checkout, after restoring the exact v5.4.1 baseline files:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements-test.txt
python -m compileall -q engine.py pychess_engine tests
python -m unittest discover -v
python engine.py selftest
python engine.py verify
python engine.py perft
```

Record the output, exit code, OS, Python version, dependency installation log, and exact Git commit SHA. Do not report skipped tests as passed; include each skip reason.

## CI gates

`.github/workflows/ci.yml` first checks that all eight exact baseline files are present. The test matrix is dependent on that gate, so tests are deliberately skipped while the source tree is incomplete. This prevents a misleading green CI result from a partial source snapshot.

After the source gate passes, CI compiles the source, runs unittest, selftest, verify, perft, and a basic UCI handshake.

## Dependency licensing

The `chess` distribution is GPL-3.0-or-later. It is currently declared as a development/test dependency for Syzygy integration; its presence does not by itself establish that the PyChess repository may be redistributed with it bundled. Review licensing and distribution obligations before producing a packaged release.
