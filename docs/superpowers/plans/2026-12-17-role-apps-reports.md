# Role Apps (Organizer, Exhibitor, Attendee), Live Stats and After-Event Reports Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Live demo into three apps: Organizer (today's monitor, extended), Exhibitor (new `/exhibitor`, code-gated) and Attendee (today's phone page, extended). Each gets its own role-filtered live stats in Simulation and Real-time, and its own after-event report (event report, booth report, personal summary) that downloads as self-contained HTML plus JSON. Add an estimated CO₂ and temperature model.

**Architecture:** Pure-Python modules compute everything in the 4 Hz hub tick:
- `environment.py`: the room-air model.
- `event_stats.py`: incremental stats, leave detection and personal stats.
- `reports.py`: report dicts.
- `svg_charts.py` and `report_html.py`: self-contained HTML.
- `report_archive.py`: JSON files per event.
- `roles.py`: exhibitor codes and the attendee and exhibitor frame filters, built by whitelisting fields from the organizer snapshot.

`DemoHub` holds one `EventStats` per mode. End event and Reset freeze it and write the reports. `DemoStream.frame()` fans one tick out to organizer (`/ws/demo`), attendee (`/ws/attendee`) and exhibitor (`/ws/exhibitor`) sockets. The routes live in a new `backend/role_api.py`. In the dashboard, the Live demo part gets three pages: Organizer `#demo`, Exhibitor `#exhibitor` (a launcher with each booth's QR and a live preview) and Attendee `#attendee` (a launcher with the phone QR, a live phone preview and the UWB noise switch). The standalone apps are `dist/exhibitor.html` and `dist/phone.html`.

**Tech Stack:** Python 3.13, FastAPI + uvicorn (single worker), pydantic 2, pytest 8.4, Playwright 1.62 (its own Chromium), plain HTML/CSS/JS in `dist/` (no build, no CDN), jupedsim 1.4.3 (simulator process and sim-only tests only).

**Spec:** `docs/superpowers/specs/2026-12-17-role-apps-reports-design.md` (binding). Also `docs/superpowers/specs/2026-12-17-demo-package-design.md` §3a (intuitive UI and noise everywhere), which applies to every app and report page here.

## Global Constraints

- **Order:** this plan runs after `2026-12-17-demo-package.md`, `2026-12-17-natural-crowd.md` and `2026-12-17-density-metrics.md`. Use their names exactly as listed under each task's "Consumes".
- **Apps:**
  - Organizer, Exhibitor and Attendee all run in both Simulation and Real-time.
  - In the part switcher, the Live demo part's pages are Organizer `#demo`, Exhibitor `#exhibitor` and Attendee `#attendee`.
- **Role streams:**
  - Attendee: "their own position, room totals, hotspot outlines and environment. No other people's positions."
  - Exhibitor: "counts and averages for their booth, plus their reviews. No positions."
  - Organizer: everything, as today.
  - The standalone phone page moves from `/ws/demo` to the attendee stream. The organizer keeps `/ws/demo`.
- **Privacy:**
  - No other person's position and no other person's tag id ever appears in an attendee frame.
  - No position and no tag id ever appears in an exhibitor frame, an exhibitor (booth) report or an event report: "only counts and averages, never individual paths or tag ids". Tests assert this.
- **Exhibitor codes:** random, 6 characters, made per server start and kept for the server's lifetime. They are checked on every exhibitor request and socket: `/exhibitor`, `/api/exhibitor/*`, `/ws/exhibitor` and `/reports/booth/*`. There are no accounts. The README says this is a demo.
- **Event lifecycle:**
  - An event starts at Reset, or at the first tick of a mode after the server starts.
  - End event freezes the stats, builds every report and shows "Event ended. See report" on every live page.
  - Each mode keeps the current event plus the last 5 ended events.
- **Leaving:** a personal summary is built when a tag's last fix lies within **1.0 m** of the door and it then has no fix for **5 s**, or when the simulator reports that the person left. In Simulation a left person's summary can be opened on the phone page by picking the tag.
- **Environment (estimated):** these values are labelled "estimated" everywhere, with the assumptions shown.
  - CO₂ follows dC/dt = (N·G·10⁶ − Q·(C − C_out)) / V, with G = 0.0052 L/s per person (= 5.2×10⁻⁶ m³/s in the formula), C_out = 420 ppm and V = width × depth × height. `room.json` gets a new `height` field, default 3.0 m. Q defaults to 3 air changes per hour and is adjustable on the organizer app.
  - Temperature: each person adds 75 W, and the room is pulled toward 24 °C with a 20-minute time constant.
  - Air bands: below 800 ppm is OK, 800–1400 is Stuffy, above 1400 is Poor. The organizer gets an alert above 1400 ppm.
- **Downloads:** each report page has Download buttons. They save a self-contained printable HTML file (inline CSS and inline SVG charts, no scripts, no external URLs) plus a JSON file.
- **Budget:** at most **10 ms** of stats per frame at 60 people. This covers `EventStats` + air + role frames and excludes `density.analyze`, which has its own 20 ms budget. A test enforces it. Reports are built once, at End event, Reset or a person's leave.
- **Stats count every fresh position** of the current mode. Booth stats use the existing presence tracker. Density and safety use the density module (`st.density`, `st.alerts`).
- **Imports:** `backend/` never imports numpy or jupedsim, except the sim-only modules. Add every new backend module to `tests/test_fog_imports.py`. There is no new dependency.
- **UI (§3a), on every app and report page:**
  - Every control has a visible label and a `title` that says what it does.
  - Each page has a one-line purpose and a dismissible how-to hint, remembered in localStorage (`locus.hint.<page>`).
  - Mode and part sit at the top, actions in one toolbar, settings grouped.
  - Every empty state says what to do next.
  - Jargon gets a plain-language glossary tooltip.
  - The **UWB noise switch** (`LocusNoise`) appears where an app shows simulated positions: Organizer `#demo` (it exists today) and the dashboard Attendee page `#attendee`.
  - The standalone Attendee app sees only its own position and must not change the whole room's noise, so it shows the room-wide state **read-only**: a chip "UWB noise On/Off" with a tooltip. The Exhibitor app and report pages show no positions; they show the state as information (a chip, or the report's assumptions line).
- **Charts:** read the `dataviz` skill before writing `backend/svg_charts.py` or the organizer's trend charts.
- **Every task ends green:** `.venv/Scripts/python.exe -m pytest -q` shows no failures and no errors. Tasks that touch `dist/` also run `checks/verify-demo.py` to exit code 0. They add the spec's four verify-demo groups (Tasks 11–13) and raise its `len(report['groups']) == N` by the number they add.
- **Other agents:** before each task run `git status` (and `git pull --rebase` if a remote is set), and never overwrite another agent's uncommitted files. Edit `README.md` only between `<!-- role-apps:start -->` and `<!-- role-apps:end -->`. If `README.md` or `docs/INVENTORY.md` has someone else's uncommitted edits, stage your hunks with `git add -p`.
- **Commits:** every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A phone left open on `phone.html?tag=S007` across a Reset. The simulator restarts its counter, so a new person gets `S007` in a new event. The phone must drop the old visits and summary when the event id changes, not mix the two people. Test in Task 13: `test_event_change_resets_phone_session`.
2. The simulator reports a departure while that person's UWB readings are still in flight (they arrive up to about 0.3 s later). A late reading must not bring the person "back" and start a second presence. The `left` report is sent only after the tag's last in-flight reading. Test in Task 6: `test_left_sent_after_last_in_flight_reading`.
3. A real tag goes quiet in the middle of the room (flat battery, pocket). It is not counted as left and gets no early summary. Its summary is still built at End event, and the event report counts it as present until the end. Test in Task 7: `test_quiet_away_from_door_is_not_left_but_summarised_at_end`.
4. Tags with characters such as `#`, a space, `/` or `..` in personal-summary URLs. File names are hashed, URLs are percent-encoded, and nothing escapes the archive folder. Test in Task 9: `test_person_report_with_odd_tag`.
5. An exhibitor page left open while the server restarts: the codes change, so its socket is refused. The page must show the "link is not valid" message and stop retrying, not reconnect forever. Test in Task 12: `test_refused_socket_stops_retrying`.

---

## How to run things (referenced by every task)

Run everything from the repo root: `C:/Users/USER/Documents/School Stuff/AY 2026-2027, 1st Sem/Fog Computing/LocusConnect-attendee-demo`.

- **Full suite:** `.venv/Scripts/python.exe -m pytest -q`. Expected: no `failed` and no `error`. The skip count is unchanged, unless a new test is meant to skip (Chromium missing, jupedsim missing).
- **verify-demo**, for every task that touches `dist/`. Use port **8023**, because 8014–8016, 8021 and 8022 belong to the earlier plans. In PowerShell:

  ```powershell
  $dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid()); New-Item -ItemType Directory $dir | Out-Null
  $env:LOCUSCONNECT_PORT = "8023"; $env:LOCUSCONNECT_ATTENDEE_DIR = $dir
  $srv = Start-Process .venv\Scripts\python.exe -ArgumentList "-m","uvicorn","backend.app:app","--host","127.0.0.1","--port","8023" -PassThru -NoNewWindow
  Start-Sleep 6
  .venv\Scripts\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8023; $code = $LASTEXITCODE
  Stop-Process -Id $srv.Id; $code
  ```

  Expected: the last line prints `0`, and every group in `verification/demo/report.json` is `pass`. Commit the refreshed `verification/demo/` with the task.
- **Commit** (bash):

  ```bash
  git add <files> && git commit -F - <<'EOF'
  <message>

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  EOF
  ```

## Decisions where the spec leaves a choice

These are binding for every task.

- **Door and leaving.** The door is the x-range `venue.door = (0.5, 1.5)` on the wall y = 0, so the door width is 1.0 m. Door distance is the distance to that segment. "No fresh positions for 5 s" means `now − last fix arrival ≥ 5.0` (`LEAVE_QUIET_S`). A tag that goes quiet more than 1.0 m from the door has not left.
- **How the simulator reports a departure.** Today it does not, and plan 2 adds nothing for it. This plan adds two things:
  - `LiveCrowd.pop_left() -> list[str]` returns the tags removed at the door.
  - An optional ingest field `left: list[str]`. `scripts/live_sim.py` sends it after the tag's last in-flight UWB reading.
- **Clearing time.** people now ÷ (door width × 1.3 people per metre per second).
- **Temperature model.** dT/dt = N·75 W / C_eff − (T − 24)/1200 s. Here C_eff = 4 × ρc_p(air) × V, with ρc_p = 1206 J/(m³·K). The 4 stands for air plus furnishings; air alone would warm a classroom about 10 K with 25 people. This assumption is shown with the others.
- **Integration.** Both models use the exact exponential step for constant N over dt, so they are stable at any dt.
- **Air bands and alert.** `< 800` is OK, `800 ≤ C ≤ 1400` is Stuffy and `> 1400` is Poor. The alert turns on when C > 1400 and clears when C < 1300.
- **Ventilation.** It is 0.5–12 air changes per hour, default 3. It is a room property: kept across Reset, and back to 3 on restart.
- **Stoppers and passers-by.** A *pass* starts when a tag comes within `crowd_rules.BROWSE_ZONE_M` (1.5 m) of a booth's presence strip. It ends when the tag is more than 2.0 m away or leaves. A pass that contains a presence `arrive` at that booth is a stopper; otherwise it is a passer-by. Conversion = stoppers ÷ (stoppers + passers-by).
- **Queue now.** Tags outside a booth's strip but within 1.0 m of it, moving below 0.3 m/s, counted only while the booth's occupancy is at least `booth_capacity(b)`.
- **Walking speed.** Taken from 1 s windows of a tag's fixes, only when the tag is not at a booth and moves at 0.2 m/s or more. Distance walked adds a step only once the tag has moved 0.5 m from the last counted point, so jitter adds nothing.
- **Groups (from positions, so it also works for real tags).** Every 1 s, a pair counts when the two tags are within `crowd_rules.FOLLOW_M` (1.2 m), both are moving at 0.3 m/s or more, and their headings differ by less than 45°. Pairs with at least 20 s together are joined into groups (union-find).
- **Safety time above 2 and 4 /m².** The time during which any cell of the chosen density method's field is at or above the value. The peak is the highest hotspot density, located by `nearest_booth`.
- **Layout.** Uses a 0.5 m occupancy grid (person-seconds and summed speed per cell) over free cells (`Room.free`):
  - Aisle cells are free cells outside every booth strip.
  - Busiest aisles: 8-connected aisle regions at or above the 75th percentile of occupancy, top 3, each named "aisle near <booth>".
  - Bottlenecks: aisle cells at or above the 90th percentile whose mean speed is below 0.6 × the median aisle speed.
  - Unused space: the share of free cells below 1 % of the busiest cell.
  - Blocking booths: pairs whose strips are within 2.0 m of each other and that are both at or above capacity at the same time; listed when that adds up to 30 s or more.
