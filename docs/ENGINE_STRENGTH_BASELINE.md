# PyChess Engine Strength Baseline — Protocol and Runbook

## Purpose

This document defines a reproducible, node-limited paired-game comparison between two PyChess engine source trees. Its first run is a **pipeline and repeatability pilot**, not a statistically valid Elo estimate. It does not configure SPRT and must not be used to claim a playing-strength gain from a small sample.

The harness is `tools/run_engine_match_baseline.py`. It uses Fastchess to manage UCI games and python-chess 2.0.0 only to validate the fixed EPD suite and the resulting PGN.

## Controlled variables

The runner applies the same settings to both players:

| Setting | Default | Rationale |
|---|---:|---|
| Python interpreter | same selected Python 3.11 or 3.12 | Avoid interpreter-version asymmetry |
| Nodes per move | 10,000 | Compare search decisions under a fixed node budget |
| Hash | 32 MB | Equal transposition-table budget |
| Threads | 1 | The current PyChess engine searches on one thread |
| OwnBook | false | Remove the built-in 20-line opening book from engine decisions |
| Deterministic | true | Avoid randomized book selection and improve repeatability |
| Games per opening | 2 | Fastchess runs both colour assignments |
| Concurrency | 1 | Avoid CPU contention in the pilot |
| Variant | standard | Keep rule set consistent |
| Max moves | 200 | Bound pathological unfinished games |
| Opening order | sequential EPD | Fixed suite and ordering |
| SPRT | disabled | Pilot data is not sufficient for a rating conclusion |

The script captures both Git commits, clean/dirty state, SHA-256 fingerprints of `engine.py` and `pychess_engine/**/*.py`, Python and Fastchess versions, hardware/platform metadata, exact Fastchess argv, stdout, stderr, EPD, PGN and a machine-readable summary. It refuses a comparison when the actual engine-source fingerprints are identical, even if documentation or tests make the enclosing commits different.

The built-in suite has 20 named legal opening positions. An external EPD file can replace it. Duplicate or illegal EPD positions are rejected. The result PGN must contain exactly two completed games per selected opening with opposite colour assignments; otherwise validation fails and no completed summary is produced.

## Prepare two clean worktrees

Example using `main` as the reference and the engine-development branch as the candidate:

```bash
git worktree add ../PyChess-baseline main
git worktree add ../PyChess-candidate engine/development-review-v5.4.5-2026-12-09
python -m pip install --require-hashes -r requirements-test.txt
```

The two worktrees must contain different engine-source fingerprints and should be clean. The run output directory must be outside both worktrees.

## Prepare a dry run

```bash
python tools/run_engine_match_baseline.py \
  --baseline-dir ../PyChess-baseline \
  --candidate-dir ../PyChess-candidate \
  --output-dir ../engine-pilot-2026-12-09
```

Without `--execute`, the program validates both source trees, prepares the EPD suite and writes the manifest and exact command without starting games. Review `manifest.json`, `openings.epd` and the Fastchess command printed to the terminal.

## Execute the pilot

Install a Fastchess binary from the official release channel, record its version, then run:

```bash
python tools/run_engine_match_baseline.py \
  --baseline-dir ../PyChess-baseline \
  --candidate-dir ../PyChess-candidate \
  --output-dir ../engine-pilot-2026-12-09 \
  --nodes-per-move 10000 \
  --hash-mb 32 \
  --concurrency 1 \
  --execute
```

To use an external opening suite, add `--opening-file /path/to/suite.epd`. To change the number of opening rounds, use `--rounds N`; N cannot exceed the number of unique positions in the suite. The runner refuses dirty worktrees by default. Use `--allow-dirty` only when intentionally measuring an uncommitted snapshot; the complete dirty-file list is then saved in the manifest.

## Evidence outputs

| File | Purpose |
|---|---|
| `manifest.json` | Commit IDs, source fingerprints, hardware, settings, exact command and run status |
| `openings.epd` | Exact opening input copied into the evidence directory |
| `match.pgn` | Completed games in UCI notation with nodes, NPS and PV annotations |
| `fastchess.stdout.log` | Tournament output |
| `fastchess.stderr.log` | Diagnostics and warnings |
| `summary.json` | Game count, paired-opening validation, candidate W/D/L and pilot score |

The PGN validator checks both colour assignments for every opening and verifies all games are completed. A PGN that cannot prove the expected pairing is not accepted as a valid comparison.

