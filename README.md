# LocusConnect Crowd Monitor

LocusConnect is a fog-computing crowd monitor by Group 9 (NYCU, Fall 2026). Simulated UWB tag positions go to a local
Python fog node, which counts people per grid cell (or per named zone), raises crowding alerts and streams the result
to a browser dashboard. Everything runs on one machine with simulated data: no UWB hardware, accounts, cloud services
or database are needed.

The pipeline is **simulator / JuPedSim replay (+ UWB measurement model) → fog node (FastAPI, `backend/`) → dashboard
(`dist/`, plain HTML/JS, no build step)**.

The package has three parts, switched at the top of every page: **Live demo**, **Venue replay** and **Research lab**.
Each part opens with a one-line purpose and a dismissible "How to use" hint (the **? Hints** button brings them back);
abbreviations such as UWB, NLOS or KDE show a plain-language tooltip.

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

### Updating an existing checkout

Pushing a commit to GitHub does not update copies already on other computers. To get the latest version, stop the
running server, open a terminal in the project folder, and pull the changes:

```sh
git pull
```

Sync the Python dependencies (this installs or updates packages when needed):

```powershell
# Windows
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```sh
# Linux / macOS
.venv/bin/python -m pip install -r requirements.txt
```

Then start the server again with `start_windows.bat` or `./scripts/start.sh` and refresh the browser. Use `Ctrl+F5`
if it still shows cached page files. The optional simulator dependencies in `requirements-sim.txt` are only needed
for the simulated crowd feature.

## Live demo

**For:** showing what LocusConnect means for one attendee: a visitor's phone beside the organizer's monitor, in a
9 m x 7 m classroom expo.
**Open:** `/` or `#demo` (the **Monitor** page). The visitor's phone as its own page: `/phone.html`.
**Needs:** nothing to open it. The simulated crowd needs JuPedSim (`requirements-sim.txt`); real tags need the Phone page
on the same Wi-Fi.

Open the **Monitor** page (`#demo`). It shows what LocusConnect means for one attendee: the visitor's phone beside
the organizer's monitor, in the **Classroom Tech Expo**, a 9 m × 7 m room with seven booths: EdgeMind AI, RoboForge,
Immersa XR, ChipCraft Labs, NestSense IoT, GreenCompute and Startup Alley. The venue is defined in `venues/classroom_9x7/`. Each booth has a team, highlights and tags in `booths.json`; Startup Alley also has the day's talk `schedule` (speaker, startup, title and demo captions in English, 中文 and Bahasa Indonesia, written in advance, not live speech). The "Now speaking" panel and the pitch listeners of the live crowd read the same schedule; the Simulation plays the event day 4x faster, starting at the first talk.

- **Simulation | Real-time.** Simulation runs a live JuPedSim crowd (default 25 people, 1-60 in the **People** box) and
  the phone follows one simulated person. Real-time uses positions sent to the general position input. In Real-time,
  the **Actual** and **Simulated** toggles choose the sources: actual tags, simulated people, or both. Each mode keeps
  its own visits, reviews, photos and trails in `data/attendee/simulation/` and `data/attendee/realtime/`
  (`LOCUSCONNECT_ATTENDEE_DIR` changes that root). Simulated people are drawn hollow, actual tags solid.
- **Security staff** have their own phone page (`/security.html`; **Security staff** in the sidebar shows its QR code
  and a preview). It works per **zone**, not per group of people: a named block of booths (the NYCU expo), else a booth's
  visitor area, the stage or a door. Each crowded zone is one entry with its people, density, how long it has lasted and
  the nearest exit, shaded on the map. A newly crowded zone says **Look**; one still crowded after 30 s says **Act**; it
  stays listed as **Clearing** for 5 s after its last alert (`backend/staff.py`). The Organizer's banner, Safety card and
  feed use the same zones; the map's red outlines still show each group. Staff press **I'm going** or **I'm there** and
  the Organizer page shows who; what has cleared
  goes to a log with the time it took to answer, and the event report lists every one by zone.
  Sound is off until turned on: one tone for a new zone, and an alarm
  that repeats only while a zone that needs somebody has nobody going. The page never gets a person's position or tag
  id. It is decision support for a class demo, not a certified life-safety system.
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
- **Edit layout** (organizer only) plans the room on the monitor's map. Drag a table to move its booth, drag the dashed
  visitor area to move only where visitors stand, drag a corner square to resize, drag the door along its wall and drag
  the stage (snap 0.1 m; arrow keys nudge the selected booth). **Add booth**, **Remove booth** and **Booth name** edit the
  booths. The fog node checks every change: an overlap, something outside the room or a table within 1 m of the door is
  refused (red, Save is disabled); an aisle narrower than 0.9 m (a red band) and a booth visitors cannot reach from the
  door are warned. **Save as** writes `venues/<name>/` (room.json and booths.json, the same schema; names are a-z, 0-9,
  `-` and `_`); the original `classroom_9x7` is read-only. **Use this layout** ends the running event (its reports are
  kept) and restarts the live crowd at the door of the chosen layout. Without a `startup` booth nobody comes for the
  talks. `LOCUSCONNECT_LAYOUT=<name>` starts the server on a saved layout; `LOCUSCONNECT_LAYOUTS_DIR` saves layouts
  elsewhere. Big outdoor venues are planned in the Studio (`Simulation/venue-sim`).
