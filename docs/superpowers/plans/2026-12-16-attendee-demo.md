# Attendee Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Simulation | Real-time attendee demo: a phone panel that shows booth content by UWB position and takes visit-gated reviews and photos, beside an organizer monitor with tags, heatmap and a live feed, in a 9 m × 7 m classroom tech expo.

**Architecture:** A new positions hub in the fog node (`backend/attendee.py` and friends) takes positions from one general input (HTTP + WebSocket), keeps per-mode state and files, detects booth presence and streams 4 Hz snapshots. A live JuPedSim simulator (`scripts/live_sim.py`) runs as a child process and sends noisy UWB-like positions to that same input. The frontend is a new dashboard page `#demo` (monitor + embedded phone) and a stand-alone `phone.html`, plain JS like the rest of `dist/`.

**Tech Stack:** Python 3.13, FastAPI/Starlette (existing pins), JuPedSim 1.4.x (optional `requirements-sim.txt`), plain HTML/CSS/JS, SVG, pytest, Playwright (existing checks).

**Spec:** `docs/superpowers/specs/2026-12-16-attendee-demo-design.md` (approved 2026-12-16, with the Reset control).

**Working copy:** the user's LocusConnect folder is not a git checkout. Work in a clone of `https://github.com/BasithZhang/LocusConnect`, on a new branch `attendee-demo` created from `origin/venue-sim-replay`. Copy the `data/` folder from the user's folder into the clone (it is git-ignored) so the existing venue tests run. Do not push until the user asks.

## Global Constraints

- Basith's `requirements.txt` stays unchanged. JuPedSim goes only in a new `requirements-sim.txt` (`jupedsim==1.4.3`, which pulls in numpy and shapely).
- No new dependency for photo upload: photos travel as base64 JPEG inside JSON (`python-multipart` is not installed).
- Frontend: plain HTML/CSS/JS in `dist/`, no build step, no CDN, no internet during a demo. Use the existing design tokens (`dist/styles.css` variables).
- Single uvicorn worker. Default bind stays `127.0.0.1`; LAN (`0.0.0.0`) only by an opt-in in `start_windows.bat`.
- Room coordinates: metres, origin at the classroom's top-left corner (the door wall), x to the right, y down.
- Freshness rule: per tag, the newest arrived position at most **1 s** old counts; otherwise the tag has "no fix" and is never guessed.
- Snapshot rate **4 Hz**. Simulator rate **5 Hz** per tag, noise σ **0.15 m**, delay **50–300 ms**.
- Presence defaults: strip **1.0 m** deep in front of a table, **0.3 m** wider each side (island: 1.0 m all round), enter after **4 s** inside, leave after **3 s** more than **0.5 m** outside. Values live in the venue file.
- Reviews: **1–5** stars, text ≤ **280** characters. Photos: JPEG, longest side ≤ **1600 px** (resized in the browser), ≤ **2 MB**.
- Heatmap: followed person on **0.25 m** cells, time-weighted; crowd density on **0.5 m** cells; trails kept **30 min**.
- Simulated crowd: default **25** people, adjustable **1–60**.
- Simulation and Real-time data live in `data/attendee/simulation/` and `data/attendee/realtime/`. `LOCUSCONNECT_ATTENDEE_DIR` overrides the root (tests use `tmp_path`).
- Simulated positions are always marked `kind: "simulated"` and drawn hollow; actual tags are drawn solid.
- All 366 existing tests keep passing after every task.

## Review Focus

1. **Bad input on the general input** (NaN, ±inf, strings, 10 000 tags in one message, unknown `kind`). Expected: 422 for that message (and an error frame on the WebSocket, which stays open), the hub is unchanged, no crash. Tests are in Task 3 and Task 6.
2. **Sender clock is wrong** (`t` 2 hours in the past or the future). Expected: if `|t − arrival| > 5 s` the arrival time is used, so a real kit with a bad clock still shows up. Test in Task 3.
3. **The simulator dies or JuPedSim is not installed.** Expected: the snapshot's `sim.status` becomes `"stopped"` with a reason, the page shows it with a Restart button, and Real-time Actual keeps working. Test in Task 8.
4. **Review or photo sent after the mode changed, or for a tag that never visited.** Expected: 409 `{"detail": "Visit this booth first"}` (no visit in the current mode) and nothing is stored. Test in Task 4.
5. **Two phones follow the same tag, or a phone reconnects mid-visit.** Expected: both get the same booth state from the next snapshot, with no duplicate visit. Test in Task 6.

