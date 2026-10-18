# LocusConnect Crowd Monitor — Phase 0 Design & Technical Specification v1

**Project:** Privacy-Preserving Crowd Density Assessment using LocusConnect UWB  
**Group:** 9 — Abdul Basith Bahi, Radya Wirawan Nurjati (Wira), Jorich Sanchez Loquero  
**Prepared:** 18 October 2026  
**Status:** Proposed working baseline for user/team approval. **No code, experiment or real UWB integration is claimed completed.**  
**Precedence:** `Group 9_HW3.pdf` is authoritative for HW3 commitments; this document defines proposed implementation decisions; `LOCUSCONNECT_MASTER_HANDOFF.md` is supplementary planning context. Where they differ on implementation proposals, use *this document*; do not override HW3 requirements.

## A. Scope and guiding rule

Create a modest, credible local-fog research prototype. Five simulated UWB-like tags provide XY coordinates and timestamps; a local Python backend assigns zones, computes occupancy and density, detects threshold-crossing events, and publishes real-time state to a web dashboard. Physical LocusConnect is conditional on equipment availability and is **not needed** for success.

Prohibit claims of actual crowd-safety certification, predicting injuries/crushes, detecting untagged people, measuring radio positioning accuracy from simulated data, biometric identification, and deployment at actual large events. No camera feed; anonymous tag IDs. Location trajectories may still be sensitive, so default to local-only processing and minimal retention.

## B. UX — freeze candidate

**Product name:** LocusConnect Crowd Monitor. **Style:** Scientific Light + Navy, academically clean, map-first, legible on projectors; no decorative enterprise features. Desktop presentation is primary; responsive small-screen presentation should remain understandable.

**Design tokens (proposed):**

| Role | Color |
|---|---|
| Background | `#F4F7FB` |
| Surface/cards | `#FFFFFF` |
| Sidebar/navy | `#132A46` |
| Primary text | `#172B45` |
| Muted text | `#66788F` |
| Border | `#DCE5EF` |
| UWB tags / selected controls | `#2563EB` |
| Normal density analytics | `#0E9488` |
| Attention | `#D97706` |
| Threshold exceeded | `#DC5A40` |

Use status text/icons alongside colors. Distinguish `SIMULATION` from `HARDWARE` (hardware option hidden/disabled until actual equipment exists). Do not show faux `Connected`, `Tests Passed`, or invented runtime numbers on production screens; in Work preview, explicitly mark all measurements `MOCK / DEMO`.

**Exactly three pages:**

1. **Live Monitor (primary)**
   - Top bar: title, data-source pill `SIMULATION`, connection/freshness status from actual backend.
   - Four small KPIs: `Tracked tags` (5 total), `Monitoring zones` (3), `Peak zone density` (people/m²), `Threshold-exceeded zones` (count, not danger judgment).
   - Most prominent component: scalable top-down SVG XY floor plan, five numbered dots, boundaries A/B/C, zone-density shading/heatmap (final). Treat shading as **zone density**, not submeter spatial inference.
   - Control strip: select `Dispersed / Convergence / Narrow Passage` and `Start / Pause / Reset`; elapsed simulation time. Controls actually operate on the simulator once implemented.
   - Adjacent panel: zones A/B/C with occupancy, area (m²), density (people/m²), threshold and state. Optional miniature bars.
   - Alert section: active threshold exceedances and short recent event log; timestamped zone-entry events at state transitions (final).
   - Small provenance/status strip: source, fog/backend connection, age of last received frame. Show `Disconnected` / `Stale` as applicable.
2. **Experiments & Results**
   - Planned scenarios/test catalog and later actual executed test results.
   - Display ground-truth vs observed labels and occupancy/density, TP/FP/TN/FN, classification accuracy, recall, false-alert rate, density error, and alert response time; ensure denominators clearly stated.
   - No automatically fabricated green metrics or self-reported pass rates; initial placeholders should explicitly say `Not run yet`.
   - Results export CSV/JSON is a **nice-to-have** for final, not midterm prerequisite.
3. **Configuration**
   - Show room dimensions, zone definitions, boundary rule, units and experimental density threshold; enable adjustment of threshold for final.
   - Basic simulation settings (2 Hz, deterministic seed, optional noise/delay experiments). Avoid complicated drag-and-drop polygon editing.
   - Simple data flow: simulator → local Python fog node → web dashboard. Lab hardware input adapter only if granted.

**Do not implement:** authentication, role management, database/cloud account platform, external Google Maps, weather, notifications, AI hazard forecasting, mobile app, remote surveillance, individual medical prediction, or real-world safety classification.

## C. Geometry, density and experimental threshold — freeze candidate