- **Heatmap:** **Crowd** (default: everybody's trail of the last 2 minutes over a faint tint of the last 30; while the **Density** tab is
  open, the density right now as its Method measures it), **Followed person** (where the person selected under
  **Follow** has been, with their path) or **Off**. Trails are kept 30 minutes.
- **Phone.** The phone panel on the page follows the selected tag. `/phone.html` is the same phone view as a stand-alone
  page for a real phone (`/phone.html?tag=<id>` picks the tag). The **QR codes** button on the monitor
  shows one for the attendee phone page and one for the Security staff page. The staff link has its own private token
  for this server run: it opens the staff page only, never the Organizer page.
- **LAN option.** `start_windows.bat` lets phones on the same Wi-Fi connect. To let only this computer in, set
  `LOCUSCONNECT_HOST=127.0.0.1` before starting it. `scripts/start.sh` answers this computer only unless you set
  `LOCUSCONNECT_HOST=0.0.0.0`. On a phone, open `http://<this PC's Wi-Fi IP>:8000/phone.html`.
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

## Venue replay

**For:** replaying recorded venue crowds (festival, temple alleys and others) with thousands of simulated people: density,
insights for organizers and booths, a live control-room view and a visitor app.
**Open:** **Venue Simulation** (`#venue`), **Crowd Insights** (`#insights`), **Live Operations** (`#operations`),
**Crowd Companion** (`#companion`) and the **Exhibitor portal** (`#portal?run=<run>&booth=<booth>`, opened from a booth link
in Insights or Operations).
**Needs:** the `data/` folder (see Data below).

| Page | What it does |
| --- | --- |
| Venue Simulation (`#venue`) | Planned events with UWB anchors. Location / behaviour / crowd-size menus, Plan tab (layout, anchors, expected coverage), Live run tab (replay 1x/5x/10x, loop or continuous mode), offline map designs, organizer zones, missed-crowding check against ground truth. |
| Crowd Insights (`#insights`) | Booth footfall, engagement and visit length, spot tiers, visitor journeys, show effect, gate flow, post-event zone report. |
| Live Operations (`#operations`) | Control-room view: risk per zone (density, crowd pressure, modelled heat and sound), sensors, 2-5 min forecast, attendee reports. |
| Crowd Companion (`#companion`) | Attendee phone app: you-are-here map, calm and shortest routes, nearby booths and waits, alerts, meeting point, help and reports. |
| Exhibitor portal (`#portal?run=...&booth=...`) | One booth's numbers against the venue median. |

### Run analysis

On **Venue Simulation** (`#venue`), **Analyse this run** (beside the playback buttons) analyses the whole replayed run;
the same panel opens by itself when a replay ends (**At the end: Stop**). It is the Live demo's Stop & analyse for a
large venue (`backend/venue_analysis.py`), computed from the exact simulated positions, one sample per second:

- **Suggestions** in plain words, first.
- **Bottlenecks**: busy walkway spots where people moved much slower than elsewhere, with the walkway's width.
- **Where people stood** and **stuck spots**: still for 8 s or more on a walkway (near-stuck), or 20 s or more (stuck).
  Standing in a stage audience or at a stall's front does not count.
- **Crowded time**: when the venue was near its peak, and how long some spot held 2 or 4 or more people per m².
- **What each kind of visitor got**: only when the run carries visitor types (`meta.json` `personas`). Exported
  venue-sim runs do not carry them yet, so the panel says so.

Large venues are polygons, so the floor is cut into 2 m × 2 m cells over the walkable area (`map.json` `walkable`,
minus buildings and the stage and stall footprints). Widths are measured on those polygons; a spot wider than 15 m is
called an open area. **Open full report** shows the analysis as a page in the event report's style, with **Download
HTML**, **Download JSON** and **Print** (`/reports/venue/<run>.html`, `/reports/venue/<run>.json`,
`/api/venue/analysis?run=<run>`). Each run is analysed once per export; a 2,500-person run takes about a second.

### Data (not in git)

The Live Monitor's scripted runs and the 20-case evaluation work from a fresh clone. The JuPedSim replays and the
venue pages read generated data in `data/jupedsim/` and `data/venues/<run>/` (about 780 MB), which is not committed.
Generate it with the companion **venue-sim** project (expected at `../Simulation/venue-sim`, or set
`LOCUSCONNECT_VENUE_SIM`): run `export_to_dashboard.bat` there, then restart the dashboard. The insight, live-operation
and study files are produced by `scripts/venue_insights.py`, `scripts/venue_live.py`, `scripts/noise_study.py` and
`scripts/app_tips_study.py` (see the docs below).

Without `data/`, the Venue replay pages show a "Data folder not found" panel that says where to put it (or which piece
is missing, if `data/` exists but lacks `venues/` or an insights / live file); the Live demo and the Research lab's
scripted runs are unaffected, and the JuPedSim replay choice on the Live Monitor is disabled with a tooltip.


## Research lab

**For:** testing the fog node's crowd counting with controlled runs and measured accuracy.
**Open:** **Live Monitor** (`#live`), **Experiments & Results** (`#experiments`), **Architecture & configuration**
(`#configuration`).
**Needs:** nothing for scripted runs and the 20-case evaluation; `data/jupedsim` for the JuPedSim replays.

| Page | What it does |
| --- | --- |
| Live Monitor (`#live`) | 12 x 6 m lab, open room or corridor + intersection. Scripted exact paths or JuPedSim + UWB replays (dispersed / convergence / narrow passage), 1-99 people, typed cell size, UWB anchors, true-position overlay, density-over-time chart, threshold events. |
| Experiments & Results (`#experiments`) | The controlled 20-case evaluation (below), per-scenario results, and the noise and cell-size study. |
| Configuration (`#configuration`) | Density threshold (persons/m2, default 5) and run settings. |