- **Rank bands.** Booths are ranked by visits, highest first. Index i of n is the "top third" if i < n/3, the "bottom third" if i ≥ 2n/3, and the "middle" otherwise. Tied booths share the better band.
- **Busyness for attendees.** People ÷ free floor area (`free_area` of the room): below 0.3 /m² is Quiet, below 0.6 /m² is Busy, otherwise Very busy.
- **Lifecycle details.**
  - Reset on an event that has seen anyone and has not ended first ends it (`ended_by: "reset"`), so its reports are kept. An event that saw nobody is discarded.
  - A server restart starts a new event. Unfinished in-memory stats are lost, and the README tells presenters to press End event first.
  - People still present at End event get their summary then.
  - A person who comes back and leaves again gets their summary rebuilt.
- **Storage.** Reports are stored as JSON only, in `<attendee_root>/<mode>/events/<event_id>/`: `event.json`, `booth-<id>.json` and `person-<sha256(tag)[:16]>.json`. HTML is rendered on request: with a toolbar and hint for viewing, or as the bare self-contained file for download. `ModeStore.clear()` never touches `events/`.
- **Photos in reports.** Booth reports and personal summaries embed up to 4 photos as `data:image/jpeg;base64,` URIs, skipping any photo over 512 KB. The event report has counts only.
- **Attendee picker.** The picker needs tag ids, which the attendee stream must not carry. It reads them from a separate `GET /api/attendee/people` that returns ids only, with no positions. This is the demo's stand-in for "scan your badge".
- **Dashboard launchers.** `#exhibitor` and `#attendee` run on the organizer's machine, so they may show codes. The organizer endpoints (`/api/demo/*`, `/reports/event/*`) stay unauthenticated, as today.

## File Structure

| File | Responsibility |
|---|---|
| `backend/environment.py` (new, pure) | `RoomAir` CO₂ and temperature model, air bands, assumptions |
| `backend/event_stats.py` (new, pure) | `EventStats`: incremental attendance, flows, speeds, groups, booths, safety, layout and air; `PersonStats`; leave detection |
| `backend/reports.py` (new, pure) | `event_report`, `booth_report`, `person_report`, `photo_uris` |
| `backend/svg_charts.py` (new, pure) | Inline SVG line chart, bars, histogram, floor map |
| `backend/report_html.py` (new, pure) | Self-contained report HTML, with or without the toolbar |
| `backend/report_archive.py` (new) | Report JSON on disk per mode and event; list and prune |
| `backend/roles.py` (new, pure) | Exhibitor codes, `attendee_frame`, `exhibitor_frame` |
| `backend/role_api.py` (new) | `/exhibitor`, `/ws/attendee`, `/ws/exhibitor`, `/api/exhibitor/*`, `/api/attendee/people`, `/api/demo/links`, `/api/demo/events`, `/reports/*` |
| `backend/demo_venue.py`, `venues/classroom_9x7/room.json` (modify) | `height`, `door_width`, `door_distance` |
| `backend/attendee.py` (modify) | Per-mode `EventStats`, end_event, reset, ventilation, left reports, snapshot keys `event`, `stats`, `env`, `room` |
| `backend/attendee_api.py` (modify) | Ingest `left`, the `end_event` and `ventilation` actions, role fan-out in `DemoStream`, calling `register_roles` |
| `backend/live_crowd.py`, `scripts/live_sim.py` (modify) | `pop_left()`; sending `left` |
| `dist/organizer.js` (new) | Organizer additions on `#demo`: Safety and Air blocks, booth columns, Trends and Reports & links tabs, End event, ended banner |
| `dist/role-pages.js` (new) | Dashboard `#exhibitor` and `#attendee` launcher pages |
| `dist/exhibitor.html`, `dist/exhibitor.js`, `dist/exhibitor.css` (new) | Exhibitor app |
| `dist/phone.js`, `dist/phone.css`, `dist/phone.html` (modify) | Attendee stream, Room tab, summary view, read-only noise chip, hint |
| `dist/demo.js`, `dist/demo.css`, `dist/index.html`, `dist/app.js`, `dist/workspaces.js`, `dist/ui-help.js` (modify) | Three pages in the Live demo part; shared LAN and QR helpers; standalone-safe help |
| `checks/verify-demo.py`, `checks/verify-parts.py` (modify) | Four new groups; standalone pages in the usability screenshots |
| Tests (new): `tests/test_environment.py`, `test_event_stats.py`, `test_event_stats_budget.py`, `test_reports.py`, `test_report_html.py`, `test_event_lifecycle.py`, `test_roles.py`, `test_role_streams.py`, `test_role_api.py`, `test_report_pages_ui.py`, `test_role_pages_ui.py`, `test_organizer_ui.py`, `test_exhibitor_ui.py`, `test_attendee_ui.py`. Tests (modify): `test_fog_imports.py`, `test_demo_venue.py`, `test_live_sim.py`, `test_attendee_api.py`, `test_parts_ui.py`, `test_ui_help.py` | Tests |

---

### Task 1: Room height, door helpers and the estimated room-air model

**Files:**
- Create: `backend/environment.py`, `tests/test_environment.py`
- Modify: `backend/demo_venue.py`, `venues/classroom_9x7/room.json` (add `"height": 3.0`), `tests/test_demo_venue.py`, `tests/test_fog_imports.py` (add `backend.environment`)

**Interfaces:**
- Consumes: `DemoVenue`, `Rect`, `load_venue` (existing); plan 2's `DemoVenue`/`Booth.capacity` changes, which stay as they are.
- Produces in `backend/demo_venue.py`:
  - `DemoVenue.height: float = 3.0`, a new last field loaded from `room["height"]`. A bool, a non-number, a non-finite value, or a value outside (0, 20] raises `ValueError("room height must be a number of metres above 0 and at most 20")`.
  - `door_width(venue) -> float`, which is `door[1] - door[0]`.
  - `door_distance(venue, x, y) -> float`, which is `Rect(door[0], 0, door[1], 0).distance_outside(x, y)`.
- Produces in `backend/environment.py` (imports `math` and `typing` only):
  - Constants: `G_LPS = 0.0052`, `C_OUT_PPM = 420.0`, `ACH_DEFAULT = 3.0`, `ACH_RANGE = (0.5, 12.0)`, `HEAT_W = 75.0`, `T_SET_C = 24.0`, `TAU_S = 1200.0`, `AIR_RHO_CP = 1206.0`, `THERMAL_MASS_FACTOR = 4.0`, `STUFFY_PPM = 800.0`, `HIGH_PPM = 1000.0`, `POOR_PPM = 1400.0`, `ALERT_CLEAR_PPM = 1300.0`.
  - `air_band(co2_ppm: float) -> Literal["OK", "Stuffy", "Poor"]`.
  - `class RoomAir(volume_m3: float, ach: float = ACH_DEFAULT)`:
    - Attributes `co2_ppm = 420.0`, `temp_c = 24.0`, `ach`, `alert: bool = False`.
    - `from_venue(venue, ach=ACH_DEFAULT)` (classmethod), with volume = width × depth × height.
    - `set_ach(ach) -> None`, which raises `ValueError("ventilation must be a number of air changes per hour from 0.5 to 12")` for a bool, a non-number, NaN or a value out of range.
    - `steady_state(people: int) -> tuple[float, float]`.
    - `step(people: int, dt: float) -> None`, the exact exponential step that also updates `alert` with hysteresis.
    - `assumptions() -> list[str]`, plain sentences giving every constant, the volume and the current ventilation.
    - `as_dict() -> dict`, with keys `co2_ppm` (rounded to whole ppm), `temp_c` (1 dp), `air`, `ach`, `volume_m3`, `height_m`, `alert` and `estimated: True`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_environment.py` (V = 9 × 7 × 3 = 189 m³):
  - `test_air_bands`: `air_band(799.9) == "OK"`, `air_band(800) == "Stuffy"`, `air_band(1400) == "Stuffy"` and `air_band(1400.1) == "Poor"`.
  - `test_co2_steady_state_known_numbers`: `RoomAir(189).steady_state(25)[0] == pytest.approx(1245.397, abs=0.01)`.
  - `test_co2_after_one_hour`: starting at 420 with 25 people, 3600 steps of 1 s give `co2_ppm == pytest.approx(1204.30, abs=0.05)`. The same result comes from one step of 3600 s.
  - `test_temperature_known_numbers`: the steady state at 25 people is `26.468 ± 0.002`; after 1200 s from 24 °C the temperature is `25.560 ± 0.002`.
  - `test_no_people_decays_to_outdoor_and_setpoint`: from 1500 ppm and 28 °C, 6 h with no people gives C < 425 and T < 24.01.
  - `test_alert_hysteresis`: the alert turns on once C > 1400, stays on at 1350, and turns off below 1300.
  - `test_set_ach_validation`: `True`, `"3"`, `float("nan")`, `0.4` and `12.5` raise; `6` is accepted, and doubling the ACH halves the steady-state excess CO₂.
  - `test_assumptions_name_every_constant`: the joined text contains `0.0052 L/s`, `420 ppm`, `189 m³`, `3 air changes per hour`, `75 W`, `24 °C`, `20 min` and `estimated`.
  
  In `tests/test_demo_venue.py`:
  - `test_room_height_default_and_validation(tmp_path, monkeypatch)`: a copied venue without `height` gives 3.0; `"x"`, `0` and `25` each raise `ValueError`.
  - `test_door_helpers`: `door_width(v) == 1.0`, `door_distance(v, 1.0, 0.6) == pytest.approx(0.6)` and `door_distance(v, 2.5, 0.0) == pytest.approx(1.0)`.
- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_environment.py tests/test_demo_venue.py`. Expected: FAIL with `ModuleNotFoundError: backend.environment`.
- [ ] **Step 3: Implement** the interfaces above. CO₂ step: `k = Q/V = ach/3600`, `C_ss = C_out + people * G_LPS/1000 * 1e6 / Q`, `C = C_ss + (C − C_ss)·exp(−k·dt)`. Temperature uses the same form with `T_ss = 24 + people·75·TAU_S / C_eff` and `exp(−dt/TAU_S)`. Add `"height": 3.0` to `venues/classroom_9x7/room.json`.
- [ ] **Step 4: Run** the two files, then the full suite. Expected: PASS and green.
- [ ] **Step 5: Commit.** Message: `Estimated room air: CO2 and temperature from occupancy, room height in room.json, door helpers`.

---

### Task 2: Event stats: attendance, flows, speeds, groups, booths, people and leaving

**Files:**
- Create: `backend/event_stats.py`, `tests/test_event_stats.py`
- Modify: `tests/test_fog_imports.py` (add `backend.event_stats`)

**Interfaces:**
- Consumes:
  - `crowd_rules.BROWSE_ZONE_M` and `crowd_rules.FOLLOW_M` (plan 2, Task 2).
  - `demo_venue.booth_capacity(b) -> int` (plan 2, Task 2), plus `door_distance` (Task 1).
  - `density_geom.Buckets(points, size).near(x, y, r)` (plan 3, Task 1).
  - `crowd_metrics.percentile(values, q)` (plan 2, Task 3).
  - `presence.PresenceEvent`.
  - For the sim-only test: `LiveCrowd(venue, people, seed)`, `.step(dt)` and `.groups() -> dict[str, list[str]]` (plan 2, Task 7).
