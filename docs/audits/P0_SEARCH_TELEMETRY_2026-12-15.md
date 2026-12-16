# PyChess search telemetry — implementation note

This note documents the P0 API telemetry contract added on
`engine/p0-search-telemetry-2026-12-15`.

## Fields

Search-backed responses from `/api/analyze`, `/api/best-move`, and
`/api/play` expose the following top-level fields:

| Field | Meaning |
|---|---|
| `nodes` | Node count reported by the UCI root `info` line; null when the engine does not report it (for example, a depth-zero tablebase line). |
| `nps` | Nodes per second reported by the same UCI root `info` line; null when unavailable. |
| `elapsedMs` | Measured wall-clock milliseconds from sending `go` to receiving `bestmove` in the Python UCI bridge. |
| `stopReason` | Conservative bridge-side classification: `depth_reached`, `stopped_before_requested_depth`, `depth_zero_result`, `no_completed_iteration`, or `bridge_timeout_stop`. Endpoints that do not start a search use `not_searched`. |

The UCI engine's own `time` field is parsed as `engineTimeMs` on each
MultiPV line, but the API-level `elapsedMs` is measured independently by
the bridge. This keeps engine-reported search time distinct from request
round-trip measurement.

## Interpretation limits

- These fields are instrumentation, not a strength rating or Elo estimate.
- `nodes` and `nps` are taken from the rank-1 UCI line in the last complete
  MultiPV depth retained by the bridge.
- `stopReason` reports what the bridge can establish. It does not claim why
  the search algorithm chose to stop early when the requested depth was not
  completed.
- A null node count or NPS is an unavailable measurement, not zero.
- Cancelled/stale requests remain stale responses and are not presented as
  completed search measurements.