---

## Phase 1: Simulation, complete

### Task 1: Classroom venue files and loader

**Files:**
- Create: `venues/classroom_9x7/room.json`, `venues/classroom_9x7/booths.json`
- Create: `backend/demo_venue.py`
- Test: `tests/test_demo_venue.py`

**Interfaces:**
- Produces: `load_venue(name: str = "classroom_9x7") -> DemoVenue`. `DemoVenue` is a frozen dataclass with:
  - `name: str`, `width: float`, `depth: float`;
  - `door: tuple[float, float]` (x range on the y = 0 wall);
  - `obstacles: list[Rect]` (tables + desk);
  - `booths: list[Booth]`;
  - `anchors: list[tuple[float, float, float]]`;
  - `alignment: dict[str, Alignment]`;
  - `presence: PresenceRules` (`enter_s`, `leave_s`, `leave_margin_m`).

  `Rect(x0, y0, x1, y1)` has `contains(x, y) -> bool` and `distance_outside(x, y) -> float` (0 inside). `Booth` has `id`, `name`, `category`, `category_label`, `description`, `demos: list[str]`, `offer`, `table: Rect` and `area: Rect` (the presence strip). `Alignment` has `dx, dy, rotation_deg, flip_y: bool, scale` (identity by default) and `apply(x, y) -> tuple[float, float]`. `VENUES_DIR = ROOT / "venues"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_classroom_shape():
    v = load_venue()
    assert (v.width, v.depth) == (9.0, 7.0) and v.door == (0.5, 1.5)
    assert len(v.booths) == 7 and len(v.anchors) == 4
    assert {b.name for b in v.booths} == {"EdgeMind AI", "RoboForge", "Immersa XR", "ChipCraft Labs",
                                          "NestSense IoT", "GreenCompute", "Startup Alley"}

def test_tables_inside_room_and_aisles_at_least_1_2_m():
    v = load_venue()
    for o in v.obstacles:
        assert 0 <= o.x0 < o.x1 <= 9 and 0 <= o.y0 < o.y1 <= 7
    # gap between any two obstacles that face each other is >= 1.2 m (or they touch a wall corner)
    assert min_gap(v.obstacles) >= 1.2   # helper in the test file: min over pairs of axis-aligned rect distance > 0

def test_presence_areas_do_not_overlap_tables_or_each_other():
    v = load_venue()
    for b in v.booths:
        assert all(not overlaps(b.area, o) for o in v.obstacles if o != b.table)   # the island's ring surrounds its own table
        assert all(not overlaps(b.area, c.area) for c in v.booths if c is not b)

def test_alignment_identity_and_transform():
    assert Alignment().apply(2.0, 3.0) == (2.0, 3.0)
    a = Alignment(dx=1, dy=0, rotation_deg=90, flip_y=False, scale=1)
    assert a.apply(1.0, 0.0) == pytest.approx((1.0, 1.0))
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_demo_venue.py -v`
Expected: FAIL (`ModuleNotFoundError: backend.demo_venue`).

- [ ] **Step 3: Write the venue files with this layout (exact values from the spec, §8)**

| Item | Rect (x0, y0, x1, y1) | Presence area |
|---|---|---|
| Presenter desk | 3.5, 0.3, 5.5, 1.1 | none |
| EdgeMind AI (left wall) | 0.0, 2.0, 0.8, 3.6 | 0.8, 1.7, 1.8, 3.9 |
| RoboForge (left wall) | 0.0, 4.6, 0.8, 6.2 | 0.8, 4.3, 1.8, 6.5 |
| Immersa XR (back wall) | 2.2, 6.2, 3.8, 7.0 | 1.9, 5.2, 4.1, 6.2 |
| ChipCraft Labs (back wall) | 5.2, 6.2, 6.8, 7.0 | 4.9, 5.2, 7.1, 6.2 |
| NestSense IoT (right wall) | 8.2, 2.0, 9.0, 3.6 | 7.2, 1.7, 8.2, 3.9 |
| GreenCompute (right wall) | 8.2, 4.6, 9.0, 6.2 | 7.2, 4.3, 8.2, 6.5 |
| Startup Alley (island) | 3.7, 3.2, 5.3, 4.0 | 2.7, 2.2, 6.3, 5.0 (minus the table) |