- Produces (`backend/event_stats.py`):
  - Constants: `LEAVE_DOOR_M = 1.0`, `LEAVE_QUIET_S = 5.0`, `SPEED_WINDOW_S = 1.0`, `WALK_MIN_MPS = 0.2`, `MOVING_MPS = 0.3`, `PASS_EXIT_M = 2.0`, `QUEUE_M = 1.0`, `QUEUE_SPEED_MPS = 0.3`, `DISTANCE_STEP_M = 0.5`, `SAMPLE_S = 10.0`, `CURVE_KEEP_S = 1800.0`, `GROUP_EVERY_S = 1.0`, `GROUP_PAIR_S = 20.0`, `GROUP_HEADING_DEG = 45.0`, `DWELL_BINS = (0, 30, 60, 120, 240)`, `SPEED_BIN = 0.2`.
  - `class XY(Protocol)`: `kind: str`, `x: float`, `y: float`. The hub's `Fix` satisfies it.
  - `@dataclass class PersonStats`, with fields `tag`, `kind`, `first_seen`, `last_seen`, `last_xy`, `left_at: float | None`, `distance_m: float` and `visits: list[list]` (`[booth_id, start, end | None]`). It has the methods `total_s(now) -> float` and `time_at(now) -> dict[str, float]`.
  - `@dataclass class BoothStats`, with fields `visits`, `stoppers`, `passers`, `dwell: list[float]`, `peak_now`, `peak_t` and `now_samples: list[tuple[float, int]]`.
  - `class EventStats(venue, started: float, ach: float = 3.0)`:
    - `observe(now, fixes: Mapping[str, XY], presence: Sequence[PresenceEvent], at_booth: Callable[[str], str | None], noise: bool) -> list[str]`. It returns the tags that left by the door rule this frame. It does nothing once frozen.
    - `mark_left(tag, now) -> bool`. It is True when the tag was present.
    - `freeze(now, by: str = "end")`. It sets `ended` and `ended_by`.
    - `people: dict[str, PersonStats]` and `booths: dict[str, BoothStats]`.
    - `curve: list[tuple[float, int]]` (people now, one sample every 10 s) and `flows: dict[int, list[int]]` (minute index → `[in, out]`).
    - `speed_hist: dict[int, int]` (bin → count) and `pair_s: dict[tuple[str, str], float]`.
    - `groups() -> list[list[str]]`, the union-find over pairs with at least 20 s together.
    - `present(now) -> int`, the tags with a fix in the last `FRESH_S` (1.0 s), which is the hub's `FRESH_S`.
    - `so_far() -> int`.
    - `live(now) -> dict`. It returns `{"attendance": {"now", "so_far", "peak", "peak_t", "avg_visit_s"}, "flows": {"in_last_min", "out_last_min", "per_min": [[minute, in, out], ...]}, "booths": [{"id", "now", "queue", "visits", "stoppers", "passers", "conversion", "avg_dwell_s"}], "curve": [[t, n], ...]}` with the curve limited to the last 30 min. Task 3 adds `safety` and `env`.
    - `booth_live(booth_id, now) -> dict`, one `booths` row plus `peak_t`.
  - Algorithms the tests do not fix:
    - Per tag, keep the window anchor `(t, x, y)`. When `now − anchor_t ≥ 1.0`, the speed is the displacement ÷ elapsed time, and the anchor moves.
    - Group pairs use `Buckets(points, FOLLOW_M)` every `GROUP_EVERY_S` over the moving tags only.

- [ ] **Step 1: Write the failing tests** in `tests/test_event_stats.py`. Use a helper `F(kind, x, y)`, a frame step of 0.25 s, and `drive(stats, frames)` that calls `observe` with a fake `at_booth`. The tests:
  - `test_attendance_now_so_far_peak`: 3 tags for 20 s, then 1 tag. `live()["attendance"]` gives now 1, so_far 3, peak 3, with `peak_t` in the first 20 s.
  - `test_entries_and_exits_per_minute`: 2 tags first seen in minute 0, one leaves (door rule) in minute 1 → `per_min == [[0, 2, 0], [1, 0, 1]]`.
  - `test_leave_near_door_after_five_quiet_seconds`: last fix at (1.0, 0.6). At +4.9 s `observe` returns `[]`; at +5.0 s it returns `[tag]`, with `people[tag].left_at == last fix time + 5.0`.
  - `test_quiet_far_from_door_never_leaves`: last fix at (6, 5) and 60 quiet seconds → never returned.
  - `test_mark_left_is_immediate_once`: `mark_left` returns True, then False the second time.
  - `test_stoppers_and_passers`: tag A walks past EdgeMind 1.0 m from its strip with no arrive, and tag B gets an `arrive` there. `booths["edgemind"]`: passers 1, stoppers 1, and `live` shows conversion 0.5.
  - `test_avg_dwell_and_bins`: visits of 20, 50 and 300 s give `avg_dwell_s ≈ 123.3`, and bins `[0–30: 1, 30–60: 1, 60–120: 0, 120–240: 0, 240+: 1]`.
  - `test_queue_only_beside_a_full_booth` (monkeypatch `event_stats.booth_capacity` to return 1): one person at the booth plus one standing 0.5 m outside its strip → queue 1. With capacity 5 → queue 0.
  - `test_walking_speed_from_one_second_windows`: a tag moving at 1.0 m/s down the middle aisle for 10 s → the histogram mode is bin 5 (1.0–1.2 m/s) or bin 4.
  - `test_distance_ignores_jitter`: ±0.1 m jitter for 60 s gives `distance_m == 0`; a straight 4 m walk gives `3.5 <= distance_m <= 4.5`.
  - `test_groups_from_pairs`: two tags walking side by side 0.6 m apart for 30 s, plus a third alone → `groups() == [[a, b]]`.
  - `test_person_time_at_booths`: arrive at 10, leave at 40 → `time_at(now)["edgemind"] == 30`.
  - `test_frozen_ignores_updates`: after `freeze`, more frames change nothing.
  - `test_group_detection_matches_sim_groups` (`pytest.importorskip("jupedsim")`): `LiveCrowd(load_venue(), people=30, seed=5)`, 180 s at 0.25 s, feeding exact positions. At least 60 % of the sim's group pairs (from `groups()`, members with leader) that lasted 30 s or more are inside one detected group.
- [ ] **Step 2: Run them.** Expected: FAIL (`ModuleNotFoundError: backend.event_stats`).
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run** the file, then the full suite. Expected: PASS and green.
- [ ] **Step 5: Commit.** Message: `Event stats: attendance, flows, walking speeds, groups, booth stoppers/passers/dwell/queue, personal stats, leaving by the door`.

---

### Task 3: Event stats: safety, layout, air, and the 10 ms budget

**Files:**
- Modify: `backend/event_stats.py`
- Create: `tests/test_event_stats_budget.py`
- Test: `tests/test_event_stats.py` (append)

**Interfaces:**
- Consumes:
  - `density.Result` (`.grid`, `.cell`, `.hotspots`), `density.Hotspot`, `density.make_method` and `density.LABELS` (plan 3, Tasks 2–3).
  - `density_alerts.AlertEvent` (plan 3, Task 4).
  - `density_geom.Room.from_venue`, `Room.free` and `free_area` (plan 3, Task 1).
  - `attendee.nearest_booth(venue, x, y)` (plan 3, Task 6). Import it lazily inside the function to avoid an import cycle, or move it to `demo_venue` and re-export it from `attendee`. Choose the move if a cycle appears.
  - `RoomAir` (Task 1); `door_width` (Task 1).
- Produces (on `EventStats`):
  - `air: RoomAir`, stepped in `observe` with `people = len(fixes)` and the frame dt (capped at 1.0 s). One air sample `(t, co2, temp)` every 10 s goes into `air_curve`. `above_1000_s` and `above_1400_s` accumulate. `air_events: list[dict]` gets `{"kind": "air", "level": "poor" | "ok", "t", "co2_ppm"}` each time the alert turns on or off.
  - `set_ach(ach)`, which delegates to `air.set_ach`.
  - `on_density(now, result: Result, events: Sequence[AlertEvent], method: str, threshold: float) -> None`. It accumulates `above2_s` and `above4_s` (any field cell ≥ 2 or ≥ 4 over the frame dt), keeps `peak = {"density", "t", "at": [x, y], "booth_id"}`, and appends each `alert` event to `alerts: list[dict]` as `{"t", "people", "density", "booth_id"}`. It records `method` and `threshold`, last values win.
  - The layout accumulators `occ: list[list[float]]` (0.5 m cells, person-seconds) and `spd: list[list[float]]` (summed speed × dt), plus `block_s: dict[tuple[str, str], float]` for blocking booth pairs (strips within 2.0 m, both at or above capacity).
  - `noise_on_s`, the seconds with noise on.
  - `clear_s(people: int) -> float`, which is `people / (door_width(venue) * 1.3)`.
  - `live(now)` gains:
    - `"safety": {"method", "method_label", "threshold", "peak_density", "peak_booth_id", "peak_t", "above2_s", "above4_s", "alerts_n", "clear_s"}`.
    - `"env": air.as_dict() | {"curve": [[t, co2, temp], ...] (last 30 min), "above_1000_s", "above_1400_s"}`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_event_stats.py`; use `RF6` and `room()` from `tests/density_sets.py`):
  - `test_time_above_two_and_four`: 20 s of `make_method("grid", room()).analyze(RF6, 2.0)` results (the RF6 cell holds 24 /m²) → `above2_s ≈ above4_s ≈ 20` (±0.25); then empty results for 10 s add nothing.
  - `test_peak_names_the_nearest_booth`: RF6 gives `peak_booth_id == "roboforge"` and `peak_density == 24.0`.
  - `test_alert_events_are_listed`: two `AlertEvent("alert", ...)` and one `clear` → `alerts_n == 2`.
  - `test_air_steps_with_people`: 25 fixes for 3600 s at dt 1 s → `live()["env"]["co2_ppm"] == 1204` (±1), `air == "Stuffy"`, and `above_1000_s > 0`.
  - `test_air_alert_event_once`: 60 people until the alert turns on → exactly one `air_events` item with level `poor`.
  - `test_clearing_time`: `clear_s(26) == pytest.approx(20.0)`.
  - `test_layout_occupancy_and_blocking` (monkeypatch `booth_capacity` to 1): one person at each of two booths whose strips are within 2 m, for 40 s → that pair's `block_s ≈ 40`. A cell's `occ` sums the person-seconds.
  - `test_noise_share`: 10 s with noise on and 10 s with noise off → `noise_on_s ≈ 10`.
- [ ] **Step 2: Write `tests/test_event_stats_budget.py`.**

```python
def test_stats_frame_within_budget_at_sixty_people():
    venue = load_venue(); stats = EventStats(venue, 0.0)
    res = make_method("grid", Room.from_venue(venue))
    rng = random.Random(4); pos = {f"S{i:03d}": [rng.uniform(1, 8), rng.uniform(1, 6)] for i in range(60)}
    def frame(t):
        for p in pos.values():
            p[0] = min(8.5, max(0.5, p[0] + rng.uniform(-0.2, 0.2))); p[1] = min(6.5, max(0.5, p[1] + rng.uniform(-0.2, 0.2)))
        fixes = {k: SimpleNamespace(kind="simulated", x=x, y=y) for k, (x, y) in pos.items()}
        r = res.analyze([(f.x, f.y) for f in fixes.values()], 2.0)       # not timed: plan 3's own 20 ms budget
        t0 = time.perf_counter()
        stats.observe(t, fixes, [], lambda tag: None, True); stats.on_density(t, r, [], "grid", 2.0); stats.live(t)
        return (time.perf_counter() - t0) * 1000
    for i in range(40): frame(i * 0.25)
    ms = [frame(10 + i * 0.25) for i in range(50)]
    assert statistics.median(ms) <= 10.0, sorted(ms)
