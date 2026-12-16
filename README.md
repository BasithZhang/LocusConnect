# LocusConnect Crowd Monitor

LocusConnect is a fog-computing crowd monitor by Group 9 (NYCU, Fall 2026). Simulated UWB tag positions go to a local
Python fog node, which counts people per grid cell (or per named zone), raises crowding alerts and streams the result
to a browser dashboard. Everything runs on one machine with simulated data: no UWB hardware, accounts, cloud services
or database are needed.

The pipeline is **simulator / JuPedSim replay (+ UWB measurement model) → fog node (FastAPI, `backend/`) → dashboard
(`dist/`, plain HTML/JS, no build step)**.

## Dashboard pages

| Section | Page | What it does |
| --- | --- | --- |
| Research workspace | **Live Monitor** (`#live`) | 12 × 6 m lab, open room or corridor + intersection. Scripted exact paths or JuPedSim + UWB replays (dispersed / convergence / narrow passage), 1–99 people, typed cell size, UWB anchors, true-position overlay, density-over-time chart, threshold events. |
| | **Experiments & Results** (`#experiments`) | The controlled 20-case evaluation (below), per-scenario results, and the noise and cell-size study. |
| | **Configuration** (`#configuration`) | Density threshold (persons/m², default 5) and run settings. |
| Event planning | **Venue Simulation** (`#venue`) | Planned events (NYCU campus festival, Hsinchu City God Temple alleys and others) with thousands of simulated people and UWB anchors. Location / behaviour / crowd-size menus, Plan tab (layout, anchors, expected coverage), Live run tab (replay 1×/5×/10×, loop or continuous mode), offline map designs, organizer zones, missed-crowding check against ground truth. |
| | **Crowd Insights** (`#insights`) | Booth footfall, engagement and visit length, spot tiers, visitor journeys, show effect, gate flow, post-event zone report. |
| During the event | **Live Operations** (`#operations`) | Control-room view: risk per zone (density, crowd pressure, modelled heat and sound), sensors, 2–5 min forecast, attendee reports. |
| | **Crowd Companion** (`#companion`) | Attendee phone app: you-are-here map, calm and shortest routes, nearby booths and waits, alerts, meeting point, help and reports. |
| | Exhibitor Portal (`#portal?run=…&booth=…`) | One booth's numbers against the venue median. |
| | **Attendee Demo** (`#demo`) | A visitor's phone beside the organizer's monitor, in a 9 × 7 m classroom tech expo. Simulation (live JuPedSim crowd) or Real-time (actual tags), booth cards by UWB position, visit-gated reviews and photos, heatmap, live feed. Stand-alone phone page at `/phone.html`. See "Attendee Demo" above. |

## Crowding rule

The fog node divides the area into square cells (default 1 m) and counts the people in each. A cell alerts when its
density reaches the threshold (default **5 persons/m²**, so 5 people in a 1 m cell, 20 in a 2 m cell); cells cut short
by a wall use their real area. Only positions the fog node has actually received are counted, and a tag without a
recent reading is never guessed. One EXCEEDED / CLEARED event is raised per state change. The Venue page can also
alert per named organizer zone. Details: [docs/CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md).

## Running it

**Windows:** double-click `start_windows.bat`. The first run creates `.venv` and installs `requirements.txt`; it then
opens http://127.0.0.1:8000.

**Linux / macOS:**

```sh
./scripts/install.sh
./scripts/start.sh
```

The server binds to 127.0.0.1:8000 with a single worker (`LOCUSCONNECT_PORT` selects another port). Opening
`dist/index.html` as a file does not run the backend.

## Simulation data (not in git)

The Live Monitor's scripted runs and the 20-case evaluation work from a fresh clone. The JuPedSim replays and the
venue pages read generated data in `data/jupedsim/` and `data/venues/<run>/` (about 780 MB), which is not committed.
Generate it with the companion **venue-sim** project (expected at `../Simulation/venue-sim`, or set
`LOCUSCONNECT_VENUE_SIM`): run `export_to_dashboard.bat` there, then restart the dashboard. The insight, live-operation
and study files are produced by `scripts/venue_insights.py`, `scripts/venue_live.py`, `scripts/noise_study.py` and
`scripts/app_tips_study.py` (see the docs below).

## Attendee Demo

Open the **Attendee Demo** page (`#demo`). It shows what LocusConnect means for one attendee: the visitor's phone beside
the organizer's monitor, in the **Classroom Tech Expo**, a 9 m × 7 m room with seven booths: EdgeMind AI, RoboForge,
Immersa XR, ChipCraft Labs, NestSense IoT, GreenCompute and Startup Alley. The venue is defined in `venues/classroom_9x7/`.