- Door x 0.5–1.5 on y = 0. Anchors at (0.2, 0.2, 2.5), (8.8, 0.2, 2.5), (8.8, 6.8, 2.5), (0.2, 6.8, 2.5).
- `presence`: `{"enter_s": 4, "leave_s": 3, "leave_margin_m": 0.5}`; `alignment`: `{}`.
- Booth text (category, description, demos, offer) follows the spec's table, in the shape of the existing `booths.json` (`name, category, category_label, description, offer`) plus `demos: ["10:30", "13:00", "15:30"]`-style times.

- [ ] **Step 4: Implement `load_venue`** in `backend/demo_venue.py`. The island's area is the ring, so `Booth.area` for it is the outer rect, and presence code must treat points inside the table as outside the area (use `table.contains`).

- [ ] **Step 5: Run the tests to verify they pass**, then the full suite: `.venv\Scripts\python.exe -m pytest -q`. Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add venues/ backend/demo_venue.py tests/test_demo_venue.py
git commit -m "Add the 9 x 7 m classroom tech expo venue and its loader"
```

### Task 2: Booth presence tracker

**Files:**
- Create: `backend/presence.py`
- Test: `tests/test_presence.py`

**Interfaces:**
- Consumes: `DemoVenue`, `Booth`, `PresenceRules` (Task 1).
- Produces: `PresenceTracker(venue: DemoVenue)` with:
  - `update(tag: str, kind: str, x: float | None, y: float | None, t: float) -> list[PresenceEvent]`. `x = None` means no fix: it doesn't count as inside, and the leave timer runs.
  - `at_booth(tag) -> str | None`
  - `visits() -> list[Visit]`
  - `has_visited(tag, booth_id) -> bool` (a visit in progress counts)
  - `reset()`

  `PresenceEvent(kind: Literal["arrive", "leave"], tag, booth_id, t)`. `Visit(tag, kind, booth_id, start: float, end: float | None)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_arrives_after_4_s_inside_the_strip():        # updates at 5 Hz at a point inside EdgeMind's area
    # no "arrive" before t0+4.0, exactly one at the first update >= t0+4.0, at_booth == "edgemind"
def test_leaves_only_after_3_s_more_than_0_5_m_outside():
    # 0.3 m outside for 10 s -> still at the booth; 1.0 m outside: "leave" at the first update >= 3.0 s later
def test_noise_between_two_booths_does_not_flicker():  # alternate inside RoboForge / 0.4 m outside, 60 s
    # exactly one arrive and zero leave events
