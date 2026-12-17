# Inventory: every tracked file by the part that uses it

Written 2026-12-17 for the Demo Package plan (Task 1). Task 2 deletes exactly the rows whose
Verdict is `unused`; Task 5 implements the "Pages and UWB noise" table.

**Parts:** Live demo, Venue replay, Research lab, Package (shared by all, or repo plumbing).

**Rule.** A file stays if any of the three workspaces, their tests, their checks or the README
uses it. A reference counts only if the referring file is itself `keep`. README references count
when they sit in a section that is kept: the Live demo / Attendee Demo, Venue replay, Research
lab (including the "Phase 3 controlled study" text), Running, Data, Tests and Documentation
sections. A byte-identical copy of a file that another kept path already holds counts as unused
if nothing kept names the copy by its own path. When in doubt the verdict is `keep`.

**Not covered:** `data/` (git-ignored, never touched) and the plan header's `docs/superpowers/**`
design documents are listed once below. Generated evidence folders are one row each.

## How the evidence was collected

- Backend modules loaded: `.venv\Scripts\python.exe -c "import sys, backend.app; print(sorted(m for m in sys.modules if m.startswith('backend')))"` gives `app, attendee, attendee_api, attendee_store, demo_venue, evaluation, fixtures, heatmap, model, presence, sim_process, simulator, venue`. Lazily imported: `backend/results.py` (`backend/app.py:629`, `:635`). Simulator process only: `backend/live_crowd.py` and `backend/uwb_model.py` (`scripts/live_sim.py:38-39`, spawned by `backend/sim_process.py`).
- Dashboard assets: every `<script>`/`<link>` in `dist/index.html:9-26` and `dist/phone.html:8-11`; `img/...` paths in `dist/architecture-extras.js:13-14`.
- Reverse references: for each tracked file, `git grep -l -F` for its basename and its path across the repo (excluding `data/`, `evaluation/runs/**`, and the file itself).
- Evaluation runs: an `evaluation/runs/<id>/` is used if its id appears in `evaluation/latest*.json`, a kept doc or the README (`git grep -F <id>`).

## Files