```

  Use 50 frames and the median, as plan 3 does, so a GC pause cannot fail it. Task 8 adds the role frames to this same budget.
- [ ] **Step 3: Run both files.** Expected: FAIL (`AttributeError: on_density`).
- [ ] **Step 4: Implement.** If the budget fails, profile with `cProfile` and fix the inner loops: precompute the cell index of each booth strip and the free-cell mask once per venue, and keep running sums rather than lists for averages. Never loosen 10 ms.
- [ ] **Step 5: Run** both files, then the full suite. Expected: PASS and green.
- [ ] **Step 6: Commit.** Message: `Event stats: time above 2 and 4 /m2, peak and alerts, layout occupancy and blocking booths, estimated air; within 10 ms at 60 people`.

---

### Task 4: Report builders

**Files:**
- Create: `backend/reports.py`, `tests/test_reports.py`
- Modify: `tests/test_fog_imports.py` (add `backend.reports`)

**Interfaces:**
- Consumes: `EventStats`, `PersonStats`, `BoothStats` (Tasks 2–3); `crowd_metrics.percentile`; `density.LABELS`; `ModeStore.reviews()`, `.photos()` and `.photo_path(id)`.
- Produces (`backend/reports.py`):
  - `REPORT_SCHEMA = 1`. `PRIVATE_KEYS = frozenset({"tag", "tags", "path", "paths", "trail", "trails", "positions"})`.
  - `event_report(stats, now, *, venue, event_id, mode, reviews, photos) -> dict`. The keys:
    - `schema`
    - `meta`: `event_id`, `mode`, `venue`, `started`, `ended`, `ended_by`, `duration_s`, `noise_on_share`, `density_method`, `threshold`
    - `attendance`: `curve`, `peak`, `peak_t`, `total_visitors`, `avg_visit_s`
    - `crowd`: `speed_hist`, `speed_mean`, `speed_median`, `groups_n`, `group_sizes`, `group_share`, `flows_per_min`
    - `booths`: rows of `id`, `name`, `visits`, `stoppers`, `passers`, `conversion`, `avg_dwell_s`, `dwell_bins`, `peak_t`, `rating_avg`, `reviews_n`, `photos_n`
    - `safety`: `peak_density`, `peak_booth_id`, `peak_t`, `above2_min`, `above4_min`, `alerts`, `clear_s_at_peak`
    - `layout`: `cell`, `grid` (occupancy, person-minutes), `busiest_aisles` (`near`, `person_min`, `at`), `bottlenecks` (`near`, `at`), `unused_share`, `blocking` (`a`, `b`, `seconds`)
    - `environment`: `curve`, `above_1000_min`, `above_1400_min`, `peak_co2`, `peak_temp`, `assumptions`
    - `assumptions`: plain sentences covering the noise share, the density method, and that walking speeds come from UWB fixes

    Reviews and photos count only when `t >= started`.
  - `booth_report(event: dict, booth_id: str, *, reviews, photos, photo_uris: list[str]) -> dict`. The keys:
    - `schema` and `meta` (copied)
    - `booth`: `id` and `name`
    - `visitors`, `stoppers`, `passers`, `conversion`, `dwell_bins`, `avg_dwell_s`, `peak_t`
    - `rating`: `avg` and `n`
    - `reviews`: `stars`, `text` and `t`, with no tag
    - `photos`: a list of data URIs and `photos_n`
    - `compare`: `avg_booth` (the mean of every booth's `visits`, `conversion` and `avg_dwell_s`) and `rank_band`
  - `rank_band(rows: list[dict], booth_id: str) -> Literal["top third", "middle", "bottom third"]`.
  - `person_report(stats, tag, now, *, venue, event_id, mode, reviews, photos, photo_uris) -> dict`. The keys: `schema`, `meta`, `tag`, `booths` (`booth_id`, `name`, `seconds`; longest first), `total_s`, `distance_m`, `reviews` (`booth_id`, `stars`, `text`, `t`), `photos` (data URIs) and `photos_n`. This is the person's own report, so it carries their tag.
  - `photo_uris(store, photos, limit=4, max_bytes=512 * 1024) -> list[str]`.
  - `find_private(obj, tags: set[str]) -> list[str]`. It returns the JSON paths where a `PRIVATE_KEYS` key, or a string equal to one of `tags`, appears. Tests and Task 9 use it.

- [ ] **Step 1: Write the failing tests** in `tests/test_reports.py`. Build a `stats` fixture by driving an `EventStats` (Tasks 2–3) for 10 min with 20 synthetic tags `P01`–`P20`, which visit booths and leave by the door, plus a `ModeStore` in `tmp_path` holding 3 reviews and 2 photos from `P01`.
  - `test_event_report_sections`: the keys are exactly the ones above; `total_visitors == 20`; the booth rows cover all 8 booths in `venue.booths` order.
  - `test_event_and_booth_reports_hold_no_tags_or_paths`: `find_private(event, tags) == []`, and the same for every `booth_report`. Their `json.dumps` also contains none of `P01`–`P20`.
  - `test_rank_bands_for_eight_booths`: visits `[9, 8, 7, 6, 5, 4, 3, 2]` give bands `[top × 3, middle × 3, bottom × 2]`; a tie at the boundary (`[9, 8, 7, 7, ...]`) puts both 7s in the top third.
  - `test_booth_report_compares_with_average`: `compare["avg_booth"]["visits"]` equals the mean of the rows.
  - `test_person_report_contents`: P01's booths are sorted longest first; `total_s` = left − first seen; `reviews` has 3 entries; there are 2 photo data URIs, each starting `data:image/jpeg;base64,`.
  - `test_photo_uris_skip_large_and_cap_at_four`: with 6 photos, one of them over 512 KB → 4 URIs, none of them the large one.
  - `test_items_before_event_start_are_ignored`.
  - `test_empty_event_report`: an `EventStats` that saw nobody → `total_visitors == 0`, every booth row zero, and `conversion is None`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the file, then the full suite. Expected: green.
- [ ] **Step 5: Commit.** Message: `Report builders: event, booth and personal summary; booth rank as thirds; no tags or paths in event and booth reports`.

---

### Task 5: Self-contained report HTML with inline SVG charts

**Files:**
- Create: `backend/svg_charts.py`, `backend/report_html.py`, `tests/test_report_html.py`
- Modify: `tests/test_fog_imports.py`

**Interfaces:**
- Consumes: the report dicts (Task 4); `venue_json`-style booth rectangles from `DemoVenue`.
- Produces (`backend/svg_charts.py`). Every chart returns an `<svg role="img">` string with a `<title>`. Text is escaped with `html.escape`, and there are no external references.
  - `line_chart(series: list[tuple[str, list[tuple[float, float]]]], *, y_label: str, width=640, height=220, ref_lines: Sequence[tuple[float, str]] = (), x_is_time=True) -> str`.
  - `bar_chart(items: list[tuple[str, float]], *, unit: str, width=640) -> str`, with horizontal bars and the value labelled at each bar end.
  - `histogram(bins: list[tuple[str, int]], *, x_label: str, width=640, height=200) -> str`.
  - `floor_map(venue, grid: list[list[float]], cell: float, *, label: str, width=640) -> str`, an aggregated occupancy heat over the room with booth outlines and names.
- Produces (`backend/report_html.py`):
  - `TERMS: dict[str, str]`, plain one-sentence explanations:
    - `CO₂`, `ppm`, `estimated`
    - `dwell time`, `stoppers`, `passers-by`, `conversion rate`
    - `people per m²`, `bottleneck`, `UWB`
    - `density method` (wording consistent with plan 3's glossary)
    
    The renderer wraps the first occurrence of each term in body text in `<abbr class="term" title="…">`, so the glossary also works in the downloaded file.
  - `render(report: dict, kind: Literal["event", "booth", "person"], *, tools: bool, links: dict[str, str] | None = None) -> str`. It returns a full `<!DOCTYPE html>` document with an inline `<style>` (screen and `@media print`, A4, no toolbar in print).

    When `tools=True` it adds, at the top:
    - the purpose line;
    - a toolbar `<nav class="report-tools">` with `<a class="button" id="dl-html" href=links["html"] download title="Save this report as one HTML file you can open offline or print.">Download HTML</a>`, `<a id="dl-json" … title="Save the numbers behind this report as JSON.">Download JSON</a>` and `<button id="print" title="Print this report or save it as PDF.">Print</button>`;
    - a dismissible hint `<aside class="howto" data-hint="report">` with a "Hide" button, driven by a 15-line inline script that wraps its localStorage use in try/catch (key `locus.hint.report`).
    
    When `tools=False` it emits no `<script>`, no toolbar and no hint.
  - Sections:
    - Event: Attendance, Crowd behaviour, Booths (a table), Safety, Layout, Environment, Assumptions.
    - Booth: Visitors, Stoppers vs passers-by, Dwell time, Peak time, Ratings and reviews, Photos, Compared with the average booth.
    - Person: Booths you visited, Time, Distance walked, Your reviews and photos.
  - Empty states, worded:
    - "No visitors were seen during this event."
    - "No reviews yet."
    - "No photos yet."
    - "You did not stop at any booth."
    - "No crowding alerts. No spot reached <threshold> people per m² for 2 s."
  - The event report's header names the mode and says "Positions from the simulated crowd" in Simulation, or "Positions from real tags" in Real-time.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_html.py`, using the Task 4 fixtures (move the fixture builder into `tests/report_fixtures.py`, imported like `data_marks`):
  - `test_downloads_are_self_contained` (parametrised over the three kinds): with `tools=False`, the HTML has no `<script`, `<link`, `src="http`, `src="/`, `href="/` or `href="http`; it contains `<style>`, at least one `<svg` (the event report has at least 5), `@media print` and `data:image/jpeg;base64,` for the person and booth fixtures.
  - `test_viewing_has_tools_and_hint`: `tools=True` with links → `id="dl-html"`, `id="dl-json"`, `class="howto"` and one `<script`.
  - `test_text_is_escaped`: review text `<script>alert(1)</script>` appears only as `&lt;script&gt;`.
  - `test_glossary_terms_are_abbr`: the booth report contains `<abbr class="term" title="` + `TERMS["conversion rate"]`.
  - `test_empty_states_say_what_happened`: the empty event report contains "No visitors were seen during this event." and "No crowding alerts".
  - `test_event_html_has_no_tags`: the rendered event and booth HTML contain none of `P01`–`P20`.
  - `test_line_chart_reference_lines`: `line_chart(..., ref_lines=[(1000, "1000 ppm"), (1400, "1400 ppm")])` contains both labels and two `<line class="ref"`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Read the `dataviz` skill, then implement.** Use one restrained palette with good contrast in print; label axes and units; show time as local `HH:MM`.
- [ ] **Step 4: Run** the file, then the full suite. Expected: green.
- [ ] **Step 5: Commit.** Message: `Self-contained report HTML with inline SVG charts, glossary abbreviations, print styles and empty states`.

---

### Task 6: The simulator reports departures

**Files:**
- Modify: `backend/live_crowd.py`, `scripts/live_sim.py`, `backend/attendee.py` (`IngestMessage`, `_ModeState.left_reports`, `ingest`)
- Test: `tests/test_live_sim.py`, `tests/test_attendee_hub.py` (append)

**Interfaces:**
- Consumes: `LiveCrowd` (plan 2, with groups: a leader is removed last). `LiveSim.in_flight: list[Reading]` (`.tag`, `.t_arrive`).
- Produces:
  - `LiveCrowd.pop_left() -> list[str]`. Every place that deletes a person from `self.people` because they reached the door appends the tag to `self._left`. Removing early leavers by unit also reaches the door, so it counts too. `reset()` clears the list; `place` never adds to it.
  - In `scripts/live_sim.py`, `LiveSim._pending_left: list[str]`. `advance()` moves `pop_left()` into it. A pending tag is released once no reading for it remains in `in_flight`. The released tags go in `"left": [...]` on the first `simulated` chunk of that send. `--dry-run` prints them too. The `reset` command clears `_pending_left`.
  - `IngestMessage.left: list[Annotated[str, StringConstraints(min_length=1, max_length=32)]] = Field(default_factory=list, max_length=500)`.
  - `DemoHub.ingest`: when `self._used(msg.kind)`, each left tag goes into `_ModeState.left_reports: list[tuple[str, float]]` as `(tag, arrival)`. Task 7 consumes them in `tick`.

- [ ] **Step 1: Write the failing tests:**
  - In `tests/test_live_sim.py`, `test_crowd_reports_who_left_by_the_door` (importorskip jupedsim): `LiveCrowd(load_venue(), people=6, seed=3)`, `set_people(0)` after 30 s, then 90 s more. The union of `pop_left()` equals every tag ever seen, and a second `pop_left()` returns `[]`. After `reset()`, `pop_left() == []`.
  - In `tests/test_live_sim.py`, `test_left_sent_after_last_in_flight_reading` (importorskip): drive `LiveSim` until a message carries `left`. For each left tag, no later message carries a `simulated` position for it, and its last `simulated` position came in an earlier or the same send.
  - In `tests/test_live_sim.py`, `test_reset_drops_pending_left`.
  - In `tests/test_attendee_hub.py`, `test_ingest_left_is_queued_for_used_kind_only`: a simulated message with `left: ["S001"]` in Simulation mode queues `("S001", arrival)`. In Real-time with simulated off, nothing is queued. A 33-character tag in `left` fails validation.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the files, the full suite, then **verify-demo** (the simulator changed). Expected: green, and `0`.
- [ ] **Step 5: Commit.** Message: `Live simulator reports who left by the door, after their last UWB reading arrives`.

---

### Task 7: Event lifecycle in the hub and the report archive

**Files:**
- Create: `backend/report_archive.py`, `tests/test_event_lifecycle.py`
- Modify: `backend/attendee.py`, `tests/test_fog_imports.py`, `tests/test_attendee_api.py` (`SNAPSHOT_KEYS` gains `event`, `stats`, `env`)

**Interfaces:**
- Consumes: `EventStats` (Tasks 2–3); `event_report`, `booth_report`, `person_report`, `photo_uris` (Task 4); `left_reports` (Task 6). From plan 3: `_ModeState.alerts`, `density`, `density_events`, `DemoHub.density_method`, `density_threshold` and the order of the tick's density step.
- Produces (`backend/report_archive.py`):
  - `EVENT_ID_RE = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")` and `BOOTH_ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")`.
  - `person_key(tag: str) -> str`, which is `"person-" + sha256(tag.encode()).hexdigest()[:16]`.
  - `class ReportArchive(root: Path)`. `root` is the attendee root; files go in `<root>/<mode>/events/<id>/`.
    - `new_event_id(mode, started) -> str`: `time.strftime("%Y%m%d-%H%M%S", localtime(started))`, plus `-2`, `-3`, … if that id already exists.
    - `write(mode, event_id, name, data: dict) -> None`: an atomic write (to a temp file, then `os.replace`). `name` is `"event"`, `"booth-<id>"` or `person_key(tag)`.
    - `read(mode, event_id, name) -> dict | None`: None for an invalid id or name, or a missing file. It never raises on bad input.
    - `events(mode) -> list[dict]`, newest first: `{"id", "started", "ended", "ended_by", "people"}` from each `event.json` meta.
    - `prune(mode, keep: int = 5, protect: str | None = None) -> None`: deletes the oldest event folders beyond `keep`, never `protect`.
