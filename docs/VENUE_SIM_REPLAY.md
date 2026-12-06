# venue-sim integration (Jorich)

![Architecture](architecture.png)

Two additions on top of Basith's dashboard. His presets, the 20-case evaluation, its fixtures and the
three-page behaviour are unchanged; all his tests and browser checks pass.

## 1. Venue Simulation page (new, `#venue`)

A planned event layout with a simulated crowd: the NYCU campus festival (Daxue Rd., Hsinchu; main stage,
24 stalls, 2 entrances, 3 exits, 2,500 people, 56 UWB anchors), planned in the venue-sim Studio and simulated with
JuPedSim plus the UWB measurement model.

**Fog processing** (`backend/venue.py`, standard library only, about 6 ms per frame):
1. take the UWB readings that have *arrived* by now and keep each tag's newest one, at most 1 s old; a tag
   without one has no fix and is not counted (never guessed);
2. assign each fix to a zone (point in polygon, grid index);
3. per zone: people, density = people / area, strict `density > threshold`, one EXCEEDED / CLEARED event per
   transition. Zones cut small by the site edge are shown but never alert. Seeking or changing the threshold is
   not crowd movement and raises no events;
4. stream a snapshot over `WS /ws/venue` at 4 Hz.

Ground truth (exact positions, per-zone counts from venue-sim) travels alongside for comparison only. The page
marks zones as **missed** when their true density is over the threshold but the UWB estimate is not: in dense
spots bodies block anchor links, so the estimate undercounts exactly where it matters.

**Page:** venue map (buildings, walkable area, zones shaded by density, stage, stalls, gates, anchors), UWB fixes
as dots, optional true positions and live UWB coverage (fix quality with buildings and the crowd blocking links),
playback 1x/5x/10x with a time slider, most-crowded-zones table (UWB vs truth), adjustable threshold (default
1.5 persons/m2, experimental), event log, provenance strip.

**API:** `GET /api/venue/runs`, `GET /api/venue/map`, `GET /api/venue/state`,
`POST /api/venue/control {action: load|start|pause|reset|speed|seek|threshold|layers, ...}`, `WS /ws/venue`.
While the lab's controlled evaluation runs, the venue replay pauses and its controls return 409, so it cannot
disturb the latency measurement.

**Data:** `data/venues/<run>/` (about 44 MB for the festival; consider keeping it out of git or in Git LFS),
written by `venue-sim/export_venue.py`.

## 2. Live Monitor

- Scenario menu: **JuPedSim + UWB (venue-sim)** group with Dispersed, Convergence and Narrow Passage, played by
  JuPedSim in the same 12 x 6 m room. They hit the presets' 24 s keyframes (2/2/1, 3/2/0, 1/1/3). The fog node
  gets UWB readings from 4 corner anchors (noise, bodies, delay); a tag without a reading is reported invalid.
  A replay plays once (60 s) and pauses; Reset replays it.
- UWB anchors on the floor plan (JuPedSim scenarios), a "Show true positions" toggle (dashed rings + link to the
  position the fog node used), and a density-over-time chart under Zone analytics. These live in
  `dist/live-extras.js`, which only reads the snapshots `app.js` accepts (one `locus:state` event in
  `acceptSnapshot`) and never changes state. Snapshots gained an `anchors` list (empty for presets).

## Files

- Backend: `backend/venue.py` (new), `backend/app.py` (venue endpoints, venue ticker, JuPedSim scenario names),
  `backend/simulator.py` (replays, anchors), `backend/evaluation.py` (manifest paths use `/`; this fixed
  `test_complete_instrumented_engineering_run_persists_and_recovers_latest` on Windows).
- Frontend: `dist/venue.js`, `dist/venue.css`, `dist/live-extras.js` (new); `dist/index.html` (nav link, page,
  markup hooks, page numbers 0x / 04); `dist/app.js` (page entry, `locus:state` hook, scenario descriptions,
  source label).
- Tests: `tests/test_jupedsim_replay.py` (8), `tests/test_venue.py` (8).
- Windows launcher: `start_windows.bat`.

## Regenerate the data

In venue-sim: `export_to_dashboard.bat` (5-tag replays and the NYCU festival), then restart the dashboard.

## Checked

`pytest`: 140 passed (124 existing + 16 new). `checks/verify-browser.py`: 13/13 groups passed. Venue page in
Chromium at 1440 px and 390 px: no horizontal overflow, no page errors.

## Update: Plan tab and the Hsinchu alleys behaviour set