| Path | Part | Used by (evidence) | Verdict |
| --- | --- | --- | --- |
| `README.md` | Package | The entry document | keep |
| `docs/INVENTORY.md` | Package | This file: the inventory behind the cleanup; linked from `README.md` Documentation | keep |
| `.gitignore` | Package | Keeps `data/`, `.venv/` out of git | keep |
| `start_windows.bat` | Package | `README.md` Running; starts `backend.app:app` (`start_windows.bat:20`); reads `requirements-sim.txt` | keep |
| `requirements.txt` | Package | `README.md`, `scripts/install.sh`, `start_windows.bat`; unchanged by plan constraint | keep |
| `requirements-sim.txt` | Live demo | `backend/sim_process.py`, `start_windows.bat`, `tests/test_sim_process.py` | keep |
| `requirements-dev.txt` | Package | `README.md`, `scripts/install.sh` | keep |
| `SOURCE_VERSION.json` | Research lab | Named by kept `requirements/PHASE2_INDEPENDENT_AUDIT.md:15`; lists only files that stay. Differs from the `reference/phase1/` copy, so it is not a duplicate | keep |
| `PHASE2_WORK_PROMPT.txt` | Package | Byte-identical (hash 4002...) to `reference/phase1/PHASE2_WORK_PROMPT.txt`, which stays. Only other path reference is `requirements/PHASE1_REVIEW_AND_PHASE2_ADDENDUM.md` (itself unused) | unused |
| `backend/__init__.py` | Package | Package marker | keep |
| `backend/app.py` | Package | The server (`uvicorn backend.app:app`, `start_windows.bat:20`, `scripts/start.sh`) | keep |
| `backend/data_status.py` | Package | `backend/app.py` (`/api/data-status`), `dist/workspaces.js`, `tests/test_data_status.py` | keep |
| `backend/attendee.py` | Live demo | `backend/app.py:17` | keep |
| `backend/attendee_api.py` | Live demo | `backend/app.py:18`, `tests/test_attendee_api.py` | keep |
| `backend/attendee_store.py` | Live demo | `backend/attendee.py:18` | keep |
| `backend/demo_venue.py` | Live demo | `backend/app.py:19`, `scripts/live_sim.py:37` | keep |
| `backend/evaluation.py` | Research lab | `backend/app.py:20`, `tests/test_evaluation.py` | keep |
| `backend/fixtures.py` | Research lab | `backend/evaluation.py`, `scripts/make_fixtures.py`, `tests/test_fixtures.py` | keep |
| `backend/heatmap.py` | Live demo | `backend/attendee.py:20` | keep |
| `backend/live_crowd.py` | Live demo | `scripts/live_sim.py:38` (simulator process only; the only backend module allowed numpy/jupedsim) | keep |
| `backend/model.py` | Research lab | `backend/venue.py:45`, `backend/simulator.py`, `scripts/live_sim.py` | keep |
| `backend/presence.py` | Live demo | `backend/attendee.py:21`, `backend/attendee_store.py:16` | keep |
| `backend/results.py` | Venue replay | `backend/app.py:629`, `:635` (`/api/scenario-results`, validation) | keep |
| `backend/sim_process.py` | Live demo | `backend/app.py:21`, `tests/test_sim_process.py` | keep |
| `backend/simulator.py` | Research lab | `backend/app.py:22`, `backend/venue.py:576` | keep |
| `backend/uwb_model.py` | Live demo | `scripts/live_sim.py:39` | keep |
| `backend/venue.py` | Venue replay | `backend/app.py:23`, `tests/test_venue.py` | keep |
| `dist/index.html` | Package | Served at `/`; entry for all pages | keep |
| `dist/phone.html` | Live demo | `README.md`, `checks/verify-demo.py`, `docs/POSITION_INPUT.md` (phone view) | keep |
| `dist/workspaces.js` | Package | `dist/index.html`; `dist/app.js` (part switcher, routing), `tests/test_parts_ui.py` | keep |
| `dist/noise-switch.js` | Package | `dist/index.html`; every page with a UWB noise switch, `tests/test_noise_switch_ui.py` | keep |
| `dist/ui-help.js` | Package | `dist/index.html` (loaded last); `tests/test_ui_help.py`, `checks/verify-parts.py` | keep |
| `dist/app.js` | Package | `dist/index.html:10` | keep |
| `dist/styles.css` | Package | `dist/index.html:9`, `dist/phone.html:8` | keep |
| `dist/architecture-extras.js` | Research lab | `dist/index.html:14` (Architecture page) | keep |
| `dist/live-extras.js` | Research lab | `dist/index.html:12` (Live Monitor) | keep |
| `dist/results-extras.js` | Research lab | `dist/index.html:13` (Experiments & Results) | keep |
| `dist/noise-extras.js` | Research lab | `dist/index.html:13`; reads `evaluation/noise_study.json` | keep |
| `dist/venue.js`, `dist/venue.css` | Venue replay | `dist/index.html:11`, `:15`; `docs/VENUE_SIM_REPLAY.md` | keep |
| `dist/insights.js`, `dist/insights.css` | Venue replay | `dist/index.html:16-17`; `backend/app.py`, `tests/test_insights.py` | keep |
| `dist/companion.js`, `dist/companion.css` | Venue replay | `dist/index.html:18-19` | keep |
| `dist/operations.js` | Venue replay | `dist/index.html:20` | keep |
| `dist/demo.js`, `dist/demo.css` | Live demo | `dist/index.html:21`, `:26` | keep |
| `dist/phone.js`, `dist/phone.css` | Live demo | `dist/index.html:22`, `:25`; `dist/phone.html:9-11` | keep |
| `dist/booth-info.js`, `dist/booth-info.css` | Live demo | `dist/index.html`, `dist/phone.html`, `dist/exhibitor.html` | keep |
| `backend/talks.py` | Live demo | `backend/demo_venue.py`, `backend/live_crowd.py`, `backend/attendee.py` | keep |
| `dist/testtag.js` | Live demo | `dist/index.html:24`, `dist/phone.html:10` | keep |
| `dist/vendor/qrcode.js` | Live demo | `dist/index.html:23`; `checks/verify-qr.py`, `tests/test_qr_vectors.py` | keep |
| `dist/img/architecture.png` | Research lab | `dist/architecture-extras.js:13` | keep |
| `dist/img/planned_architecture.png` | Research lab | `dist/architecture-extras.js:14` | keep |
| `scripts/start.sh`, `scripts/install.sh` | Package | `README.md` Running (lines 41-42, 184-185) | keep |
| `scripts/live_sim.py` | Live demo | Spawned by `backend/sim_process.py`; `tests/test_live_sim.py`, `tests/test_sim_process.py` | keep |
| `scripts/send_positions.py` | Live demo | `README.md:106`, `docs/POSITION_INPUT.md`, `tests/test_send_positions.py` | keep |
| `scripts/live_positions.py` | Live demo | `docs/POSITIONS_API.md` (kept doc) | keep |
| `scripts/qr_decode_check.py` | Live demo | `checks/verify-qr.py`, `tests/test_qr_vectors.py` | keep |
| `scripts/venue_insights.py` | Venue replay | `README.md:54`, `backend/app.py`, `tests/test_insights.py` | keep |
| `scripts/venue_live.py` | Venue replay | `README.md:54`, `backend/app.py`, `tests/test_companion.py` | keep |
| `scripts/app_tips_study.py` | Venue replay | `README.md:55`, `backend/app.py`, `tests/test_companion.py` | keep |
| `scripts/noise_study.py` | Research lab | `README.md`, `backend/app.py`, `tests/test_cell_size.py` | keep |
| `scripts/make_fixtures.py` | Research lab | `README.md:171`, `docs/CELL_GRID_RULE.md` | keep |
| `scripts/run-evaluation.py` | Research lab | `README.md:210` | keep |
| `checks/verify-demo.py` | Live demo | `README.md`; plan "verify-demo" | keep |
| `checks/verify-browser.py` | Research lab | `README.md`; plan "verify-browser"; output `verification/screenshots/` | keep |
| `checks/verify-restart.py` | Research lab | `README.md`; writes `verification/restart-report.json` (`:117`) | keep |
| `checks/verify-study.py` | Research lab | `README.md` (re-verify run `4f383311...`) | keep |
| `checks/verify-qr.py` | Live demo | `tests/test_qr_vectors.py`, `tests/qr_vectors.json` | keep |
| `checks/verify-parts.py` | Package | `README.md` Browser checks; writes `verification/parts/` | keep |
| `tests/test_*.py`, `tests/conftest.py`, `tests/qr_vectors.json` | Package | The test suite (`README.md` Tests); every file is collected by pytest | keep |
| `venues/classroom_9x7/booths.json`, `room.json` | Live demo | `backend/demo_venue.py`, `scripts/send_positions.py`, `tests/test_attendee_api.py` | keep |
| `docs/API_CONTRACT.md` | Research lab | `README.md` Documentation | keep |
| `docs/PHASE3_CONTRACT.md` | Research lab | `README.md` Documentation and Phase 3 section | keep |
| `docs/CELL_GRID_RULE.md` | Research lab | `README.md` Documentation | keep |
| `docs/CROWD_ANALYTICS.md` | Venue replay | `README.md` Documentation | keep |
| `docs/POSITIONS_API.md` | Live demo | `README.md` Documentation | keep |
| `docs/POSITION_INPUT.md` | Live demo | `README.md` Documentation | keep |
| `docs/VENUE_SIM_REPLAY.md` | Venue replay | `README.md` Documentation | keep |
| `docs/architecture.png` | Venue replay | Embedded by kept `docs/VENUE_SIM_REPLAY.md:3` (`![Architecture](architecture.png)`). Recon expected unused; the embed shows it is used | keep |
| `docs/planned_architecture.png` | Research lab | Byte-identical to `dist/img/planned_architecture.png`, which stays. No file names `docs/planned_architecture.png` (`git grep` finds only `dist/architecture-extras.js:14`, which is the `dist/img/` copy) | unused |
| `docs/superpowers/specs/*.md`, `docs/superpowers/plans/*.md` | Package | This branch's design and plan documents; the attendee-demo design is linked from `README.md:118`, `:155`, the package spec is binding for the plan | keep |
| `evaluation/PLANNED_TEST_CATALOG.csv` | Research lab | `backend/fixtures.py`, `backend/app.py`, `backend/evaluation.py`, `tests/test_api.py` | keep |
| `evaluation/fixtures.json` | Research lab | `backend/fixtures.py`, `backend/evaluation.py`, `tests/test_fixtures.py` | keep |
| `evaluation/latest.json` | Research lab | `backend/evaluation.py`, `tests/test_evaluation.py`, `README.md` | keep |
| `evaluation/latest_zone_rule_v1.json` | Research lab | `README.md`, `docs/CELL_GRID_RULE.md` | keep |
| `evaluation/noise_study.json` | Research lab | `backend/app.py`, `dist/noise-extras.js`, `tests/test_cell_size.py` | keep |
| `evaluation/app_tips_study.json` | Venue replay | `backend/app.py`, `docs/CROWD_ANALYTICS.md`, `tests/test_companion.py` | keep |
| `evaluation/runs/f0b6c083-989a-4180-95af-36c2f48ec1dd/**` | Research lab | Named in `evaluation/latest.json` | keep |
| `evaluation/runs/611998f4-7118-4747-9925-34e6d4ee6c3c/**` | Research lab | Named in `evaluation/latest_zone_rule_v1.json` | keep |
| `evaluation/runs/4f383311-bd33-48cf-a7cd-5b2ddcb3b358/**` | Research lab | `README.md` (recorded run, `verify-study.py` example), `verification/PHASE3_QA.md` | keep |
| `evaluation/runs/031b75e2-3d27-4a7d-b212-c3e96f736e51/**` | Research lab | Id appears in no file outside its own folder | unused |
| `evaluation/runs/098e8e9b-84d4-4f6c-9f8d-cdbcc7286f47/**` | Research lab | Same | unused |
| `evaluation/runs/0bcf9d05-c54c-4f37-96c4-253d4f56faba/**` | Research lab | Same | unused |
| `evaluation/runs/1e225a9e-a8df-4caf-b4c0-fc34dbca84f9/**` | Research lab | Same | unused |
| `evaluation/runs/4956876b-0e15-4295-b739-e2ca323ac661/**` | Research lab | Same | unused |
| `evaluation/runs/ce32e381-1b0e-4d99-90ac-f5055162b338/**` | Research lab | Same | unused |
| `verification/demo/**` | Live demo | Default output of `checks/verify-demo.py:651`; refreshed by every dist task | keep |
| `verification/parts/**` | Package | Default output of `checks/verify-parts.py` (screenshots, `report.json` with the usability pass) | keep |
| `verification/screenshots/**` | Research lab | Default output of `checks/verify-browser.py:313` | keep |
| `verification/restart-report.json` | Research lab | Written by `checks/verify-restart.py:117` | keep |
| `verification/ENVIRONMENT_SETUP.md` | Research lab | `README.md:258` | keep |
| `verification/PHASE2_QA.md` | Research lab | `README.md:256` | keep |
| `verification/PHASE3_QA.md` | Research lab | `README.md:256` | keep |
| `verification/PHASE1_QA.md` | Research lab | Byte-identical to `reference/phase1/verification/PHASE1_QA.md`, which stays. Only path references are the unused `PHASE2_WORK_PROMPT.txt` and `requirements/PHASE1_REVIEW_AND_PHASE2_ADDENDUM.md` | unused |
| `verification/install-validation.txt` | Package | Named by no file | unused |
| `verification/phase3/fresh-checkout/**` | Research lab | Cited by kept `verification/PHASE3_QA.md:49` (`REPORT.md`, `commands.json`) and `requirements/PHASE2_INDEPENDENT_AUDIT.md:51`. Recon expected unused; kept documents cite it. One row for the whole folder | keep |
| `verification/phase3/evaluation-browser-report.json`, `run-result.json`, `persistence-check.json`, `independent-audit.md` | Research lab | `verification/PHASE3_QA.md:45`, `:51`; `scripts/run-evaluation.py` writes the first two | keep |
| `verification/phase3/results-desktop.png`, `results-desktop-viewport.png`, `results-mobile-viewport.png`, `configuration-mobile.png`, `experiments-mobile.png`, `live-mobile.png` | Research lab | `verification/PHASE3_QA.md:51` names the three results images and "all three mobile-page screenshots" | keep |
| `verification/phase3/configuration-desktop.png`, `live-desktop.png` | Research lab | Not named by `PHASE3_QA.md` (which lists the three results images and the three mobile pages only) or any other kept file | unused |
| `verification/phase3/offline-metrics-audit.json`, `pause-sync-check.json` | Research lab | Named by no file (`git grep` finds only the run id inside the first, which is not a use) | unused |
| `reference/phase1/**` | Package | `README.md:256` ("Older evidence remains in ... `reference/phase1/`"), `verification/PHASE2_QA.md:17` (originals preserved here). Holds the single copy of the Phase 1 originals once the duplicates below are removed | keep |
| `design/PHASE1_DESIGN_REFERENCE.md`, `design/design-tokens.json` | Package | Both byte-identical to `reference/phase1/design/*`, which stays. No kept file names `design/...` by path | unused |
| `requirements/Group 9_HW3.pdf` | Package | The authoritative HW3 requirements document (`requirements/PHASE0_DESIGN_SPEC_v1.md:7`); identical to the `reference/phase1/requirements/` copy but it is the project's source of truth, so it is kept | keep |
| `requirements/PHASE0_DESIGN_SPEC_v1.md` | Package | Same reasoning (source of truth, `docs/` and the README rely on its decisions); identical copy also under `reference/phase1/requirements/` | keep |
| `requirements/PHASE2_INDEPENDENT_AUDIT.md` | Research lab | `README.md:256` | keep |
| `requirements/PHASE1_REVIEW_AND_PHASE2_ADDENDUM.md` | Package | Named by no file except plans (not uses) | unused |
| `backend/density_geom.py` | Live demo | Room, bucket index, hulls and clipping for `backend/density.py` and `backend/density_score.py` (pure Python) | keep |
| `backend/density.py` | Live demo | The five density methods and two grid baselines; `backend/attendee.py` (`DemoHub.tick`), `scripts/density_compare.py` | keep |
| `backend/density_alerts.py` | Live demo | Crowding alerts (2 s on, 3 s off); `backend/attendee.py`, `backend/density_score.py`, `scripts/density_compare.py` | keep |
| `backend/density_score.py` | Research lab | Shared 1 m reference and the scorer; `scripts/density_compare.py` | keep |
| `scripts/density_compare.py` | Research lab | Writes `evaluation/density_methods.json` and the README `density-methods` block; `tests/test_density_compare.py` | keep |
| `evaluation/density_methods.json` | Research lab | `GET /api/density-methods` (`backend/app.py`), the Density methods page, the README block | keep |
| `dist/density-methods.js` | Research lab | Density methods page `#density`, loaded by `dist/index.html` | keep |
| `tests/density_sets.py` | Package | Shared point sets for the `tests/test_density_*.py` files | keep |
| `tests/test_density_geom.py`, `tests/test_density_methods.py`, `tests/test_density_budget.py`, `tests/test_density_alerts.py`, `tests/test_density_score.py`, `tests/test_density_hub.py`, `tests/test_density_api.py`, `tests/test_density_ui.py`, `tests/test_density_compare.py` | Package | The suite (`pytest`) for the density methods, alerts, scorer, hub, API, UI and compare script | keep |
| `backend/environment.py` | Live demo | Estimated CO₂ and temperature from occupancy (`RoomAir`); `backend/event_stats.py`, `tests/test_environment.py` | keep |
| `backend/event_stats.py` | Live demo | Live event stats (attendance, flows, booths, groups, safety, air, who left); `backend/attendee.py` (`DemoHub`), `tests/test_event_stats.py` | keep |
| `backend/reports.py` | Live demo | Event, booth and personal report builders; `backend/attendee.py`, `tests/test_reports.py` | keep |
| `backend/report_archive.py` | Live demo | Report JSON files per mode and event, last 5 kept; `backend/attendee.py`, `backend/role_api.py` | keep |
| `backend/report_html.py` | Live demo | Self-contained report HTML; `backend/role_api.py` (`/reports/...`), `tests/test_report_html.py` | keep |
| `backend/svg_charts.py` | Live demo | Inline SVG charts for `backend/report_html.py` | keep |
| `backend/roles.py` | Live demo | Exhibitor codes and the attendee and exhibitor frames; `backend/attendee_api.py`, `backend/role_api.py`, `tests/test_roles.py` | keep |
| `backend/role_api.py` | Live demo | `/ws/attendee`, `/ws/exhibitor`, `/exhibitor`, `/api/exhibitor/*`, `/api/demo/links`, `/api/demo/events`, `/api/attendee/people`, `/reports/*`; registered by `backend/attendee_api.py` | keep |
| `dist/live-motion.js` | Live demo | Display smoothing of the Live demo map (dots glide between frames, alpha-beta filter with noise On, curved trails); `dist/index.html`, `dist/demo.js`, `tests/test_live_motion_ui.py` | keep |
| `dist/organizer.js` | Live demo | Organizer app additions on `#demo` (Safety, Air, Trends, Reports & links, End event); `dist/index.html`, `tests/test_organizer_ui.py` | keep |
| `dist/role-pages.js` | Live demo | The dashboard's Exhibitor and Attendee pages (`#exhibitor`, `#attendee`); `dist/index.html`, `tests/test_role_pages_ui.py` | keep |
| `backend/layout_planner.py`, `backend/layout_api.py` | Live demo | Edit layout: layout checks, named layouts in `venues/<name>/`, `/api/layouts*` (organizer only); `backend/app.py`, `tests/test_layout_planner.py` | keep |
| `dist/layout-planner.js` | Live demo | The Edit layout editor on the monitor's map; `dist/index.html`, `tests/test_layout_planner_ui.py`, `checks/verify-demo.py` | keep |
| `dist/exhibitor.html`, `dist/exhibitor.js`, `dist/exhibitor.css` | Live demo | The Exhibitor app, served at `/exhibitor` by `backend/role_api.py`; `tests/test_exhibitor_ui.py`, `checks/verify-demo.py` | keep |
| `tests/report_fixtures.py`, `tests/report_seed.py` | Package | Shared helpers: a recorded event for the report tests, and seeding a live test server over HTTP for the browser tests | keep |
| `tests/test_environment.py`, `tests/test_event_stats.py`, `tests/test_event_stats_budget.py`, `tests/test_reports.py`, `tests/test_report_html.py`, `tests/test_event_lifecycle.py`, `tests/test_roles.py`, `tests/test_role_streams.py`, `tests/test_role_api.py`, `tests/test_report_pages_ui.py`, `tests/test_role_pages_ui.py`, `tests/test_organizer_ui.py`, `tests/test_exhibitor_ui.py`, `tests/test_attendee_ui.py` | Package | The suite (`pytest`) for the role apps and reports | keep |