- Produces (`backend/attendee.py`):
  - `_ModeState` gains:
    - `event: EventStats | None = None` and `event_id: str | None = None`
    - `summarised: set[str]`, the tags with a current summary
    - `left_reports: list[tuple[str, float]]` (Task 6)
  - `DemoHub` gains:
    - `archive: ReportArchive` and `ach: float = 3.0`.
    - `_ensure_event(now)`, which creates the mode's event at its first tick.
    - `end_event(now: float | None = None, by: str = "end") -> str`. It builds and writes `event`, every `booth-<id>` and every person not yet summarised, then freezes. It raises `EventEnded("The event has already ended.")` (a new exception; HTTP 409) when already ended, and raises the same when the event saw nobody.
    - `set_ventilation(ach)`, which sets `self.ach` and the current event's air.
    - `reset()`: when the current event has `so_far() > 0` and has not ended, it calls `end_event(by="reset")`. Then it clears the mode as today, sets `event = None` (a new event starts at the next tick) and calls `archive.prune(mode)`. Ventilation is kept.
  - `tick(now)`, after plan 3's density step:
    1. `left = st.event.observe(now, fixes, events, st.tracker.at_booth, self.noise)`.
    2. `st.event.on_density(now, st.density, new_density_events, self.density_method, self.density_threshold)`.
    3. Drain `left_reports` through `mark_left`.
    4. `_summarise(tag, now)` for each tag that left. It writes the person report and adds the tag to `summarised`. A tag that is seen again is removed from `summarised`, so it is rebuilt when it leaves again.

    Nothing runs once the event has ended, except that a frozen event still answers `live()`.
  - `summary_url(tag) -> str | None`: `/reports/me/<mode>/<event_id>/<urlquote(tag, safe='')>.html` when `tag in summarised`.
  - `snapshot()` adds:
    - `"event": {"id", "mode", "started", "ended", "ended_by", "report": "/reports/event/<mode>/<id>.html" | None}`
    - `"stats": st.event.live(now)` without `env`
    - `"env": live["env"]`
- Reports exclude tags: `event_report` and `booth_report` are called only with the frozen stats. `find_private` (Task 4) runs on each report before it is written; a non-empty result raises `AssertionError` in tests and logs an error in production.

- [ ] **Step 1: Write the failing tests** in `tests/test_event_lifecycle.py`. Use `DemoHub(load_venue(), tmp_path)` with fake times and kind `actual` in Real-time. `walk(hub, tag, path, t0)` ingests and ticks every 0.25 s.
  - `test_first_tick_starts_an_event_per_mode`: `snapshot["event"]["id"]` matches `EVENT_ID_RE`; switching mode and ticking gives a different id; `ended is None`.
  - `test_end_event_builds_reports_and_freezes`: 3 tags visit EdgeMind, then `end_event`. On disk: `event.json`, 8 `booth-*.json` files and 3 `person-*.json` files. `snapshot["event"]["ended"]` is set. More positions leave `stats.attendance.so_far` unchanged.
  - `test_end_event_twice_is_refused` and `test_end_event_with_nobody_is_refused`.
  - `test_reset_ends_running_event_and_keeps_its_reports`: `ended_by == "reset"`, the files survive `ModeStore.clear()`, and the new event gets a new id after the next tick.
  - `test_reset_without_people_keeps_no_empty_event`.
  - `test_keeps_current_and_last_five`: 7 events, each with one person, ended by reset → `archive.events(mode)` has 5 entries plus the current one in the snapshot.
  - `test_leaving_by_door_builds_personal_summary`: walk to EdgeMind, then to (1.0, 0.5), stop, tick 5.25 s later → `summary_url(tag)` is set and the person JSON lists edgemind.
  - `test_sim_left_report_builds_summary`: queue `("S001", t)` through `ingest(... left=["S001"])` → a summary on the next tick.
  - `test_summary_rebuilt_when_person_returns_and_leaves_again`: the second summary's `total_s` is larger.
  - `test_quiet_away_from_door_is_not_left_but_summarised_at_end` (Review Focus 3).
  - `test_modes_have_separate_events`: ending Real-time leaves Simulation's event running.
  - `test_ventilation_validation_and_kept_across_reset`: `set_ventilation(6)` → `snapshot["env"]["ach"] == 6`; Reset keeps 6; `0.4` raises `ValueError`.
  - `test_restart_starts_new_event_keeps_archive`: a new `DemoHub` on the same root lists the old event, and its own event id differs.
  - `test_event_and_booth_files_hold_no_tags`: `find_private` on every non-person file is `[]`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Update `SNAPSHOT_KEYS` in `tests/test_attendee_api.py`.
- [ ] **Step 4: Run** the file, `tests/test_attendee_api.py`, `tests/test_attendee_hub.py`, the plan 3 density hub tests, then the full suite. Expected: green.
- [ ] **Step 5: Commit.** Message: `Events per mode: start, End event, Reset ends and keeps reports, last 5 kept, personal summary on leaving`.

---

### Task 8: Exhibitor codes, role filters and the role streams

**Files:**
- Create: `backend/roles.py`, `backend/role_api.py`, `tests/test_roles.py`, `tests/test_role_streams.py`
- Modify: `backend/attendee.py` (`codes`, `room` snapshot key, `booth_items`), `backend/attendee_api.py` (`DemoStream` fan-out; `register` calls `register_roles`), `tests/test_event_stats_budget.py` (append), `tests/test_fog_imports.py`

**Interfaces:**
- Consumes: the snapshot keys from Task 7 and plan 3's `density` key (`alerts[].outline`, `density`, `booth_id`); `free_area`, `Room` (plan 3); `door_distance` (Task 1); `summary_url` (Task 7).
- Produces (`backend/roles.py`, pure):
  - `CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"` and `CODE_LEN = 6`.
  - `new_codes(booth_ids: Iterable[str], rng: random.Random | None = None) -> dict[str, str]`. It uses `secrets.SystemRandom()` when `rng` is None, and every code is unique.
  - `check_code(codes, booth_id, code) -> bool`. It uses `hmac.compare_digest` and is False for an unknown booth, None, the wrong length or another booth's code.
  - `room_view(venue, room: Room, fixes_n: int, density: dict, env: dict) -> dict`. It returns:
    - `people`, `busyness`, `density_per_m2` (2 dp)
    - `hotspots`: `[{"outline", "density", "booth_id"}]`, from the alerting tracks only
    - `exit`: `{"x": mid door, "y": 0.0}`
    - `air`: `{"air", "co2_ppm", "temp_c", "estimated": True, "assumptions"}`
  - `attendee_frame(snap: dict, tag: str | None, summary_url: str | None) -> dict`. It is built only from whitelisted fields:
    - `role: "attendee"`, `mode`, `noise`, `sources`
    - `me`: the snapshot's own `tags` entry (`tag`, `kind`, `x`, `y`, `age`, `booth`), or None
    - `events`: own events only
    - `booths`: `id`, `people`, `visits`, `stars_avg`, `stars_n`
    - `feed`: `type`, `id`, `booth_id`, `stars`, `text`, `t`, `url`, and `mine: bool`, with no `tag`
    - `room`: from `snap["room"]`, with `exit.distance_m` for `me` (or None)
    - `event`: `id`, `started`, `ended`
    - `summary`: `{"ready": bool, "url"}`
  - `exhibitor_frame(snap: dict, booth_id: str, items: list[dict], report_url: str | None) -> dict`. Its keys:
    - `role: "exhibitor"`, `mode`, `noise`
    - `booth`: `id` and `name`
    - `event`: `id`, `started`, `ended` and `report: report_url`
    - `now`: `visitors` and `queue`
    - `so_far`: `visits`, `stoppers`, `passers`, `conversion`, `avg_dwell_s` and `peak_t`
    - `rating`: `avg` and `n`
    - `reviews`: `id`, `stars`, `text` and `t`, newest first, at most 50
    - `photos`: `id`, `url` and `t`, newest first, at most 24
- Produces (`backend/attendee.py`):
  - `DemoHub.codes: dict[str, str]`, made once in `__init__`.
  - `snapshot()` adds `"room": room_view(...)`.
  - `booth_items(booth_id) -> list[dict]`: the visible reviews and photos at that booth since the event started, cached per frame.
- Produces (`backend/attendee_api.py`, `DemoStream`):
  - `attendees: dict[asyncio.Queue, str | None]` and `exhibitors: dict[asyncio.Queue, str]`.
  - `frame()`, after `snap`, puts `attendee_frame(snap, tag, hub.summary_url(tag))` and `exhibitor_frame(...)` on each role queue with `_put`. The organizer viewers still get `snap`.
- Produces (`backend/role_api.py`): `register_roles(application, hub, stream) -> None`, called at the end of `attendee_api.register`. This task adds:
  - `WS /ws/attendee?tag=<1..32 chars, optional>`. An invalid tag closes with 4422 before accept.
  - `WS /ws/exhibitor?booth=&code=`. A failing `check_code` closes with code **4403** before accept.

- [ ] **Step 1: Write the failing tests:**
  - In `tests/test_roles.py` (pure, built from a real hub snapshot):
    - `test_codes_are_six_unambiguous_chars_and_unique`: 8 codes, each `re.fullmatch("[A-HJ-NP-Z2-9]{6}")`, all different; `new_codes` with `random.Random(1)` is deterministic.
    - `test_check_code`: right → True; wrong, lowercase, None, unknown booth and the code of booth A used for booth B → False.
    - `test_attendee_frame_has_no_other_people`: 60 tags at unique positions (`x = 1.03 + i * 0.1171`, `y = 1.07 + i * 0.0913`, wrapped into the room), plus an RF6 alert so hotspots are present. For `S000`, `json.dumps(frame)` contains no `S001`–`S059`, and no number anywhere in the frame (walked recursively) equals another tag's x or y rounded to 3 dp. `frame["me"]["tag"] == "S000"`.
    - `test_attendee_frame_without_tag_has_no_me`.
    - `test_attendee_feed_has_no_tags_but_marks_mine`.
    - `test_exhibitor_frame_has_no_positions_or_tags`: no key `x`, `y`, `tag`, `tags`, `outline`, `truth` or `heat` anywhere; no tag string; and only reviews and photos from its own booth.
    - `test_busyness_bands`: 10, 25 and 60 people in the 9 × 7 room → Quiet, Busy and Very busy.
  - In `tests/test_role_streams.py` (TestClient and the fake clock, as in `tests/test_attendee_api.py`):
    - `test_ws_exhibitor_refuses_wrong_code`: a wrong code, a missing code and an unknown booth each raise `WebSocketDisconnect` with code 4403. The right code (from `app.state.attendee.codes`) gets a frame with `booth.id`.
    - `test_ws_attendee_streams_own_position_only`: tags A and B ingested → A's frames have `me.tag == "A"` and never contain `"B"`.
    - `test_ws_attendee_gets_summary_url_after_leaving`.
    - `test_organizer_snapshot_keeps_everything`: `/ws/demo` still has both tags and the keys `room`, `event`, `stats`, `env` and `density`.
  - Append to `tests/test_event_stats_budget.py`, `test_stats_and_role_frames_within_budget_at_sixty_people`: the Task 3 frame plus `room_view`, 60 `attendee_frame`s and 8 `exhibitor_frame`s, built from a snapshot dict made once with those 60 tags. The median is at most 10 ms.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `attendee_frame` and `exhibitor_frame` must build new dicts field by field; they never copy a snapshot sub-dict whole.
- [ ] **Step 4: Run** the three files, `tests/test_attendee_api.py`, then the full suite. Expected: green.
- [ ] **Step 5: Commit.** Message: `Role streams: attendee sees only itself, exhibitor sees only booth counts; exhibitor codes checked on every socket`.

---

### Task 9: Exhibitor, report, link and lifecycle routes, and the report pages

**Files:**
- Modify: `backend/role_api.py`, `backend/attendee_api.py` (`DemoControl` actions `end_event` and `ventilation`; `settings()` gains `ach`)
- Create: `tests/test_role_api.py`, `tests/test_report_pages_ui.py`, and `dist/exhibitor.html` as a minimal shell. The shell holds `<title>LocusConnect · Exhibitor</title>`, `<main id="ex-app" data-help-root>` and the text "Loading your booth…". Task 12 fills it in. Because this touches `dist/`, run verify-demo in Step 5.

