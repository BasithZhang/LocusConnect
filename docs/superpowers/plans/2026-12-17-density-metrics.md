# Crowd Density Methods, Alerts and Metrics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add five selectable crowd-density methods (Grid, DBSCAN, KDE, Voronoi, k-NN) with hotspot alerts to the Live demo. Score them and two grid baselines on the same simulated runs against one shared reference, with UWB noise On and Off side by side. Publish the result as `evaluation/density_methods.json`, a marked README block and a read-only "Density methods" page in the Research lab.

**Architecture:** Five new pure-Python backend modules, all without numpy or jupedsim:
- `density_geom.py`: geometry and the bucket index.
- `density.py`: the methods. Each is `Method.analyze(points, threshold) -> Result`.
- `density_alerts.py`: hotspot tracking, alert timing and episodes.
- `density_score.py`: the shared reference and the scorer.

`DemoHub` runs the chosen method on every fresh position each tick. It tracks alerts per mode and adds a `density` key to the snapshot. `dist/demo.js` draws the method's field, the alert outlines and the Live feed items. `scripts/density_compare.py` runs the natural crowd headless. One crowd run per seed feeds two UWB models, noise On and noise Off. The script scores all seven methods and writes the JSON and the README block. `dist/density-methods.js` renders the JSON.

**Tech Stack:** Python 3.13, FastAPI, pytest 8.4, Playwright 1.62 (its own Chromium), jupedsim 1.4.3 (compare script only), and plain HTML/CSS/JS in `dist/`.

**Spec:** `docs/superpowers/specs/2026-12-17-density-metrics-design.md` (binding). Also `docs/superpowers/specs/2026-12-17-demo-package-design.md` §3a (intuitive UI and noise everywhere) for every control and page this plan adds.

## Global Constraints

- **Methods and defaults**, verbatim from spec §2:
  - Grid: cell 0.5 m. A hotspot is a cell at or above the threshold with at least 2 people.
  - DBSCAN: eps 1.0 m, min_people 3. Density = group size ÷ the area of the group's hull buffered by 0.5 m.
  - KDE: a Gaussian per person, σ 0.7 m, cut at 3σ. The field integrates to the people count.
  - Voronoi: each person's cell, clipped to the room, minus tables, within a 2 m radius. Density = 1 ÷ cell area.
  - k-NN: k ÷ (π r²), with k = 4.
  - KDE, Voronoi and k-NN hotspots are connected regions above the threshold with at least 2 people inside.
  - **Grid** is the default.
- **Baselines:**
  - "Lab grid": Basith's rule, 1 m cells at 5 people per m² (`backend/model.py`).
  - "Grid 1 m": the same cells at the demo threshold.
- **Alerts:**
  - Threshold 2 people/m², adjustable 1–6.
  - A hotspot alerts after 2 s above the threshold and clears after 3 s below. Hotspots are matched frame to frame within 1.5 m.
  - Outline label "6 people · 3.0 /m²". Feed item "Crowded near <booth>", naming the nearest booth.
  - Alerts work in both modes and count every fresh position.
  - Method and threshold are global, like Noise. They return to Grid / 2 at Reset and on restart.
- **Reference:** for each person, the number of people within 1.0 m (the person included, see Decisions) divided by π·1² m². A reference hotspot is a connected group of people at or above the threshold for at least 2 s.
- **Runs:**
  - Crowd sizes 20, 40 and 60, with 5 seeds each and 10 minutes of event time each.
  - Noise **On** and **Off**, with **every score reported for both, side by side**.
  - `--quick` runs 1 seed for 2 minutes.
  - Every score is reported as mean ± sd over seeds, per crowd size.
- **Budget:** at most 20 ms per frame for 60 people, for **every** method, enforced by a test.
- **Imports:** `backend/` never imports numpy or jupedsim. The exceptions are `live_crowd.py` and the files plan 2 marks sim-only: `live_crowd_classic.py` and `crowd_models.py`. No new dependency. `scripts/density_compare.py` may use the simulator environment.
- **Text:** README verdicts are worded "on these simulated runs" and make no claim beyond them. README edits stay between `<!-- density-methods:start -->` and `<!-- density-methods:end -->`.
- **UI (§3a):**
  - Every new control has a visible label and a `title`.
  - DBSCAN, KDE, Voronoi and k-NN get plain one-sentence glossary text.
  - The new page has a dismissible how-to hint.
  - Every empty state says what to do next.
  - The existing UWB noise switch stays the way it is.
- **Pinned behaviour:** `backend/heatmap.py` `crowd_grid` and `heat.crowd` in the snapshot do not change (`tests/test_heatmap.py`).
- **Every task ends green:** `.venv/Scripts/python.exe -m pytest -q` passes. Tasks that touch `dist/` also pass `checks/verify-demo.py`.
- **Working alongside others:** before each task run `git pull --rebase` if a remote is set, otherwise `git status`. Never overwrite another agent's uncommitted files.
- **Commits:** every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Coincident fixes.** Two tags at exactly the same point can come from two test tags, a drag, or noise Off. Every method must return finite densities and must not raise. Voronoi has no bisector for such a pair, k-NN gets r = 0, and DBSCAN gets a degenerate hull. Test in Task 3: `test_coincident_points_are_finite`.
2. **Fixes outside the room or inside a table.** UWB noise produces both, and ingest accepts −50..50 m. Points outside the room are dropped. Points inside a table are kept as people, but table cells hold no field. Nothing raises. Tests in Task 2 and Task 3: `test_points_outside_room_or_in_tables_never_crash`.
3. **Threshold values sent to the control.**
   - The API: an integer threshold such as `3` is accepted. A bool, a string, NaN, `0.5` or `7` gets a 422. Test in Task 6: `test_density_control_validation`.
   - The UI: after a 422 the inputs go back to the server's values and say why. Test in Task 7: `test_rejected_threshold_reverts`.
4. **Changing method or threshold during an alert.** This clears the tracks without a stale "clear" event and without a duplicate alert. Each mode keeps its own alerts. Test in Task 6: `test_method_change_clears_alerts_without_events`.
5. **Nulls in the JSON.** The Density methods page gets `null` scores, for example F1 at 20 people when there was no reference crowding, or robustness when F1 Off is 0. It shows "—", never `NaN` or `null`, and raises no page error. Test in Task 9: `test_density_page_renders_nulls_as_dash`.

---

## How to run things (referenced by every task)

Run everything from the repo root: `C:/Users/USER/Documents/School Stuff/AY 2026-2027, 1st Sem/Fog Computing/LocusConnect-attendee-demo`.

- **Full suite:** `.venv/Scripts/python.exe -m pytest -q`. Expected: no `failed` and no `error`. The skip count stays as it was before the task.
- **verify-demo**, for Tasks 7, 9 and 10. Use port **8022**, because 8014–8016 and 8021 belong to other work. In PowerShell:

  ```powershell
  $dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid()); New-Item -ItemType Directory $dir | Out-Null
  $env:LOCUSCONNECT_PORT = "8022"; $env:LOCUSCONNECT_ATTENDEE_DIR = $dir
  $srv = Start-Process .venv\Scripts\python.exe -ArgumentList "-m","uvicorn","backend.app:app","--host","127.0.0.1","--port","8022" -PassThru -NoNewWindow
  Start-Sleep 6
  .venv\Scripts\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8022; $code = $LASTEXITCODE
  Stop-Process -Id $srv.Id; $code
  ```

  Expected: the last line prints `0`. Commit the refreshed `verification/demo/` with the task.
- **Commit** (bash):

  ```bash
  git add <files> && git commit -F - <<'EOF'
  <message>

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  EOF
  ```

## Decisions where the spec leaves a choice

These are binding for every task.

- **Reference counting.** "People within 1.0 m" includes the person, and the 1.0 m bound is inclusive (+1e-9). So 2 /m² needs 7 people within 1 m. Reference groups link people within 1.0 m of each other. There is no minimum group size.
- **Raster and density at a point.**
  - KDE, Voronoi and k-NN rasterise at `FIELD_CELL = 0.25` m. DBSCAN paints the same raster. Grid uses its own cell.
  - `Result.density_at(x, y)` is the value of the raster cell holding (x, y), or 0 outside the room.
  - The compare script's density error uses `density_at` at each person's **true** position.
- **Points.**
  - Points outside `[0, width] × [0, depth]` are dropped, as `crowd_grid` does.
  - Points inside a table or the desk are kept.
  - A raster cell whose centre lies inside an obstacle holds 0 and never joins a region.
- **Hotspot values.**
  - `people` is the number of points inside the hotspot, and `(x, y)` is their mean.
  - For regions, `density` is the mean field over the region's cells, and the outline is the convex hull of the region's cell corners.
  - Regions are 8-connected.
  - For Grid, the outline is the cell rectangle.
  - For DBSCAN, the outline is the buffered hull, clipped to the room.
