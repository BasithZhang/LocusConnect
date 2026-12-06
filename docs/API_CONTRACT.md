# Phase 2 integration contract

> **Update (cell grid rule):** zones A / B / C and the 0.01–0.50 density threshold described below were replaced by square grid cells (default 1 m, alert at >= 5 people per cell). See [CELL_GRID_RULE.md](CELL_GRID_RULE.md). The rest of this document is kept as the original specification.

Baseline contract retained for demo compatibility. Phase3 evaluation/viewer extensions are specified in `PHASE3_CONTRACT.md`; research storage, noise/delay and acknowledgement APIs apply only to those controlled runs.

Local single-session Python simulator/fog; the existing dependency-free dashboard stays in `dist/`. No browser-side position generation or density classification.

- `GET /api/health`: readiness `{status:"ok", mode:"simulation"}`.
- `GET /api/state`: current snapshot below.
- `POST /api/control`: JSON `{action:"start"|"pause"|"reset"|"scenario"|"configure", scenario?:"dispersed"|"convergence"|"narrow", threshold?:number}`. Returns snapshot. Scenario/configuration reset time/history and stop playback. Invalid values return 422, no state change.
- `GET /api/catalog`: JSON array of records read from `evaluation/PLANNED_TEST_CATALOG.csv`. Never executes research cases.
- `WS /ws`: current snapshot immediately, then snapshot/heartbeat every 500 ms, even while ready/paused. Data frames advance only while running. Backend startup does not auto-start playback. No client commands on WebSocket.
- `/`: existing static dashboard, all assets served locally by the same backend.

Snapshot shape (root object, `type:"state"`):

```
{
  type, instance_id, session_id, revision, frame_id, elapsed, scenario, threshold, seed,
  running, playback, // playback: ready|running|paused; pause at t=0 is paused
  event_time, received_at, processed_at, emitted_at, // UTC ISO8601
  tags: [{id,x,y,zone}], // zone A|B|C|outside|invalid; invalid coords null, never invented
  ground_truth: [{id,x,y}], // clean, separate copies; not consumed for dashboard calculation
  zones: [{id,minX,maxX,area,width,occupancy,density,threshold,exceeded}],
  tracked_count, assigned_count, outside, invalid, peak, exceeded,
  events: [{id,session_id,elapsed,frame_id,event_time,received_at,processed_at,zone,kind,occupancy,density}]
}
```

`kind` is EXCEEDED or CLEARED. Instance IDs identify a backend lifetime; a new instance is authoritative only when received on the current WebSocket (old HTTP replies must not replace it). Session IDs change on reset/reconfiguration/scenario; frame_id resets to zero, revision always increases across sessions. UTC timestamps identify source emission and backend receipt, not research latency. `emitted_at` is the latest stream send/HTTP response time; other timestamps describe the actual source frame and stay fixed while paused. The UI uses monotonic local arrival times for freshness (stale >2 seconds without a new data frame while running; missing heartbeats also become stale while paused). A closed WebSocket is Disconnected independently of playback. Controls require a live, fresh stream; errors keep last received values labeled as historical. The renderer ignores lower revisions and does not claim connection from a successful HTTP response alone.

Threshold backend validation: finite 0.01–0.50 inclusive in 0.01 increments. Compare density strictly against full precision. Reset establishes baseline active states without movement events, preserving configured threshold/scenario. Event history bounded at 100 transitions; display latest eight. IDs exactly tag_01…tag_05 in normal source frames. Missing coordinates are invalid; malformed identity sets are rejected. Geometry is fixed 12×6 m with half-open boundaries. No ingress endpoint, credentials, storage, auth, hardware, noise/delay harness or research metrics in Phase 2.
