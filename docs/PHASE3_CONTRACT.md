# Phase 3 bounded evaluation contract

> **Update (cell grid rule):** zones A / B / C and the 0.01–0.50 density threshold described below were replaced by square grid cells (default 1 m, alert at >= 5 people per cell). See [CELL_GRID_RULE.md](CELL_GRID_RULE.md). The rest of this document is kept as the original specification.

Continue the existing app and Python fog. Preserve all 66 Phase2 tests, three pages, map geometry, default demo controls and loopback-only single worker. No DBSCAN, hardware, auth, cloud, or new website. Engineering tests and research runs stay distinct. Never invent metrics; targets may fail.

## Fixtures (fixtures agent owns)

`evaluation/fixtures.json`: `{schema_version:1, sample_interval_s:0.5, cases:[...]}` exactly N01..N10,C01..C10 matching the original CSV's final reference occupancy/outside/class. Each case:

```
{case_id, description, threshold:0.1, reference_class:"Normal"|"Congested",
 observation_frame_id:8,
 noise:{distribution:"none"|"gaussian", std_m:0|0.05, seed:integer},
 delay:{distribution:"none"|"uniform", min_s:0|max, max_s:0|0.35, seed:integer},
 frames:[{frame_id:0..8,elapsed:0..4 by .5,
   ground_truth:[{id:"tag_01".."tag_05",x:number,y:number}],
   reference_occupancy:{A:int,B:int,C:int},reference_outside:int}],
 crossings:[{zone:"A"|"B"|"C",frame_id:int,window_end_frame_id:int}]
}
```

All five coordinates explicit for every frame, realistic continuous paths, initial C-case frames below threshold, no teleport requirement. Expected occupancies authored/independently audited; no production duplicate classifier. Boundary cases hit x4,x10,x12,y6 at observation. Noise N09/C09 only, Gaussian sigma0.05m independent x/y/tag/frame seeded, with near-boundary clean coordinates to exercise it. Delay N10/C10 only, seeded uniform0.10..0.35s (<.5 means no packet reordering). Remaining cases noise/delay none (explicit parameters). Crossings list all clean NOT-exceeded→EXCEEDED transitions with matching window [crossing frame, min(crossing+2,8)]. Initial baseline is not a crossing. Ground truth and observed copied separately.

`backend/fixtures.py`: `load_fixtures()` returns root dict with cases, validates schema+geometry+CSV matching+explicit reference occupancy+crossings. `observations(case)` returns deterministic list of `{frame_id,elapsed,ground_truth,observed,delay_s}` without mutating fixture and without timestamps; runtime adds real source timestamps. Reference calculations may use existing analyze to validate, never another production classifier. Tests independently assert boundary/key reference expectations. Runner receives observed via existing Session fog processing. No reference values replace measured observations.

## Runtime and API (evaluation backend agent owns)

- WebSocket client sends `{type:"evaluation_viewer",viewer_id:UUID}` after open; backend registers this viewer for this live socket and replies `{type:"evaluation_viewer_ready",viewer_id}`. Other inbound messages stay ignored. Original clients/tests that send no hello receive unchanged Phase2 state stream. Viewer removed on disconnect.
- `POST /api/evaluation/start` `{viewer_id}` requires registered live viewer and idle runner, otherwise409. Starts all20 cases at real2Hz and returns status. Input is fixture selection only; no arbitrary position-ingress API. Keep source lock; pause normal producer while evaluation active. Reject normal control POST with409 during run. Selected viewer is fixed for measurement; reconnect/new viewer cannot impersonate its acknowledgements.
- `POST /api/evaluation/cancel` `{run_id}` cancels matching active run, saves aborted evidence, never counts partial run as a completed study.
- `GET /api/evaluation/status`: `{status:"idle"|"running"|"completed"|"cancelled"|"failed",run_id,case_id,case_index,total_cases:20,completed_cases,error?}`.
- `GET /api/evaluation/latest`: completed run object below or JSON null. Load persisted latest completed artifact on process restart; no demo playback populates results.
- `GET /api/evaluation/runs/{uuid}`: completed/aborted run object;404 otherwise.
- Read-only artifact links `/api/evaluation/runs/{uuid}/artifacts/{name}` whitelist manifest.json,frames.jsonl,cases.json,crossings.json,metrics.json,fixtures.json. Validate paths/UUID; no arbitrary file exposure.
- `POST /api/evaluation/ack`: `{viewer_id,run_id,case_id,instance_id,session_id,frame_id,revision,render_token,active_zones:[...],event_ids:[...]}`. No browser clock timestamps. Validate all identity/frame/token/zone/event fields against an actually published snapshot to that selected live viewer. Idempotent duplicates never improve results. Reject invalid/old/other viewer (409 or422). Server's own monotonic receipt clock measures latency.