- **Alert episodes.**
  - An alert episode is active from its alert time until its clear time.
  - A reference episode is a track of reference hotspots: 2 s to start, 0 s to clear (`AlertTracker(on_s=2.0, off_s=0.0)`). It is active from its first frame (`onset`).
  - An alert matches a reference when, at some frame where both are active, their centroids are within 1.5 m.
  - Delay = max(0, the earliest matching alert's start − the reference onset).
- **Undefined scores.**
  - Precision is `None` when there are no alerts. Recall is `None` when there are no reference hotspots.
  - F1 is `None` when both are empty, and 0.0 when exactly one is empty.
  - Robustness is `None` when either F1 is `None` or F1 Off is 0.
  - mean ± sd skips `None`. sd is the sample sd, or 0.0 when n = 1.
- **Paired conditions.** Each (size, seed) is one crowd run measured by two `UwbModel`s: noise On (seed + 1) and noise Off (`exact = True`). The evaluation frame is 0.2 s, the UWB send grid; the hub runs at 0.25 s. The methods see fresh fixes (≤ `FRESH_S` = 1.0 s), as the hub does.
- **Lab grid.** It alerts at its own 5 /m² (5 people per 1 m cell). Like every method, it is scored against the shared 2 /m² reference.
- **`--quick`.**
  - It sets seeds 1 and minutes 2.
  - Without `--out` it prints the JSON to stdout, and it writes the README only when `--readme` is given. A CI quick run therefore never overwrites the committed results.
  - The suite's test runs `--quick --sizes 20 --jobs 1`, to keep the suite fast. Task 10 runs the full `--quick` once from the command line.
- **Budget test.** It asserts the **median** of 25 frames at 60 people ≤ 20 ms per method, so a GC pause cannot fail it. The compare script reports median and p95.
- **UI.**
  - Alert outlines show in every heatmap mode, because they are a safety signal.
  - The feed shows alert items only. Clears remove the outline but add no feed item.
  - The Density methods page shows On and Off side by side and has **no** noise switch. It shows no positions, like Experiments in the package spec's noise table.
- **Spec values kept as given.**
  - KDE at σ 0.7 peaks at about 1.9 /m² for a tight group of 6, so it needs about 7 packed people to reach 2 /m².
  - Grid's 0.5 m cell flags any two people in one cell (8 /m²).
  - Both are left to the comparison to expose.

## File Structure

| File | Responsibility |
|---|---|
| `backend/density_geom.py` (new, pure) | `Room`, `Buckets`, convex hull, polygon area and clipping, disc, buffered hull, free area |
| `backend/density.py` (new, pure) | `Hotspot`, `Result`, the 7 methods, `make_method`, labels and defaults, region detection |
| `backend/density_alerts.py` (new, pure) | `AlertTracker`, `Track`, `AlertEvent`, `Episode` |
| `backend/density_score.py` (new, pure) | Reference density and hotspots, episode matching, `score_run`, `robustness`, `mean_sd` |
| `backend/attendee.py` (modify) | Density settings, per-mode tracker, `density` snapshot key, Reset, `nearest_booth` |
| `backend/attendee_api.py` (modify) | `density` control action; `settings()` includes density |
| `backend/app.py` (modify) | `GET /api/density-methods` |
| `scripts/density_compare.py` (new, sim env) | Headless paired runs, scoring, aggregation, verdicts, JSON, README block |
| `evaluation/density_methods.json` (new, generated) | Results |
| `dist/demo.js`, `dist/demo.css` (modify) | Method picker, Alert-at input, field rendering, outlines, Density side block, feed items |
| `dist/density-methods.js` (new) | Research lab page: size picker, On/Off table, F1 chart, verdicts, empty state |
| `dist/index.html`, `dist/app.js`, `dist/workspaces.js`, `dist/ui-help.js`, `dist/styles.css` (modify) | Register the page; glossary, hints and tooltips |
| `checks/verify-demo.py` (modify) | Groups `density method picker` and `density alert` |
| `README.md` (marked block), `docs/INVENTORY.md` (rows) | Docs |
| Tests (new): `tests/test_density_geom.py`, `test_density_methods.py`, `test_density_budget.py`, `test_density_alerts.py`, `test_density_score.py`, `test_density_hub.py`, `test_density_api.py`, `test_density_ui.py`, `test_density_compare.py`. Tests (modify): `test_fog_imports.py`, `test_parts_ui.py`, `test_ui_help.py` | Tests |

Shared test point sets go in `tests/density_sets.py`, imported as `from density_sets import ...`, the same way as `data_marks`:
- `CLUSTER6`: `[(6.6,1.6),(6.75,1.6),(6.9,1.6),(6.6,1.9),(6.75,1.9),(6.9,1.9)]`, centre (6.75, 1.75). All six lie in Grid cell (13, 3).
- `TWO`: two 4 × 4 lattices at 0.4 m spacing, centred at `A = (6.6, 1.8)` and `B = (2.2, 5.0)`, 32 people.
- `ONE`: `[(2.0, 1.5)]`.
- `RF6`: `[(1.2,5.3),(1.3,5.3),(1.4,5.3),(1.2,5.45),(1.3,5.45),(1.4,5.45)]`. All six lie in RoboForge's presence strip and in one Grid cell (2, 10). The hub, UI and verify-demo tests use it.
- `EMPTY`: `[]`.
- `room()`: `Room.from_venue(load_venue())`.

None of the points of `CLUSTER6` or `TWO` lie in an obstacle.

---

### Task 1: Geometry and the bucket index

**Files:**
- Create: `backend/density_geom.py`, `tests/test_density_geom.py`, `tests/density_sets.py`
- Modify: `tests/test_fog_imports.py` (add `backend.density_geom` to the imported list)

**Interfaces:**
- Consumes: `backend.demo_venue.load_venue`, `DemoVenue.obstacles: list[Rect]` (desk and tables); `tests/test_fog_imports.py` (plan 2, Task 1).
- Produces (`backend/density_geom.py`, imports only `math` and `dataclasses`):
  - `Point = tuple[float, float]`.
  - `@dataclass(frozen=True) class Room`:
    - Fields: `width: float`, `depth: float`, `obstacles: tuple[tuple[float, float, float, float], ...]`.
    - `Room.from_venue(venue) -> Room`.
    - `in_bounds(x, y) -> bool`: finite and within `[0, width] × [0, depth]`.
    - `free(x, y) -> bool`: in bounds and not strictly inside any obstacle.
  - `class Buckets(points: Sequence[Point], size: float)`. `near(x, y, r) -> list[int]` gives the indices within distance r, inclusive with +1e-9. `nearest(x, y, k, r_max) -> list[tuple[float, int]]` gives up to k `(distance, index)` pairs, nearest first, using a ring search outward that stops once a ring is farther than the k-th best or than r_max.
  - `convex_hull(points) -> list[Point]`: counter-clockwise, without duplicates. 0, 1 or 2 points are returned as they are.
  - `polygon_area(poly) -> float`: absolute value of the shoelace formula.
  - `clip_halfplane(poly, a, b, c) -> list[Point]`: keeps `a*x + b*y <= c` (Sutherland–Hodgman).
  - `clip_rect(poly, x0, y0, x1, y1) -> list[Point]`.
  - `disc(cx, cy, r, n=32) -> list[Point]`: an inscribed regular n-gon.
  - `buffered_hull(points, r, n=16) -> list[Point]`: `convex_hull` of every point offset by every vertex of `disc(0, 0, r, n)`.
  - `point_in_convex(poly, x, y) -> bool`.
  - `free_area(poly, room) -> float`: area of `poly ∩ room rectangle` minus the sum of the areas of `poly ∩ obstacle` for each obstacle.

- [ ] **Step 1: Write the failing tests** in `tests/test_density_geom.py`:
  - `test_room_from_venue`: `room()` has width 9.0, depth 7.0 and 8 obstacles. `free(4.5, 3.6)` is False (the Startup Alley table). `free(6.75, 1.75)` is True. `in_bounds(-0.1, 1)` is False.
  - `test_hull_and_area`: the hull of a unit square plus its centre has 4 vertices and area 1.0. The hulls of 1 and 2 points are returned unchanged.
  - `test_clip_halfplane_and_rect`: clipping the square `[0,2]²` by `x <= 1` gives area 2.0. `clip_rect` of the same square to `[1,3]²` gives area 1.0.
  - `test_disc_area`: `polygon_area(disc(0, 0, 2, 32)) == pytest.approx(16 * 4 * math.sin(2 * math.pi / 32))`.
  - `test_buffered_hull_of_rect`: for the hull of `CLUSTER6`, a 0.3 × 0.3 m rectangle, `polygon_area(buffered_hull(CLUSTER6, 0.5))` approximately equals `0.09 + 1.2 * 0.5 + 8 * 0.25 * math.sin(math.pi / 8)`, within 1e-6. That is the rectangle, plus its perimeter × r, plus the 16-gon area.
  - `test_free_area_subtracts_tables`: a square around the Startup Alley table (`[3.5,5.5]×[3.0,4.2]`, area 2.4) has free area `2.4 - 1.6*0.8`.
  - `test_buckets_match_brute_force`: 200 random points (seed 3). For 50 random queries, `near` and `nearest` equal a brute-force search.
- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_density_geom.py`. Expected: FAIL with `ModuleNotFoundError: backend.density_geom`.
- [ ] **Step 3: Implement** `backend/density_geom.py` and `tests/density_sets.py`. Add `backend.density_geom` to the import string in `tests/test_fog_imports.py`.
- [ ] **Step 4: Run** the same command, then the full suite. Expected: PASS, and the suite is green.
- [ ] **Step 5: Commit.** `Density geometry: room, bucket index, hull, clipping, buffered hull`.

---

### Task 2: Density results, Grid, the two grid baselines and DBSCAN

**Files:**
- Create: `backend/density.py`, `tests/test_density_methods.py`
- Modify: `tests/test_fog_imports.py` (add `backend.density`)

**Interfaces:**
- Consumes: Task 1's names; `backend.heatmap.crowd_grid` and `_dims`; `backend.model.people_needed`.
- Produces (`backend/density.py`):
  - Constants:
    - `FIELD_CELL = 0.25`, `DEFAULT_THRESHOLD = 2.0`, `THRESHOLD_RANGE = (1.0, 6.0)`, `REGION_MIN_PEOPLE = 2`.
    - `DEMO_METHODS = ("grid", "dbscan", "kde", "voronoi", "knn")`, `BASELINES = ("lab_grid", "grid_1m")`, `ALL_METHODS = DEMO_METHODS + BASELINES`.
    - `LABELS = {"grid": "Grid", "dbscan": "DBSCAN", "kde": "KDE", "voronoi": "Voronoi", "knn": "k-NN", "lab_grid": "Lab grid", "grid_1m": "Grid 1 m"}`.
    - `DEFAULTS`:
      - `"grid": {"cell_m": 0.5, "min_people": 2}`
      - `"dbscan": {"eps_m": 1.0, "min_people": 3, "buffer_m": 0.5}`
      - `"kde": {"sigma_m": 0.7, "cut_sigmas": 3.0}`
      - `"voronoi": {"max_radius_m": 2.0}`
      - `"knn": {"k": 4}`
      - `"lab_grid": {"cell_m": 1.0, "threshold": 5.0, "min_people": 5}`
      - `"grid_1m": {"cell_m": 1.0, "min_people": 2}`
  - `@dataclass(frozen=True) class Hotspot`, with fields `x: float`, `y: float`, `people: int`, `density: float`, `outline: tuple[Point, ...]`.
  - `@dataclass(frozen=True) class Result`, with fields `method: str`, `cell: float`, `grid: list[list[float]]` (rows by y, `grid[iy][ix]`, /m²) and `hotspots: list[Hotspot]` (sorted by density, highest first). Method `density_at(x, y) -> float`.
  - `class Method(Protocol)`: `name: str`; `analyze(points: Sequence[Point], threshold: float) -> Result`.
  - `make_method(name: str, room: Room) -> Method`, which raises `ValueError(f"unknown density method {name!r}")`.
  - `regions(name, grid, cell, threshold, points, room) -> list[Hotspot]`: the shared region rule for KDE, Voronoi and k-NN (8-connected cells ≥ threshold whose centres are `free`, at least `REGION_MIN_PEOPLE` points inside). Task 3 uses it.
  - `GridMethod(room, cell_m, min_people, fixed_threshold: float | None = None)`:
    - It uses `crowd_grid` unchanged.
    - A cell's people count is `round(value * cell²)`.
    - A hotspot is `value >= threshold and people >= min_people`.
    - `lab_grid` = `GridMethod(room, 1.0, people_needed(5, 1.0), fixed_threshold=5.0)`. It ignores the `threshold` argument.
    - `grid_1m` = `GridMethod(room, 1.0, 2)`.
  - `DbscanMethod(room, eps_m=1.0, min_people=3, buffer_m=0.5)`:
    - Standard DBSCAN. A core point has ≥ `min_people` points within eps, itself included. Neighbours come from `Buckets(size=eps)`.
    - Each cluster's outline = `clip_rect(buffered_hull(members, 0.5), room)`.
    - Its density = `len(members) / max(0.05, free_area(outline, room))`.
    - Raster cells whose centre is `free` and inside an outline take that cluster's density (the highest, if outlines overlap).

- [ ] **Step 1: Write the failing tests** in `tests/test_density_methods.py`. Parametrise them over `ALL_METHODS` where the name says "every method". Tasks 2 and 3 share this file. In this task, set `IMPLEMENTED = ("grid", "dbscan", "lab_grid", "grid_1m")` at the top of the file. Task 3 replaces it with `ALL_METHODS`.

```python
@pytest.mark.parametrize("name", IMPLEMENTED)
def test_empty_room(name):
    r = make_method(name, room()).analyze(EMPTY, 2.0)
    assert r.hotspots == [] and not any(v for row in r.grid for v in row)

@pytest.mark.parametrize("name", IMPLEMENTED)
def test_one_person_is_never_a_hotspot(name):
    assert make_method(name, room()).analyze(ONE, 1.0).hotspots == []

def test_grid_tight_cluster():
    (h,) = make_method("grid", room()).analyze(CLUSTER6, 2.0).hotspots
    assert (h.people, h.density) == (6, 24.0)
    assert set(h.outline) == {(6.5, 1.5), (7.0, 1.5), (7.0, 2.0), (6.5, 2.0)}
    assert (h.x, h.y) == pytest.approx((6.75, 1.75))

@pytest.mark.parametrize("name", ["grid_1m", "lab_grid"])
def test_one_metre_grids_tight_cluster(name):
    (h,) = make_method(name, room()).analyze(CLUSTER6, 2.0).hotspots
    assert (h.people, h.density) == (6, 6.0)

def test_lab_grid_ignores_demo_threshold():
    pts = CLUSTER6[:4]                       # 4 people in one 1 m cell: 4 /m2 >= 2 but < 5
    assert make_method("grid_1m", room()).analyze(pts, 2.0).hotspots
    assert make_method("lab_grid", room()).analyze(pts, 2.0).hotspots == []

def test_dbscan_tight_cluster():
    (h,) = make_method("dbscan", room()).analyze(CLUSTER6, 2.0).hotspots
    assert h.people == 6 and h.density == pytest.approx(6 / polygon_area(h.outline), rel=1e-6)
    assert 4.3 < h.density < 5.0

@pytest.mark.parametrize("name", IMPLEMENTED)
def test_two_clusters(name):
    hs = make_method(name, room()).analyze(TWO, 2.0).hotspots
    near = lambda c: [h for h in hs if math.dist((h.x, h.y), c) <= 1.0]
    assert near(A) and near(B) and len(near(A)) + len(near(B)) == len(hs)

def test_dbscan_two_clusters_exact():
    hs = make_method("dbscan", room()).analyze(TWO, 2.0).hotspots
    assert sorted(h.people for h in hs) == [16, 16]
```

  Also add:
  - `test_points_outside_room_or_in_tables_never_crash` (every method in `IMPLEMENTED`): `CLUSTER6 + [(-3, 2), (12, 1), (4.5, 3.6), (float("nan"), 1.0)]` gives the same hotspot people counts as `CLUSTER6 + [(4.5, 3.6)]`. The table point is kept, and `density_at(4.5, 3.6) == 0` for the raster methods.
  - `test_unknown_method_raises`.
- [ ] **Step 2: Run.** Expected: FAIL (`ModuleNotFoundError: backend.density`).
- [ ] **Step 3: Implement** the interfaces above. Add `backend.density` to `tests/test_fog_imports.py`.
- [ ] **Step 4: Run** the file and then the full suite. `tests/test_heatmap.py` must pass unchanged.
- [ ] **Step 5: Commit.** `Density methods: result types, Grid, Lab grid and Grid 1 m baselines, DBSCAN`.

---

### Task 3: KDE, Voronoi, k-NN and the 20 ms budget

**Files:**
- Modify: `backend/density.py`, `tests/test_density_methods.py` (set `IMPLEMENTED = ALL_METHODS`)
- Create: `tests/test_density_budget.py`

**Interfaces:**
- Consumes: Task 1 and Task 2 names.
- Produces, in `backend/density.py`:
  - `KdeMethod(room, sigma_m=0.7, cut_sigmas=3.0)`:
    - Each point spreads `exp(-d²/2σ²)` over the `FIELD_CELL` cells whose centres are `free` and within 3σ of it.
    - Each point's weights are normalised so that its cells sum to 1 / FIELD_CELL². The field then integrates exactly to the number of points, and mass at a wall or table stays in the room.
    - Hotspots come from `regions`.
  - `VoronoiMethod(room, max_radius_m=2.0)`, with `person_densities(points) -> list[float]` exposed for tests.
    - The algorithm is fixed by the plan:
      1. Start from `clip_rect(disc(p, 2.0, 32), room)`.
      2. Take neighbours from `Buckets(size=1.0).near(p, 4.0)`, sorted by distance.
      3. Clip by each neighbour's perpendicular bisector. Stop as soon as a neighbour's distance exceeds twice the largest distance from p to a current vertex.
    - A neighbour at a distance below 1e-6 is coincident. It is skipped for clipping, and the `m` coincident points share the cell, so density = `m / area`.
    - area = `max(0.01, free_area(cell, room))`.
    - The raster cell at centre c takes the density of the point nearest to c, from `Buckets.nearest(c, 1, 2.0)`, if one lies within 2 m. Otherwise it is 0.
    - Hotspots come from `regions`.
  - `KnnMethod(room, k=4)`:
    - At a cell centre c, r = the distance to the k-th nearest point (`Buckets.nearest(c, k, 3.0)`), floored at 0.1 m.
    - The value is `k / (π r²)`. It is 0 when fewer than k points lie within 3 m.
    - Hotspots come from `regions`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_density_methods.py`):
  - `test_kde_integrates_to_people_count`: for `TWO`, `CLUSTER6 + ONE`, and a point 0.1 m from the wall at (0.1, 3.0), `sum(map(sum, r.grid)) * 0.25**2 == pytest.approx(len(points), rel=1e-9)`.
  - `test_kde_tight_cluster`: one hotspot with 6 people at threshold 1.5, and none at 2.5.
  - `test_voronoi_areas_match_sampling`: `1 / density` lies within 5 % of a lattice estimate for the 4 inner points of lattice A, two of its edge points, and every point of `CLUSTER6`. The estimate counts the points of a 0.02 m grid that are `free`, within 2 m of p, and nearer to p than to any other person (use `Buckets.nearest`), times 0.0004 m². Keep the test under 5 s.
  - `test_voronoi_two_clusters`: exactly two hotspots, centroids within 0.3 m of A and B, each with `people >= 4`.
  - `test_knn_tight_cluster`: one hotspot with 6 people, centroid within 0.1 m of (6.75, 1.75), density ≥ 2.
  - `test_knn_two_clusters` and `test_kde_two_clusters`: exactly two hotspots, `people == 16` each, centroids within 0.3 m of A and B.
  - `test_knn_needs_k_people`: three points within 0.2 m of each other give an all-zero field and no hotspot.
  - `test_coincident_points_are_finite` (every method): `CLUSTER6 + [(6.75, 1.6)] * 3` gives all-finite grids and hotspot densities, and nothing raises.
  - `test_regions_need_two_people` (`kde`): one point gets a threshold of 0.8 × its own peak value, so a region exists but holds 1 person. The result has no hotspot.
