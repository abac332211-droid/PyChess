# HCE experiment: isolated passed-pawn evaluation

**Status:** isolated candidate; no playing-strength or Elo claim.

## Exact source boundary

- Base: `main` at `46fb08640ad8aeb71535875b72ebea3f18b9b24b` (the exact Base currently recorded on PR #73).
- Candidate branch: `strength/hce-passed-pawns-isolated-2026-12-25`.
- Production scope: `pychess_engine/eval.py` and `pychess_engine/constants.py`.
- Verification scope: `tests/test_eval.py`, `tests/test_engine_ab_benchmark.py`, and this document.
- No web assets, opponent profiles, search policy, move ordering, TT, SEE, UCI, or HCE parameter policy is changed by this experiment.
- Narrow Android exception: `MainActivity.java` increases only the bounded WebView renderer-recovery deadline from 60s to 90s, and `MainActivitySmokeTest.java` waits up to 120s for the replacement page's actual loaded state. This was justified by the prior CI Logcat: the replacement WebView completed loading after about 65s, beyond the old 60s test deadline. It does not alter HCE or search behavior.

## Feature

Add a white-relative passed-pawn term to the tapered HCE score. A pawn is treated as passed when no opposing pawn is ahead of it on the same or either adjacent file. The implementation uses one 8-bit row mask per file and clamps advancement to the seven configured bands.

| Advancement from the pawn's starting rank | Middlegame | Endgame |
|---:|---:|---:|
| 0 | 0 cp | 0 cp |
| 1 | 4 cp | 8 cp |
| 2 | 8 cp | 16 cp |
| 3 | 16 cp | 32 cp |
| 4 | 28 cp | 55 cp |
| 5 | 48 cp | 90 cp |
| 6 | 80 cp | 150 cp |

The terms are blended by the evaluator's existing phase interpolation. No search parameter or opponent level is changed.

## Regression and reference coverage

- Exercise all seven advancement bands for White and Black.
- Verify that an enemy pawn on the same, left-adjacent, or right-adjacent file ahead blocks the bonus for both colours.
- Verify behind-pawns and both board edges, including positive unblocked a-file/h-file passers for both colours.
- Mutate the MG and EG bonus tables independently and verify the other phase output is unchanged; verify full-MG/full-EG tapering isolates the corresponding term.
- Exercise exact `+98000` and `-98000` static-evaluation boundaries and reject values one centipawn beyond either limit.
- Extend the independent `python-chess` reference comparison to passed-pawn and blocked-pawn FENs.
- Bound an adversarial static evaluation below the mate-score band.

The static-evaluation guard is raised to 98,000 cp. The conservative component bound remains 96,500 cp (87,200 cp material/PST bound plus at most 9,300 cp passed-pawn term), below the 99,000 cp mate threshold.

## Known model limitations

**Reachability note:** the current seven-entry bonus table has an index that no legal unpromoted pawn can reach. With the board representation used here, White reaches index 6 only on row 0 (rank 8), and Black reaches index 6 only on row 7 (rank 1); both are promotion ranks, where a legal move must promote the pawn. The index-6 test cases therefore exercise synthetic, illegal board arrays rather than legal chess positions. The maximum reachable index for a legal passer is 5. The table/value policy is left unchanged pending an explicit decision on whether index 6 is intended only as defensive handling for invalid positions or whether the schedule should be reduced/reindexed.

This first isolated term does not yet model the king's distance to the promotion square, blockade by pieces other than pawns, friendly pawn support, connected passers, or pawn races. Those are separate candidate components and must not be bundled into this experiment.

## Acceptance protocol

1. Run the full Python 3.11/3.12 functional suites, engine selftest, evaluation/Zobrist verification, Perft, browser integration, and Android integration on the exact candidate SHA.
2. Use the exact baseline `46fb08640ad8aeb71535875b72ebea3f18b9b24b` and the exact candidate SHA. Each measurement mode is one independent manually dispatched workflow run and writes its own log set, report, SHA-256 manifest, and artifact.
3. Keep the original protocol unchanged: 100 paired opening rounds (200 games maximum), 10,000 nodes per move for Fixed Nodes, 5+0.5 for Fixed Time, Threads=1, Hash=32 MB, 320 deterministic openings, seed `20261214`, color-swapped pairs, and SPRT (Elo0=0, Elo1=2, alpha=0.05, beta=0.05).
4. A single-mode run is never an overall strength acceptance. Review both independently valid mode reports and all raw evidence together; if either mode is invalid or inconclusive, retain that result without an Elo claim.

A successful CI run proves implementation integrity, not increased playing strength. The experiment remains unapproved until both separate mode reports and their raw evidence receive explicit review.

## Separated mode execution and measured time budget

The prior raw artifact `17879987744` (SHA-256 `ec91cba36b87bf12467c542887cdb6b8ad1d0087c7355065ee9f079cd4aee4f0`) from run `51832454093` is the timing basis. It recorded 126/200 completed Fixed Nodes games over 9,000.896s and 176/200 completed Fixed Time games over 9,001.246s. The event-level mean completed-game durations were 69.626s and 49.358s respectively. Linear projections for 200 games are approximately 232.1 minutes (Fixed Nodes) and 164.5 minutes (Fixed Time); these are estimates, not guarantees.

- Fixed Nodes uses a 285-minute Fastchess process budget (about 22.8% above its linear projection).
- Fixed Time uses a 210-minute Fastchess process budget (about 27.6% above its linear projection).
- The workflow job limit is 330 minutes, leaving time after the Fastchess deadline to write the report and upload evidence, and remaining below GitHub-hosted runners' six-hour job limit.
- The two modes are dispatched separately; each artifact contains only its own `openings.epd`, PGN, NDJSON events, Fastchess log, stdout/stderr, report, and per-file SHA-256/size manifest.
- Each mode report separately records scheduled, started, finished, incomplete, cancelled/aborted and not-started game counts, plus the exact Fastchess tournament finish reason. `games_incomplete` means started without a `game_finished` event; `games_cancelled` counts unique aborted game IDs, `cancelled_event_count` records raw abort events, and duplicate abort IDs invalidate the measurement.
- The report embeds hashes for the raw evidence files. A detached `evidence-manifest.json` is written after the final report and includes the report's SHA-256 and size. The report cannot contain its own SHA-256: changing the report to insert its digest changes that digest again (a self-referential hash). The detached manifest avoids this cycle and is uploaded beside the report.
- The dispatch entrypoint is `.github/workflows/engine-ab-benchmark.yml`, a workflow path already present on the repository default branch. The PR branch supplies the HCE-specific one-mode inputs on that existing path, so dispatch can target the PR branch without modifying `main` or adding an untriggerable new workflow path. It requires `confirm_experiment=true` and an exact `expected_candidate_sha`, and refuses to run unless the selected candidate, checkout HEAD, pinned baseline, current `origin/main`, and expected branch all match.

This protocol hardening has been tested by its unit suite only. No Fastchess, SPRT, or strength workflow was run while making this change.

## Observed CI snapshot — 2026-12-25

All entries below were associated with candidate head `c3bb2ea17a29571ff7ac790076799629385e7263`.

- Workflow run `51717987868` (Python/browser): Python 3.11 and 3.12 validation jobs passed; browser integration and evidence generation passed. The generic Python workflow also ran its TT-history benchmark and Python 3.12 SEE capture-ordering benchmark successfully. These are not passed-pawn playing-strength measurements.
- Workflow run `51717987901` (search-depth/Quiescence validation): functional tests, full-search depth 5–8 jobs, Quiescence generation comparison, and Quiescence-only microbenchmark jobs completed successfully. These are search/Quiescence validation and performance tasks, not an HCE passed-pawn A/B match.
- Workflow run `51717987804` (Android APK/emulator): asset equality, APK build, 16 KiB alignment, checksum, and APK upload passed. Android instrumentation failed at `MainActivitySmokeTest.java:400` with `Replacement WebView did not load after renderer termination`. The log also records transient `adb: device offline` messages during emulator readiness. This PR changes no Android source or instrumentation-test files, so the failure is outside this PR's changed-file scope; its underlying cause is not established by this run.

Accordingly, Python and browser CI passed on this candidate head, but the full acceptance gate is not green because Android instrumentation failed. No Fixed Nodes/Fixed Time passed-pawn match was run, and no HCE Elo or playing-strength conclusion is available.


## Follow-up CI snapshot — 2026-12-25 (candidate PR head `f691d701744c0a470a898e4810e9ad1f89f8751d`)

A subsequent validation on the current PR head completed after the earlier Android instrumentation failure:

- Workflow run `51734053128` (educational-arrows-mvp): Python 3.11 and Python 3.12 validation passed, including compile, unittest suite, engine selftest, evaluation/Zobrist verification and Perft. The Python 3.12 TT-history and SEE capture-ordering benchmark steps also passed. Browser integration and evidence generation passed. These are correctness/integration checks and microbenchmarks, not an HCE playing-strength result.
- Workflow run `51734053007` (Android APK/emulator validation): all steps passed, including embedded web-asset equality, debug/test APK build, 16 KiB native-library alignment, checksum, APK upload, ADB readiness guard, and Android emulator instrumentation. The instrumentation reports artifact was uploaded (artifact ID `17829008547`). This supersedes the earlier failing Android snapshot for this later candidate head; it does not prove the earlier failure's root cause.
- Workflow run `51734053114` (Search depth and Quiescence validation): all listed jobs passed. This includes Python 3.11/3.12 functional suites; Quiescence generation Legacy versus Selective; Quiescence-only Legacy versus Reused; and full-search Legacy versus Reused trials at requested depths 5, 6, 7 and 8. The depth-8 job completed and uploaded its raw JSON report (artifact ID `17828488946`). These are search implementation/performance comparisons, not a passed-pawn HCE A/B match and not Elo evidence. The uploaded report must be inspected before making any quantitative speed or NPS claim.

The seven-entry passed-pawn table remains unchanged. Index 6 remains unreachable by a legal unpromoted pawn (maximum legal advancement index is 5); its tests are synthetic defensive coverage. No HCE values were changed in response to these CI results.

**Decision:** the previously incomplete CI gate is now green on PR head `f691d701744c0a470a898e4810e9ad1f89f8751d` for Python, Browser, Android and the listed search/Quiescence validation jobs. The HCE acceptance gate is still not complete: no Fixed Nodes/Fixed Time Fastchess match for the passed-pawn candidate has been run, so there is no supported HCE Elo or playing-strength conclusion. Keep this PR unmerged and the HCE values unchanged pending that isolated strength evidence.

## Depth-8 full-search A/B raw-result review — 2026-12-25

Artifact `17828488946` from workflow run `51734053114` was downloaded and parsed. Its embedded benchmark source SHA is `ffe59d754ad66c41cda6c934379445ef3681763d`, the GitHub pull-request merge ref combining candidate `f691d701744c0a470a898e4810e9ad1f89f8751d` with base `93b708047d84b58118b005876bbdef5f407c919a`. This is not the later documentation-only branch head; the engine code under test is the PR candidate code.

Configuration: Python 3.12.16; Intel Xeon Platinum 8370C; one thread; 32 MB hash; single-PV; fresh process and transposition table per trial; identical FEN per paired Legacy/Reused trial; three repetitions per mode and position; requested depth 8.

| Position | Legacy median time | Reused median time | Time reduction | Legacy median NPS | Reused median NPS | NPS increase |
|---|---:|---:|---:|---:|---:|---:|
| Opening start | 5.47945 s | 5.14969 s | 6.02% | 11,887.51 | 12,648.72 | 6.40% |
| Kiwipete middlegame | 152.04251 s | 140.52278 s | 7.58% | 8,243.50 | 8,919.28 | 8.20% |

All 12/12 requested-depth trials completed; all 6/6 paired comparisons completed at the same depth. Best move, score, PV and node count matched in every pair; settings mismatches, functional mismatches, invalid trials and warm-up errors were all zero. Median RSS was approximately 46.5 MiB in both paths.

**Interpretation:** this supports a measured speed improvement for the reused-quiescence search path on these two fixed positions, with identical search outputs. It is a small fixed-position performance sample, not a general benchmark guarantee, not a playing-strength tournament, and not evidence of any HCE Passed Pawns Elo effect. It must not be used to alter the passed-pawn bonus table.

The separate Passed Pawns strength gate remains pending: no Fixed Nodes/Fixed Time Fastchess tournament has yet been run for base `93b708047d84b58118b005876bbdef5f407c919a` versus the exact PR candidate. Keep all HCE values unchanged and do not merge pending paired-match evidence.


## Latest CI snapshot on documentation head — 2026-12-25

The branch head advanced to `e1912b4d83d373d2d44b3e6d803238b9d74337be` with the documentation-only commit `docs: record measured depth-8 search benchmark results`. Base `main` remains `93b708047d84b58118b005876bbdef5f407c919a`.

The exact-head pull_request workflow runs all completed successfully:

- `51782873657` (Python/browser): Python 3.11, Python 3.12, and Browser integration/evidence jobs passed.
- `51782873723` (Search depth/Quiescence): Python 3.11/3.12 functional jobs, full-search depths 5–8, Quiescence generation Legacy versus Selective, and Quiescence-only Legacy versus Reused all passed.
- `51782873602` (Android): embedded web-asset equality, APK/test APK build, 16 KiB alignment, and emulator instrumentation job passed.

No jobs in these three runs failed or remained in progress.

The depth-8 artifact `17847189230` from run `51782873723` was downloaded and parsed. It records benchmark source/merge SHA `057c64d6def0df661a2ce9394e1679b6eae524e1`, Python 3.12.16, AMD EPYC 7763, one thread, 32 MB hash, single-PV, three repetitions per mode and position, and fresh isolated processes/TTs.

| Position | Legacy median time | Reused median time | Time reduction | Legacy median NPS | Reused median NPS |
|---|---:|---:|---:|---:|---:|
| Opening start | 6.17753 s | 5.77929 s | 6.45% | 10,544.18 | 11,270.77 |
| Kiwipete middlegame | 171.48816 s | 157.24891 s | 8.30% | 7,308.74 | 7,970.56 |

All 12/12 depth-8 trials and 6/6 paired comparisons completed. Every pair had equal best move, score, PV and node count; there were zero functional mismatches, configuration mismatches, invalid results, or warm-up errors. The paired elapsed-time ratios show the reused path faster in all six observations. This is evidence of a repeatable improvement in this narrow fixed-position search-path comparison only; it is not a general strength measurement and is unrelated to Passed Pawns Elo.

**Current decision:** integration CI is green on exact PR head `e1912b4d83d373d2d44b3e6d803238b9d74337be`. No Fixed Nodes/Fixed Time Fastchess match has been run for the Passed Pawns Base/Candidate pair. Keep the seven HCE table levels unchanged, do not claim Elo gain, and keep PR #73 unmerged pending explicit authorization and the separately defined playing-strength experiment.