def test_deepest_area_wins_when_in_two():              # build a test venue with two overlapping areas
def test_no_fix_counts_as_outside_for_leaving():
def test_has_visited_includes_visit_in_progress_and_after_leaving():
def test_point_on_island_table_is_not_in_the_island_area():
```

- [ ] **Step 2: Run them**: `.venv\Scripts\python.exe -m pytest tests/test_presence.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement `PresenceTracker`.** Keep one state per tag: candidate booth and when it entered, current booth, and when the tag first went outside the leave margin. "Depth" is the distance from the point to the nearest edge of the area.
- [ ] **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git add backend/presence.py tests/test_presence.py && git commit -m "Add booth presence tracking with hysteresis"`

### Task 3: Positions hub (input, freshness, modes, per-mode store, reset)

**Files:**
- Create: `backend/attendee.py` (hub), `backend/attendee_store.py` (per-mode files)
- Test: `tests/test_attendee_hub.py`

**Interfaces:**
- Consumes: `load_venue`, `PresenceTracker`.
- Produces:
  - `IngestMessage` (pydantic, `extra="forbid"`): `source: str` (1–64 chars), `kind: Literal["actual", "simulated", "truth"]`, `positions: list[Pos]` (max 500). `Pos` is `tag: str` (1–32), `x: float`, `y: float` (finite, −50..50), `t: float | None`, `quality: float | None` (0..1).
  - `DemoHub(venue, root: Path)` with:
    - `mode: Literal["simulation", "realtime"]`
    - `sources: dict` (`actual: bool`, `simulated: bool`; defaults True/False)
    - `auto_reset: bool`
    - `follow: str | None`
    - `ingest(msg: IngestMessage, arrival: float) -> None`
    - `set_mode(mode)`
    - `set_sources(actual: bool, simulated: bool)`, which raises `ValueError` if both are False
    - `reset()`: current mode only
    - `fixes(now) -> dict[tag, Fix]`, where `Fix(tag, kind, x, y, age)`
    - `tick(now) -> list[PresenceEvent]`: runs presence on the fixes and stores visits
    - `snapshot(now) -> dict`
    - `source_status(now) -> list[dict]`
  - `ModeStore(dir: Path)` with:
    - `add_visit(Visit)`, `visits()`
    - `add_review(...)`, `reviews()`, `add_photo(...)`, `photos()`, `photo_path(id)`
    - `hide(item_id)`
    - `clear()`

    It writes append-only JSONL files (`visits.jsonl`, `reviews.jsonl`, `photos.jsonl`, `hidden.jsonl`) plus `photos/`.
- Snapshot keys (later tasks rely on these): `mode, sources, auto_reset, follow, tags: [{tag, kind, x, y, age, booth}], truth: [{tag, x, y}], booths: [{id, people, visits, stars_avg, stars_n}], events: [{kind, tag, booth_id, t}]` (since the last snapshot), `feed: [...]` (latest 30 reviews and photos, hidden excluded), `sources_status, sim: {status, reason, people}, heat: {...}` (Task 5).

- [ ] **Step 1: Write the failing tests**

```python
def test_only_fresh_positions_count(hub):        # ingest at arrival 100.0; fixes(100.9) has it, fixes(101.1) not
def test_bad_sender_clock_uses_arrival(hub):     # t = arrival - 7200 -> fix age measured from arrival, still fresh
def test_simulation_mode_ignores_actual(hub):    # mode simulation: actual input -> no tag, but source_status lists it with used=False
def test_realtime_sources_toggle(hub):           # realtime, actual only: simulated ignored; both on: both present, kinds kept
def test_both_sources_off_is_rejected(hub):      # pytest.raises(ValueError)
def test_alignment_applied_per_source(hub_with_alignment)
def test_modes_keep_separate_files(hub):         # visit in simulation, switch, realtime store empty, switch back -> still there
def test_reset_clears_only_current_mode(hub):    # files + trails + test tags gone for current mode, other mode untouched
def test_auto_reset_on_switch(hub):              # auto_reset True: set_mode("realtime") clears realtime before use
def test_invalid_message_rejected():             # NaN, 501 positions, kind "ghost" -> pydantic ValidationError
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement `ModeStore` and `DemoHub`.**
  - Mode routing, as in the spec §7.2: Simulation uses `simulated` and `truth` input. Real-time uses `actual` if `sources.actual` is on, and `simulated`/`truth` if `sources.simulated` is on.
  - Unused input still updates `source_status` (`{source, kind, last_age, used}`).
  - The root comes from `LOCUSCONNECT_ATTENDEE_DIR`, defaulting to `ROOT / "data" / "attendee"`.
- [ ] **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git commit -m "Add the attendee positions hub with per-mode storage and reset"` (adding the files listed above).

### Task 4: Visit-gated reviews and photos

**Files:**
- Modify: `backend/attendee.py`, `backend/attendee_store.py`
- Test: `tests/test_attendee_reviews.py`

**Interfaces:**
- Produces, on `DemoHub`:
  - `review(tag, booth_id, stars: int, text: str) -> dict`
  - `photo(tag, booth_id, jpeg: bytes) -> dict`
  - `hide(item_id) -> None`

  These raise `NotVisited` (→ 409), `ValueError` (→ 422) and `PhotoTooLarge` (→ 413). Feed items: `{id, type: "review"|"photo", tag, kind, booth_id, t, stars?, text?, url?}`, with `url = "/api/demo/photo/<id>"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_review_requires_a_visit_in_this_mode(hub)      # no visit -> NotVisited; visit in simulation, switch to realtime -> NotVisited