- [ ] **Step 2: Write `tests/test_density_budget.py`:**

```python
def sixty(seed=7):
    """30 people spread over the free floor (rejection sampling), plus two packed groups of 15."""

@pytest.mark.parametrize("name", ALL_METHODS)
def test_method_within_budget_at_sixty_people(name):
    m, pts = make_method(name, room()), sixty()
    for _ in range(3): m.analyze(pts, 2.0)
    ms = []
    for _ in range(25):
        t0 = time.perf_counter(); m.analyze(pts, 2.0); ms.append((time.perf_counter() - t0) * 1000)
    assert statistics.median(ms) <= 20.0, (name, sorted(ms))
```

  The two packed groups are 15 people each, at 0.45 m jitter around A and B.
- [ ] **Step 3: Run both files.** Expected: FAIL (`unknown density method 'kde'`).
- [ ] **Step 4: Implement** `KdeMethod`, `VoronoiMethod` and `KnnMethod`, and register them in `make_method`. If a budget test fails, profile with `cProfile` and optimise the inner loops: precompute the free-cell mask once per `Room`, and keep per-cell values in flat lists. Never loosen the 20 ms.
- [ ] **Step 5: Run** both files, then the full suite. Expected: green.
- [ ] **Step 6: Commit.** `Density methods: KDE, Voronoi, k-NN; every method within 20 ms at 60 people`.