### Summary of `unused` rows (what Task 2 deletes)

- `PHASE2_WORK_PROMPT.txt`
- `docs/planned_architecture.png`
- `design/PHASE1_DESIGN_REFERENCE.md`, `design/design-tokens.json`
- `requirements/PHASE1_REVIEW_AND_PHASE2_ADDENDUM.md`
- `verification/PHASE1_QA.md`, `verification/install-validation.txt`
- `verification/phase3/configuration-desktop.png`, `live-desktop.png`, `offline-metrics-audit.json`, `pause-sync-check.json`
- `evaluation/runs/` folders `031b75e2-...`, `098e8e9b-...`, `0bcf9d05-...`, `1e225a9e-...`, `4956876b-...`, `ce32e381-...`

Notes for Task 2: `backend/evaluation.py:426` hashes every file under `dist/` and `backend/`
(unaffected by these rows). `evaluation/runs/` is iterated by `EvaluationRunner._recover`
(`backend/evaluation.py:475`), which only needs run folders that exist; no test counts runs.
Note for Task 6: `fresh-checkout/**`, `reference/phase1/**`, the audit and the PHASE2/PHASE3 QA
notes stay only because README lines 256 and 258 cite them. If Task 6 removes those sentences, they
become `unused` and need another pass.

Removed in Task 2: every `unused` row above (the files are gone from the tree).