def test_review_during_visit_in_progress_is_accepted(hub)
def test_review_limits(hub)                             # stars 0 or 6 -> ValueError; 281 chars -> ValueError; 280 ok
def test_photo_must_be_jpeg_under_2_mb(hub)             # b"\x89PNG..." -> ValueError; 2*1024*1024+1 bytes -> PhotoTooLarge
def test_hidden_items_leave_feed_and_averages(hub)
def test_booth_average_stars(hub)                       # reviews 4 and 5 -> stars_avg 4.5, stars_n 2
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** A JPEG starts with `b"\xff\xd8\xff"`. Photo ids are `uuid4().hex`. Review text is stored as given; the frontend escapes it.
- [ ] **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git commit -m "Accept reviews and photos only from booth visitors"`

### Task 5: Heatmaps and trails

**Files:**
- Create: `backend/heatmap.py`
- Modify: `backend/attendee.py` (feed fixes into it; add `heat` to the snapshot; `clear_trails()`)
- Test: `tests/test_heatmap.py`

**Interfaces:**
- Produces:
  - `TrailMap(width, depth, cell=0.25, keep_s=1800)` with `add(tag, x, y, dt)`, `grid(tag) -> list[list[float]]` (seconds per cell) and `path(tag) -> list[[x, y, t]]` (thinned to ≤ 1 point per 0.5 s).
  - `crowd_grid(fixes, width, depth, cell=0.5) -> list[list[float]]` (persons/m²).
  - Snapshot `heat`: `{"followed": {"tag", "cell": 0.25, "grid", "path"} | None, "crowd": {"cell": 0.5, "grid"}}`. The followed grid is sent in full at most once per second; it's small: 36 × 28 cells.
  - `DemoHub.set_follow(tag)` and `DemoHub.clear_trails()`.

- [ ] **Step 1: Write the failing tests**

```python
def test_dwell_accumulates_time_in_the_right_cell()   # 10 s at (1.1, 1.1) -> grid[4][4] == pytest.approx(10.0)
def test_trail_forgets_after_30_min()
def test_crowd_grid_density()                          # 2 fixes in one 0.5 m cell -> 8.0 persons/m2
def test_no_fix_adds_nothing()
def test_snapshot_heat_follows_followed_tag(hub)
```

- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git commit -m "Add followed-person heatmap, trail and crowd density"`

### Task 6: HTTP and WebSocket API

**Files:**
- Create: `backend/attendee_api.py` with `register(application: FastAPI, hub: DemoHub, sim: "SimProcess | None") -> None` (sim is wired in Task 8)
- Modify: `backend/app.py`:
  - `create_app(evaluation_dir=None, attendee_dir=None)` builds the hub and calls `register`;
  - add a 4 Hz `demo_producer` task to `lifespan`;
  - register before the static mount.
- Test: `tests/test_attendee_api.py`

**Interfaces (exact routes):**
- `GET /api/demo/venue` returns the venue as JSON: room, door, obstacles, booths with text, areas, anchors.
- `POST /api/positions/ingest` takes an `IngestMessage` and returns `{"accepted": n}`. Errors are 422.
- `WS /ws/positions/ingest`: each text frame is an `IngestMessage`. A bad frame gets `{"error": ...}` back and the socket stays open. The server may send commands down this socket: `{"cmd": "place", "tag", "x", "y"}`, `{"cmd": "reset"}` and `{"cmd": "people", "n"}`.
- `WS /ws/demo` pushes `hub.snapshot()` at 4 Hz.
- `POST /api/demo/control` takes `{"action": ...}` with one of these:
  - `"mode", "mode"`
  - `"sources", "actual", "simulated"`
  - `"follow", "tag"`
  - `"reset"`
  - `"auto_reset", "on"`
  - `"people", "n"` (1–60)
  - `"place", "tag", "x", "y", "dragging": bool`
  - `"clear_trails"`
  - `"hide", "id"`
- `POST /api/demo/review` takes `{tag, booth_id, stars, text}`. `POST /api/demo/photo` takes `{tag, booth_id, jpeg_base64}`. `GET /api/demo/photo/{id}` serves `image/jpeg`.
- Tests use `create_app(evaluation_dir=tmp, attendee_dir=tmp_path)` with `TestClient`.

- [ ] **Step 1: Write the failing tests**

```python
def test_ingest_http_then_snapshot_has_tag(client)
def test_ingest_ws_bad_frame_keeps_socket_open(client)        # send NaN frame -> {"error"}; then a good frame -> accepted
def test_demo_ws_streams_snapshots(client)                    # two frames received, keys as in Task 3
def test_two_phones_same_tag_same_state(client)              # two /ws/demo clients, same booth in tags[]; one visit only
def test_reconnect_mid_visit_no_duplicate_visit(client)
def test_review_409_without_visit_and_200_after(client)
def test_photo_roundtrip_and_413(client)
def test_control_validation(client)                            # people 0 / 61 -> 422; sources both off -> 422
def test_existing_routes_untouched(client)                     # /api/health, /api/state still 200
```

- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git commit -m "Expose the attendee hub over HTTP and WebSocket"`

### Task 7: Live crowd simulator

**Files:**
- Create: `scripts/live_sim.py` (CLI + loop), `backend/live_crowd.py` (JuPedSim crowd), `backend/uwb_model.py` (UWB error)
- Create: `requirements-sim.txt` (`jupedsim==1.4.3`)
- Test: `tests/test_live_sim.py`, skipped with `pytest.importorskip("jupedsim")` except for the UWB tests

**Interfaces:**
- Produces:
  - `UwbModel(anchors, sigma=0.15, nlos_prob_per_body=0.08, nlos_sigma=0.6, dropout=0.03, delay=(0.05, 0.30), rate_hz=5, seed=None)` with `measure(tag, x, y, t, bodies_between: int) -> Reading | None`. `Reading(tag, x, y, t_measured, t_arrive)`. Pure Python (`random`), so it's testable without numpy.
  - `LiveCrowd(venue, people=25, seed=None)` with:
    - `step(dt: float) -> list[tuple[str, float, float]]`: exact positions of people in the room;
    - `place(tag, x, y)`;
    - `set_people(n)`;
    - `reset()`.

    Behaviour (spec §7.3): people enter at the door and visit 2–5 booths, weighted by a per-booth popularity in `booths.json` (default 1.0) times a random interest. They stay 20–120 s at each, standing inside the presence strip, then leave by the door. Arrivals keep the count near `people`. Tag ids are `S001…`. Walkable area = room minus obstacles, via JuPedSim `CollisionFreeSpeedModel`. Model and parameters are left to the builder.
  - `scripts/live_sim.py --url ws://127.0.0.1:8000/ws/positions/ingest --people 25 [--seed S] [--dry-run SECONDS]`:
    - runs in real time;
    - sends `kind: "simulated"` readings (source `live-sim`) and `kind: "truth"` exact positions every 0.2 s;
    - obeys `place`, `reset` and `people` commands from the socket;
    - posts canned reviews (stars 3–5, from a list of 12 short texts) for about 30 % of finished visits, through `POST /api/demo/review`;
    - with `--dry-run` it prints JSON lines instead of connecting.

- [ ] **Step 1: Write the failing tests**

```python
def test_uwb_noise_and_delay_statistics()     # 5000 readings, no bodies: |err| median 0.15*1.1774 +- 20 %, delays in [0.05, 0.30]
def test_uwb_bodies_increase_error()
def test_uwb_dropout_rate()                   # about 3 % None, +- 1 %
def test_crowd_stays_walkable():              # 60 s at dt 0.2: every position inside room, none inside a table/desk
def test_crowd_visits_booths():               # within 300 s simulated, >= 60 % of people have stood >= 20 s in some presence area
def test_place_moves_the_agent()
def test_dry_run_cli_outputs_messages()       # subprocess --dry-run 2 -> lines parse as IngestMessage
```

- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Install `requirements-sim.txt` into `.venv` and implement.** **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git commit -m "Add the live JuPedSim crowd simulator with a UWB error model"`

### Task 8: Simulator process control in the fog node

**Files:**
- Create: `backend/sim_process.py`
- Modify: `backend/attendee_api.py` (pass `sim`), `backend/app.py` (create `SimProcess`, stop it in `lifespan` shutdown), `start_windows.bat` (install `requirements-sim.txt` too; optional `set LOCUSCONNECT_HOST=0.0.0.0` line, commented out, for phones on the LAN)
- Test: `tests/test_sim_process.py`

**Interfaces:**
- Produces: `SimProcess(url: str, cmd: list[str] | None = None)` with `start(people)`, `stop()`, `restart(people)`, `status() -> {"status": "running" | "stopped" | "missing", "reason": str, "people": int}`.
  - The default command is `[sys.executable, "scripts/live_sim.py", ...]`. `LOCUSCONNECT_SIM_CMD` overrides it, which tests use.
  - `"missing"` means `importlib.util.find_spec("jupedsim")` is None; the reason is then `"Install requirements-sim.txt"`.
- The hub wiring:
  - the simulator should run when mode is simulation, or when realtime has `sources.simulated` on;
  - `reset()` sends the `reset` command;
  - `people` restarts it with the new count;
  - a crashed child shows `stopped` and its exit code in `reason`;
  - `control {"action": "sim_restart"}` restarts it.

- [ ] **Step 1: Write the failing tests**

```python
def test_starts_and_stops_with_mode(fake_sim_cmd)          # fake = python -c "import time; time.sleep(60)"
def test_crash_reported(fake_sim_cmd_exit_3)                # status stopped, reason contains "3"
def test_missing_jupedsim_reported(monkeypatch)             # find_spec -> None: status "missing"
def test_realtime_actual_works_without_simulator(client)
```

- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run the tests and the full suite.** Expected: pass.
- [ ] **Step 5: Commit**: `git commit -m "Start and stop the live simulator from the fog node"`

### Task 9: Attendee Demo page: shell and monitor

**Files:**
- Create: `dist/demo.js`, `dist/demo.css`
- Modify:
  - `dist/index.html`:
    - load the new script and stylesheet;
    - add a nav link `#demo` "Attendee Demo" under *DURING THE EVENT*;
    - add `<section id="page-demo" class="page" hidden>` with `#demo-root`.
  - `dist/app.js`: add `demo: 'Attendee Demo'` to `pages`.