---

### Task 4: Alert tracking

**Files:**
- Create: `backend/density_alerts.py`, `tests/test_density_alerts.py`
- Modify: `tests/test_fog_imports.py` (add `backend.density_alerts`)

**Interfaces:**
- Consumes: `backend.density.Hotspot`.
- Produces (`backend/density_alerts.py`):
  - Constants: `ALERT_ON_S = 2.0`, `ALERT_OFF_S = 3.0`, `MATCH_M = 1.5`.
  - `@dataclass class Episode`, with fields `id: int`, `onset: float`, `start: float | None`, `end: float` and `samples: list[tuple[float, float, float]]`. `start` is the alert time. `end` is the time last seen. Each sample is `(t, x, y)` for a frame where the track was matched, and samples begin at `onset`.
  - `@dataclass(frozen=True) class AlertEvent`, with fields `kind: Literal["alert", "clear"]`, `id: int`, `t: float`, `x: float`, `y: float`, `people: int` and `density: float`.
  - `@dataclass class Track`, with fields `id`, `hotspot: Hotspot` (the latest), `onset: float`, `last_seen: float`, `alerting: bool` and `episode: Episode`.
  - `class AlertTracker(on_s=ALERT_ON_S, off_s=ALERT_OFF_S, match_m=MATCH_M)`:
    - `update(t: float, hotspots: Sequence[Hotspot]) -> list[AlertEvent]`.
    - `alerting() -> list[Track]`.
    - `finish(t: float) -> None`: closes the open episodes at the end of a run. It emits no event.
    - `reset() -> None`: drops every track and episode. It emits nothing.
    - `episodes: list[Episode]`: every track that alerted, in the order it alerted.
  - Rules for `update`:
    1. Match greedily: pairs (track, hotspot) with centroid distance ≤ `match_m`, nearest first, each used once.
    2. A matched track takes the hotspot and adds a sample.
    3. An unmatched hotspot starts a pending track with `onset = t`.
    4. An unmatched pending track is dropped.
    5. An unmatched alerting track clears when `t - last_seen >= off_s`. That emits `clear`, sets `episode.end = last_seen`, and removes the track.
    6. A pending track whose `t - onset >= on_s - 1e-9` alerts. That emits `alert`, sets `start = t`, and appends the episode.
    7. Track ids increase from 1.

- [ ] **Step 1: Write the failing tests.** Frames every 0.25 s, with `H(x, y)` a 3-person hotspot at (x, y).
  - `test_alerts_after_two_seconds`: H(5, 5) at every frame from 0. The first `alert` event comes at `t == 2.0`, and only one alert is emitted up to t = 4.
  - `test_clears_after_three_seconds`: as above, then no hotspot from t = 5.0 (last seen 4.75). The `clear` comes at `t == 7.75`, with `episodes[0].end == 4.75`.
  - `test_short_gap_keeps_alert`: an alerting track with no hotspot for 2.0 s, then H again. No clear, and the same id.
  - `test_pending_drops_on_gap`: H at 0–1.5, missing at 1.75, back from 2.0. The alert comes at 4.0, not 2.0.
  - `test_drift_matches_jump_does_not`: H moving 1.0 m per frame keeps one id. A 2.0 m jump starts a new track, and the old one clears 3 s later.
  - `test_two_hotspots_two_tracks`: H(2, 2) and H(6, 2) give two alerts with different ids.
  - `test_reference_mode`: `AlertTracker(on_s=2.0, off_s=0.0)` with H at 0–3.0 and absent at 3.25. A clear comes at 3.25, and `episodes[0].onset == 0.0`, `start == 2.0`, `end == 3.0`, with 13 samples.
  - `test_reset_is_silent`: `reset()` then `update(t, [])` returns `[]`.
- [ ] **Step 2: Run.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** Add the module to `tests/test_fog_imports.py`.
- [ ] **Step 4: Run** the file and the full suite. Expected: green.
- [ ] **Step 5: Commit.** `Density alerts: 2 s to alert, 3 s to clear, tracks matched within 1.5 m, episodes`.

---

### Task 5: Shared reference and the scorer

**Files:**
- Create: `backend/density_score.py`, `tests/test_density_score.py`
- Modify: `tests/test_fog_imports.py` (add `backend.density_score`)

**Interfaces:**
- Consumes: `Hotspot` and `Buckets`, `convex_hull`; `Episode` (Task 4); `backend.crowd_metrics.percentile(values, q) -> float` (plan 2, Task 3; it returns `nan` for an empty list, which this module turns into `None`).
- Produces (`backend/density_score.py`):
  - `REF_RADIUS_M = 1.0`.
  - `reference_density(points) -> list[float]`: the count within 1.0 m, self included, ÷ π.
  - `reference_hotspots(points, threshold) -> list[Hotspot]`: people at or above the threshold, linked within 1.0 m. `people` is the group size, the centroid is the group's mean, `density` is the members' mean reference density, and the outline is the members' convex hull.
  - `match(alerts: list[Episode], refs: list[Episode], match_m=1.5) -> dict[int, list[int]]`: maps a reference index to the indices of the alerts that match it. Samples are keyed by `round(t, 3)`, and alert samples count only at or after the alert's `start`.
  - `score_run(alerts, refs, minutes: float, changes: int) -> dict[str, float | None]`. Keys: `precision`, `recall`, `f1`, `false_alarms_per_min`, `delay_median_s`, `delay_p95_s`, `flicker_per_min`. `changes` is the number of alert plus clear events.
  - `robustness(f1_on, f1_off) -> float | None`.
  - `mean_sd(values: list[float | None]) -> dict`, giving `{"mean": float | None, "sd": float | None, "n": int}`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_reference_density_hand_sets():
    assert reference_density(ONE) == [pytest.approx(1 / math.pi)]
    assert reference_density(CLUSTER6) == [pytest.approx(6 / math.pi)] * 6
    d = dict(zip(TWO, reference_density(TWO)))
    corner, inner = TWO[0], ...           # corner of lattice A; an inner point (offset (1,1) from that corner)
    assert d[corner] == pytest.approx(8 / math.pi) and d[inner] == pytest.approx(15 / math.pi)

def test_reference_boundary_is_inclusive():
    assert reference_density([(1.0, 1.0), (2.0, 1.0)]) == [pytest.approx(2 / math.pi)] * 2

