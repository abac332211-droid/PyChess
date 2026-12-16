# Search telemetry contract

This document defines the measured search telemetry exposed by the PyChess analysis APIs.

## API fields

Search-backed responses from `/api/analyze`, `/api/best-move`, and `/api/play` expose:

| Field | Meaning |
| --- | --- |
| `nodes` | Node count reported by the UCI rank-1 line retained from the last completed MultiPV depth. Null when the engine does not report it. |
| `nps` | Nodes per second reported by that same UCI rank-1 line. Null when unavailable. |
| `elapsedMs` | Python bridge wall-clock time from sending `go` to receiving `bestmove`. |
| `stopReason` | Conservative bridge-side classification: `depth_reached`, `stopped_before_requested_depth`, `depth_zero_result`, `no_completed_iteration`, or `bridge_timeout_stop`. Requests that do not start a search use `not_searched`. |

The UCI engine's `time` field is retained separately as `engineTimeMs` on its parsed information line. It is not substituted for bridge-measured `elapsedMs`.

## Interpretation limits

- Telemetry is instrumentation, not a strength rating, Elo estimate, or explanation of why a move is strategically best.
- `nodes` and `nps` describe the rank-1 root line in the last complete MultiPV depth retained by the bridge; they are not summed across MultiPV lines.
- `stopReason` reports only what the bridge can establish. It does not invent an internal engine stop cause.
- A null node count or NPS means unavailable, not zero.
- Stale or cancelled requests must not be presented as completed measurements.
- Consumers must continue to distinguish requested depth from completed depth; telemetry does not make an incomplete iteration complete.