### Crowding rule

The fog node divides the area into square cells (default 1 m) and counts the people in each. A cell alerts when its
density reaches the threshold (default **5 persons/m²**, so 5 people in a 1 m cell, 20 in a 2 m cell); cells cut short
by a wall use their real area. Only positions the fog node has actually received are counted, and a tag without a
recent reading is never guessed. One EXCEEDED / CLEARED event is raised per state change. The Venue page can also
alert per named organizer zone. Details: [docs/CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md).

### Phase 3 controlled study (original specification)

> The sections below are the original Phase 2/3 specification of the lab prototype. They describe the earlier rule of
> three zones A / B / C with a 0.01–0.50 threshold; the evaluation has since been regenerated for the grid-cell rule
> (1 m cells, threshold 5, `scripts/make_fixtures.py`), and the zone-rule run is kept as
> `evaluation/latest_zone_rule_v1.json`. See [docs/CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md).

Local prototype by Group 9: **Python simulator → Python fog processor → dashboard**. Phase 2 provides five tags, three zones, three demonstration presets and real-time controls. Phase 3 adds **20 repeatable experiment fixtures**, a runner that goes through the same fog processor, measured results, and browser acknowledgements for alert response. The three pages, the SVG geometry and the Scientific Light + Navy style are kept.

This is a five-tag simulation study with an experimental threshold, not a validation of UWB radio or a crowd-safety certification. It needs no hardware, accounts, database or credentials. Results appear only after a real run has finished; targets may be missed and are never hard-coded as successes.

#### Installation and server

Tested on Linux with Python 3.12. Requires Python 3.12+ and `venv`; the PyPI registry is needed for the first installation. Direct and transitive dependencies are pinned in `requirements.txt` and `requirements-dev.txt`.

```sh
cd /workspace/LocusConnect
./scripts/install.sh
./scripts/start.sh
```

Open a local browser on port **8000**. The server binds to **127.0.0.1** with a single worker; all browsers share one session. `LOCUSCONNECT_PORT=8001 ./scripts/start.sh` picks another port. Do not use multiple workers, since each would have its own state and runner. There is no npm build, CDN, external font, database or separate frontend process. Opening the HTML as a file or serving it with a static server does not run the backend.

Readiness check: `curl --fail http://127.0.0.1:8000/api/health`, then `/api/state`. The UI must accept the WebSocket and show Connected before the controls are used. A restart starts the Dispersed demo at time 0, threshold 0.10, not running; completed experiment results are still loaded from disk.

For the runtime only on another machine: `python3 -m venv .venv`, then `.venv/bin/python -m pip install -r requirements.txt`. Chromium and Playwright are only needed to run the automated browser evaluation and QA. This cloud environment provides Chromium; on other Linux systems install Chromium through the OS package manager. `scripts/install.sh` installs the development dependencies, including Playwright.

#### Phase 2 demonstration

1. Dispersed → Start → Pause at about 24 s: A/B/C **2/2/1**.
2. Convergence at about 24 s: **3/2/0**; A = 0.125, shown as **0.13 participants/m²**, threshold exceeded.
3. Narrow Passage at about 24 s: **1/1/3**; C = **0.25 participants/m²**.
4. Start/Pause/Resume/Reset control the Python source. Changing the scenario or threshold resets the time and history; the threshold persists across Reset and scenario changes. Click a marker, or use Tab + Enter/Space, to inspect a position.

Clean presets, seed 9, 2 Hz, 48 s cycle. Pause freezes the source frames; the heartbeat keeps running. Stale means more than 2 s without a frame while running, or without a heartbeat. Disconnected is different from Paused; old values are labelled as historical. The demo never fills in research results.

#### Running the 20-case study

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

#### Metrics and alert timing

Case classification: positive if any zone exceeds the threshold at the observation frame. Accuracy = (TP + TN) / 20, recall = TP / (TP + FN), false-alert rate = FP / (FP + TN). Density MAE is the mean absolute error over all 540 zone-frame pairs; the report states the denominator. Noise-free mismatches are compared against an explicit reference; noise and delay are not combined into a claim about radio accuracy.

The alert-response denominator is **all 10 ground-truth crossings**, separate from the 20 cases. For each crossing, one observed EXCEEDED event is matched within the stated window, followed by an ACK from the selected viewer for an onset that is still active. Early or pre-existing alerts get no credit as a new onset. A missing onset or missing ACK is a failure; an ACK after more than 2 s is late and is also a failure. The latency summary lists the number of acknowledged samples, while the pass rate still uses all crossings.

Start time = when the backend receives the crossing update; end time = when the backend receives the ACK, both on the same monotonic server clock. The browser sends the ACK after the alert DOM has been updated and two `requestAnimationFrame` calls, and only when Live, the document and the alert panel are visible in the viewport, the state is unchanged and the connection is fresh. The token is bound to the snapshot actually sent to the selected socket; duplicate, forged, stale or other-viewer ACKs are rejected or idempotent. **This is a proxy for a visible render, not an exact measurement of physical paint or human perception.** HW3 targets: accuracy ≥ 90%, ≥ 90% of crossings acknowledged within ≤ 2 s; actual results are reported even when lower.

#### Geometry and controls