def test_reference_hotspots():
    assert reference_hotspots(CLUSTER6, 2.0) == []                   # 6 / pi = 1.91 < 2
    (h,) = reference_hotspots(CLUSTER6, 1.5); assert h.people == 6
    hs = reference_hotspots(TWO, 2.0)
    assert sorted(h.people for h in hs) == [16, 16]

def ep(i, onset, start, end, xy, dt=0.2):
    n = int(round((end - onset) / dt)) + 1
    return Episode(i, onset, start, end, [(round(onset + k * dt, 3), *xy) for k in range(n)])

def test_score_run_known_timeline():
    refs = [ep(1, 10.0, 12.0, 20.0, (5, 5)), ep(2, 30.0, 32.0, 35.0, (1, 1))]
    alerts = [ep(1, 10.4, 12.4, 22.0, (5.5, 5)),   # matches ref 1, delay 2.4
              ep(2, 38.0, 40.0, 45.0, (8, 6)),     # no reference at that time
              ep(3, 29.0, 31.0, 33.0, (3, 1))]     # overlaps ref 2 but 2.0 m away
    s = score_run(alerts, refs, minutes=1.0, changes=6)
    assert s["precision"] == pytest.approx(1 / 3) and s["recall"] == pytest.approx(0.5)
    assert s["f1"] == pytest.approx(0.4) and s["false_alarms_per_min"] == pytest.approx(2.0)
    assert s["delay_median_s"] == pytest.approx(2.4) and s["delay_p95_s"] == pytest.approx(2.4)
    assert s["flicker_per_min"] == pytest.approx(6.0)

def test_alert_before_reference_onset_counts_zero_delay(): ...   # alert start 9.0, ref onset 10.0 -> delay 0.0

def test_undefined_scores():
    assert score_run([], [], 1.0, 0)["f1"] is None
    s = score_run([], [ep(1, 0, 2, 4, (1, 1))], 1.0, 0)
    assert s["precision"] is None and s["recall"] == 0.0 and s["f1"] == 0.0
    s = score_run([ep(1, 0, 2, 4, (1, 1))], [], 1.0, 2)
    assert s["precision"] == 0.0 and s["recall"] is None and s["f1"] == 0.0

def test_robustness_and_mean_sd():
    assert robustness(0.6, 0.8) == pytest.approx(0.75)
    assert robustness(0.6, 0.0) is None and robustness(None, 0.5) is None
    assert mean_sd([1.0, 2.0, 3.0]) == {"mean": 2.0, "sd": 1.0, "n": 3}
    assert mean_sd([None, 1.0]) == {"mean": 1.0, "sd": 0.0, "n": 1}
    assert mean_sd([None]) == {"mean": None, "sd": None, "n": 0}
```

  The `...` placeholders are concrete. In `test_reference_density_hand_sets`, `inner` is the lattice-A point at offset (0.4, 0.4) from its corner, as defined in `density_sets.py`. `test_alert_before_reference_onset_counts_zero_delay` uses the episodes given in its comment.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Add the module to `tests/test_fog_imports.py`.
- [ ] **Step 4: Run** the file and the full suite. Expected: green.
- [ ] **Step 5: Commit.** `Density scoring: shared 1 m reference, episode matching, precision/recall/F1, delay, flicker`.

---

### Task 6: Hub and API

**Files:**
- Modify: `backend/attendee.py`, `backend/attendee_api.py`
- Create: `tests/test_density_hub.py`, `tests/test_density_api.py`

**Interfaces:**
- Consumes: `make_method`, `DEMO_METHODS`, `LABELS`, `DEFAULT_THRESHOLD`, `THRESHOLD_RANGE`, `Room` and `Result` (Tasks 1–3); `AlertTracker`, `AlertEvent` (Task 4).
- Produces, in `backend/attendee.py`:
  - On `DemoHub`:
    - `density_method: str = "grid"` and `density_threshold: float = 2.0`.
    - `set_density(method: str, threshold: float) -> None`. It raises `ValueError` for an unknown method, and for a threshold that is a bool, not a real number, not finite, or outside 1–6. On success it sets both values, calls `reset()` on the trackers of **both** modes, and clears their pending density events.
    - `reset()` also calls `set_density("grid", 2.0)`.
    - Methods are built lazily per name from `Room.from_venue(self.venue)` and cached.
  - `_ModeState` gains `alerts: AlertTracker`, `density: Result | None` and `density_events: list[AlertEvent]`.
  - `tick(now)` gains a step after presence:
    1. `res = method.analyze([(f.x, f.y) for f in fixes.values()], threshold)`, using the same `fixes` that tick already computes, so it covers every fresh position of the current mode.
    2. `st.density = res`.
    3. `st.density_events += st.alerts.update(now, res.hotspots)`.
  - `nearest_booth(venue, x, y) -> str`: the booth id with the smallest `area.distance_outside(x, y)`. Ties go to the first booth in `venue.booths` order.
  - The snapshot gains a key `"density"`, and drains `density_events` the way `pending` is drained:

    ```
    {"method": str, "threshold": float, "methods": [{"id": "grid", "label": "Grid"}, ...],
     "field": {"cell": float, "grid": [[round(v, 2)]]} | None,
     "alerts": [{"id", "x", "y", "people", "density", "outline": [[x, y], ...], "booth_id", "since"}],
     "events": [{"kind": "alert" | "clear", "id", "t", "x", "y", "people", "density", "booth_id"}]}
    ```

    Coordinates are rounded to 3 dp and densities to 2 dp. `heat.crowd` is unchanged.
- Produces, in `backend/attendee_api.py`:
  - The `DemoControl` action `"density"`. `_NEEDS["density"] = {"method", "threshold"}`.
  - New fields: `method: Literal["grid", "dbscan", "kde", "voronoi", "knn"] | None = None` and `threshold: float | None = Field(default=None, ge=1, le=6, allow_inf_nan=False)`.
  - The handler calls `hub.set_density(c.method, float(c.threshold))`.
  - `settings()` gains `"density": {"method": ..., "threshold": ...}`.

- [ ] **Step 1: Write the hub tests** in `tests/test_density_hub.py`. Use `DemoHub(load_venue(), tmp_path)`, and the `send` helper style from `tests/test_heatmap.py` with kind `actual` in realtime mode. The cluster is 6 tags at the `RF6` points, sent and ticked every 0.25 s.
  - `test_defaults_in_snapshot`: `snapshot["density"]` has method `"grid"`, threshold `2.0`, `[m["label"] for m in methods] == ["Grid", "DBSCAN", "KDE", "Voronoi", "k-NN"]`, and `alerts == []`.
  - `test_cluster_raises_one_alert_naming_the_booth`: after 2.5 s exactly one alert, with `people == 6`, `booth_id == "roboforge"` and an outline of at least 3 points. Across every snapshot taken, exactly one `alert` event.
  - `test_alert_clears_when_people_leave`: stop sending at t0. The fixes go stale after 1 s, and a `clear` event comes between t0 + 3.75 and t0 + 4.5.
  - `test_every_fresh_position_counts`: in realtime with sources actual + simulated, 3 `actual` plus 3 `simulated` tags in the same cluster give one alert with `people == 6`.
  - `test_set_density_validation`: `("foo", 2)`, `("kde", 0.5)`, `("kde", 7)`, `("kde", float("nan"))` and `("kde", True)` each raise `ValueError`. `("kde", 3)` works.
  - `test_method_change_clears_alerts_without_events`: while alerting, `set_density("kde", 2.0)` → the next snapshot has `alerts == []` and no `clear` event, and the alert returns only after a fresh 2 s.
  - `test_reset_restores_grid_and_two`: after `set_density("voronoi", 4.0)` and then `reset()`, the values are `("grid", 2.0)`, in either mode.
  - `test_modes_keep_separate_alerts`: an alert in realtime; switch to simulation, so it has no alerts; switch back, and the realtime track is still alerting.
  - `test_nearest_booth`: `nearest_booth(v, 1.3, 5.4) == "roboforge"` and `nearest_booth(v, 4.5, 2.0) == "startup"`.
- [ ] **Step 2: Write the API tests** in `tests/test_density_api.py`. Use the TestClient pattern of `tests/test_attendee_api.py`.
  - `test_density_control_validation`:
    - `{"action": "density", "method": "kde", "threshold": 3}` → 200 with `density == {"method": "kde", "threshold": 3.0}`.
    - `2.5` → 200.
    - Each of `threshold` `0.5`, `7`, `true`, `"3"`, `method` `"foo"`, a missing `threshold`, and an extra `on` → 422.
  - `test_reset_action_restores_density`.
- [ ] **Step 3: Run both files.** Expected: FAIL.
- [ ] **Step 4: Implement.** If pydantic's strict mode rejects the integer `3` for `threshold: float`, make the field `int | float` and validate it in `valid_payload`. The test fixes the behaviour, not the type.
- [ ] **Step 5: Run** both files, `tests/test_heatmap.py`, and the full suite. Expected: green.
- [ ] **Step 6: Commit.** `Live demo hub: density method and threshold, hotspot alerts per mode, Reset to Grid / 2`.

---

### Task 7: Live demo UI (method picker, threshold, outlines, feed) and verify-demo groups

**Files:**
- Modify: `dist/demo.js`, `dist/demo.css`, `dist/ui-help.js` (GLOSSARY, TOOLTIPS and the demo hint), `checks/verify-demo.py`, `verification/demo/`
- Create: `tests/test_density_ui.py`

**Interfaces:**
- Consumes:
  - The snapshot's `density` key and the `density` control (Task 6).
  - `LocusHelp.GLOSSARY`, `HINTS`, `TOOLTIPS` and `untitledControls()` (plan 1, Task 6).
  - The conftest fixtures `server`, `browser` and `page` (plan 1, Task 5).
  - The `act()`, `renderHeat()`, `renderFeed()` and `state.events` code paths in `demo.js`.
- Produces, as markup ids used by the tests and checks:
  - `#demo-density`, a `<span>` inside `.demo-map-tools` right after `#demo-heat`:
    - `<label for="demo-method"><span class="demo-label">Method</span><select id="demo-method" title="How the fog node measures crowd density for the heatmap and the alerts.">` with one `<option value="<id>" title="<plain sentence>">` per entry of `density.methods`.
    - `<label for="demo-threshold"><span class="demo-label">Alert at</span><input type="number" id="demo-threshold" min="1" max="6" step="0.5" title="Density in people per m² at which a crowded spot alerts after 2 s; it clears after 3 s below. 1 to 6, default 2."> /m²</label>`.
  - `#demo-l-alerts`, an SVG layer above `#demo-l-heat`. It holds one `<g class="dm-alert" data-alert="<id>">` per alert: a `polygon` for the outline and a `text.dm-alert-label` reading `"<people> people · <density with 1 dp> /m²"`.
  - `#demo-density-block`, a `.demo-side-block` in `.demo-map-side` with the mini-label `DENSITY`. It holds:
    - `#demo-method-desc`: `"<Label>: <GLOSSARY[label] or, for Grid, 'counts people in each 0.5 m square.'>"`.
    - `#demo-alerts`: a list of "Crowded near <booth> · 6 people · 3.0 /m²". Its empty state reads "No crowded spots. A spot alerts after 2 s at or above <threshold> /m² (Alert at)."
  - Live feed items: `li.demo-item.is-alert` with the text "Crowded near <booth name>", and meta "<people> people · <density> /m² · Alert · <clock>". They come from `density.events` of kind `alert`, put into `state.events` with `kind: 'crowded'`. The feed's mini-label becomes "VISITS · ALERTS · REVIEWS · PHOTOS", and its empty text becomes "Nothing yet. Visits, crowding alerts, reviews and photos appear here as they happen."
  - Heatmap "Crowd" draws `density.field` instead of `heat.crowd`. For Grid, the colour scale stays as it is today (`max(max, 8)`). Other methods use `max(max, 2 × threshold)`.
  - Changing `#demo-method` or `#demo-threshold` calls `act('density', {method, threshold}, ...)`, using the `noisePendingUntil` pattern (`densityPendingUntil`, 1500 ms).
    - Feedback example: "Density method: KDE. Alerts at 2 /m²."
    - The threshold commits on `change`. A value outside 1–6, or one that is not a number, is not sent: say "Alert at must be a number from 1 to 6." and restore the server value.
    - After a 422 the inputs return to the snapshot's values.