**Interfaces:**
- Consumes: `/api/demo/venue`, `WS /ws/demo`, `POST /api/demo/control`.
- Produces: `window.LocusDemo = { venue, onSnapshot(fn), control(action, body) }`, so `phone.js` (Task 10) reuses one socket on the dashboard page.

Contents (spec §7.8):
- **Top bar:** Simulation | Real-time switch. In Real-time, the Actual and Simulated checkboxes. Source status. Simulator status with a Restart button. People count (1–60). **Reset**, with a confirm dialog, and an **Auto-reset** checkbox, and a **Clear trails** button.
- **Monitor map (SVG):**
  - room, door, desk, tables with booth names, presence strips (faint), anchors;
  - tags: actual solid, simulated hollow, the followed one ringed;
  - optional truth overlay;
  - Heatmap toggle: Followed person / Crowd / Off.
  - Dragging the followed person sends `place` with `dragging: true`, and `dragging: false` on release.
- **Lower row:** a booth table (people now, visits, ★ average) and a live feed (visits, reviews, photo thumbnails, a Hide button on each).
- **Layout:**
  - ≥ 1200 px wide: phone column (≈ 9:19.5 frame, height-fitted) plus the monitor;
  - 900–1199 px, or height ≤ 800: the lower row turns into tabs;
  - < 900 px or portrait: stacked, phone first.

- [ ] **Step 1: Implement the page**, following the patterns in `dist/venue.js` for SVG drawing and `esc()` for every user text.
- [ ] **Step 2: Check it manually.** Start the server and open `#demo` in Simulation. Expected: the crowd moves, the switch changes mode, Reset clears the feed and restarts the crowd, and there are no console errors. The automated check comes in Task 11.
- [ ] **Step 3: Run the full suite** (no regressions), then commit: `git commit -m "Add the Attendee Demo page with the organizer monitor"`

### Task 10: Phone view (embedded and stand-alone)

**Files:**
- Create: `dist/phone.js` (a component: `mountPhone(container, {standalone: bool, tag?: string})`), `dist/phone.css`, `dist/phone.html` (stand-alone), `dist/vendor/qrcode.js` (a vendored MIT QR generator, with its license header)
- Modify: `dist/demo.js` (mount the phone in its column; show a QR code with `http://<LAN-IP>:8000/phone.html?tag=<followed>` when the server is bound to the LAN), `backend/attendee_api.py` (`GET /api/demo/lan` returns `{host, port, lan: bool}`)