Space `[0,12)×[0,6)` m, origin at the top left, y pointing down. A `[0,4)` = 24 m²; B `[4,10)` = 36 m²; C `[10,12)` = 12 m². x = 4 → B, x = 10 → C, x = 12 or y = 6 → outside. Exactly tag_01 … tag_05; invalid or missing coordinates are reported as invalid with no made-up fallback. Python computes occupancy, density and status with **strict `density > threshold` and no rounding**; the browser shows two decimals. Demo threshold 0.01–0.50 in steps of 0.01; the study fixtures always use 0.10.

One EXCEEDED/CLEARED event per transition, at most 100 in the demo, with the latest eight shown. Reset or reconfiguration makes the first frame the baseline, with no movement events. `instance_id` distinguishes restarts, `session_id` distinguishes resets, and the revision orders states. `event_time`, `received_at`, `processed_at` and `emitted_at` are UTC timestamps; browser freshness uses its own monotonic arrival age.

#### Validation and evidence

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

## UWB noise switch

Every page that shows simulated UWB positions has the same **UWB noise On / Off** switch: On shows the simulated error
(jitter, blocked links, dropouts, delay), Off shows exact positions. Where there is no true track it is disabled and its
tooltip says why.

| Page | Switch | How |
| --- | --- | --- |
| Monitor `#demo` (and `/phone.html`) | enabled | `/api/demo/control` action `noise`; the phone follows it |
| Live Monitor `#live` | enabled for JuPedSim replays; disabled for scripted runs ("exact paths, no UWB track") | `/api/control` `fog_input` `uwb` / `truth` |
| Venue Simulation `#venue` | enabled when a run is loaded | `/api/venue/control` `fog_input` |
| Crowd Insights `#insights`, Exhibitor portal | enabled when the run's `insights.json` has a UWB source (they share one setting) | the page shows `sources.uwb` or `sources.truth` |
| Live Operations `#operations`, Crowd Companion `#companion` | disabled: the live view was computed from exact positions only | `live.json` has no UWB track |
| Experiments & Results, Configuration | none: no positions shown | |

The noise study on Experiments & Results compares the lab with and without UWB noise.

## Tests

```sh
.venv\Scripts\python.exe -m pytest -q          # Linux / macOS: .venv/bin/python -m pytest -q
```

With the `data/` folder present: 556 tests pass. Without `data/`: 0 fail; the tests that need it are skipped with a reason that
names the missing `data/...` path (372 pass, 103 skipped). `data/` is produced as described in "Data" above.

## Browser checks

All use Playwright's own Chromium (`.venv\Scripts\python.exe -m playwright install chromium`) and live in `checks/`.
Start a server for each as shown below (an empty temporary attendee folder, because some write reviews or click Reset):

```powershell
$dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid())
New-Item -ItemType Directory $dir | Out-Null
$env:LOCUSCONNECT_PORT = "8014"
$env:LOCUSCONNECT_ATTENDEE_DIR = $dir
.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8014
```

Restart the server with a new empty folder for each run. Then, in another terminal:

- `checks/verify-demo.py --base-url http://127.0.0.1:8014` (Live demo; needs JuPedSim; writes `verification/demo/`).
- `checks/verify-browser.py --base-url ... --output ...` (Research lab pages): also set `LOCUSCONNECT_EVALUATION_DIR` to
  another new empty directory, so the not-yet-evaluated state is checked.
- `checks/verify-parts.py --base-url ...` (every page of every part at 1920x1080 and 1280x800: no page errors, no
  horizontal overflow, a tooltip on every control; writes `verification/parts/`).
- `checks/verify-qr.py` (the phone-link QR code), `checks/verify-restart.py` (starts and restarts its own backend; takes
  about a minute because it warms `/api/validation` after each start), `checks/verify-study.py <run directory>` (re-checks a
  recorded evaluation run).

## Documentation

- [docs/INVENTORY.md](docs/INVENTORY.md): every tracked file, the part that uses it, and the UWB noise table
- [docs/VENUE_SIM_REPLAY.md](docs/VENUE_SIM_REPLAY.md): Venue Simulation page, JuPedSim replays, corridor room, per-scenario results
- [docs/CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md): the grid-cell crowding rule and its API
- [docs/CROWD_ANALYTICS.md](docs/CROWD_ANALYTICS.md): Insights, Live Operations, Companion, Exhibitor Portal, and their assumptions
- [docs/POSITION_INPUT.md](docs/POSITION_INPUT.md): the general position input of the Live demo (HTTP and WebSocket)
- [docs/superpowers/specs/2026-12-16-attendee-demo-design.md](docs/superpowers/specs/2026-12-16-attendee-demo-design.md): Live demo design
- [docs/POSITIONS_API.md](docs/POSITIONS_API.md): getting readings, fixes and ground-truth positions for calculations
- [docs/API_CONTRACT.md](docs/API_CONTRACT.md), [docs/PHASE3_CONTRACT.md](docs/PHASE3_CONTRACT.md): the original lab API and Phase 3 contract

## Scope

This is a simulation study with experimental thresholds. It is not a validation of UWB radio accuracy or a crowd-safety
certification. Environmental values (heat, sound, air) are modelled, not measured. Not included: UWB hardware, public
deployment, authentication, cloud database, or tracking of real participants.

## Crowd realism (live simulator)

<!-- crowd-realism:start -->
Model: **cfsm** (fallback: yes). No model beat cfsm cleanly (avm: overlaps 2; sfm: excluded (fails test_standing_people_shuffle_inside_the_strip (seed 24: 0.094 m outside strip, limit 0.05); passers-by push standing people 0.4-0.8 m); cfsm_v3: overlaps 705, stuck 95 above cfsm 53).