- `ui-help.js` edits:
  - `GLOSSARY`:
    - `DBSCAN`: "Groups people who stand within 1 m of each other (at least 3); a group's density is its size divided by the floor it covers."
    - `KDE`: "Kernel density estimate: spreads each person over a soft circle about 0.7 m wide and adds the circles up, giving a smooth crowd map."
    - New `Voronoi`: "Gives each person the floor that is closer to them than to anyone else, up to 2 m away; a small share means a crowded spot."
    - New `k-NN`: "Nearest neighbours: how far you must go from a spot to reach 4 people; a short distance means a dense spot."
  - `HINTS.demo` gets an appended sentence: "Choose a density Method and an Alert at level beside the heatmap; a crowded spot gets a red outline and a Live feed item."

- [ ] **Step 1: Write the browser tests** in `tests/test_density_ui.py`. Use the conftest `server` and `page` fixtures.
  - A helper `cluster(server, seconds)` posts 6 `actual` tags at the `RF6` points to `/api/positions/ingest` every 0.2 s on a thread. Before it runs, set realtime mode with sources actual only through `/api/demo/control`.
  - Each test starts with `POST /api/demo/control {"action": "reset"}`.
  - The tests:
    - `test_method_picker_lists_five_methods`: the `#demo-method` option texts are `["Grid", "DBSCAN", "KDE", "Voronoi", "k-NN"]` and its value is `"grid"`. `#demo-threshold` has value `"2"`, min `"1"` and max `"6"`. The labels read "Method" and "Alert at". `LocusHelp.untitledControls()` lists neither control.
    - `test_choosing_a_method_sends_control`: `page.expect_request` on `/api/demo/control` while selecting `kde`. The body is `{"action": "density", "method": "kde", "threshold": 2}`, and `/api/demo/control` settings then show kde. Filling 3 and pressing Enter sends threshold 3. Afterwards `#demo-method-desc abbr.term` has the text `KDE` and a title starting "Kernel density estimate".
    - `test_alert_outline_and_feed_item`: with `cluster(server, 5)`, within 6 s `#demo-l-alerts .dm-alert-label` contains "6 people" and "/m²", and the feed (click `#demo-tab-feed` if it is visible) contains "Crowded near RoboForge". `#demo-alerts` lists RoboForge.
    - `test_alerts_empty_state`: after a reset with nothing sending, `#demo-alerts` contains "No crowded spots" and "Alert at".
    - `test_rejected_threshold_reverts`: `page.route("**/api/demo/control", ...)` fulfils a 422 with `{"detail": "threshold out of range"}`. Fill 4 and press Enter. Within 3 s `#demo-threshold` shows `2` again and `#demo-feedback` is not empty.
    - `test_reset_returns_to_grid_and_two`: set kde / 4 through the API, then reset through the API. The UI shows grid and 2 within 3 s.
- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_density_ui.py`. Expected: FAIL (no `#demo-method`).
- [ ] **Step 3: Implement** the UI above in `dist/demo.js` and `dist/demo.css`. The outline is red with a translucent fill, and the label has a white halo so it reads over the heatmap. Do the `ui-help.js` edits too.
- [ ] **Step 4: Add two groups to `checks/verify-demo.py`**, after `real-time crowd layer`:
  - `density method picker`:
    1. `set_mode` to simulation.
    2. For each of the 5 options, select it in `#demo-method`, then `wait_for` until `ws_snapshot(base, 'simulation')['density']['method']` equals it.
    3. Click `[data-heat="crowd"]` and assert `#demo-l-heat` has child elements.
    4. Take screenshot `density-kde.png` while KDE is selected.
    5. Finally `control(base, 'density', method='grid', threshold=2)`.
  - `density alert`:
    1. `set_mode` to realtime, with actual on and simulated off.
    2. Start six `Sender`s, `TESTD1`–`TESTD6`, at the `RF6` points, copied into the check as a constant.
    3. `wait_for` a `.dm-alert` to appear within 10 s, and "Crowded near RoboForge" in `feed_text(page)`. Take screenshot `density-alert.png`.
    4. Stop the senders, then `wait_for` `.dm-alert` count 0 within 10 s.

  Raise the `len(report['groups']) == N` check by 2, from whatever N is now.
- [ ] **Step 5: Run** `tests/test_density_ui.py`, then the full suite, then verify-demo. Expected: PASS, green, and the last line `0`, with both new groups `pass`.
- [ ] **Step 6: Commit** `dist/demo.js`, `dist/demo.css`, `dist/ui-help.js`, `checks/verify-demo.py`, `verification/demo`, `tests/test_density_ui.py`. Message: `Live demo: density Method picker and Alert-at level, alert outlines and Live feed items, plain glossary`.

---

### Task 8: `scripts/density_compare.py`

**Files:**
- Create: `scripts/density_compare.py`, `tests/test_density_compare.py`

**Interfaces:**
- Consumes:
  - From plan 2: `backend.live_crowd.LiveCrowd(venue, people, seed, dt=SIM_DT, tag_prefix="S", model=DEFAULT_MODEL)` with `.step(dt) -> list[tuple[str, float, float]]`, and `DEFAULT_MODEL`.
  - `backend.uwb_model.UwbModel` (`.exact`, `.measure`).
  - `bodies_between` and `SEND_DT` from `scripts/live_sim.py`, imported after `sys.path.insert(0, str(ROOT / "scripts"))`.
  - `backend.attendee.FRESH_S`.
  - Tasks 2–5: `make_method`, `ALL_METHODS`, `LABELS`, `DEFAULTS`, `DEMO_METHODS`, `AlertTracker`, `reference_density`, `reference_hotspots`, `score_run`, `robustness`, `mean_sd`.