**World:** rectangular testing space of width 12 m (x) and height 6 m (y). Origin at top-left on the SVG visualization; positive x to right, positive y downward. Coordinates in meters. Zones are mutually exclusive rectangles:

| Zone | Coordinates | Dimensions | Area |
|---|---|---|---:|
| A | `0 ≤ x < 4`, `0 ≤ y < 6` | 4 m × 6 m | 24 m² |
| B | `4 ≤ x < 10`, `0 ≤ y < 6` | 6 m × 6 m | 36 m² |
| C | `10 ≤ x < 12`, `0 ≤ y < 6` | 2 m × 6 m | 12 m² |

**Boundary semantics:** x=4 belongs to B, x=10 belongs to C; x=12 or y=6 is outside. Any point outside `[0,12) × [0,6)` is classified `outside`, not assigned to a zone; invalid/missing coordinates must be reported, not silently replaced. A tracked tag can be outside, so sum of A+B+C occupancies might be under five: show an `Outside` count where needed. Every valid in-room tag contributes to exactly one zone.

**Per-zone occupancy:** `N_z(t) = count(valid observed tag coordinates in zone z at time t)`.

**Density:** `D_z(t) = N_z(t) / A_z` with units `participants/m²`.

**Proposed configurable experimental criterion:** `congested(z,t) = D_z(t) > 0.10 participants/m²`. Compare **unrounded** values; display densities to 2 decimal places with the unit. At equality `D_z = 0.10`, treat as *not exceeded*. This numeric threshold is chosen to exercise a five-tag prototype and is **not a real-world safety standard**. Do not call an untriggered state `safe`; use `Below experimental threshold`.

**Illustrative target keyframe counts** (not all intermediate frames):

| Scenario | A | B | C | Expected zones exceeded at keyframe |
|---|---:|---:|---:|---|
| Dispersed | 2 (0.0833/m²) | 2 (0.0556/m²) | 1 (0.0833/m²) | None |
| Convergence | 3 (0.125/m²) | 2 (0.0556/m²) | 0 | A |
| Narrow passage | 1 (0.0417/m²) | 1 (0.0278/m²) | 3 (0.2500/m²) | C |

Make **continuous plausible paths**, not instant teleporting between keyframes. The five distinct tag IDs are `tag_01` through `tag_05`. Scenarios must be repeatable from a deterministic seed and reset to known starting states. An illustrated narrow region is *not* proof of actual crowd-crush physics; these are synthetic concentration patterns.

## D. Processing architecture and data ownership

**Recommended stack, not prescribed by HW3:** React + TypeScript (Vite) frontend; SVG plan; Python FastAPI backend; WebSocket state stream; Python deterministic simulator; pytest evaluation fixtures. Tailwind optional. Run backend locally as the fog processing node. Avoid unnecessary DB and cloud dependency.

**Authority rules:** Simulator produces timestamped synthetic tag positions and preserves ground truth. Backend receives updates, validates exactly five distinct tag IDs per normal frame, assigns zones, computes all per-zone counts/densities, compares experimental thresholds, and emits dashboard state. Frontend only visualizes backend output; no independent production recalculation of density. Backend state is single source of truth.

**Minimum simulator frame contract (illustrative):**

```json
{
  "mode": "simulation",
  "scenario": "dispersed",
  "frame_id": 42,
  "event_time": "ISO-8601 timestamp",
  "tags": [
    {"id":"tag_01", "x_m":1.0, "y_m":2.0},
    {"id":"tag_02", "x_m":3.0, "y_m":3.0},
    {"id":"tag_03", "x_m":5.0, "y_m":2.0},
    {"id":"tag_04", "x_m":7.0, "y_m":4.0},
    {"id":"tag_05", "x_m":11.0,"y_m":3.0}
  ]
}
```

Backend dashboard output should include source/mode, frame ID, backend reception time, processed tag points including zone IDs, per-zone area/occupancy/density/threshold/current status, outside count and timestamped alert transitions. For experiments with positioning noise or delay, maintain two separate series: **clean ground truth** and **observed positions**. Compare backend outputs against ground truth; simulation result is not measured UWB accuracy.

**Frame rate:** initial 2 updates/s (500 ms between frames), tunable if necessary. **Connection/freshness rule:** UI reports actual state based on last received frame; preliminary `Stale` threshold e.g. >2 s without frame while a stream is expected (revisit during implementation).

**Playback semantics:** `Start` begins/resumes progression; `Pause` freezes simulated time and updates; `Reset` returns to first frame, resets simulation time and active threshold states, and clears the current session's alert log (persisted evaluation reports, if any, are not erased). Changing scenarios resets playback and alert state to avoid misleading event counts. When paused, indicate `Paused`, not `Disconnected`.

