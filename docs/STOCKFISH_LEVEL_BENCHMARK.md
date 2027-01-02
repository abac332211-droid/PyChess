# PyChess levels vs Stockfish 19 — external benchmark

This experiment tests each of the five shipped PyChess opponent profiles against
a pinned official Stockfish 19 binary. It is independent of the existing
adjacent-level self-calibration and does not claim a human/FIDE Elo rating,
Android performance, or release certification.

## Pinned engine
- Official release tag: \`sf_19\`
- Linux x86-64 universal archive:
  https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-linux-x86-64-universal.tar.gz
- Archive SHA-256:
  \`9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f\`
- Binary SHA-256 is also recorded in the JSON report.

## Matrix and protocol
Each PyChess level (1–5) plays six Stockfish anchors: UCI_Elo 1320, 1600, 1900,
2200, 2500, and full strength. Limited anchors explicitly enable UCI_LimitStrength and set UCI_Elo; the
full-strength anchor explicitly sends UCI_LimitStrength=false. The standard UCI
protocol has no option read-back command: the harness sends the exact settings,
waits for the engine's ready response, and records the requested configuration
in each game record. Each configuration
uses 20 distinct openings by default, each played twice with colors reversed:
40 games per configuration, 30 configurations, 1,200 games total.

PyChess uses its actual configured depth/MultiPV profile and no opening book.
Stockfish uses one thread, 32 MB hash, no book, and 0.25 seconds per move by
default. The budgets are intentionally **not equal**: PyChess is depth-limited,
Stockfish is time-limited. Search times are recorded. Therefore this is
cross-play against a controlled external opponent ladder, not a normalized
engine-speed test.

Automatic chess endings and valid claimable threefold/fifty-move draws are
honored using the rules library's claim-draw adjudication; no synthetic result is
assigned. The default 500-ply safety cap is censored, never scored as a draw;
any incomplete opening pair blocks a strength verdict. The CI smoke run also executes unit tests for checkmate winner/color mapping,
draws, PGN result tags, illegal-move rejection, engine cleanup, and explicit
Stockfish UCI configuration before launching games. Results include paired bootstrap 95%
intervals, Wilson intervals, exact sign tests, UCI move lists, final FENs and PGN. Schema v2
also records per-move PyChess and Stockfish depth, nodes, NPS, elapsed search time,
stop reason, and MultiPV completeness where the engine reports those fields. Weighted
NPS is reported as a diagnostic only; it is not a cross-engine strength comparison.

Stockfish documents that UCI_Elo only applies with UCI_LimitStrength enabled
and takes precedence over Skill Level. These are Stockfish-internal engine
strength anchors, not FIDE/human ratings:
https://github.com/official-stockfish/Stockfish/wiki/Stockfish-FAQ
https://github.com/official-stockfish/Stockfish/wiki/UCI-&-Commands

## Run
Open Actions → **PyChess vs Stockfish 19 level benchmark** → Run workflow.
Keep 20 pairs for a baseline. Two pairs are smoke-only and cannot support a
strength conclusion. Download the JSON and PGN artifacts when finished.

A score above 0.5 means PyChess scored more than half the available points
against that specific Stockfish setting under this protocol. It is not an Elo
rating. Repeat with a second independent opening set and a larger sample before
making public strength claims. The benchmark does not modify application code
or user-facing behavior.

## Product target ladder (owner-defined; not measured ratings)

The intended five-level experience is deliberately non-linear. Levels 1 and 2
are teaching opponents: they must make beginner-accessible mistakes and are
not expected to compete with Stockfish 1320. Their approximate design targets
are 700–800 and 1000–1100, respectively. Their purpose is to help beginners
learn, not to maximize engine strength.

Levels 3–5 are the stronger progression:

| PyChess level | Intended role | Approximate target strength |
|---|---|---:|
| 1 | Beginner teaching opponent | 700–800 |
| 2 | Easy teaching opponent | 1000–1100 |
| 3 | Medium | around 1600; close to or slightly above the target |
| 4 | Advanced | around 1900; close to the target |
| 5 | Expert | around 2200 or higher |

These numbers are owner-defined product targets and approximate calibration
guides, not measured FIDE ratings, certified Elo values, or claims about the
current implementation. The rating pool and time-control context must be kept
consistent when validating them. In particular, Stockfish UCI_Elo settings
such as 1320/1600/1900/2200 are Stockfish-internal strength controls, not
human-rating measurements; cross-play against those anchors is supporting
evidence only and must not be presented as a direct rating conversion.

A benchmark result in which levels 1 or 2 lose heavily to Stockfish 1320 is
therefore compatible with the intended design and is not, by itself, a defect.
The relevant question is whether each level delivers its intended learning
experience and whether levels 3–5 reach their stronger target bands. All
claims about achieved strength still require adequate paired samples,
uncertainty analysis, and independent confirmation. The cancelled/partial
external benchmark is exploratory evidence only.