## Interpretation rules

1. The first default run is 20 paired openings / 40 games. This validates the measurement pipeline; it is not enough for an Elo claim.
2. Report W/D/L, candidate score, node count and runtime data separately. Never infer strength from NPS alone.
3. Do not compare runs made with different Python versions, Hash sizes, node budgets, book settings, tablebase contents or opening suites as if they were controlled pairs.
4. A meaningful strength test requires a larger pre-registered match, balanced openings and colours, fixed settings, preserved PGNs, and a preselected statistical method such as SPRT with documented hypotheses and error rates.
5. No SPRT configuration is enabled by this pilot runner. Do not add it after looking at the results; define the hypothesis and bounds before a formal run.
6. Keep engine-source changes isolated. A match that combines move-generator, search and evaluation changes cannot tell which change caused the result.

## Fastchess reference

- Official project: https://github.com/Disservin/fastchess
- Command-line manual: https://github.com/Disservin/fastchess/blob/master/man.md
- The manual defines engine command/args/working-directory options, per-engine node limits, paired game rounds, EPD openings and PGN export. The exact Fastchess version is recorded by the runner and must be held constant across compared runs.


## Automated CI pilot

The dedicated branch now contains .github/workflows/engine-strength-pilot.yml. It performs a real matched-engine run with the following pinned inputs:

- Baseline engine tree: main snapshot ba76826c53344c94bb18b6bb6774617c80f2d675.
- Candidate: the engine-development branch commit checked out by that workflow run.
- Fastchess: v1.8.3-alpha (official Linux x86-64 release archive), SHA-256 7ab4879eda78de88f210d87c04c65f9ea274d20e18d4f1745c6a3ddd8ef35d7e.
- Python: 3.12, using the repository's hash-pinned python-chess==2.0.0 test dependency.
- Match size: 20 EPD openings, -rounds 20 -repeat, i.e. 40 games with the two colour assignments.
- Search settings: 10,000 nodes per move, Hash 32 MB, Threads 1, OwnBook false, Deterministic true, concurrency 1.
- The workflow uploads its evidence directory even on failure, so a failed attempt can be diagnosed from the manifest and logs rather than discarded.