During active run, usual state snapshots include:
`evaluation:{active:true,run_id,case_id,case_index,total_cases:20,phase:"frames"|"ack_grace",render_token?:string}`. Only selected registered WS viewer receives a unique render_token registered against that exact snapshot. HTTP state never supplies a render_token. State tags/zones remain backend-authoritative. Each case resets source session/history, uses fixture threshold; original producer does not tick. At last frame set playback paused (heartbeats continue through 2.5s acknowledgement grace). Save every source+observed frame and processing timestamps/monotonic receipts. After run restore original demo scenario/threshold at zero/ready, clear eval context and unlock controls. `create_app(evaluation_dir=None)` supports isolated temporary result directories for tests.

Crossing evaluation: denominator = ALL fixture clean EXCEEDED crossings. Corresponding crossing frame's actual backend monotonic receipt is latency origin. Match one-to-one earliest observed backend EXCEEDED event of same zone in declared frame window, then valid visible-ACK of that event with zone active. An onset earlier than window does not count as this detection. Acknowledgement delay >=0 and <=2.0s passes, >2s is late failure; no event or no valid ACK is missing failure. Never remove failures from denominator. Grace after last frame2.5s allows late ACK classification; after case closes ACKs cannot revise saved outcomes. Document early/preexisting and missed events. Browser ACK is a visible-render proxy, not certified physical paint/perception.

Artifacts immutable per run under evaluation/runs/{run_id}/: manifest includes UTC run dates, selected viewer/protocol, runtime/platform, fixture/catalog/source SHA256, git parent commit/dirty status, parameter schema, actual executed20 IDs (partial on abort); copied fixtures.json; raw frames.jsonl (clean+observed, delay, source UTC, receipt UTC+monotonic, fog values, events, published/ACK evidence); cases.json; crossings.json; metrics.json. Finish atomically, latest only after completed20 cases. Restart marks interrupted runs as incomplete, never fabricates completed metrics.

Completed run JSON:
```
{run_id,status:"completed",started_at,completed_at,
 manifest:{...},
 metrics:{case_count,normal_count,congested_count,TP,FP,TN,FN,
   accuracy,recall,false_alert_rate,density_mae,density_pairs,
   noise_free_mismatches,
   crossings_total,alerts_within_2s,alerts_late,alerts_missing,alert_success_rate,
   latency_samples,latency_mean_s,latency_max_s,
   classification_target_met,latency_target_met},
 cases:[{case_id,reference_class,observed_class,confusion:"TP"|"FP"|"TN"|"FN",
   observed_occupancy:{A,B,C},observed_outside,density_mae,density_pairs,
   crossings_total,alerts_within_2s,alerts_late,alerts_missing}],
 crossings:[...],artifacts:{manifest:string,frames:string,cases:string,crossings:string,metrics:string,fixtures:string}}
```
Rates raw0..1, null for undefined denominators (N/A). MAE over all declared observed zone-frame pairs; classification at observation_frame_id only. Actual noise-free mismatch count compared with explicit known fixture occupancy/density; all target flags derived. Late/missing events remain in alert total; latency summary only valid matched ACKs with explicit sample count. No completed case/rate from planned rows alone.

## Browser (frontend agent owns dist files only)

Keep existing three pages. Add run/cancel controls and run/provenance/export status within existing Experiments panels; no redesign. Run requests registered viewer, navigates to Live before frames (keep it visible); controls disabled for evaluation. Existing provenance shows case/progress. Renderer sends ACK ONLY after accepting a WS evaluation snapshot, updating actual DOM and two requestAnimationFrame callbacks, verifying current same run/case/frame/revision and visible Live page/document/active alert inside the viewport. Scroll the active alert into view once on evaluation start; subsequent scrolling/navigation away skips ACKs instead of forcing the user back. Payload active_zones/event_ids from rendered backend alert state (event_ids ONLY latest currently active EXCEEDED onset per zone, never historical cleared onsets), dedup per frame/revision; send no synthetic/trivial ACKs. Pending stale/hidden/disconnected frames are not acknowledged. If user leaves Live, latency may fail and report honestly. Selected viewer registered on every new socket with fresh UUID.

Results fetch latest/status initially and when entering Experiments plus bounded poll during run. Show Not run yet until completed real artifact exists; join measured cases to original catalog by ID, render backend metrics and denominators, target attained/not attained honestly, source/fixture hashes and run ID/date/artifact links. UI never computes confusion/density truth. Configuration accurately notes controlled noise/delay in evaluation only; demo remains clean. Existing Phase2 browser QA must use a temporary empty evaluation directory when checking initial not-run behavior; root adjusts QA harness orchestration, not assertions.