- **Simulation | Real-time.** Simulation runs a live JuPedSim crowd (default 25 people, 1-60 in the **People** box) and
  the phone follows one simulated person. Real-time uses positions sent to the general position input. In Real-time,
  the **Actual** and **Simulated** toggles choose the sources: actual tags, simulated people, or both. Each mode keeps
  its own visits, reviews, photos and trails in `data/attendee/simulation/` and `data/attendee/realtime/`
  (`LOCUSCONNECT_ATTENDEE_DIR` changes that root). Simulated people are drawn hollow, actual tags solid.
- **Real tag plus a crowd (Real-time).** With **Actual** and **Simulated crowd** both on, simulated people are a layer
  on top of your real tag(s); turn **Simulated crowd** off to show only real tags. The monitor and phone then
  auto-follow your real tag (a real kit first, then a `TEST#` tag), never a simulated person, unless you pick someone.
- **Noise: On | Off** (monitor toolbar, default On). Off removes all position error at once: the simulated crowd is
  exact (no jitter, blocked-link errors, dropouts or delay) and the test tag and **Move me** send exact positions.
  It is one global switch (not per mode). It goes back to On on **Reset** (and on **Auto-reset**'s reset at every mode
  switch) and on a server restart; it is not saved. Restarting the simulator or switching mode keeps the setting. A
  simulator started through a `LOCUSCONNECT_SIM_CMD` override cannot start Off; it is told the state when it connects.
- **Presentation** (monitor toolbar) hides the sidebar and top bar, goes full screen if the browser allows it, and
  enlarges the text for the back of the room. Leave with the same button or **Esc**; leaving `#demo` also exits.
  The map and the phone use the whole window height; the phone's text grows with it.
- **Reset** (asks for confirmation) clears the current mode: visits, reviews, photos and trails, and restarts the crowd.
  The other mode is not touched. **Auto-reset** does the same for the mode you switch to, on every mode switch.
  **Clear trails** only clears the trails.
- **Booth cards by position.** Standing in a booth's presence strip (about 4 s) opens its card on the phone. A
  **review** (1-5 stars, up to 280 characters) or **photo** is accepted only for a booth that tag has visited in the
  current mode; otherwise the server answers 409 "Visit this booth first". Photos are resized to 1600 px in the
  browser and sent as base64 JPEG, at most 2 MB.
- **Heatmap:** **Followed person** (where the person selected under **Follow** has been), **Crowd** (density of
  everyone) or **Off**. Trails are kept 30 minutes.
- **Phone.** The phone panel on the page follows the selected tag. `/phone.html` is the same phone view as a stand-alone
  page for a real phone (`/phone.html?tag=<id>` picks the tag). The **Phone link** button on the monitor shows a QR
  code and address for it.