**Interfaces:**
- Consumes: `check_code`, `exhibitor_frame` (Task 8); `ReportArchive`, `person_key`, `end_event`, `set_ventilation`, `EventEnded`, `summary_url` (Task 7); `render`, `TERMS` (Task 5); `find_private` (Task 4); the conftest `server`, `browser` and `page` fixtures (plan 1).
- Produces (all in `register_roles`, so they come before the `StaticFiles` mount):
  - `GET /exhibitor?booth=&code=`: `FileResponse(dist/exhibitor.html)` with the right code. Otherwise a **403** `HTMLResponse` that reads "This exhibitor link is not valid. Ask the organizer for your booth's QR code." with a link to `/`. Task 12 creates `dist/exhibitor.html`; until then, the test checks only the status codes.
  - `GET /api/exhibitor/live?booth=&code=`: one `exhibitor_frame`, or 403 `{"detail": "Wrong exhibitor code."}`.
  - `GET /api/exhibitor/reports?booth=&code=`: `[{"event_id", "mode", "started", "ended", "url"}]` for every archived event in both modes that has that booth's file. Each `url` carries `?code=`.
  - `GET /api/demo/links`: `{"attendee": "/phone.html", "exhibitors": [{"booth_id", "name", "code", "path": "/exhibitor?booth=<id>&code=<code>"}]}`.
  - `GET /api/demo/events?mode=<simulation|realtime>` (default: the current mode): `{"mode", "current": {...} | None, "past": [...]}`. Each entry is `{"id", "started", "ended", "ended_by", "people", "report": url | None, "booths": [{"booth_id", "name", "url"}], "people_reports": [{"tag", "url"}]}`.
  - `GET /api/attendee/people`: for the current mode and event, `{"mode", "present": [tags with a fix in the last 10 s, sorted], "left": [tags in summarised, sorted]}`. It returns ids only.
  - `GET /reports/event/{mode}/{event_id}.{fmt}`, `GET /reports/booth/{mode}/{event_id}/{booth_id}.{fmt}?code=` and `GET /reports/me/{mode}/{event_id}/{tag}.{fmt}`:
    - `fmt` is `html` or `json`; any other format, mode, id or booth gives 404 (`archive.read` returns None).
    - Booth reports need the right code, else 403.
    - The HTML is `render(report, kind, tools=True, links=...)`, where `links` point to `?download=1` of each format (with `code` kept).
    - `?download=1` returns the `tools=False` HTML, or the JSON, with `Content-Disposition: attachment; filename="locusconnect-<kind>-<event_id>[-<booth>|-me].<fmt>"`.
    - The person file name never contains the tag.
  - `DemoControl` actions:
    - `end_event` (no values): calls `hub.end_event(stream.clock())`; `EventEnded` → 409 with its message.
    - `ventilation` (`{"ach"}`): `ach: float | int | None = Field(default=None, ge=0.5, le=12, allow_inf_nan=False)`; bool and string → 422.

    Both return `settings()` plus `"event": snapshot-style event dict`.

- [ ] **Step 1: Write the failing API tests** in `tests/test_role_api.py`:
  - `test_exhibitor_page_needs_right_code`: the right code → 200 HTML containing `id="ex-app"`; a wrong code, a missing code or an unknown booth → 403 with "not valid".
  - `test_every_exhibitor_endpoint_checks_code`, parametrised over `/api/exhibitor/live`, `/api/exhibitor/reports` and a booth report URL: a wrong code gives 403, the right one 200.
  - `test_end_event_control_then_report_urls`: walk 2 tags, then `{"action": "end_event"}` → 200. Event `.html` and `.json` → 200; the event JSON has `attendance`; `find_private(json, {"P1", "P2"}) == []`.
  - `test_download_headers_and_bare_html`: `?download=1` gives `attachment` and the HTML has no `<script`.
  - `test_report_paths_reject_bad_input`: `..%2F..`, `abc`, a bad mode and a bad fmt → 404, never 500.
  - `test_person_report_with_odd_tag` (Review Focus 4): tag `"A #/.. x"` → its quoted URL returns 200, the archive folder holds only `person-<16 hex>.json`, and nothing exists outside `events/`.
  - `test_end_event_twice_409`.
  - `test_ventilation_control_validation`: `3` and `2.5` → 200 with `ach`; `0.4`, `13`, `true`, `"3"` and a missing `ach` → 422.
  - `test_attendee_people_lists_ids_without_positions`: no `x`/`y` anywhere.
  - `test_events_list_current_and_past`.
  - `test_links_give_one_path_per_booth`: 8 entries; each `path` contains that booth's code.
- [ ] **Step 2: Write the failing browser tests** in `tests/test_report_pages_ui.py` (conftest `server` and `page`). Seed through HTTP: Real-time mode, actual only, two tags walking to a booth, `end_event`.
  - `test_report_page_downloads`: open the event report; `page.expect_download()` on `#dl-html` → the suggested filename ends `.html` and the file has no `<script`; `#dl-json` → JSON that parses.
  - `test_report_hint_dismissal_is_remembered`: Hide, reload, still hidden.
  - `test_report_controls_have_titles`: every visible `a.button` and `button` has a non-empty `title`.
  - `test_print_hides_toolbar`: with `page.emulate_media(media="print")`, `.report-tools` is not visible.
- [ ] **Step 3: Run both files.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** both files, then the full suite, then **verify-demo**. Expected: green, and `0`.
- [ ] **Step 6: Commit** the code, the tests, `dist/exhibitor.html` and `verification/demo`. Message: `Routes: exhibitor page and API gated by code, report pages with HTML/JSON downloads, links, events list, End event and ventilation controls`.

---

### Task 10: Live demo part: Organizer, Exhibitor and Attendee pages in the dashboard

**Files:**
- Create: `dist/role-pages.js`, `tests/test_role_pages_ui.py`
- Modify:
  - `dist/workspaces.js`: the demo part's pages and purpose.
  - `dist/app.js`: `pages`.
  - `dist/index.html`: sidebar, two sections, scripts, and h1 "Organizer".
  - `dist/demo.js`: the socket stays open across the Live demo pages; expose `lanUrl` and `qrSvg`.
  - `dist/ui-help.js`: standalone-safe; `hint()`; hints, tooltips and glossary.
  - `dist/styles.css`.
  - `tests/test_parts_ui.py`, `tests/test_ui_help.py`.

**Interfaces:**
- Consumes:
  - `LocusParts.{PARTS, partOf, resolve}` (plan 1, Task 4).
  - `LocusNoise.create({id, on, enabled, reason, onChange})`, which returns `{el, set, setEnabled}`, and `LocusNoise.ENABLED_TITLE` (plan 1, Task 5).
  - `LocusHelp.{GLOSSARY, HINTS, TOOLTIPS, annotate, showHints, applyTooltips, untitledControls}` and its internal `PAGES` list (plan 1, Task 6).
  - The conftest fixtures `server`, `browser` and `page`.
  - `window.LocusDemo` (`state`, `control`, `onSnapshot`, `ready`).
  - `/api/demo/links` and `/api/attendee/people` (Task 9).
- Produces:
  - `LocusParts.PARTS` demo entry: `pages: ['demo', 'exhibitor', 'attendee']`, with purpose "Run the event as the organizer, an exhibitor and a visitor, live and with reports after the event." `resolve('#exhibitor')` and `resolve('#attendee')` select the demo part.
  - `app.js` `pages`: `demo: 'Organizer'`, `exhibitor: 'Exhibitor'`, `attendee: 'Attendee'`.
  - Sidebar (`data-part="demo"`): "Organizer" `#demo`, "Exhibitor" `#exhibitor`, "Attendee" `#attendee`. The old "Phone page" link goes; the Attendee page links to `phone.html`. In `#page-demo` the h1 becomes "Organizer"; keep `id="demo-title"`.
  - `window.LocusDemo.lanUrl(path: string) -> string | null`: the existing LAN logic of `phoneUrl()`, generalised. `window.LocusDemo.qrSvg(url: string) -> string`: `QRCode.toSvg` or `''`. `phoneUrl()` uses both.
  - `demo.js`'s `onRoute` keeps the `/ws/demo` socket open while `LocusParts.partOf(page) === 'demo'`.
  - `#page-exhibitor`:
    - A `.page-heading`: eyebrow `EXHIBITOR APP · ONE BOOTH, NO POSITIONS`, h1 "Exhibitor", and the paragraph "What one exhibitor sees on their own phone or tablet: their booth's visitors, queue and reviews live, and their booth report after the event."
    - A toolbar `.role-bar`:
      - `<label for="ex-booth"><span>Booth</span><select id="ex-booth" title="Choose the booth whose exhibitor app is shown below.">`
      - `<button id="ex-open" title="Open this booth's exhibitor app in a new tab.">Open in new tab</button>`
      - `<button id="ex-copy" title="Copy this booth's private link.">Copy link</button>`
      - a read-only `.noise-info` chip, `title="UWB noise is set on the Organizer page. The exhibitor app shows counts only, no positions."`
    - `#ex-qr`: the QR, or the plan's existing "start with LOCUSCONNECT_HOST=0.0.0.0" note.
    - `<iframe id="ex-frame" title="Exhibitor app preview">`, with src = the chosen `path`.
  - `#page-attendee`:
    - A `.page-heading`: eyebrow `ATTENDEE APP · YOUR POSITION ONLY`, h1 "Attendee", and the paragraph "What a visitor sees on their phone: where they are, booths near them, how busy and how fresh the room is, and their own summary when they leave."
    - A `.role-bar`:
      - `<label for="at-person"><span>Person</span><select id="at-person" title="Choose which person's phone is shown below; people who left show their summary.">`, with two optgroups, "In the room" and "Left · summary ready"
      - `#at-open` and `#at-copy`
      - `LocusNoise.create({id: 'attendee-noise', …})`, bound to `LocusDemo.control('noise', {on})`; its state follows `LocusDemo` snapshots
    - `#at-qr`.
    - `<iframe id="at-frame" title="Attendee phone preview">` inside `.role-phone` (390 × 760 frame), with src `phone.html?tag=<tag>`, or `phone.html` when nobody is picked.
    - Empty state `#at-empty`: "Nobody is sending positions. Start the simulated crowd on the Organizer page or add a test tag."
  - `ui-help.js` changes:
    - It does nothing that needs `window.LocusParts` when that is absent.
    - The help root is `#main-content || [data-help-root]`.
    - New export `hint(container: Element, page: string) -> void` inserts the same `.howto` aside at the top of `container`.
    - `PAGES` gains `exhibitor`, `attendee`, `phone`, `exhibitor-app` and `report`.
    - New `HINTS`:
      - `demo`: append "Press End event to build the event, booth and personal reports; Reset also ends the event and keeps them."
      - `exhibitor`: "Pick a booth to preview its exhibitor app, then give the exhibitor its QR code; each booth has its own private code."
      - `attendee`: "Pick a person to preview their phone. The UWB noise switch here changes the whole room, as on the Organizer page."
      - `phone`: "Pick who you are. The map shows only you; Room tells you how busy and how fresh the room is, and where crowds are."
      - `exhibitor-app`: "These are your booth's numbers, live. When the organizer ends the event, your booth report appears under Reports."
    - New `GLOSSARY` entries (exact text):
      - `'CO₂'`: "Carbon dioxide that people breathe out; here it is estimated from the number of people, not measured, and shows how fresh the air is."
      - `'ppm'`: "Parts per million: 1000 ppm means 0.1 % of the air."
      - `'dwell time'`: "How long a visitor stays at a booth."
      - `'stoppers'`: "People who stopped at the booth for a visit (4 s or more in front of it)."
      - `'passers-by'`: "People who came within 1.5 m of the booth but did not stop."
      - `'conversion rate'`: "The share of people near a booth who stopped for a visit."
      - `'air changes per hour'`: "How many times per hour the ventilation replaces the room's air; 3 is typical for a classroom."
    - `TOOLTIPS` for every new control id above.

- [ ] **Step 1: Write the failing tests:**
  - In `tests/test_parts_ui.py`: `PART_PAGES["demo"] = ["Organizer", "Exhibitor", "Attendee"]`, and add `exhibitor` and `attendee` to `test_old_hashes_select_their_part`.
  - In `tests/test_ui_help.py`: add `#exhibitor` and `#attendee` to `test_every_control_has_a_tooltip`.
  - In `tests/test_role_pages_ui.py`:
    - `test_exhibitor_page_previews_each_booth`: choosing `roboforge` sets `#ex-frame` src to `/exhibitor?booth=roboforge&code=<code from /api/demo/links>`, and the iframe shows "RoboForge" once Task 12 exists (until then assert only the src). `#ex-qr` is not empty.
    - `test_attendee_page_lists_people_and_previews_phone`: ingest tag `A1` → `#at-person` offers it within 3 s; choosing it sets `#at-frame` src to `phone.html?tag=A1`.
    - `test_attendee_page_empty_state`: nothing sending → `#at-empty` visible, containing "Start the simulated crowd".
    - `test_attendee_page_noise_switch_drives_room_noise`: click `#attendee-noise [data-noise=off]` → `/api/demo/control` gives `noise: false`; `#demo-noise` shows Off on `#demo`.
    - `test_demo_socket_stays_open_across_live_demo_pages`: `LocusDemo.state.connected` stays true after going `#demo` → `#attendee` → `#exhibitor`.
    - `test_hints_on_new_pages`: `.howto[data-hint=exhibitor]` and `.howto[data-hint=attendee]` are visible.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Styles reuse `.panel`, `.button` and `.demo-small`; the toolbar goes directly under the heading, the same place on both pages.
- [ ] **Step 4: Run** `tests/test_parts_ui.py`, `tests/test_ui_help.py` and `tests/test_role_pages_ui.py`, then the full suite, then **verify-demo**. Expected: green, and `0`. If a verify-demo group reads the old "Monitor" or "Phone page" text, update that selector in the check (text only) and say so in the commit.
- [ ] **Step 5: Commit** `dist`, the tests, `checks/verify-demo.py` (if touched) and `verification/demo`. Message: `Live demo part: Organizer, Exhibitor and Attendee pages, booth QR codes and live previews, noise switch on the Attendee page`.