**Alert event semantics:** one `EXCEEDED` event on transition `not exceeded → exceeded` for a zone; one `CLEARED` event on reverse transition; no alert spam per repeated frame. Distinguish active threshold status from historical alert events. Reconfiguration of threshold should explicitly restart or reevaluate state with a documented event policy; avoid treating threshold-only changes as actual participant movement in evaluation.

## E. Required quality checks and evaluation semantics

### Phase 2 / Midterm Definition of Done

- [ ] Local simulator streams exactly five *moving* virtual positions with timestamp and identifier.
- [ ] Backend calculates zone assignment, occupancy and people/m²; frontend displays exactly the same values and matching five markers.
- [ ] `Dispersed`, `Convergence`, `Narrow Passage` presets can be replayed, even if only basic movement is shown by midterm.
- [ ] `Start / Pause / Reset` operate correctly and update the visible simulation timer.
- [ ] Known noise-free positions produce exact occupancy and density values; boundary cases x=4, x=10, x=12 and y=6 handled consistently.
- [ ] `Connected`, `Paused`, `Stale`, `Disconnected` labels reflect real backend state; `SIMULATION` visibly marked.
- [ ] Setup and run instructions in README; no real hardware dependency.

### Phase 3 / Final Definition of Done (from HW3 with clarifications)

- [ ] Three controlled dynamic scenarios using about five virtual tags.
- [ ] Zone-density heatmap/shading, configurable threshold, actual on-screen warning, event log.
- [ ] At least 20 controlled test cases: at least 10 normal and 10 congested; include distribution, boundary, movement, noise/delay variants.
- [ ] In predefined noise-free verification cases, occupancy/density agrees with known simulated ground truth for all cases.
- [ ] Confusion metrics derived from **observed actual runs**: accuracy=(TP+TN)/(TP+TN+FP+FN), recall=TP/(TP+FN), false alert rate=FP/(FP+TN), reported with denominator/sample size. If unavailable/undefined, show N/A.
- [ ] Classification accuracy **target** ≥90% across controlled cases; report actual value even if lower.
- [ ] For all known simulated ground-truth threshold-crossing events, ≥90% must produce a visible dashboard alert within **2 seconds of the corresponding update's backend receipt**. Missing or late alerts **fail** this criterion; report total events and count passing.
- [ ] Measure alert display acknowledgement from frontend to backend for a server-clock elapsed-time estimate (e.g. frontend acknowledges after rendering, backend tracks its own monotonic clock). Document caveat that acknowledgement is only a proxy for visually perceived paint timing. Do not subtract Python and browser monotonic clocks directly.
- [ ] Record density estimation error, recall, false alerts and response time; never hardcode success.
- [ ] If physical tags become available, treat measurements as an additional, clearly separated study; if not, simulation-only remains acceptable.

**Ground truth caveat:** Labels of normal/congested for evaluation are determined from clean known positions and the same predefined experimental rule. No claims about physical safety classification. Test-case counts (classification) and threshold-crossing events (latency) are separate denominators.

## F. Responsibility split and review sequence

HW3 responsibilities: Basith — architecture, software/UI with Jorich, testing/validation; Wira — spatial/algorithm/data analysis and conditional physical integration; Jorich — software/UI with Basith; all collaborate on presentation.

**Suggested handoffs:**
1. Basith confirms page hierarchy, geometry, data contract, units, and acceptance checklist.
2. Wira reviews zone assignment, threshold semantics, algorithm and test fixtures.
3. Jorich reviews component layout, SVG map, visual controls, responsive behavior.
4. Team tests that all five markers agree with counts/density during replay.

## G. Feature transition plan

- **Chat / Phase 0:** approve this document. User/team confirmation is required before describing candidate details as user-approved.
- **Work / Phase 1:** preview only; receive `Group 9_HW3.pdf`, this spec and the Work prompt file; mock values labelled. Deliver three-page reviewable design, notes and screenshots. Do not assume an editable source export is automatically supported.
- **Codex / Phase 2–3:** commit a real local repository; implement backend and frontend with repeatable scenarios and tests; do not build an unrelated second site for production. Preserve Work preview as the styling reference.
- **Chat / Phase 4:** audit source code/test evidence and prepare demonstration script. Return concrete bugs to Codex.

## H. Phase 0 sign-off checklist

- [ ] User approves Scientific Light + Navy; three-page layout; core controls.
- [ ] User approves **proposed** 12 × 6 m, A/B/C areas 24/36/12 m² and boundary policy.
- [ ] User approves **proposed** strict `>0.10 participants/m²` experimental threshold and initial 2 Hz.
- [ ] User understands no physical hardware or real-world safety threshold is implied.

**Approval shortcut:** "Setuju Phase 0 v1". If the user requests changes, revise this document first, then move to Work.