- **LAN option.** By default the server listens on 127.0.0.1, so only this computer can open it. To let phones on the
  same Wi-Fi connect, remove `rem` from the `set LOCUSCONNECT_HOST=0.0.0.0` line in `start_windows.bat` (or set
  `LOCUSCONNECT_HOST=0.0.0.0` yourself), restart, and open `http://<this PC's Wi-Fi IP>:8000/phone.html` on the phone.
  There is no login, so use it only on a network you trust. Notes for the day:
  - The first time Windows asks, allow Python through the **Windows Firewall on Private networks** (or set the Wi-Fi
    network's profile to Private in Settings). Without it, phones cannot connect even with the right address.
  - Many campus Wi-Fi networks use client isolation, so a phone cannot reach the PC at all. Use a phone hotspot or
    your own router instead.
  - Open the phone URL once on the phone before presenting, to confirm it loads.
- **Before presenting,** open the dashboard once: the first load computes some pages and can take several seconds.
- **Test tag and Move me.** **Add test tag** creates a `TEST#` tag you can drag on the map (or move with the arrow
  keys) in Real-time. On the phone, **Move me** (Real-time only) lets you drag your own dot on the phone's map.
- **Send positions from a script** (standard library only), then switch to Real-time and turn **Actual** on:

  ```sh
  .venv\Scripts\python.exe scripts/send_positions.py --walk                    # a loop past every booth
  .venv\Scripts\python.exe scripts/send_positions.py --csv path.csv --tag T01  # replay a CSV with columns t,x,y
  ```

  The script sends to `http://127.0.0.1:8000` by default; use `--url http://127.0.0.1:<port>` for another port or
  computer. On Linux / macOS use `.venv/bin/python`. The message format for a real UWB kit is in
  [docs/POSITION_INPUT.md](docs/POSITION_INPUT.md).
- **JuPedSim is optional.** `requirements-sim.txt` (`jupedsim==1.4.3`, which brings numpy and shapely) is installed by
  `start_windows.bat` if missing, and on Linux / macOS with `.venv/bin/python -m pip install -r requirements-sim.txt`.
  Without it the simulated crowd is unavailable (the page shows "Simulator missing"), but Real-time with **Actual**
  still works.

Design: [docs/superpowers/specs/2026-12-16-attendee-demo-design.md](docs/superpowers/specs/2026-12-16-attendee-demo-design.md).

**Browser checks.** `checks/verify-demo.py` needs JuPedSim installed (see above) and a server started with an empty temporary data folder, because it writes
reviews and clicks Reset. In PowerShell, from the repo root:

```powershell
$dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid())
New-Item -ItemType Directory $dir | Out-Null
$env:LOCUSCONNECT_PORT = "8014"
$env:LOCUSCONNECT_ATTENDEE_DIR = $dir
.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8014
```

Then in another terminal: `.venv\Scripts\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8014`. Restart
the server with a new empty folder for each run. The report and screenshots go to `verification/demo/`.

## Tests

```sh
.venv\Scripts\python.exe -m pytest -q          # Linux / macOS: .venv/bin/python -m pytest -q
```

With the `data/` folder present, 498 tests pass. On a fresh clone without `data/`, 329 pass, 62 are skipped and 19 fail
(3 in `tests/test_cell_size.py`, 15 in `tests/test_jupedsim_replay.py`, 1 in `tests/test_model.py`), because those tests
read the generated JuPedSim replays; the skips are the venue, insight and corridor tests that look for exported runs.
`data/` is produced as described in "Simulation data (not in git)" above. The attendee demo's own tests do not need it.

Browser checks are in `checks/` (Playwright + Chromium). `checks/verify-browser.py` is for the lab pages and
`checks/verify-demo.py` is for the Attendee Demo (see "Attendee Demo" above). `verify-browser.py` finds Chromium
only as `chromium` or `chromium-browser` on `PATH`; on Windows put a Chromium build's folder on `PATH`. `verify-demo.py` falls back to Playwright's own Chromium (`playwright install chromium`).

## Documentation

- [docs/VENUE_SIM_REPLAY.md](docs/VENUE_SIM_REPLAY.md): Venue Simulation page, JuPedSim replays, corridor room, per-scenario results
- [docs/CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md): the grid-cell crowding rule and its API
- [docs/CROWD_ANALYTICS.md](docs/CROWD_ANALYTICS.md): Insights, Live Operations, Companion, Exhibitor Portal, and their assumptions
- [docs/POSITION_INPUT.md](docs/POSITION_INPUT.md): the general position input of the Attendee Demo (HTTP and WebSocket)
- [docs/superpowers/specs/2026-12-16-attendee-demo-design.md](docs/superpowers/specs/2026-12-16-attendee-demo-design.md): Attendee Demo design
- [docs/POSITIONS_API.md](docs/POSITIONS_API.md): getting readings, fixes and ground-truth positions for calculations
- [docs/API_CONTRACT.md](docs/API_CONTRACT.md), [docs/PHASE3_CONTRACT.md](docs/PHASE3_CONTRACT.md): the original lab API and Phase 3 contract

## Scope

This is a simulation study with experimental thresholds. It is not a validation of UWB radio accuracy or a crowd-safety
certification. Environmental values (heat, sound, air) are modelled, not measured. Not included: UWB hardware, public
deployment, authentication, cloud database, or tracking of real participants.

---

# Phase 3 controlled study (original specification)

> The sections below are the original Phase 2/3 specification of the lab prototype. They describe the earlier rule of
> three zones A / B / C with a 0.01–0.50 threshold; the evaluation has since been regenerated for the grid-cell rule
> (1 m cells, threshold 5, `scripts/make_fixtures.py`), and the zone-rule run is kept as
> `evaluation/latest_zone_rule_v1.json`. See [docs/CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md).

Local prototype by Group 9: **Python simulator → Python fog processor → dashboard**. Phase 2 provides five tags, three zones, three demonstration presets and real-time controls. Phase 3 adds **20 repeatable experiment fixtures**, a runner that goes through the same fog processor, measured results, and browser acknowledgements for alert response. The three pages, the SVG geometry and the Scientific Light + Navy style are kept.

This is a five-tag simulation study with an experimental threshold, not a validation of UWB radio or a crowd-safety certification. It needs no hardware, accounts, database or credentials. Results appear only after a real run has finished; targets may be missed and are never hard-coded as successes.

### Installation and server

Tested on Linux with Python 3.12. Requires Python 3.12+ and `venv`; the PyPI registry is needed for the first installation. Direct and transitive dependencies are pinned in `requirements.txt` and `requirements-dev.txt`.

```sh
cd /workspace/LocusConnect
./scripts/install.sh
./scripts/start.sh
```

Open a local browser on port **8000**. The server binds to **127.0.0.1** with a single worker; all browsers share one session. `LOCUSCONNECT_PORT=8001 ./scripts/start.sh` picks another port. Do not use multiple workers, since each would have its own state and runner. There is no npm build, CDN, external font, database or separate frontend process. Opening the HTML as a file or serving it with a static server does not run the backend.

Readiness check: `curl --fail http://127.0.0.1:8000/api/health`, then `/api/state`. The UI must accept the WebSocket and show Connected before the controls are used. A restart starts the Dispersed demo at time 0, threshold 0.10, not running; completed experiment results are still loaded from disk.

For the runtime only on another machine: `python3 -m venv .venv`, then `.venv/bin/python -m pip install -r requirements.txt`. Chromium and Playwright are only needed to run the automated browser evaluation and QA. This cloud environment provides Chromium; on other Linux systems install Chromium through the OS package manager. `scripts/install.sh` installs the development dependencies, including Playwright.

### Phase 2 demonstration

1. Dispersed → Start → Pause at about 24 s: A/B/C **2/2/1**.
2. Convergence at about 24 s: **3/2/0**; A = 0.125, shown as **0.13 participants/m²**, threshold exceeded.
3. Narrow Passage at about 24 s: **1/1/3**; C = **0.25 participants/m²**.
4. Start/Pause/Resume/Reset control the Python source. Changing the scenario or threshold resets the time and history; the threshold persists across Reset and scenario changes. Click a marker, or use Tab + Enter/Space, to inspect a position.

Clean presets, seed 9, 2 Hz, 48 s cycle. Pause freezes the source frames; the heartbeat keeps running. Stale means more than 2 s without a frame while running, or without a heartbeat. Disconnected is different from Paused; old values are labelled as historical. The demo never fills in research results.

### Running the 20-case study

On **Experiments & Results**, click **Run controlled evaluation**. This registered browser becomes the measured observer. The UI switches to Live and positions the Threshold events panel in the viewport. Keep the tab and that panel visible for about **135 seconds**; switching pages, scrolling away, a background tab or a lost connection can leave alerts unacknowledged, and they count as failures. The demo controls are locked during the study. Cancel saves the partial evidence as cancelled, not as a completed study.

The automated browser runner uses the same UI and protocol against the running server:

```sh
.venv/bin/python scripts/run-evaluation.py --base-url http://127.0.0.1:8000
```

Add `--headed` on a machine with a display to watch the browser. The script does not fabricate ACKs or speed up the source clock; the source runs at 2 Hz. It saves browser reports and screenshots to `verification/phase3/`. The script checks the structure and consistency of the results and **does not force the targets to pass**.

The fixtures are in `evaluation/fixtures.json`: N01–N10 and C01–C10, 9 frames per case over 4 seconds, 180 frames in total. Each frame contains five ground-truth coordinates, the reference occupancy/outside counts and a nominal time. The classification observation point is frame 8. The ten clean crossings have explicit frames and windows. The original CSV remains the reference plan; executed results are stored separately, so playback does not change the CSV.

- Noise only in N09/C09: independent Gaussian on x/y per tag and frame, sigma 0.05 m, seeds 109/909. Not clipped, so outside positions are still reported.
- Delay only in N10/C10: uniform 0.10–0.35 s, seeds 110/910, smaller than the 0.5 s interval so no reordering occurs. Real source and receive UTC times are recorded.
- Parameters are frozen before the run and are not searched or tuned to make the targets pass. All other cases have no noise or delay. Ground truth and observed data are kept separate; the fog only receives observed data.

Immutable per-run results are in `evaluation/runs/<UUID>/`: a copy of the fixtures, a provenance/hash manifest, `frames.jsonl` (source, observed, fog, publication, ACK), cases, crossings, metrics and a run summary. `evaluation/latest.json` only points to a complete 20-case run. An interrupted run is recorded as failed/incomplete at the next startup. `LOCUSCONNECT_EVALUATION_DIR` selects another results directory for empty or isolated testing; the source fixtures still come from the repository.

The Experiments page loads the last **actually completed** result, including the run ID, hash, denominators and artifact links. If there is no complete run yet, it shows Not run yet. A new run that is in progress or cancelled does not replace an earlier complete result. All traces are anonymous synthetic data only; no trajectories of physical participants are stored.

### Metrics and alert timing

Case classification: positive if any zone exceeds the threshold at the observation frame. Accuracy = (TP + TN) / 20, recall = TP / (TP + FN), false-alert rate = FP / (FP + TN). Density MAE is the mean absolute error over all 540 zone-frame pairs; the report states the denominator. Noise-free mismatches are compared against an explicit reference; noise and delay are not combined into a claim about radio accuracy.

The alert-response denominator is **all 10 ground-truth crossings**, separate from the 20 cases. For each crossing, one observed EXCEEDED event is matched within the stated window, followed by an ACK from the selected viewer for an onset that is still active. Early or pre-existing alerts get no credit as a new onset. A missing onset or missing ACK is a failure; an ACK after more than 2 s is late and is also a failure. The latency summary lists the number of acknowledged samples, while the pass rate still uses all crossings.

Start time = when the backend receives the crossing update; end time = when the backend receives the ACK, both on the same monotonic server clock. The browser sends the ACK after the alert DOM has been updated and two `requestAnimationFrame` calls, and only when Live, the document and the alert panel are visible in the viewport, the state is unchanged and the connection is fresh. The token is bound to the snapshot actually sent to the selected socket; duplicate, forged, stale or other-viewer ACKs are rejected or idempotent. **This is a proxy for a visible render, not an exact measurement of physical paint or human perception.** HW3 targets: accuracy ≥ 90%, ≥ 90% of crossings acknowledged within ≤ 2 s; actual results are reported even when lower.

### Geometry and controls

Space `[0,12)×[0,6)` m, origin at the top left, y pointing down. A `[0,4)` = 24 m²; B `[4,10)` = 36 m²; C `[10,12)` = 12 m². x = 4 → B, x = 10 → C, x = 12 or y = 6 → outside. Exactly tag_01 … tag_05; invalid or missing coordinates are reported as invalid with no made-up fallback. Python computes occupancy, density and status with **strict `density > threshold` and no rounding**; the browser shows two decimals. Demo threshold 0.01–0.50 in steps of 0.01; the study fixtures always use 0.10.

One EXCEEDED/CLEARED event per transition, at most 100 in the demo, with the latest eight shown. Reset or reconfiguration makes the first frame the baseline, with no movement events. `instance_id` distinguishes restarts, `session_id` distinguishes resets, and the revision orders states. `event_time`, `received_at`, `processed_at` and `emitted_at` are UTC timestamps; browser freshness uses its own monotonic arrival age.

### Validation and evidence

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
node --check dist/app.js
```

The Phase 2 browser regression checks the not-yet-evaluated state. Run a server with `LOCUSCONNECT_EVALUATION_DIR` pointing to an empty directory outside the research results (do not delete existing results), then:

```sh
.venv/bin/python checks/verify-browser.py --base-url http://127.0.0.1:8000
.venv/bin/python checks/verify-restart.py
```

Recorded run `4f383311-bd33-48cf-a7cd-5b2ddcb3b358`: accuracy 20/20, alerts 10/10 within 2 s, density MAE 0.0023662551440329217 over 540 zone-frame pairs. This is a result on the 20 stated fixtures and seeds, not a general performance claim. To re-verify the artifacts: `.venv/bin/python checks/verify-study.py evaluation/runs/4f383311-bd33-48cf-a7cd-5b2ddcb3b358`.

Phase 3 source and results: [verification/PHASE3_QA.md](verification/PHASE3_QA.md). Contract: [docs/PHASE3_CONTRACT.md](docs/PHASE3_CONTRACT.md). Phase 2 audit: [requirements/PHASE2_INDEPENDENT_AUDIT.md](requirements/PHASE2_INDEPENDENT_AUDIT.md). Older evidence remains in `verification/PHASE2_QA.md` and `reference/phase1/`; historical metadata is not a new evaluation result. No instructor or team approval, or final success, is assumed.

The GitHub source and the cloud snapshot are separate. Each cloud task is already isolated; use the available checkout without a Git worktree unless asked. Dependencies and the filesystem can be snapshotted, but the server process must be started again. Publishing or restoring the cloud environment is not proven by pushing the source; see `verification/ENVIRONMENT_SETUP.md`.

Not yet included: DBSCAN, UWB hardware, radio accuracy, public deployment, auth, a cloud database, surveillance of physical participants, or safety certification. None of these are needed for this core simulation study.