---

### Task 11: Organizer app: safety, air, booths, trends, reports, End event

**Files:**
- Create: `dist/organizer.js` (loaded after `demo.js`, before `ui-help.js`), `tests/test_organizer_ui.py`
- Modify: `dist/demo.js` (markup hooks only: toolbar button, side blocks, lower tabs), `dist/demo.css`, `dist/index.html`, `dist/ui-help.js` (TOOLTIPS), `checks/verify-demo.py`, `verification/demo/`

**Interfaces:**
- Consumes:
  - Snapshot keys `event`, `stats`, `env` (Task 7) and `density` (plan 3).
  - The `end_event` and `ventilation` controls, `/api/demo/events` and `/api/demo/links` (Task 9).
  - `LocusDemo.{onSnapshot, control, state, lanUrl, qrSvg}` (Task 10).
  - Plan 3's markup `#demo-density` (with `#demo-method` and `#demo-threshold`), `#demo-density-block`, `#demo-method-desc`, `#demo-alerts`, `#demo-l-alerts`, and its feed path `state.events` with `kind: 'crowded'`.
- Produces (ids are the contract for tests and checks):
  - Actions toolbar: `<button id="demo-end-event" class="button demo-small" title="Freeze this mode's stats and build the event, booth and personal reports (asks first).">End event</button>`, placed right before `#demo-reset`. Its confirm text: "End the event in <Simulation|Real-time>? Live stats stop and every report is built. Reset starts a new event." While the event has ended it is disabled, with title "This event has ended. Reset starts a new one."
  - `#demo-ended` (`role="status"`, hidden while live), under the toolbar: "Event ended. <a href=report>See report</a>".
  - `#demo-safety-block` (`mini-label` "SAFETY") **replaces** plan 3's `#demo-density-block` and keeps its children's ids. `#demo-density` moves out of `.demo-map-tools` into it. It adds:
    - `#demo-peak`: "Peak 3.1 people per m² near RoboForge at 10:42", or "No peak yet".
    - `#demo-above`: "At or above 2 per m²: 1 min 20 s · at or above 4: 0 s".
    - `#demo-clear-time`: "If everyone left now: about 25 s through the 1.0 m door (estimated)".
  - `#demo-air-block` (`mini-label` "AIR · ESTIMATED"):
    - `#demo-air` ("Air: Stuffy", class `is-ok`, `is-stuffy` or `is-poor`), `#demo-co2` ("≈ 1050 ppm CO₂") and `#demo-temp` ("≈ 25.1 °C").
    - `<label for="demo-ach"><span class="demo-label">Ventilation</span><input type="number" id="demo-ach" min="0.5" max="12" step="0.5" title="Air changes per hour used by the estimate; 3 is typical for a classroom. Kept across Reset."> air changes per hour</label>`. It commits on `change` with the `densityPendingUntil` pattern (`achPendingUntil`). A value it cannot send gives "Ventilation must be a number from 0.5 to 12."; after a 422 it reverts to the snapshot value.
    - `<details class="demo-assume"><summary title="Show how the air values are estimated.">How is this estimated?</summary><ul>` with `env.assumptions`.
  - Booth table: the columns become Booth · Now · Queue · Visits · Stoppers / passers-by · Avg dwell · ★ Avg. `#demo-booths-sub` reads "NOW · QUEUE · VISITS · STOPPED/PASSED · DWELL · ★". Each header `th` has a `title` explaining it.
  - Lower tabs: add `#demo-tab-trends` (panel `#demo-trends`) and `#demo-tab-reports` (panel `#demo-reports`) after the Live feed tab.
    - `#demo-trends`:
      - `#demo-attendance`: now, so far, peak and when, average visit, in and out in the last minute.
      - `#demo-attendance-chart`: an inline SVG line chart of `stats.curve`.
      - `#demo-env-chart`: CO₂ and temperature, with 1000 and 1400 ppm reference lines.
      - `#demo-flow`: walking in and out per minute.
      - Empty state: "No data yet. Start the simulated crowd or connect a tag; the curves fill every 10 s."
    - `#demo-reports`:
      - `#demo-report-list`: the current event plus the past 5 from `/api/demo/events`, each with its event-report link and a `<details>` of booth and personal links. Empty state: "No reports yet. Press End event to build them; Reset also ends the event and keeps its reports."
      - `#demo-exhibitor-links`: a table of booth, code, Copy, and Show QR (toggling an inline QR from `LocusDemo.qrSvg(LocusDemo.lanUrl(path))`).
      - A line linking the Attendee page.
  - Feed: an `env.alert` rising edge adds `state.events` `{kind: 'air', ...}`, rendered as `li.demo-item.is-alert` "Air poor (estimated 1450 ppm CO₂)". The feed mini-label becomes "VISITS · ALERTS · REVIEWS · PHOTOS" (as plan 3).

- [ ] **Step 1: Write the failing browser tests** in `tests/test_organizer_ui.py` (conftest `server` and `page`; each test starts with `reset`):
  - `test_safety_block_holds_density_controls`: `#demo-safety-block #demo-method` and `#demo-safety-block #demo-threshold` are visible; `#demo-peak` shows "No peak yet".
  - `test_air_block_shows_estimated_values`: `#demo-air-block` text contains "ESTIMATED" and "ppm"; `#demo-ach` has value `3`.
  - `test_ventilation_sends_control_and_reverts_on_422`: fill 6 and Enter → request body `{"action": "ventilation", "ach": 6}`. Then a route fulfilling 422 → reverts to 6 within 3 s, and `#demo-feedback` is not empty.
  - `test_booth_table_has_new_columns`: the header texts include "Queue", "Stoppers / passers-by" and "Avg dwell".
  - `test_end_event_builds_reports_and_shows_banner`: post 2 tags at a booth spot for 6 s; click `#demo-end-event`, accepting the dialog → `#demo-ended` is visible, and its link opens a page whose h1 contains "Event report". `#demo-end-event` is disabled. After `reset`, the banner is hidden.
  - `test_reports_tab_lists_events_and_exhibitor_links`: after End event, `#demo-report-list a` count ≥ 1, and `#demo-exhibitor-links tr` count = 8, each row with a 6-character code.
  - `test_trends_empty_state` and `test_reports_empty_state`.
  - `test_every_new_control_titled`: `LocusHelp.untitledControls()` is empty on `#demo`, with the Trends and then the Reports tab open.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Read the `dataviz` skill, then implement.** Draw the charts client-side as inline SVG with the same look as `backend/svg_charts.py`. Keep plan 3's density tests passing; they find controls by id.
- [ ] **Step 4: Add the verify-demo group `end event reports`**, after plan 3's groups:
  1. `set_mode` to Real-time with actual only.
  2. Start two `Sender`s, `TESTE1` and `TESTE2`, at EdgeMind's spot (1.3, 2.8), and wait for the booth `Now` cell to read 2.
  3. Click `#demo-end-event`, accepting the dialog; wait for `#demo-ended`.
  4. `api(base, link)` for the event JSON returns `attendance.total_visitors >= 2` and contains neither tag string.
  5. Screenshot `end-event.png`.
  6. Stop the senders and `control(base, 'reset')`.

  Raise the group count by 1.
- [ ] **Step 5: Run** `tests/test_organizer_ui.py`, the plan 3 `tests/test_density_ui.py`, the full suite, then **verify-demo**. Expected: green, and `0` with the new group `pass`.
- [ ] **Step 6: Commit** `dist`, `tests/test_organizer_ui.py`, `checks/verify-demo.py` and `verification/demo`. Message: `Organizer app: safety and estimated air panels, booth queue/stoppers/dwell, trends, reports and exhibitor links, End event`.

---

### Task 12: Exhibitor app

**Files:**
- Create: `dist/exhibitor.js`, `dist/exhibitor.css`, `tests/test_exhibitor_ui.py`
- Modify: `dist/exhibitor.html` (the Task 9 shell), `dist/ui-help.js` (TOOLTIPS for the `#ex-*` app ids), `checks/verify-demo.py`, `verification/demo/`

**Interfaces:**
- Consumes: `/exhibitor`, `/ws/exhibitor` (close code 4403), `/api/exhibitor/reports` and the exhibitor frame shape (Tasks 8–9); `LocusHelp.hint` and `GLOSSARY` (Task 10).
- Produces (`dist/exhibitor.html` loads `styles.css`, `exhibitor.css`, `ui-help.js` and `exhibitor.js`; `<main id="ex-app" data-help-root>`):
  - Header:
    - `#ex-name` (booth name).
    - `#ex-mode` (Simulation or Real-time chip).
    - `#ex-status` ("Live" or "Event ended").
    - `.noise-info` (read-only "UWB noise On/Off", title "Set by the organizer for the whole room. Your numbers are counts only; no positions reach this page.").
    - The purpose line "Your booth's visitors, live, and your booth report after the event."
  - `LocusHelp.hint(#ex-app, 'exhibitor-app')`.
  - Tiles (`.ex-tile`, each with a visible label and a `title`):
    - `#ex-now` "Visitors now"
    - `#ex-queue` "Waiting nearby"
    - `#ex-visits` "Visits so far"
    - `#ex-conv` "Stopped / passed by", showing "12 / 30 · 29 % conversion rate"
    - `#ex-dwell` "Average dwell time"
    - `#ex-rating` "Rating"
  - Lists:
    - `#ex-reviews`: newest first; a `.is-new` badge "New" for 60 s after it first appears. Empty state: "No reviews yet. Visitors can rate your booth on their phone after a visit."
    - `#ex-photos`. Empty state: "No photos yet."
  - `#ex-reports`: from `/api/exhibitor/reports`, refreshed when `event.ended` changes. Empty state: "No report yet. It appears here when the organizer presses End event."
  - `#ex-ended` banner: "Event ended. See your booth report", linking `event.report`.
  - Empty live state (no visits yet): "No visitors yet. Anyone who stands in front of your booth for 4 seconds counts as a visitor."
  - Connection: reconnect with backoff, as `phone.js` does. On close code **4403**, show `#ex-refused` ("This exhibitor link is not valid anymore. Ask the organizer for your booth's QR code.") and **stop** reconnecting.
  - Glossary terms in the labels (dwell time, stoppers, passers-by, conversion rate) are annotated by `LocusHelp.annotate`.

- [ ] **Step 1: Write the failing browser tests** in `tests/test_exhibitor_ui.py` (conftest `server` and `page`; codes from `/api/demo/links`):
  - `test_wrong_code_is_refused`: `goto /exhibitor?booth=edgemind&code=AAAAAA` → status 403 and the text contains "not valid".
  - `test_live_tiles_update_from_positions`: Real-time with actual only; post tag `X1` at (1.3, 2.8) every 0.25 s for 6 s → `#ex-now` reads `1` and `#ex-visits` reads `1`.
  - `test_no_positions_reach_the_page`: collect frames with `page.on("websocket", ...)` and `ws.on("framereceived")` while two tags move. No frame has the keys `x`, `y`, `tag` or `tags`, and no frame contains `X1` or `X2`.
  - `test_review_appears_as_new`: after a visit, `POST /api/demo/review` → `#ex-reviews .is-new` within 3 s.
  - `test_report_link_after_end_event`: `end_event` → `#ex-ended a` and `#ex-reports a` lead to a 200 page with "Booth report".
  - `test_refused_socket_stops_retrying` (Review Focus 5): open with the right code, then replace `app.state.attendee.codes[booth]` in the server and close the socket from the server side (`stream.exhibitors.clear()`, or a test-only route if needed). `#ex-refused` is visible, and over 5 s at most 1 further WebSocket is opened.
  - `test_hint_and_titles`: `.howto[data-hint="exhibitor-app"]` is visible; Hide then reload keeps it hidden; every visible control has a title.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The page is laid out for phones and tablets (one column below 700 px, a tile grid above), in the existing tokens from `styles.css`.
- [ ] **Step 4: Add the verify-demo group `exhibitor wrong code`:**
  1. `GET /exhibitor?booth=edgemind&code=ZZZZZZ` returns 403 with "not valid".
  2. `websocket.connect('/ws/exhibitor?booth=edgemind&code=ZZZZZZ')` is refused.
  3. With the right code from `/api/demo/links`, a page at 768 × 1024 shows the booth name and no page errors.
  4. Screenshot `exhibitor.png`.

  Raise the group count by 1.
- [ ] **Step 5: Run** `tests/test_exhibitor_ui.py`, `tests/test_role_api.py`, the full suite, then **verify-demo**. Expected: green, and `0`.
- [ ] **Step 6: Commit.** Message: `Exhibitor app: one booth's live counts, reviews and photos, its booth report, refused links stop retrying`.

---

### Task 13: Attendee app on the attendee stream