- Produces (`scripts/density_compare.py`):
  - Constants: `SIZES = (20, 40, 60)`, `SEEDS = 5`, `MINUTES = 10.0`, `QUICK_SEEDS = 1`, `QUICK_MINUTES = 2.0`, `FRAME_S = SEND_DT` (0.2), `CONDITIONS = ("on", "off")`, `MARK_START = "<!-- density-methods:start -->"` and `MARK_END = "<!-- density-methods:end -->"`.
  - `SCORES = ("precision", "recall", "f1", "false_alarms_per_min", "delay_median_s", "delay_p95_s", "density_mae", "flicker_per_min", "cost_median_ms", "cost_p95_ms")`.
  - `fresh_fixes(latest: dict[str, tuple[float, float, float, float]], now: float) -> list[Point]`. `latest` maps a tag to `(x, y, t_measured, arrival)`. The function returns the points whose `now - arrival <= FRESH_S`.
  - `run_one(size: int, seed: int, minutes: float, threshold: float = 2.0) -> dict`, returning `{"on": {method: scores}, "off": {method: scores}}`. Every frame of `FRAME_S` does the following:
    1. Step the crowd.
    2. Measure each person with both UWB models at frame time.
    3. Deliver the arrived readings into the two `latest` maps, keeping the newest `t_measured` per tag.
    4. Compute the reference on the truth once.
    5. For each condition and method: time `analyze` on that condition's fresh fixes (`perf_counter`), update that method's `AlertTracker`, and add up `|density_at(true p) - ref_p|` over every person.
    6. Update one reference `AlertTracker(on_s=2.0, off_s=0.0)` with `reference_hotspots(truth, threshold)`.

    At the end, `finish()` every tracker and build each method's scores with `score_run` + `density_mae` + `cost_median_ms` and `cost_p95_ms` (`crowd_metrics.percentile`).
  - `aggregate(per_seed: list[dict]) -> dict`, returning `{method: {cond: {score: mean_sd(...)}, "robustness": mean_sd([robustness(on_f1, off_f1) per seed])}}`.
  - `verdict(method: str, report: dict) -> str`. It uses the largest size. The wording is `f"{LABELS[m]}: F1 {on} with UWB noise On, {off} Off; {fa} false alarms/min (On); {ms} ms per frame at {size} people; {qualifier}"`. The qualifier is:
    - `"no reference crowding to score on these simulated runs"` if F1 On is `None`;
    - `"best on these simulated runs"` if this method is `best`;
    - `"about as good as the best on these simulated runs"` if it is within 0.05 of the best's F1;
    - otherwise `"behind the best on these simulated runs"`.

    It appends `"; loses more than 20 % of its F1 to UWB noise"` when robustness is below 0.8.
  - `best(report) -> dict`, returning `{"method": str | None, "reason": str}`. It picks the highest mean F1 with noise On at the largest size, with ties to the lower `cost_median_ms`.
  - `readme_block(report) -> str`. In order, it holds:
    1. One line on the runs: sizes, seeds, minutes, threshold, the reference definition, "noise On and Off share each crowd run".
    2. The table `Method | Defaults | F1 (On / Off) | Precision (On / Off) | Recall (On / Off) | False alarms/min (On / Off) | Delay median / p95 s (On / Off) | Density MAE /m² (On / Off) | Flicker/min (On / Off) | Robustness | ms/frame median / p95 (On / Off) | Verdict`. It has one row per method in `ALL_METHODS` order, values at the largest size, written as mean ± sd and "—" for `None`.
    3. "Best on these simulated runs: <label> (<reason>)".
    4. One line on the Live demo controls: Method, Alert at and Reset.
    5. A pointer to Research lab → Density methods for the other sizes.
    6. The regeneration command.
  - `write_block(path: Path, block: str) -> None`. It replaces the text between the markers. If they are absent, it appends `"\n## Crowd density methods\n\n" + MARK_START + "\n" + block + "\n" + MARK_END + "\n"`. It never touches other text.
  - `parse_args(argv)`: `--sizes 20,40,60`, `--seeds 5`, `--minutes 10`, `--threshold 2`, `--jobs <cpu_count - 1, at least 1>`, `--out PATH`, `--readme PATH`, `--no-readme` and `--quick`.
    - Without `--quick`, `--out` defaults to `evaluation/density_methods.json` and `--readme` to `README.md`.
    - With `--quick`, seeds = 1, minutes = 2, `--out` defaults to stdout, and the README is written only if `--readme` is given.
  - `main(argv) -> int`:
    - Runs the `(size, seed)` jobs on `ProcessPoolExecutor(jobs)`, or in-process when `jobs == 1`. Seeds are `1..N`.
    - Writes the JSON: `{"schema_version": 1, "generated": iso8601, "config": {"sizes", "seeds", "minutes", "frame_s", "fresh_s", "threshold", "reference": "people within 1.0 m, self included, / π m²", "crowd_model": DEFAULT_MODEL, "quick": bool}, "methods": {m: {"label", "params": DEFAULTS[m], "demo": m in DEMO_METHODS}}, "results": {m: {str(size): aggregate}}, "best": best(...), "verdicts": {m: verdict(...)}}`.
    - The module docstring gives usage and the run time: about 30–60 minutes at the defaults on 4+ cores, and about 2 minutes with `--quick`.

- [ ] **Step 1: Write the failing tests** in `tests/test_density_compare.py`. Load the script with `importlib.util.spec_from_file_location`, as `tests/test_crowd_realism.py` does.
  - `test_quick_defaults`: `parse_args(["--quick"])` has seeds 1, minutes 2.0, sizes `[20, 40, 60]`, `out is None` and `readme is None`.
  - `test_fresh_fixes`: with `now = 10`, a reading that arrived at 8.9 is dropped, and one at 9.0 is kept.
  - `test_aggregate_and_robustness`: two synthetic per-seed dicts where F1 On is 0.5 and 0.7 and F1 Off is 1.0 and 1.0 give `robustness["mean"] == pytest.approx(0.6)`, and `on.f1` has mean 0.6 and sd ≈ 0.1414.
  - `test_best_and_verdict_wording`: in a synthetic report where `knn` has the highest F1 On, `best(...)["method"] == "knn"`. Every verdict contains "on these simulated runs". With robustness 0.5 the verdict contains "UWB noise".
  - `test_write_block_touches_only_the_block`: a README with text before and after the markers. Rewriting changes only the inside, and running it twice is idempotent.
  - `test_quick_run_writes_valid_json(tmp_path)`:
    - `pytest.importorskip("jupedsim")`.
    - `main(["--quick", "--sizes", "20", "--jobs", "1", "--out", str(out), "--readme", str(readme)]) == 0`.
    - In the JSON: `config.quick is True`, `set(results) == set(ALL_METHODS)`, and for every method `results[m]["20"]` has both `"on"` and `"off"` with every key of `SCORES`, each a dict with `mean`, `sd` and `n`, plus `robustness`.
    - The README holds both markers and every label from `LABELS`.
- [ ] **Step 2: Run.** Expected: FAIL (file missing).
- [ ] **Step 3: Implement.** Keep every pure helper importable at module level, so that `spawn` workers on Windows can pickle `run_one`.
- [ ] **Step 4: Run** the file, then the full suite. Expected: green. Note how long the quick test takes in the commit message, under 120 s.
- [ ] **Step 5: Commit** the script and the test. Message: `density_compare.py: paired noise On/Off runs, one shared reference, scores per method, README block`.

---

### Task 9: Research lab page "Density methods"

**Files:**
- Create: `dist/density-methods.js`
- Modify:
  - `backend/app.py`: the route and `DENSITY_METHODS_JSON`.
  - `dist/index.html`: the section, the sidebar link and the script tag.
  - `dist/app.js`: the `pages` entry.
  - `dist/workspaces.js`: lab pages.
  - `dist/ui-help.js`: `PAGES`, `HINTS.density`, `TOOLTIPS`, and the glossary terms `Precision` and `Recall`.
  - `dist/styles.css`.
  - Tests: `tests/test_parts_ui.py` (the lab list), `tests/test_ui_help.py` (add `density` to `PAGES`), `tests/test_density_ui.py` (append), `tests/test_density_api.py` (append).

**Interfaces:**
- Consumes:
  - The JSON layout from Task 8.
  - From plan 1: `LocusParts.PARTS` (lab: `['live', 'experiments', 'configuration']`), `pages` in `app.js`, `showPage()`, and `LocusHelp.{PAGES, HINTS, TOOLTIPS, GLOSSARY, annotate}`.
  - The palette and chart helpers of `dist/noise-extras.js`. Read the `dataviz` skill before writing the chart.