## Pages and UWB noise

| Page | Part | Positions? | Switch | How |
| --- | --- | --- | --- | --- |
| Monitor `#demo` (+ `/phone.html`) | Live demo | yes | enabled (done: `#demo-noise`) | `/api/demo/control` action `noise`; phone follows the demo's state, no own switch |
| Exhibitor `#exhibitor` (dashboard page) and the Exhibitor app `/exhibitor` | Live demo | no (counts for one booth) | none: an info chip `.noise-info` shows UWB noise On or Off (`#ex-noise`) | read from the exhibitor frame's `noise` |
| Attendee `#attendee` (dashboard page) | Live demo | yes (the phone preview) | enabled (`#attendee-noise`) | `/api/demo/control` action `noise`, as on `#demo` |
| Stand-alone Attendee app `/phone.html` | Live demo | yes (only your own position) | none: a read-only chip `.ph-noise` | read from the attendee frame's `noise` |
| Report pages `/reports/...` | Live demo | no (counts and averages) | none: the assumptions line says how long noise was On | the event's `noise_on_s` |
| Live Monitor `#live` | Research lab | yes | enabled for JuPedSim replays; disabled for scripted runs ("exact paths, no UWB track") (done: `#live-noise`) | `/api/control` `fog_input` `uwb`/`truth` (`simulator.Session.set_fog_input`) |
| Experiments & Results `#experiments` | Research lab | no (tables, sigma study) | none | none |
| Density methods `#density` | Research lab | no (scores from `evaluation/density_methods.json`) | none: shows UWB noise On and Off side by side | none |
| Architecture & configuration `#configuration` | Research lab | no | none | none |
| Venue Simulation `#venue` | Venue replay | yes | enabled when a run is loaded (every run has `truth.bin` and `readings.bin`) (done: `#venue-noise`) | `/api/venue/control` `fog_input` |
| Crowd Insights `#insights` | Venue replay | yes (booth map from positions) | enabled iff `insights.json` has `sources.uwb` (done: `#insights-noise`) | client-side: render `sources.uwb` vs `sources.truth` |
| Exhibitor portal `#portal` | Venue replay | booth numbers from positions | enabled iff `sources.uwb` (done: `#portal-noise`) | client-side, same as Insights |
| Live Operations `#operations` | Venue replay | yes (zone map) | disabled: "live view computed from exact positions only" (done: `#ops-noise`) | `live.json` from `scripts/venue_live.py` has no UWB track |
| Crowd Companion `#companion` | Venue replay | yes (you-are-here) | disabled, same reason (done: `#cc-noise`) | same |