**Files:**
- Modify: `dist/phone.js`, `dist/phone.css`, `dist/phone.html` (load `ui-help.js` before `phone.js`; `data-help-root` on `#phone-root`), `dist/ui-help.js` (TOOLTIPS), `checks/verify-demo.py`, `verification/demo/`
- Create: `tests/test_attendee_ui.py`

**Interfaces:**
- Consumes: `/ws/attendee` and the attendee frame (Task 8); `/api/attendee/people` and the `summary` URLs (Task 9); `LocusHelp.hint` (Task 10); `LocusTestTag.nextName`, `set`, `release` and `setNoise` (existing).
- Produces (`dist/phone.js`):
  - The standalone `ownSource(getTag)` connects to `/ws/attendee` (adding `?tag=` when a tag is chosen) and reconnects when the tag changes. It **never** opens `/ws/demo`. `toSnap(frame)` maps the frame to the shape `onFrame` reads today: `tags: frame.me ? [frame.me] : []`, plus `events`, `booths`, `feed`, `mode`, `noise` and `sources`, and it keeps `room`, `event` and `summary`.
  - The embedded phone (on `#demo`) keeps `hubSource(LocusDemo)`, and its Room tab reads `snap.room` and `snap.env` from the organizer snapshot.
  - Picker: polls `GET /api/attendee/people` every 2 s while open. It has two lists, "In the room" (`[data-pick]`) and "Left · summary ready" (`[data-pick][data-left]`). The `[data-move-new]` button is kept. `T.nextName` takes `present`.
  - Review rows show "You" for `mine`, else "A visitor". The feed has no tags.
  - New tab `<button data-tab="room" title="How busy and how fresh the room is, crowds to avoid and the way out.">Room</button>` and view `.ph-v-room`:
    - `.ph-busy`: "Busy · 25 people" with `title` giving the per-m² value.
    - `.ph-air`: "Air: Stuffy" (`is-ok`, `is-stuffy` or `is-poor`).
    - `.ph-co2` "≈ 1050 ppm CO₂" and `.ph-temp` "≈ 25.1 °C".
    - `.ph-est`: "estimated", with `title` = the assumptions.
    - `.ph-avoid`: one item per hotspot, "Crowded near RoboForge". Empty state: "No crowded spots right now."
    - `.ph-exit`: "Exit: the door at the top left, 4.2 m from you", or "Exit: the door at the top left" when there is no fix.
  - Map additions: `.pm-hot` red outlines (hotspots) and a `.pm-exit` door marker.
  - Header chip `.ph-noise`: "UWB noise On" or "UWB noise Off", read-only, with title "Set by the organizer for the whole room. On: positions include simulated UWB error. Off: exact positions."
  - `.ph-ended` banner when `event.ended`: "The event has ended." plus a summary link when ready.
  - Summary view `.ph-v-summary`. It opens by itself once `summary.ready` turns true, with a toast "You left. Here is your summary." It shows booths, time at each, total time, distance, and "Open and download" (`a.ph-summary-link`, title "Open your summary as a page you can download and keep.").
  - On an `event.id` change, `resetSession()` clears visits, the summary and drafts.
  - `LocusHelp.hint(<phone body>, 'phone')`.

- [ ] **Step 1: Write the failing browser tests** in `tests/test_attendee_ui.py` (conftest `server` and `page`; viewport 390 × 844; each test starts with `reset`):
  - `test_phone_uses_attendee_stream_only`: open `phone.html?tag=A1` → every WebSocket URL contains `/ws/attendee`, and none contains `/ws/demo`.
  - `test_no_other_positions_reach_the_phone`: post A1 and B1 (B1 at x = 6.4321, y = 4.5678). Frames received contain no `B1`, `6.432` or `4.568`; `.ph-who` contains A1.
  - `test_room_tab_shows_busyness_air_exit_and_avoid`: post the 6 `RF6` tags plus A1 for 4 s; open Room → `.ph-avoid` contains "Crowded near RoboForge", `.ph-air` starts "Air:", `.ph-est` has a title containing "0.0052", and `.ph-exit` contains "m from you".
  - `test_noise_is_shown_not_switchable`: `.ph-noise` text is "UWB noise On" and contains no button. After `control noise off` → "UWB noise Off" within 2 s.
  - `test_summary_after_leaving`: A1 walks from EdgeMind (6 s) to (1.0, 0.5) and stops → within 8 s `.ph-v-summary` is visible and contains "EdgeMind AI"; `a.ph-summary-link` returns 200.
  - `test_picker_lists_left_people_with_summary`: after the above, `phone.html` with no tag → `[data-left][data-pick="A1"]` is present, and clicking it shows the summary.
  - `test_event_change_resets_phone_session` (Review Focus 1): A1 visits a booth, then `reset`, then A1 posts again elsewhere → "My visits" is empty and no summary is shown.
  - `test_move_me_still_works_standalone`: in Real-time with actual on, `phone.html` → `[data-move-new]` is visible; clicking it sets `.ph-who` to contain "TEST".
  - `test_hint_and_titles`: `.howto[data-hint="phone"]` is visible and dismissal is remembered; every visible control in `#phone-root` has a title.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Keep the existing review, photo and Move me paths unchanged.
- [ ] **Step 4: Add two verify-demo groups:**
  - `attendee no other positions`:
    1. Real-time with actual only.
    2. Senders `TESTA1` at (2.5, 5.0) and `TESTB1` at (6.4321, 4.5678).
    3. Open `phone.html?tag=TESTA1` at 390 × 844 and record WebSocket frames for 3 s.
    4. Assert no frame contains `TESTB1`, `6.432` or `4.568`, and no `/ws/demo` socket was opened.
    5. Screenshot `attendee-room.png` with the Room tab open.
  - `personal summary after leaving`:
    1. Sender `TESTL1` walks to EdgeMind (1.3, 2.8) for 6 s, then to (1.0, 0.5), then stops.
    2. On `phone.html?tag=TESTL1`, wait up to 12 s for `.ph-v-summary`.
    3. `GET` its link returns 200 with "EdgeMind AI".
    4. Screenshot `attendee-summary.png`.

  Raise the group count by 2. The existing `move me` group must still pass (the standalone picker and `[data-move-new]`).
- [ ] **Step 5: Run** `tests/test_attendee_ui.py`, the full suite, then **verify-demo**. Expected: green, and `0` with every group `pass`.
- [ ] **Step 6: Commit.** Message: `Attendee app on its own stream: Room tab (busyness, estimated air, crowds to avoid, exit), personal summary after leaving, read-only noise state`.

---

### Task 14: Usability pass, README block, inventory, final checks

**Files:**
- Modify: `checks/verify-parts.py`, `verification/parts/`, `README.md` (the marked block only), `docs/INVENTORY.md` (rows)

**Interfaces:**
- Consumes: everything above; `LocusParts.PARTS` (now with exhibitor and attendee); `verify-parts.py`'s control-title rule (plan 1, Task 6).
- Produces:
  - `verify-parts.py` covers, besides every page of every part, these standalone pages at 1920 × 1080 and 1280 × 800 (plus 390 × 844 for the phone):
    - `/phone.html`, and `/phone.html?tag=<a present tag>`
    - `/exhibitor?booth=<first booth>&code=<code from /api/demo/links>`
    - the current event report, after the check posts two `TESTV*` tags and presses End event through the API, then Resets at the end
    
    It checks no page errors, no horizontal overflow and the control-title rule, and writes screenshots named `<app>-<w>x<h>.png`.
  - The README block `<!-- role-apps:start -->` … `<!-- role-apps:end -->`, with:
    - The three apps and how to open each: the Organizer at `#demo`, the Exhibitor through the booth QR on the Reports & links tab or `#exhibitor`, and the Attendee through the phone link or `#attendee`.
    - The live stats each role sees.
    - The event lifecycle: End event, Reset ends and keeps reports, the last 5 kept, and "End the event before you stop the server".
    - Reports and downloads.
    - The environment estimate, with its formulas and assumptions.
    - Privacy: role-filtered streams; no positions or tag ids in exhibitor or event data.
    - "No accounts or passwords: this is a demo; anyone on the same network who has a booth link can open that booth's app."
    - The UWB noise behaviour per app.
    - The new test and check names.
  - `docs/INVENTORY.md` gets a `keep` row for every new file of this plan, with the part (Live demo) and the evidence; the "Pages and UWB noise" table gains Exhibitor (none, info chip), Attendee dashboard page (switch), the standalone attendee app (read-only chip) and report pages (assumptions line).

- [ ] **Step 1: Extend `verify-parts.py`** as above. Run it against a server started as in "How to run things" (port 8024, empty attendee dir). Expected: exit 0.
- [ ] **Step 2: Usability pass.** Open every new screenshot, and the live pages at both sizes, and check §3a:
  - a visible label and a tooltip on every control;
  - a purpose line and a dismissible hint per app and report page;
  - mode and part at the top, actions in one toolbar (End event beside Reset), settings grouped (Safety, Air);
  - empty states that name the next action;
  - glossary tooltips on CO₂, ppm, dwell time, stoppers, passers-by, conversion rate and the density methods;
  - the noise switch on Organizer and Attendee pages, and read-only chips on the Exhibitor app, the standalone Attendee app and the report assumptions.
  
  Fix what fails in this task. Record the pass (date, viewports, findings, fixes) under `usability_pass_role_apps` in `verification/parts/report.json`.
- [ ] **Step 3: Write the README block and the INVENTORY rows.** Check that every linked path exists in `git ls-files`.
- [ ] **Step 4: Final run.** Run the full suite, **verify-demo** (expect `0` and all groups `pass`, 4 more than before this plan) and verify-parts (expect exit 0).
- [ ] **Step 5: Commit** `checks/verify-parts.py`, `verification/parts`, `verification/demo`, the README hunk and the INVENTORY hunk (with `git add -p` where needed). Message: `Role apps: usability pass on every app and report page, README section, inventory`.

---

## Self-review notes

- **Spec coverage:**

  | Spec section | Task |
  |---|---|
  | §1 three apps in the part switcher, both modes | 10 (switcher), 11–13 (apps); both modes are tested in 7, 11 and 13 |
  | §2 Organizer live: map, safety panel, environment, booths at a glance, attendance, flows | 2, 3, 11 |
  | §2 Exhibitor live: visitors, queue, so far, stoppers vs passers-by, dwell, new reviews and photos | 2, 8, 12 |
  | §2 Attendee live: booth content, busyness, crowds to avoid, nearest exit, Air OK/Stuffy/Poor with CO₂ and temperature | 8, 13 |
  | §2 Event report (attendance, crowd behaviour, booths, safety, layout, environment) | 2–5 |
  | §2 Booth report (conversion, dwell distribution, peak, ratings, reviews, photos, comparison and thirds) | 4, 5 |
  | §2 Personal summary and download link | 4, 5, 7, 13 |
  | §2 Lifecycle: start, End event, banner, Reset, last 5, leave rule, picking in Simulation | 6, 7, 11–13 |
  | §2 Downloads (self-contained HTML + JSON) | 5, 9 |
  | §3 QR codes and links, codes checked on every request and socket, no accounts | 8, 9, 11, 12, 14 |
  | §3 Role-filtered streams; the phone moves off `/ws/demo`; privacy in reports | 4, 7, 8, 13 |
  | §4 Environment model, `height`, ventilation control, bands, alert | 1, 3, 9, 11 |
  | §5 No CDN, inline SVG, 4 Hz, ≤ 10 ms, reports built once | 3, 5, 8 |
  | §5 verify-demo groups (wrong code, no other positions, End event → reports, summary after leaving) | 11, 12, 13 (×2) |
  | §5 pytest: stats, environment numbers, report builders, role filters | 1–4, 8 |
  | §6 layouts, charts, aisles and unused space, clearing time, wording | Decisions; 5, 11–13 |
  | Package §3a on every app and report page | 5, 9–14 |

- **Fixed names used across tasks:**
  - `RoomAir`, `air_band`, `door_width`, `door_distance` (1).
  - `EventStats.{observe, mark_left, on_density, live, booth_live, freeze, groups, set_ach, clear_s, people, booths}` and `PersonStats` (2, 3).
  - `event_report`, `booth_report`, `person_report`, `rank_band`, `photo_uris`, `find_private` (4).
  - `render`, `TERMS`, `line_chart`, `bar_chart`, `histogram`, `floor_map` (5).
  - `LiveCrowd.pop_left`, `IngestMessage.left`, `_ModeState.left_reports` (6).
  - `ReportArchive`, `person_key`, `DemoHub.{end_event, set_ventilation, summary_url, archive}`, `EventEnded` and the snapshot keys `event`, `stats`, `env` (7).
  - `new_codes`, `check_code`, `room_view`, `attendee_frame`, `exhibitor_frame`, `DemoHub.codes`, the snapshot key `room` and `register_roles` (8).
  - The routes in 9.
  - `LocusDemo.{lanUrl, qrSvg}` and `LocusHelp.hint` (10).