- **Plan tab** on the Venue Simulation page (next to **Live run**): the planned layout and its inventory, the UWB
  deployment, capacity, and the coverage the anchors are expected to give with an assumed crowd of 0 / 0.5 / 1 / 2
  persons/m2, including one example anchor's open-air range next to the area it actually reaches. "Edit this
  layout in the Studio" opens the layout in venue-sim's Studio (`studio.bat`, port 8765). Data: `plan.json` per run,
  `GET /api/venue/plan`.
- **Hsinchu City God Temple alleys** (street network from OpenStreetMap, 12,212 m2, 383 zones, 234 anchors,
  8 alley-end gates), five crowd behaviours of 5 minutes each: 1 Normal (evening stroll), 2 Convergence (temple
  festival into the 2 m temple lanes), 3 Narrow passage (two streams crossing the temple lanes), 4 Counterflow
  (main street), 5 Evacuation (everyone to the alley ends at 2:30). On street venues zones of 10 m2 or more can
  alert (a 10 m stretch of a 2 m lane is about 20 m2); slivers below that never alert.
- OpenStreetMap has few buildings mapped around the temple, so building blocking is understated there; blocking
  by the crowd is modelled in full.

## Update: menus, map designs, Studio button, positions API

- **Location** and **Crowd behaviour** are separate menus (above the Plan / Live run tabs); `GET /api/venue/runs`
  returns `location` and `behaviour` for each run.
- **Map design** menu on the venue map: Street (OpenStreetMap), Light and Dark (recoloured street map), Humanitarian
  (OSM HOT), Esri streets, Satellite (Esri), or None. The maps are downloaded once by `export_venue.py`, resampled
  to the venue's local metres and served by the backend (`GET /api/venue/basemap?run=&style=`), so the dashboard
  needs no internet during a demo. The attribution of the chosen design is shown under the map.
- **Edit this layout in the Studio** now works: `POST /api/studio/open` starts venue-sim's Studio
  (`studio.py --no-browser`, port 8765) if it is not running and the page opens it on the run's layout. venue-sim is
  looked for at `../Simulation/venue-sim` (override with `LOCUSCONNECT_VENUE_SIM`).
- **Positions for calculations**: `GET /api/venue/positions?source=fixes|readings|truth&t=`; see
  [POSITIONS_API.md](POSITIONS_API.md).

## Update: readable zone names, landmarks, loop

- Zones have names instead of codes (`zone_names.py` in venue-sim, applied by `export_venue.py`): street segments
  "Zhongyang Rd Lane 3 · 3" (OSM street name, English where OSM has it, otherwise romanised with pypinyin and
  路/街/巷/弄 translated; parts numbered from the west end), unnamed lanes after the landmark or street they belong
  to ("City God Temple lane · 8", "Alley off Ximen St"), junctions "Rende St × Chang'an St", open-ground cells
  "E13 · near Main stage". The local name and the code are kept (`map.json` zones: `name`, `local`, `id`).
- The page shows names in the table, events, alerts and map labels; clicking a zone (map, table or event) highlights
  it and shows its name, local name, code, area and current values. Named landmarks (temples, markets, parks) are
  labelled in English on the map (`map.json` `landmarks`).
- **Loop**: `POST /api/venue/control {action: "loop", loop: true}` restarts the run from 0:00 at the end and keeps
  going (continuous-monitoring demo); the wrap is logged as a LOOP event and raises no threshold events.

## Update: crowd sizes and continuous mode

- Each Hsinchu behaviour now exists in three crowd sizes: **Light** (x0.5), **Normal** and **Packed** (x1.6).
  Each size has its own random seed, so start positions, arrival times, walking speeds and party sizes differ too.
  The variants are made by `venue-sim/make_variants.py`. `export_to_dashboard.bat` simulates and exports all 15.
- The run's `meta.json` has `crowd_size`. `/api/venue/runs` returns it, and the page has a third menu
  (Location → Crowd behaviour → Crowd size).
- **At the end** (`{"action": "loop", "loop": "off" | "repeat" | "continuous"}`):
  - `repeat` restarts the same run.
  - `continuous` moves on to a random other run at the same location and logs a `NEXT` event.
  - In both modes the threshold is kept, and the jump raises no EXCEEDED/CLEARED events.
  - The old `true` / `false` values still work.
- At most 4 runs are kept in memory, to limit RAM.

## Update: corridor + intersection room (Live Monitor)

The Live Monitor scenario is now chosen with three menus: **Room** (open lab 12 × 6 m, or corridor + intersection),
**Positions** (scripted exact positions, or JuPedSim + UWB) and **Movement** (dispersed / convergence / narrow passage).
The Movement menu is the original `#scenario-select`; its values are the backend scenario ids:

| Room | Positions | Scenario ids |
|---|---|---|
| Open lab | Scripted (exact) | `dispersed`, `convergence`, `narrow` |
| Open lab | JuPedSim + UWB | `jps_dispersed`, `jps_convergence`, `jps_narrow` |
| Corridor + intersection | Scripted (exact) | `corridor_dispersed`, `corridor_convergence`, `corridor_narrow` |
| Corridor + intersection | JuPedSim + UWB | `jps_corridor_dispersed`, `jps_corridor_convergence`, `jps_corridor_narrow` |

Corridor room: 2 m partitions turn the lab into a 2 m east-west corridor crossed by a 2 m north-south corridor; the
4 anchors sit at the corridor ends, and the partitions block or degrade UWB links. Densities use the **walkable** area of
each zone (A 8, B 20, C 4 m²), so selecting the room sets the threshold to 0.30 p/m² (one person in the 4 m² dead end is
already 0.25), and leaving it restores the previous threshold. Expected alerts: dispersed none; convergence Zone A
(4 people in 8 m²); narrow passage Zone C (2 people in 4 m²). The replay files carry `walls`, `zones` (walkable areas)
and `suggested_threshold`; Basith's 20-case evaluation is unchanged (it uses the open-room zones).

Tests: `tests/test_intersection.py` (walls, nobody inside a wall, crossing from all four arms, corridor counterflow,
noise-free density equals known positions, expected alerts per movement, UWB vs truth ≥ 90 % per zone-frame,
threshold restore, API snapshot). Sources: venue-sim `scenarios/locus_corridor_*.json`, `layouts/lab_12x6_intersection.json`.

### Scripted corridor movements

Scripted (exact) runs for the corridor room follow waypoints inside the corridors (turns happen in the intersection), with
Basith's timing: move from 6 s to 18 s, hold until 28 s, walk back by 42 s, 48 s cycle. Convergence: three walk into
the west corridor (Zone A 4 people, 0.50/m²). Narrow passage: two walk into the dead end (Zone C 3 people, 0.75/m²).

## Scenario results (`GET /api/scenario-results`, shown on Experiments & Results)

Per zone and frame, congestion from the positions the fog node received vs from the exact simulated positions:

| Room | Positions | Movement | Threshold | Accuracy | Recall | False alerts | Density error | Missing readings | Congested → alerted |
|---|---|---|---|---|---|---|---|---|---|
| Open lab 12 x 6 m | Scripted (exact) | Dispersed | 0.10 | 100.0 % | — | 0.0 % | 0.000 | 0 | none → none |
| Open lab 12 x 6 m | Scripted (exact) | Convergence | 0.10 | 100.0 % | 100.0 % | 0.0 % | 0.000 | 0 | A → A |
| Open lab 12 x 6 m | Scripted (exact) | Narrow passage | 0.10 | 100.0 % | 100.0 % | 0.0 % | 0.000 | 0 | C → C |
| Open lab 12 x 6 m | JuPedSim + UWB | Dispersed | 0.10 | 100.0 % | — | 0.0 % | 0.000 | 0 | none → none |
| Open lab 12 x 6 m | JuPedSim + UWB | Convergence | 0.10 | 99.4 % | 97.9 % | 0.3 % | 0.001 | 0 | A → A |
| Open lab 12 x 6 m | JuPedSim + UWB | Narrow passage | 0.10 | 99.2 % | 95.9 % | 0.3 % | 0.003 | 0 | C → C |
| Corridor + intersection | Scripted (exact) | Dispersed | 0.30 | 100.0 % | — | 0.0 % | 0.000 | 0 | none → none |
| Corridor + intersection | Scripted (exact) | Convergence | 0.30 | 100.0 % | 100.0 % | 0.0 % | 0.000 | 0 | A → A |
| Corridor + intersection | Scripted (exact) | Narrow passage | 0.30 | 100.0 % | 100.0 % | 0.0 % | 0.000 | 0 | C → C |
| Corridor + intersection | JuPedSim + UWB | Dispersed | 0.30 | 100.0 % | — | 0.0 % | 0.006 | 0 | none → none |
| Corridor + intersection | JuPedSim + UWB | Convergence | 0.30 | 98.9 % | 93.3 % | 0.3 % | 0.008 | 5 | A → A |
| Corridor + intersection | JuPedSim + UWB | Narrow passage | 0.30 | 99.4 % | 97.1 % | 0.3 % | 0.010 | 3 | C → C |

Scripted runs feed exact positions, so they test the fog logic itself (100 %). JuPedSim runs add the UWB model; their few misses are frames where a tag stands near a zone line and noise moves it across, or a reading is blocked by a wall. Alert timing (≤ 2 s) is measured by Basith's controlled evaluation.