The first actual attempt, [run 48277600186](https://github.com/abac332211-droid/PyChess/actions/runs/48277600186), stopped before starting a game. The cause was literal quote characters retained inside file="..." after constructing a subprocess argv list without a shell. The runner was corrected to pass raw key=value argv fields as single arguments, and the test now asserts that event names and paths are not shell-quoted inside argument values. The corrected run is [48277783900](https://github.com/abac332211-droid/PyChess/actions/runs/48277783900).

**Do not read any pilot score from the first failed run.** The corrected run remains non-final until Fastchess completes, the PGN validator accepts all 40 completed games, and the summary/manifest artifacts are present. Even then, the result is a small reproducibility pilot, not an Elo or SPRT conclusion.

### Warning policy discovered by the first real tournament attempt

The first executed tournament, [run 48279710504](https://github.com/abac332211-droid/PyChess/actions/runs/48279710504), verified and launched the pinned Fastchess binary, then stopped before the expected 40 games were completed. Its captured output contains six instances of:

`Warning; PV continues after threefold repetition - move f7e7 from PyChess-baseline-ba76826`

All captured instances identify the pinned **main baseline** engine, not the candidate. Fastchess documents that `-strict` exits with code 1 on any warning; the runner had enabled that global switch. Therefore the failure identifies an overly broad warning-fatal policy combined with a known baseline PV-reporting warning. It is not a completed match, a candidate loss, or a strength result. The run's incomplete PGN is not scored.

The runner now removes the global `-strict` switch and applies a narrow, explicit warning allowlist: only this PV-after-threefold warning from the exact baseline engine name is tolerated and recorded in the manifest. Unknown warnings, malformed warning lines, or the same warning from the candidate are rejected. A run is accepted only if Fastchess exits successfully and the PGN validator confirms all 40 completed games, all 20 opening positions, and both colour assignments for every opening. See the upstream [Fastchess manual](https://github.com/Disservin/fastchess/blob/master/man.md#testing--debugging), which defines the all-warnings-fatal behaviour of `-strict`.

### First completed matched-engine pilot

The first completed pilot is [workflow run 48281269533](https://github.com/abac332211-droid/PyChess/actions/runs/48281269533), comparing baseline `ba76826c53344c94bb18b6bb6774617c80f2d675` with candidate `2ba22c073d16caf21188d91f7f1fdaacb874cbfa`. Fastchess completed all 40 games across 20 colour-paired openings and the PGN validator accepted the match.

| Candidate result | Games |
|---|---:|
| Wins | 15 |
| Draws | 5 |
| Losses | 20 |
| Points | 17.5 / 40 |
| Score | 43.75% |

This is an unfavourable pilot signal against the pinned `main` baseline, not a statistically conclusive strength result. No Elo estimate or SPRT conclusion is claimed. The match was deterministic, node-limited to 10,000 nodes per move, with both engines receiving the same Hash option (32 MB requested; the engine reports 19.0 MB allocated), Threads=1, OwnBook=false, and the same Python 3.12 interpreter. The candidate scored 9/20 as White and 8.5/20 as Black, so the result is not explained by a single colour assignment. The 13 accepted repetition-PV warnings were all emitted by the baseline engine.

The next step is to isolate engine changes and run controlled ablation matches before proposing any strength-oriented change. Do not infer that the entire development branch is stronger than `main`, and do not merge the mixed-scope branch based on this pilot.

### Reproducibility confirmation — second completed run

A second completed Fastchess run is [workflow run 48281625223](https://github.com/abac332211-droid/PyChess/actions/runs/48281625223), candidate commit `19c935fbc3563b004827a4049ee46fe6a784536c`. It again passed PGN validation for 40 completed games across 20 colour-paired openings and returned 15 wins, 5 draws, 20 losses (17.5/40; 43.75%).

Important statistical qualification: its candidate engine-source SHA-256 is exactly the same as the first completed pilot at `2ba22c073d16caf21188d91f7f1fdaacb874cbfa` (`c31cd1bad09966f97330388747f698103bc028fa5e47cb4f465c8beebf319db0`). The baseline fingerprint, settings, 20-position suite and seed are also the same. This second run is therefore a reproducibility check of the same deterministic comparison, **not** 40 additional independent games and not a larger statistical sample.

Both pilots are an unfavourable but non-conclusive signal against the pinned `main` engine. They do not tell us whether the history-aware TT key, search changes, draw handling, or evaluation changes caused the score. Next experiment must isolate one change at a time, record TT probes/hits and achieved depth, and pre-register either a sufficiently large fixed match or SPRT bounds before looking at results.

### Repeatability run on the same engine source

A second completed workflow, [run 48281625223](https://github.com/abac332211-droid/PyChess/actions/runs/48281625223), tested candidate commit `19c935fbc3563b004827a4049ee46fe6a784536c` against the same pinned `main` baseline. It also completed and its PGN passed the same 40-game/two-colour-pair validator.

The second manifest records the **same engine-source SHA-256** as the earlier candidate `2ba22c073d16caf21188d91f7f1fdaacb874cbfa`:
`c31cd1bad09966f97330388747f698103bc028fa5e47cb4f465c8beebf319db0`.
Both pilots report the same W/D/L: 15 wins, 5 draws, 20 losses (43.75% candidate score). After removing PGN headers and annotations, the two PGN mainline bodies are byte-identical. This is a reproducibility confirmation for the same engine-source snapshot and deterministic seed/opening suite, **not an independent 80-game sample** and not additional statistical evidence.

### Scope of the TT-history microbenchmark

`tools/benchmark_tt_history.py` compares two implementations of the **same ordered-history key** on a single fixed 10-ply reversible history: full recomputation of the rolling history signature versus the incremental signature maintained by `Position.make_move/unmake_move`. It verifies equal key values, equal 9,756-node searches and the same best move, then measures NPS. It does **not** compare the new key with the former legacy/multiset key, and it does not collect TT probes/hits. Therefore it measures the cost of incremental signature maintenance, not the effect of the new key on TT hit rate or playing strength.

On the completed `f379ceb` CI snapshot, seven repeats measured median NPS of 23,539 vs 23,348 (Python 3.11, approximately +0.82% for incremental) and 18,857 vs 18,697 (Python 3.12, approximately +0.86%). One fixed history and depth are insufficient to generalize this small difference. A genuine GHI/TT ablation requires separate key variants and explicit counters for TT probes, score hits, move-only hits, cutoffs, plus fixed-node and paired-game comparisons.