| Measure | Old crowd | New crowd (cfsm) | Target | Met |
|---|---|---|---|---|
| Walking speed sd (m/s) | 0.22 | 0.21 | >= 0.15 | yes |
| Acceleration p95 (m/s^2) | 8.81 | 8.47 | below old crowd | yes |
| Sharp turns per min | 77.68 | 21.99 | - | - |
| Overlaps | 0 | 0 | 0 | yes |
| Stuck people | 94 | 53 | below old crowd | yes |
| Stuck agents (spec target 0) | 94 | 53 | 0 | no |
| Share in groups | 0.00 | 0.64 | - (40% of arrivals are groups, about 0.6 of people) | - |
| Dwell median (s) | 65.47 | 43.06 | 45 +/- 9 | yes |
| Dwell KS distance | 0.26 | 0.13 | <= 0.15 | yes |
| Sim ms per step | 1.01 | 10.55 | <= 15 | yes |

Excluded: sfm (fails test_standing_people_shuffle_inside_the_strip (seed 24: 0.094 m outside strip, limit 0.05); passers-by push standing people 0.4-0.8 m).

Ruling: the spec's 0 stuck was not reached by any of the 4 benchmarked JuPedSim models with the current crowd logic, so the model is chosen on stuck no worse than cfsm and judged on stuck below the old crowd.

Also unmet with cfsm: the 60 s opening-wave target is missed on some seeds (8 of 12 seeds reach 49 or more arrivals, minimum 40).

The smoothness gain is mainly in sharp turns (about 78 to 22 per minute); acceleration p95 improves only slightly (8.81 to 8.47).

Benchmark per model:

- classic: accel p95 8.81, sharp turns/min 77.68, overlaps 0, stuck 94, ms/step 1.01, failed steps 2
- cfsm: accel p95 8.47, sharp turns/min 21.99, overlaps 0, stuck 53, ms/step 10.55
- avm: accel p95 5.93, sharp turns/min 6.25, overlaps 2, stuck 52, ms/step 8.62
- sfm: accel p95 2.79, sharp turns/min 17.97, overlaps 0, stuck 24, ms/step 10.48
- cfsm_v3: accel p95 5.94, sharp turns/min 3.70, overlaps 705, stuck 95, ms/step 14.99

Regenerate: `.venv/Scripts/python.exe scripts/crowd_realism.py --seeds 3 --seconds 420 --people 40`
<!-- crowd-realism:end -->

## Crowd density methods

<!-- density-methods:start -->
Runs: crowd sizes 20, 40, 60, 75; 5 seed(s) each; 10 min of event time each; alert threshold 2 people/m²; reference = people within 1.0 m, self included, / π m² on the true positions (a reference hotspot is a group at or above the threshold for 2 s); noise On and Off share each crowd run. Values are mean ± sd over seeds.

Main score, time-F1 (UWB noise On / Off), by crowd size:

| Method | 20 people | 40 people | 60 people | 75 people |
|---|---|---|---|---|
| Grid | 0.23 / 0.16 | 0.70 / 0.58 | 0.92 / 0.88 | 0.94 / 0.91 |
| DBSCAN | 0.37 / 0.39 | 0.77 / 0.79 | 0.92 / 0.91 | 0.94 / 0.93 |
| KDE | 0.37 / 0.43 | 0.82 / 0.85 | 0.91 / 0.92 | 0.93 / 0.93 |
| Voronoi | 0.39 / 0.42 | 0.78 / 0.78 | 0.89 / 0.89 | 0.90 / 0.89 |
| k-NN | 0.46 / 0.57 | 0.83 / 0.83 | 0.92 / 0.92 | 0.93 / 0.93 |
| Lab grid | not comparable (vs 5/m²: — / —) | not comparable (vs 5/m²: 0.00 / 0.00) | not comparable (vs 5/m²: 0.05 / 0.05) | not comparable (vs 5/m²: 0.27 / 0.27) |
| Grid 1 m | 0.14 / 0.13 | 0.72 / 0.71 | 0.92 / 0.92 | 0.94 / 0.94 |
| *Reference crowded time* | 7 % | 83 % | 95 % | 98 % |

Every score at 75 people:

| Method | Defaults | Time-F1 (On / Off) | Time precision (On / Off) | Time recall (On / Off) | Per-alert F1 (On / Off) | False alarms/min (On / Off) | Delay median / p95 s (On / Off) | Density MAE /m² (On / Off) | Flicker/min (On / Off) | Robustness (time-F1 On ÷ Off) | ms/frame median / p95 (On / Off) | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Grid | cell_m 0.5, min_people 2 | 0.94 ± 0.01 / 0.91 ± 0.02 | 0.93 ± 0.02 / 0.95 ± 0.01 | 0.96 ± 0.01 / 0.88 ± 0.03 | 0.88 ± 0.02 / 0.69 ± 0.07 | 1.44 ± 0.36 / 1.98 ± 0.30 | 0.0 ± 0.0, 2.2 ± 1.7 / 0.0 ± 0.0, 8.7 ± 2.2 | 2.22 ± 0.03 / 2.25 ± 0.05 | 16.22 ± 1.08 / 17.70 ± 1.90 | 1.03 ± 0.02 | 0.3 ± 0.1, 0.5 ± 0.1 / 0.2 ± 0.1, 0.4 ± 0.0 | about as good as the best on these simulated runs |
| DBSCAN | eps_m 0.65, min_people 5, buffer_m 0.25, max_area_m2 4, split_factor 0.8, min_eps_m 0.4 | 0.94 ± 0.02 / 0.93 ± 0.02 | 0.96 ± 0.01 / 0.94 ± 0.02 | 0.92 ± 0.03 / 0.93 ± 0.03 | 0.75 ± 0.05 / 0.76 ± 0.05 | 1.04 ± 0.43 / 1.48 ± 0.42 | 0.0 ± 0.0, 5.9 ± 1.7 / 0.0 ± 0.0, 3.7 ± 1.1 | 1.84 ± 0.07 / 1.82 ± 0.11 | 13.62 ± 2.04 / 16.54 ± 2.24 | 1.01 ± 0.01 | 3.7 ± 0.9, 7.4 ± 1.2 / 4.6 ± 1.1, 8.9 ± 1.3 | about as good as the best on these simulated runs |
| KDE | sigma_m 0.65, cut_sigmas 2.5 | 0.93 ± 0.01 / 0.93 ± 0.01 | 0.92 ± 0.01 / 0.93 ± 0.02 | 0.93 ± 0.02 / 0.94 ± 0.02 | 0.72 ± 0.07 / 0.77 ± 0.08 | 0.26 ± 0.18 / 0.12 ± 0.08 | 1.1 ± 1.1, 5.5 ± 0.9 / 2.0 ± 0.3, 5.1 ± 1.2 | 0.32 ± 0.00 / 0.29 ± 0.00 | 3.52 ± 0.75 / 3.72 ± 0.65 | 1.00 ± 0.01 | 6.5 ± 1.4, 11.0 ± 1.1 / 6.9 ± 1.6, 11.4 ± 1.0 | about as good as the best on these simulated runs |
| Voronoi | max_radius_m 2 | 0.90 ± 0.02 / 0.89 ± 0.03 | 0.83 ± 0.03 / 0.83 ± 0.04 | 0.98 ± 0.01 / 0.98 ± 0.01 | 0.76 ± 0.06 / 0.76 ± 0.03 | 1.12 ± 0.30 / 1.20 ± 0.16 | 0.0 ± 0.0, 3.0 ± 0.5 / 0.1 ± 0.3, 3.6 ± 0.9 | 0.64 ± 0.01 / 0.53 ± 0.01 | 7.18 ± 1.09 / 7.08 ± 0.50 | 1.00 ± 0.01 | 16.7 ± 3.9, 27.0 ± 2.7 / 17.5 ± 4.2, 28.2 ± 2.6 | about as good as the best on these simulated runs |
| k-NN | k 7 | 0.93 ± 0.01 / 0.93 ± 0.01 | 0.90 ± 0.01 / 0.90 ± 0.01 | 0.95 ± 0.01 / 0.96 ± 0.01 | 0.80 ± 0.05 / 0.81 ± 0.04 | 0.20 ± 0.16 / 0.16 ± 0.05 | 0.5 ± 0.7, 4.6 ± 0.9 / 0.4 ± 0.8, 3.7 ± 0.6 | 0.50 ± 0.02 / 0.49 ± 0.02 | 3.88 ± 0.85 / 3.80 ± 0.58 | 1.00 ± 0.01 | 8.9 ± 2.1, 13.4 ± 0.7 / 9.0 ± 2.1, 13.6 ± 0.8 | about as good as the best on these simulated runs |
| Lab grid | cell_m 1, threshold 5, min_people 5 | 0.80 ± 0.05 / 0.78 ± 0.07 | 1.00 ± 0.00 / 1.00 ± 0.00 | 0.67 ± 0.07 / 0.65 ± 0.09 | 0.19 ± 0.06 / 0.20 ± 0.05 | 0.18 ± 0.16 / 0.60 ± 0.16 | 8.5 ± 6.5, 19.0 ± 10.6 / 3.0 ± 1.5, 24.0 ± 10.5 | 0.88 ± 0.01 / 0.88 ± 0.01 | 7.50 ± 0.73 / 7.52 ± 1.24 | 1.02 ± 0.03 | 0.2 ± 0.0, 0.4 ± 0.0 / 0.2 ± 0.0, 0.4 ± 0.0 | not comparable at threshold 2 (its rule is a fixed 5 people/m²); against a 5 people/m² reference on these simulated runs its time-F1 is 0.27 On, 0.27 Off |
| Grid 1 m | cell_m 1, min_people 3 | 0.94 ± 0.01 / 0.94 ± 0.01 | 0.90 ± 0.02 / 0.90 ± 0.02 | 0.99 ± 0.01 / 0.99 ± 0.01 | 0.85 ± 0.02 / 0.84 ± 0.05 | 1.82 ± 0.24 / 1.88 ± 0.58 | 0.0 ± 0.0, 0.3 ± 0.4 / 0.0 ± 0.0, 0.4 ± 0.4 | 0.88 ± 0.01 / 0.88 ± 0.01 | 13.48 ± 0.38 / 12.88 ± 0.62 | 1.00 ± 0.00 | 0.2 ± 0.1, 0.4 ± 0.0 / 0.2 ± 0.1, 0.4 ± 0.0 | best on these simulated runs |

Highest time-F1 at the largest crowd size (the overall pick is under Recommendation): Grid 1 m (highest mean time-F1 with UWB noise On at 75 people (0.94; 0.94 with noise Off), 0.23 ms per frame).

Notes:

- Time-F1 is the main score. Time precision is the share of alert time whose alert centre is within 1.5 m of real crowding (the outline of the crowded people); time recall is the share of crowded time that has an alert within 1.5 m. Per-alert F1 (shown second) counts an alert as right if its centre comes within 1.5 m of a crowded spot's centre even once.
- How often the reference finds crowding (2 people/m² or more for 2 s): 7 % of the time at 20 people, 83 % of the time at 40 people, 95 % of the time at 60 people, 98 % of the time at 75 people. When crowding is almost always somewhere (the 9 x 7 m room holds about 65-75 people), an alert anywhere in the crowd is right, so the bigger crowds separate the methods less: look at the smaller sizes, the area ratio and the false alerts too.
- The runs follow the Live demo's own pipeline: the live crowd, the LEAPS-fitted UWB model at 10 Hz, and with noise On the fog node's tracker (outliers gated, Kalman-smoothed) before the density method, which runs 5 times a second like the hub; noise Off uses the exact positions.
- Grid counts people in 0.5 m squares and needs at least 2 in one square, so it really alerts at about 8 people/m², whatever the Alert at level says: small squares that flicker on and off as people move. Time-F1 0.94 with noise On, 0.91 Off at 75 people.
- DBSCAN groups people with at least 5 within 0.65 m; a group's density is its people over its outline grown by 0.25 m (half a body). A group larger than 4 m² is split at its thinner links (a smaller distance), so a busy room no longer chains into one sprawling, low-density group.
- Lab grid alerts at a fixed 5 people/m² in 1 m squares, whatever the Alert at level says, so its score at 2 people/m² is not comparable. It is also scored against its own 5 people/m² reference, which finds crowding 0 % of the time at 20 people, 0 % of the time at 40 people, 1 % of the time at 60 people, 12 % of the time at 75 people. Against it, its time-F1 is 0.27 with UWB noise On and 0.27 Off at 75 people.

In the Live demo, pick the density **Method** and the **Alert at** level (people/m²) beside the Crowd heatmap (Density tab); a crowded spot alerts after 1 s and clears after 3 s below. **Reset** puts them back to DBSCAN + Grid / 5 (the comparison above was run at 2 people/m²). In the Simulation the Density tab also shows how well the method agrees with the reference, live.

Other crowd sizes, a chart and every score: Research lab → Density methods.

Regenerate: `.venv/Scripts/python.exe scripts/density_compare.py`
<!-- density-methods:end -->

The same comparison at the Live demo's **5 people/m²**, with DBSCAN + Grid, larger layouts and how long crowding lasts: Research lab → Density methods (its **Alert level** buttons switch to the 2 people/m² one above). Data: `evaluation/density_methods_5.json`.

**At the demo's own limit, 5 people/m².** The comparison above was run at 2 people/m². For 5 the methods were tuned again
on two classroom seeds (31, 32) and checked on two others (41, 42), at 40, 60 and 75 people with UWB noise On, and on the NYCU
festival with 300 people (one seed). The reference is the people in the 1 m² around each person, from the true positions.

| Method | Setting | Classroom time-F1 | Festival time-F1 |
|---|---|---|---|
| **DBSCAN** | 0.55 m, 5 people, outline grown 0.15 m | 0.71 | 0.72 |
| KDE | sigma 0.2 m | 0.61 | 0.46 |
| k-NN | 4 neighbours | 0.60 | 0.71 |
| Grid | 1 m squares | 0.59 | 0.66 |
| Voronoi | 2 m | 0.33 | 0.39 |

These are few simulated runs: read them as a ranking, not as exact accuracy.

**DBSCAN + Grid** (the default) also calls a spot crowded when one 1 m square holds 5 people, the midterm rule. On the 20
controlled cases it gets 20/20 (DBSCAN alone 18/20: it misses C07 and C08); `tests/test_density_combined.py` checks this.

## Role apps and reports

<!-- role-apps:start -->
The Live demo part has three apps, one per role. All three work in both modes (Simulation and Real-time); each mode has
its own event.