- Produces:
  - In `backend/app.py`: the module constant `DENSITY_METHODS_JSON = ROOT / "evaluation" / "density_methods.json"`, read at call time. The route `GET /api/density-methods` returns the JSON, or a 404 with the detail `"Run scripts/density_compare.py first."`.
  - Page id `density`:
    - `pages.density = 'Density methods'`.
    - Lab pages become `['live', 'experiments', 'density', 'configuration']`.
    - Sidebar link `<a class="nav-link" href="#density" data-page="density" data-part="lab" hidden>`, labelled "Density methods", placed after "Experiments & Results".
  - `<section id="page-density" class="page" hidden aria-labelledby="density-title">`:
    - A `.page-heading` with eyebrow `SAME RUNS · SAME REFERENCE · UWB NOISE ON AND OFF`, h1 "Density methods", and the paragraph "How the five Live demo methods and two grid baselines catch crowding on simulated runs, scored against one shared reference, with UWB noise On and Off side by side."
    - Then `#density-root`.
    - `<script src="density-methods.js" defer>` goes before `ui-help.js`.
  - `dist/density-methods.js` fetches once, on the first visit to `#density`, and renders:
    - **Missing JSON:** `.density-empty` (`role="status"`) reads "No comparison yet. Run `.venv/Scripts/python.exe scripts/density_compare.py` (about 30 to 60 minutes; add `--quick --out evaluation/density_methods.json` for a 2-minute check), then reload this page."
    - **A run summary line** built from `config`.
    - **Crowd size:** `<label for="dm-size">Crowd size</label><select id="dm-size">`, with options from `config.sizes`. The default is the largest size.
    - **The table `#dm-table`:** one row per method. The first column holds the label and a "Live demo" or "Baseline" tag. Then come the defaults, then each score of `SCORES` as two adjacent columns `On` and `Off` under a grouped header, then `Robustness`. Values are written `mean ± sd`. A `null` becomes "—" with `title="Not defined on these runs (no alerts or no reference crowding)."`.
    - **The figure `#dm-chart`:** an SVG grouped bar chart of F1 per method, with UWB noise On and UWB noise Off bars using `SERIES[0]` and `SERIES[1]` of noise-extras, sd whiskers, a legend reading "UWB noise On" and "UWB noise Off", and an `aria-label`.
    - **`#dm-verdicts`:** one `<li>` per verdict, plus the best line.
    - **Short definitions:** one sentence each for F1, false alarms, delay, density error, robustness, flicker and cost. They use the glossary words so that `annotate` marks them.
  - `ui-help.js` additions:
    - `HINTS.density`: "Pick a crowd size to read how each density method scored on the simulated runs, with UWB noise On and Off side by side. The numbers come from scripts/density_compare.py."
    - `TOOLTIPS['#dm-size']`: "Show the scores for this many simulated people."
    - `GLOSSARY.Precision`: "The share of alerts that matched real crowding."
    - `GLOSSARY.Recall`: "The share of real crowding that raised an alert."

- [ ] **Step 1: Write the failing tests.**
  - API (`tests/test_density_api.py`): `test_density_methods_route` monkeypatches `backend.app.DENSITY_METHODS_JSON`.
    - A missing path gives 404 with the detail `"Run scripts/density_compare.py first."`.
    - A `tmp_path` file `{"schema_version": 1}` gives 200 with that body.
  - UI (append to `tests/test_density_ui.py`). Each uses `page.route("**/api/density-methods", ...)` with `FIXTURE`. `FIXTURE` is a JSON in the Task 8 layout with sizes `[20, 60]`, two methods `grid` and `knn`, `knn.20.on.f1.mean = None`, and `robustness = None` for `grid` at 20.
    - `test_density_page_in_lab_part`: at `#density`, `.part-switcher [data-part=lab]` is current, the visible sidebar texts are `["Live Monitor", "Experiments & Results", "Density methods", "Architecture & configuration"]`, and `.howto[data-hint=density]` is visible.
    - `test_density_page_shows_on_and_off_side_by_side`: `#dm-table thead` contains "On" and "Off" under the "F1" group. `#dm-size` options are `["20", "60"]` with `"60"` selected. `#dm-chart` legend text contains "UWB noise On" and "UWB noise Off". Selecting `"20"` re-renders.
    - `test_density_page_renders_nulls_as_dash`: at size 20, the k-NN F1 On cell reads "—", and `#page-density` text contains neither "NaN" nor "null".
    - `test_density_page_empty_state`: the route fulfils a 404. `.density-empty` contains "scripts/density_compare.py".
    - `test_density_glossary`: `#page-density abbr.term` texts include `DBSCAN`, `KDE`, `Voronoi` and `k-NN`. FIXTURE's `methods` holds all 7 labels, even though `results` has only two.
  - Existing tests:
    - `tests/test_parts_ui.py`: the lab list gains "Density methods" after "Experiments & Results", and `density` joins the old-hash parametrisation.
    - `tests/test_ui_help.py`: `PAGES` gains `pytest.param("density", id="density")`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** the route, the registration in the four `dist` files, `dist/density-methods.js` and the styles. Reuse the existing table and panel classes (`panel`, `table-scroll`, `test-table`).
- [ ] **Step 4: Run** `tests/test_density_api.py`, `tests/test_density_ui.py`, `tests/test_parts_ui.py` and `tests/test_ui_help.py`, then the full suite. Then run verify-demo. Expected: PASS, green, and `0`.
- [ ] **Step 5: Commit.** Message: `Research lab: Density methods page (On/Off side by side, F1 chart, verdicts, empty state)`.

---

### Task 10: Full comparison, README block, inventory

**Files:**
- Create: `evaluation/density_methods.json` (generated)
- Modify: `README.md` (marked block only), `docs/INVENTORY.md` (rows), `tests/test_density_compare.py` (append)

**Interfaces:**
- Consumes: everything above.
- Produces: the committed results, and a README block equal to `readme_block(json)`.

- [ ] **Step 1: Write the failing test:**

```python
def test_committed_results_are_complete_and_match_readme():
    m = _mod()
    rep = json.loads((ROOT / "evaluation" / "density_methods.json").read_text(encoding="utf-8"))
    c = rep["config"]
    assert (c["sizes"], c["seeds"], c["minutes"], c["quick"]) == ([20, 40, 60], 5, 10.0, False)
    for meth in m.ALL_METHODS:
        for size in ("20", "40", "60"):
            r = rep["results"][meth][size]
            assert set(r["on"]) == set(r["off"]) == set(m.SCORES) and "robustness" in r
        assert "on these simulated runs" in rep["verdicts"][meth]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    inside = readme.split(m.MARK_START)[1].split(m.MARK_END)[0]
    assert inside.strip() == m.readme_block(rep).strip()
```

- [ ] **Step 2: Run it.** Expected: FAIL (`FileNotFoundError`).
- [ ] **Step 3: Run the quick mode once from the command line** as a smoke check. `.venv/Scripts/python.exe scripts/density_compare.py --quick > $TEMP/density_quick.json` must exit 0, and the output must parse.
- [ ] **Step 4: Run the full comparison** in the background: `.venv/Scripts/python.exe scripts/density_compare.py`. It takes about 30–60 minutes and writes the JSON and the README block. Then:
  - Read the JSON. Every `cost_median_ms` at size 60 must be ≤ 20. If one is not, the budget test from Task 3 is missing a slow case: use superpowers:systematic-debugging, fix the method, and rerun.
  - Check `git diff README.md`. It must show only the marked block, appended or replaced. If `README.md` holds another agent's uncommitted edits, stage only this hunk with `git add -p`.
- [ ] **Step 5: Add `docs/INVENTORY.md` rows** with verdict `keep`, each naming its user:
  - `backend/density_geom.py`, `backend/density.py`, `backend/density_alerts.py`, `backend/density_score.py`;
  - `scripts/density_compare.py`;
  - `evaluation/density_methods.json`;
  - `dist/density-methods.js`;
  - the new tests and `tests/density_sets.py`.
- [ ] **Step 6: Run** the test, the full suite and verify-demo. Expected: PASS, green, and `0`.
- [ ] **Step 7: Commit** `evaluation/density_methods.json`, the README hunk, `docs/INVENTORY.md` and the test. Message: `Density methods compared on 3 crowd sizes x 5 seeds, UWB noise On and Off; best on these simulated runs: <label>`.

---

## Self-review notes

- **Spec coverage:**

  | Spec section | Task |
  |---|---|
  | §2 five methods and defaults | 2, 3 |
  | §2 Method dropdown, Grid default | 7 |
  | §2 pure Python, bucket index | 1 |
  | §2 budget | 3, test; 10, measured |
  | §2 threshold, timing, matching | 4, 6 |
  | §2 outline, feed, nearest booth | 6, 7 |
  | §2 alert scope (every fresh position) | 6 |
  | §2 Reset and restart | 6, 7 |
  | §2 organizer app keeps the interface | `Method`, `Result` and `AlertTracker` are standalone |
  | §3 runs, sizes, seeds, minutes | 8, 10 |
  | §3 noise On/Off everywhere | 8 (paired), 9 (side by side), 10 (README) |
  | §3 `--quick` | 8, 10 |
  | §3 baselines | 2 |
  | §3 shared reference | 5 |
  | §3 every score | 5, 8 |
  | §3 mean ± sd per size | 8 |
  | §3 outputs (JSON, README, lab page with hint) | 8, 9, 10 |
  | §3 tests: hand sets | 2, 3 |
  | §3 tests: reference and scorer | 5 |
  | §3 tests: `--quick` | 8 |
  | §4 constraints | Global Constraints; the import guard in 1–5; verify-demo groups in 7 |
  | demo-package §3a (labels, tooltips, glossary, hints, empty states) | 7, 9 |

- **Names used across tasks:**
  - `Room`, `Buckets` and the geometry helpers (1 → 2, 3, 5).
  - `make_method`, `ALL_METHODS`, `DEMO_METHODS`, `LABELS`, `DEFAULTS`, `Hotspot`, `Result.density_at` (2 → 3, 6, 8).
  - `AlertTracker`, `AlertEvent`, `Episode` (4 → 5, 6, 8).
  - `reference_density`, `reference_hotspots`, `score_run`, `robustness`, `mean_sd` (5 → 8).
  - `set_density`, `density_method`, `density_threshold`, `nearest_booth`, the snapshot `density` key (6 → 7).
  - `SCORES`, `MARK_START`, `MARK_END`, `readme_block`, `write_block`, `parse_args`, `main` (8 → 10).
  - `DENSITY_METHODS_JSON`, `/api/density-methods`, `#dm-size`, `#dm-table`, `#dm-chart` (9).