Behaviour (spec §7.5, §7.7, §7.8):
- **Header:** mode badge, plus "Simulated person" when the followed tag is simulated. The stand-alone page opens its own `/ws/demo` and offers a tag picker when there's no `?tag=`.
- **Map tab:** you-are-here dot, booths, and a "Near you" list sorted by distance.
- **Booth card:** opens on an `arrive` event for the phone's tag, with a "You're at …" banner, and folds on `leave`. Tapping a booth also opens it, marked "Not visited yet" when that's true. The card shows the description, demo times, offer, ★ average, reviews, photos, **Rate & review** (stars + text ≤ 280) and **Add photo**.
- **Add photo:** `<input type="file" accept="image/*" capture="environment">`. The photo is drawn to a canvas with its longest side ≤ 1600 px, exported with `toBlob('image/jpeg', 0.85)` (quality 0.7 if it's still > 2 MB), then base64-encoded and POSTed.
- A 409 shows "Visit this booth first". A 413 shows "Photo too large".
- **My visits tab:** this tag's visits in the current mode.

- [ ] **Step 1: Implement.** **Step 2: Check it manually** in a 390 × 844 browser window and on a real phone over the LAN if one is available: walk (or drag) to EdgeMind AI, the card opens, a review and a photo appear on the monitor feed.
- [ ] **Step 3: Run the full suite**, then commit: `git commit -m "Add the attendee phone view, stand-alone page and QR link"`

### Task 11: Browser checks for the demo

**Files:**
- Create: `checks/verify-demo.py`, following the style of `checks/verify-browser.py`: a Playwright script with a `--base-url` argument that writes a JSON report and screenshots to `verification/demo/`.

Checks:
- For each viewport (1920×1080, 1280×800, 1024×768, 390×844):
  - `document.documentElement.scrollWidth <= innerWidth` (no horizontal overflow);
  - no `pageerror`;
  - the phone frame and the monitor map are visible;
  - a screenshot is saved.
- **Simulation:** within 30 s at least 5 hollow tags are on the map, and a feed item appears within 120 s.
- **Review flow:** in Real-time with Actual on, POST a test tag standing in EdgeMind's strip for 5 s. Its card opens on the phone, a review submits, and the review appears in the monitor feed.
- **Reset:** the feed empties and the other mode's feed is unchanged.

- [ ] **Step 1: Write the script.** **Step 2: Run it** against a server started with `LOCUSCONNECT_ATTENDEE_DIR` pointing at an empty temp folder: `.venv\Scripts\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8000`. Expected: all groups pass, report written.
- [ ] **Step 3: Commit**: `git commit -m "Add browser checks for the attendee demo"`

## Phase 2: Real-time

### Task 12: Real-time source controls, alignment and the position-input doc

**Files:**
- Modify: `dist/demo.js` (enable the Actual/Simulated toggles and the per-source status list: name, kind, last message age, used or not)
- Create: `docs/POSITION_INPUT.md`. For whoever writes the UWB adapter: the message format, both endpoints, units and axes, the freshness rule, the clock rule, alignment and how to measure it (put a tag on two known spots), the error responses, and an example in Python and in curl.
- Test: `tests/test_attendee_hub.py` (alignment through the API: venue file with `alignment: {"uwb-kit-1": {"dx": 1, ...}}`)

- [ ] **Step 1: Write the failing alignment-through-API test. Step 2: run it (FAIL). Step 3: Implement. Step 4: Run the tests and the full suite (PASS).**
- [ ] **Step 5: Commit**: `git commit -m "Real-time source toggles, alignment and the position input guide"`

### Task 13: Test tag (monitor, phone, script)

**Files:**
- Modify: `dist/demo.js` (**Add test tag** button. The tag is `TEST1`, `TEST2`, …, drawn solid. Drag it with the mouse or touch, or move it with the arrow keys at 1.2 m/s. While a tag exists, its position is sent every 0.2 s with Gaussian noise σ 0.10 m, as `{source: "test", kind: "actual"}`.)
- Modify: `dist/phone.js` (in Real-time, "Move me" mode: drag your own dot on the phone map, sent the same way)
- Create: `scripts/send_positions.py`:
  - `--url http://127.0.0.1:8000`, `--tag T01`;
  - either `--csv FILE` (columns `t,x,y`, replayed at real speed) or `--walk` (a built-in loop past every booth, stopping 8 s at each);
  - `--source script --kind actual`.
- Test: `tests/test_send_positions.py` (the walk visits all 7 presence areas; CSV parsing; message shape validates as `IngestMessage`)

- [ ] **Step 1: Write the failing tests. Step 2: run them (FAIL). Step 3: Implement. Step 4: Run the tests and the full suite (PASS), and re-run `checks/verify-demo.py`.**
- [ ] **Step 5: Commit**: `git commit -m "Add the test tag and a position sender script"`

### Task 14: README and final verification

**Files:**
- Modify: `README.md`. Add "Attendee Demo" to the pages table, a short section on Simulation / Real-time, Reset, the stand-alone phone page and the LAN option, and links to `docs/POSITION_INPUT.md` and the spec. Update the test count to the real number.

- [ ] **Step 1: Edit the README.**
- [ ] **Step 2: Run the full suite and the checks.** Run `.venv\Scripts\python.exe -m pytest -q` and expect all to pass. Then run `checks/verify-browser.py` (Basith's, against an empty evaluation dir) and `checks/verify-demo.py`, and expect all groups to pass.
- [ ] **Step 3: Commit**: `git commit -m "Document the attendee demo"`