| App | How to open it | Live stats it shows |
|---|---|---|
| **Organizer** | `http://<server>/#demo` (the Live demo part's first page) on the server's own computer; from another device, the organizer link with `?token=` that the server prints in its console at start | the map, attendance (now, so far, peak), walking in and out per minute, every booth's visitors, queue, visits, stoppers / passers-by and average dwell time, Safety (density method, alert level, peak, time at or above 2 and 4 people/m², time to clear the room through the door), estimated Air (CO₂, temperature, ventilation), Trends and Reports & links |
| **Exhibitor** | the booth's private link or QR code: Organizer → **Reports & links** tab, or the **Exhibitor** page (`#exhibitor`) of the dashboard; the link is `/exhibitor?booth=<id>&code=<6 characters>` | one booth only: visitors now, waiting nearby, visits so far, stopped / passed by with the conversion rate, average dwell time, rating, its reviews (new ones marked **New**) and photos, and its booth reports |
| **Attendee** | the phone link or QR code on the **Attendee** page (`#attendee`) of the dashboard, or `/phone.html` (Simulation: pick who you are; Real-time: type the id printed on your tag, since no list of people is shown) and `/phone.html?tag=<tag>` | the map with only you on it, booths near you, My visits, reviews and photos, and the **Room** tab: how busy the room is, the estimated air, crowded spots to avoid and the distance to the exit |

**Event lifecycle.** An event starts when the first person is seen in a mode. **End event** (Organizer toolbar, beside
Reset) freezes that mode's stats and builds the reports. **Reset** also ends a running event and keeps its reports. The
last 5 events per mode are kept (in the attendee folder, `LOCUSCONNECT_ATTENDEE_DIR`); left-over folders of an event that
never got its event report are removed at Reset. Stopping the server (Ctrl+C) ends each running event that has seen
anyone and builds its reports, marked as ended by "shutdown"; a crash or a killed process still loses that event. A person
who walks out by the door (no reading for 5 s, last seen within 1 m of the door) gets a personal summary on their phone at
once. A tag that is silent for 60 s anywhere else (handed back at the desk, a flat battery) is "signal lost": the visit
ends at its last reading and the summary is built then, so it does not count as present until End event.

**Reports and downloads.** Each report is a page with an **HTML** download (self-contained: inline charts, no scripts,
prints well) and a **JSON** download:

- Event report `/reports/event/<mode>/<event id>.html`: attendance, flows, booths ranked, walking speeds, groups, safety,
  layout occupancy and blocking booths, and the estimated air. Organizer only (Reports & links tab).
- Booth report `/reports/booth/<mode>/<event id>/<booth>.html?code=<code>`: one booth, with its rank as a third (top,
  middle, bottom) instead of other booths' numbers. Needs the booth's code.
- Personal summary `/reports/me/<mode>/<event id>/<tag>.html`: booths visited, time at each, total time, distance walked,
  your reviews and photos.

**Environment (estimated).** There are no sensors: CO₂ and temperature are **estimates from the number of people**, and
every page labels them that way, with the assumptions one click away.

- CO₂, a well-mixed room: dC/dt = (N·G·10⁶ − Q·(C − C_out)) / V, with G = 0.0052 L/s per person, C_out = 420 ppm,
  V = width × depth × height (9 × 7 × 3 m = 189 m³ in the classroom) and Q = ACH · V / 3600. Ventilation (air changes per
  hour, ACH) is 3 by default and set from 0.5 to 12 in the Organizer's Air block.
- Temperature, first order: dT/dt = N·75 W / C_eff − (T − 24 °C) / 20 min, with C_eff = 4 × 1206 J/(m³·K) × V
  (air plus furnishings).
- Both are stepped with the exact exponential solution. Air is **OK** below 800 ppm, **Stuffy** up to 1400 ppm and
  **Poor** above; an air alert starts above 1400 ppm and clears below 1300 ppm.

**Privacy.** Every role gets its own stream. `/ws/attendee` carries only the chosen person's own position (no one else's
position or tag). `/ws/exhibitor` and the exhibitor API carry counts for one booth only, with no positions and no tag ids,
and the event and booth reports hold no tag ids and no paths (checked in tests). The exhibitor code is a new random
6-character code per server start, checked on every request and socket; a socket whose code is no longer valid is closed.
No accounts or passwords: this is a demo. The organizer routes (the live view `/ws/demo` with every tag and position,
the controls `/api/demo/control`, `/api/demo/links` with every booth's code, `/api/demo/events` and the event report)
answer the server's own computer (a loopback client: 127.0.0.1 or ::1), or a request carrying the organizer token, a
random token per server start printed in the console with the organizer link. Anyone else gets 403, or the socket is
closed with 1008. Attendees never see each other: in every mode `/api/attendee/people` lists no tags and the phone asks for your own tag id; the Live demo and Reports & links offer "Open as this visitor" and "Open as a random visitor" for simulated people (the link is `/phone.html?tag=<tag>`; the phone's own stream carries only that tag). A personal summary
(`/reports/me/<mode>/<event>/<tag>.html`) needs its `key`, an HMAC of the tag, event and mode with a server secret
(`report-secret.key` in the attendee folder, created once, so archived summaries keep opening after a restart). The key
is sent only on that person's own `/ws/attendee?tag=` stream; the organizer's computer or token also opens it.

**Caution.** A tunnel or reverse proxy on the same machine (ngrok, cloudflared, nginx) makes every client look like
loopback, so the gate lets everyone in. Do not put one in front of the server, or bind it to a different host. With
`LOCUSCONNECT_HOST=0.0.0.0`, keep the server on a network you trust and check the firewall. One gap remains, because
this project has no login system: anyone who already knows a real tag id can open that tag's live attendee stream
(`/ws/attendee?tag=`), with its position and, after it leaves, its summary link.

**UWB noise per app.** Organizer and the dashboard's Attendee page: the **UWB noise** On/Off switch (the whole room).
Exhibitor app: a read-only chip (its numbers are counts only). Stand-alone Attendee app: a read-only chip ("Set by the
organizer for the whole room"). Reports: the assumptions line says whether noise was on, and for how long.

**Tests and checks.** `tests/test_environment.py`, `tests/test_event_stats.py`, `tests/test_event_stats_budget.py`,
`tests/test_reports.py`, `tests/test_report_html.py`, `tests/test_event_lifecycle.py`, `tests/test_roles.py`,
`tests/test_role_streams.py`, `tests/test_role_api.py`, `tests/test_report_pages_ui.py`, `tests/test_role_pages_ui.py`,
`tests/test_organizer_ui.py`, `tests/test_exhibitor_ui.py`, `tests/test_attendee_ui.py`. `checks/verify-demo.py` adds the
groups `end event reports`, `exhibitor wrong code`, `attendee no other positions` and `personal summary after leaving`;
`checks/verify-parts.py` also covers `/phone.html`, the Exhibitor app and the event report.
<!-- role-apps:end -->
