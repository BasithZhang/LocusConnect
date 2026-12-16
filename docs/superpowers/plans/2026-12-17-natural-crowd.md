# Natural Crowd Behaviour Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the live simulator's JuPedSim crowd (`backend/live_crowd.py`) look like visitors at a tech-convention booth event: varied pace, smooth starts, stops and turns, groups, browsing, natural standing, arrival waves and varied routes. Measure the result against the old crowd with `scripts/crowd_realism.py`, and pick the walking model by benchmark.

**Architecture:** Pure-Python rules and random draws go in a new `backend/crowd_rules.py`, and pure-Python realism metrics in a new `backend/crowd_metrics.py`. Both can be tested without jupedsim. The JuPedSim model table goes in a new `backend/crowd_models.py`. `LiveCrowd` keeps its public API and protocol and gains a `model` argument, `agents()`, and the behaviour layers. A Python-side speed controller ramps every agent's `desired_speed`, so even first-order models start and stop smoothly. The current crowd is frozen as `backend/live_crowd_classic.py`, so the "old" numbers can always be measured. `scripts/crowd_realism.py` runs both crowds headless, writes `evaluation/crowd_realism.json`, and rewrites one marked README subsection.

**Tech Stack:** Python 3.13, jupedsim 1.4.3, shapely, and pytest 8.4. Everything outside the simulator is pure Python, with no numpy.

**Spec:** `docs/superpowers/specs/2026-12-17-natural-crowd-design.md` (binding). Also `docs/superpowers/specs/2026-12-17-demo-package-design.md` §3a. This plan touches no UI, so §3a needs nothing here. Rendering smoothing (spec §6) is decided as **none**: truth dots and UWB dots stay raw.

## Global Constraints

- `backend/app.py` and the other fog-node modules never import jupedsim or numpy. `live_crowd.py`, `live_crowd_classic.py` and `crowd_models.py` are imported only by the simulator process, its tests and `scripts/crowd_realism.py`. `crowd_rules.py`, `crowd_metrics.py` and `demo_venue.py` are pure Python.
- The live_sim command protocol stays as it is: `place {tag,x,y}`, `people {n}`, `noise {on}`, `reset`. So do the `--tag-prefix`, `--no-noise` and `--dry-run` flags, and the `LiveCrowd(venue, people, seed, dt, tag_prefix)` signature (`model` is added as the last keyword).
- Real tags and `TEST#` tags behave exactly as today. `backend/uwb_model.py` does not change.
- Real time at 60 people: the sim steps at 20 Hz (`SIM_DT = 0.05`), and the mean sim time per step at 60 people is **at most 15 ms**.
- Determinism: every random draw comes from `self.rng` (`random.Random(seed)`), and the AnticipationVelocityModel's `rng_seed` comes from it too. The same seed gives the same run.
- Existing live_crowd tests are updated, not deleted. They still assert that arrivals reach the target, booths get visited, people leave by the door, and nobody stands inside a table.
- Spec values, verbatim: walking speed normal(1.25, 0.20) clipped to 0.6–1.8 m/s. Browsing speed is walking × 0.55. Radius uniform 0.18–0.25 m. Patience uniform 5–30 s. Other per-agent parameters vary ±20 %. Browsing applies within 1.5 m of a booth front, with a 20 % chance of one unplanned stop of 5–20 s per booth. Leaving speed is walking × 1.1. 40 % of arrivals are groups, of size 2 (60 %), 3 (30 %) or 4 (10 %), with followers within 1.2 m of the leader and a member dropped after 10 s stuck. Dwell is lognormal with median 45 s and σ 0.6, clipped to 10–240 s. People shuffle every 5–15 s within 0.3 m. Booth capacity defaults to strip area ÷ 0.8 m². The opening wave brings the target count within 60 s; after it, arrival gaps follow Poisson timing with a mean of 2 s, clipped to 0.3–8 s. Waypoint jitter is ±0.3 m, and routing keeps 0.3 m clearance.
- Another agent is editing `dist/`, `README.md`, `docs/INVENTORY.md` and `checks/`. Do not edit `dist/`, `docs/INVENTORY.md` or `checks/`. In `README.md`, only append or rewrite the block between `<!-- crowd-realism:start -->` and `<!-- crowd-realism:end -->`. Before each task run `git pull --rebase` if a remote is set, or otherwise `git status`, and do not overwrite their uncommitted files.
- Every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Dragging a simulated person who is in a group sends a burst of `place` commands. verify-demo's "drag release" sends about 13 in 0.8 s. The placed person must leave its group and carry on solo. If it was the leader, the next member becomes the leader. Nothing raises and no follower is left orphaned. Test in Task 7: `test_place_detaches_group_member_and_promotes_leader`.
2. `set_people` is lowered during the wave or while groups are inside. Whole units (a group or a solo person) leave, the active count settles at or below the target, and members still queued at the door are dropped. Test in Task 7: `test_lowering_people_removes_whole_groups`.
3. `reset` is sent while group members are queued at the door or people are waiting at a full booth. The room empties, the tag counter restarts, and nobody from the old run spawns afterwards. Test in Task 7: `test_reset_clears_door_queue_and_waiters`.
4. A bad `capacity` in `booths.json` (0, a negative number, or a non-number string) makes `load_venue` raise a `ValueError` that names the booth. A missing capacity gives the default. Test in Task 2: `test_capacity_invalid_raises`.
5. At 60 people every booth is over capacity, so waiting, skipping and leaving must not jam the door or the aisles: no overlaps and no stuck agents. Test in Task 7: `test_sixty_people_no_overlap_no_stuck`.

---

## How to run things (referenced by every task)

Run everything from the repo root, `C:/Users/USER/Documents/School Stuff/AY 2026-2027, 1st Sem/Fog Computing/LocusConnect-attendee-demo`.

- **Full suite:** `.venv/Scripts/python.exe -m pytest -q`. Expected: no failures. The count of skips without `data/` stays as it was before the task.
- **verify-demo** is needed by Tasks 4–7 and 9, which touch the sim. Use port **8021**, because 8014–8016 and 8732 belong to other work. Run it in PowerShell:

  ```powershell
  $dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid()); New-Item -ItemType Directory $dir | Out-Null
  $env:LOCUSCONNECT_PORT = "8021"; $env:LOCUSCONNECT_ATTENDEE_DIR = $dir
  $srv = Start-Process .venv\Scripts\python.exe -ArgumentList "-m","uvicorn","backend.app:app","--host","127.0.0.1","--port","8021" -PassThru -NoNewWindow
  Start-Sleep 6
  .venv\Scripts\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8021; $code = $LASTEXITCODE
  Stop-Process -Id $srv.Id; $code
  ```

  Expected: the last line prints `0`, and `verification/demo/` reports every group passed. If a group fails because of the other agent's in-progress `dist/` or `checks/` edits rather than the crowd, re-run once after their commit and note it. Never edit `checks/`.
- **Commit** (bash):

  ```bash
  git add <files> && git commit -F - <<'EOF'
  <message>

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  EOF
  ```

## File Structure

| File | Responsibility |
|---|---|
| `backend/live_crowd_classic.py` (new) | Frozen copy of today's `live_crowd.py` (`ClassicCrowd`), the "old" baseline for metrics only |
| `backend/crowd_rules.py` (new, pure) | Spec constants, the per-person random draws, `situation_speed`, `wave_gap` and `arrival_gap` |
| `backend/crowd_metrics.py` (new, pure) | `AgentInfo`, `Frame` and the §4 realism metrics |
| `backend/crowd_models.py` (new, jupedsim) | `ModelSpec`, the `MODELS` table (cfsm, avm, sfm, cfsm_v3) and building per-agent parameters |
| `backend/demo_venue.py` (modify) | `Booth.capacity` (optional), `booth_capacity()` and `strip_area()` |
| `backend/live_crowd.py` (modify) | Behaviour: speed controller, arrivals, visits, groups, `agents()` and `model=` |
| `scripts/crowd_realism.py` (new) | Headless benchmark of old vs new and of every model; writes the JSON and the README block |
| `evaluation/crowd_realism.json` (new, generated) | Numbers and model choice |
| `tests/test_fog_imports.py`, `tests/test_crowd_rules.py`, `tests/test_crowd_metrics.py`, `tests/test_live_crowd_behaviour.py`, `tests/test_crowd_realism.py` (new); `tests/test_live_sim.py`, `tests/test_demo_venue.py` (modify) | Tests |

`live_crowd.py` will grow to about 650 lines. That is acceptable: it is one class with one job. Do not split the group logic into another module.

---

### Task 1: Freeze the baseline crowd and guard the fog node's imports

**Files:**
- Create: `backend/live_crowd_classic.py`
- Test: `tests/test_fog_imports.py`, `tests/test_live_sim.py` (append one test)

**Interfaces:**
- Produces: `backend.live_crowd_classic.ClassicCrowd`, a byte-for-byte copy of today's `LiveCrowd` class body with the class renamed, plus the module docstring line "Frozen baseline (the crowd before 2026-12-17-natural-crowd); used only by scripts/crowd_realism.py." Its module constants (`RADIUS = 0.2` and the others) stay as they are. It is never changed after this task.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_fog_imports.py
import subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def test_fog_node_never_imports_jupedsim_or_numpy():
    code = ("import sys, backend.app, backend.crowd_rules, backend.crowd_metrics, backend.demo_venue;"
            "bad = {'jupedsim', 'numpy'} & set(sys.modules); assert not bad, bad")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
```

```python
# tests/test_live_sim.py (append)
def test_classic_crowd_still_runs():
    pytest.importorskip("jupedsim")
    from backend.live_crowd_classic import ClassicCrowd
    crowd = ClassicCrowd(load_venue(), people=6, seed=1)
    seen = set()
    for _ in range(150):
        seen.update(t for t, _, _ in crowd.step(0.2))
    assert len(seen) >= 4
```

- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_fog_imports.py tests/test_live_sim.py::test_classic_crowd_still_runs`. Expected: both FAIL. The first fails with `ModuleNotFoundError: backend.crowd_rules`, and the second because `live_crowd_classic` does not exist.
- [ ] **Step 3: Create `backend/live_crowd_classic.py`** (copy `backend/live_crowd.py`, then rename the class `LiveCrowd` → `ClassicCrowd`). Also create empty placeholder modules `backend/crowd_rules.py` and `backend/crowd_metrics.py`, each holding only a module docstring ("Pure Python; never imports numpy or jupedsim."), so the guard test can import them. Tasks 2 and 3 fill them in.
- [ ] **Step 4: Run them again.** Same command. Expected: PASS.
- [ ] **Step 5: Run the full suite.** Expected: green.
- [ ] **Step 6: Commit.** Message: `Freeze the pre-natural-crowd simulator as ClassicCrowd; test that the fog node never imports jupedsim or numpy`.

---

### Task 2: Pure crowd rules and booth capacity

**Files:**
- Modify: `backend/crowd_rules.py`, `backend/demo_venue.py`
- Test: `tests/test_crowd_rules.py` (new), `tests/test_demo_venue.py` (append)

**Interfaces:**
- Produces, in `backend/crowd_rules.py` (only `random` and `math`):
  - Constants: `WALK_MEAN = 1.25`, `WALK_SD = 0.20`, `WALK_MIN = 0.6`, `WALK_MAX = 1.8`, `BROWSE_FACTOR = 0.55`, `LEAVE_FACTOR = 1.1`, `RADIUS_RANGE = (0.18, 0.25)`, `PATIENCE_S = (5.0, 30.0)`, `PARAM_SPREAD = 0.2`, `GROUP_PROB = 0.4`, `GROUP_SIZES = ((2, 0.6), (3, 0.3), (4, 0.1))`, `FOLLOW_M = 1.2`, `MEMBER_STUCK_S = 10.0`, `DWELL_MEDIAN = 45.0`, `DWELL_SIGMA = 0.6`, `DWELL_MIN = 10.0`, `DWELL_MAX = 240.0`, `BROWSE_ZONE_M = 1.5`, `STOP_PROB = 0.2`, `STOP_S = (5.0, 20.0)`, `SHUFFLE_EVERY_S = (5.0, 15.0)`, `SHUFFLE_M = 0.3`, `WAVE_S = 60.0`, `GAP_MEAN = 2.0`, `GAP_MIN = 0.3`, `GAP_MAX = 8.0`, `WAYPOINT_JITTER_M = 0.3`, `ACCEL = 1.0`, `DECEL = 1.0`, `BRAKE_FLOOR = 0.2` (m/s², m/s² and m/s for the speed controller).
  - `walk_speed(rng) -> float`: normal(1.25, 0.2), then clipped.
  - `radius(rng) -> float`, `patience(rng) -> float`, `stop_duration(rng) -> float`, `shuffle_gap(rng) -> float`: uniform over their ranges.
  - `dwell(rng) -> float`: `rng.lognormvariate(math.log(45), 0.6)`, clipped to 10–240.
  - `vary(default: float, rng) -> float`: default × uniform(0.8, 1.2).
  - `group_size(rng) -> int`: 1 with probability 0.6. Otherwise one draw from `GROUP_SIZES` using `rng.choices`.
  - `arrival_gap(rng) -> float`: `rng.expovariate(1 / 2.0)`, clipped to 0.3–8.
  - `wave_gap(rng, now: float, wave_end: float, remaining: int) -> float`: `uniform(0.5, 1.0) * max(0.0, wave_end - now) / max(1, remaining)`. Each gap is at most a fair share of the time left, so the whole wave fits in 60 s.
  - `jitter_offset(rng) -> tuple[float, float]`: uniform ±0.3 on each axis.
  - `situation_speed(walk: float, phase: str, near_planned_booth: bool) -> float`: returns `walk * 1.1` if `phase == "leave"`, `walk * 0.55` if `phase in ("walk", "follow")` and `near_planned_booth`, and `walk` otherwise.
- Produces, in `backend/demo_venue.py`:
  - `Booth.capacity: int | None = None`, a new last field. It is loaded from the optional `"capacity"` key and must be an int ≥ 1 (a float that is a whole number is accepted). Anything else raises `ValueError(f"booth {bid}: capacity must be a whole number >= 1")`.
  - `strip_area(b: Booth) -> float`: the area rectangle's area, minus the table's area when the table lies inside the area rectangle (the island).
  - `booth_capacity(b: Booth) -> int`: `b.capacity`, or else `max(1, round(strip_area(b) / CAPACITY_M2))`, with `CAPACITY_M2 = 0.8`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_crowd_rules.py
import math, random, statistics
from backend import crowd_rules as cr

def _many(f, n=20000, seed=1):
    rng = random.Random(seed); return [f(rng) for _ in range(n)]

def test_walk_speed_distribution():
    v = _many(cr.walk_speed)
    assert min(v) >= 0.6 and max(v) <= 1.8
    assert abs(statistics.fmean(v) - 1.25) < 0.02 and 0.18 < statistics.pstdev(v) < 0.21

def test_uniform_draws_in_range():
    assert all(0.18 <= r <= 0.25 for r in _many(cr.radius))
    assert all(5 <= p <= 30 for p in _many(cr.patience))
    assert all(5 <= s <= 20 for s in _many(cr.stop_duration))
    assert all(5 <= s <= 15 for s in _many(cr.shuffle_gap))
    assert all(0.8 * 2.0 <= x <= 1.2 * 2.0 for x in _many(lambda r: cr.vary(2.0, r)))

def test_dwell_lognormal():
    d = _many(cr.dwell)
    assert min(d) >= 10 and max(d) <= 240
    assert abs(statistics.median(d) - 45) < 2
    assert abs(statistics.pstdev([math.log(x) for x in d]) - 0.6) < 0.04

def test_group_sizes():
    g = _many(cr.group_size)
    groups = [x for x in g if x > 1]
    assert abs(len(groups) / len(g) - 0.4) < 0.015
    for size, share in ((2, 0.6), (3, 0.3), (4, 0.1)):
        assert abs(groups.count(size) / len(groups) - share) < 0.02

def test_arrival_gap():
    gaps = _many(cr.arrival_gap)
    assert min(gaps) >= 0.3 and max(gaps) <= 8.0 and 1.9 < statistics.fmean(gaps) < 2.1

def test_wave_fits_in_sixty_seconds():
    rng, now, left = random.Random(2), 0.0, 60
    while left:
        now += cr.wave_gap(rng, now, 60.0, left); left -= 1
    assert now <= 60.0

def test_situation_speed():
    assert cr.situation_speed(1.2, "walk", True) == 1.2 * 0.55
    assert cr.situation_speed(1.2, "walk", False) == 1.2
    assert cr.situation_speed(1.2, "leave", True) == 1.2 * 1.1

def test_same_seed_same_draws():
    assert _many(cr.dwell, 50, 9) == _many(cr.dwell, 50, 9)
```

```python
# tests/test_demo_venue.py (append)
def test_capacity_default_and_override(tmp_path, monkeypatch):
    from backend.demo_venue import booth_capacity, strip_area
    v = load_venue()
    b = {x.id: x for x in v.booths}
    assert booth_capacity(b["edgemind"]) == 3            # 1.0 x 2.2 = 2.2 m2 / 0.8 -> 2.75 -> 3
    assert abs(strip_area(b["startup"]) - 8.8) < 1e-9    # 3.6 x 2.8 - 1.6 x 0.8
    assert booth_capacity(b["startup"]) == 11
    # explicit capacity: copy the venue folder to tmp_path, set "capacity": 2 on edgemind, monkeypatch VENUES_DIR
    ...  # assert load_venue(...) booth edgemind .capacity == 2 and booth_capacity(...) == 2

def test_capacity_invalid_raises(tmp_path, monkeypatch):
    # for bad in (0, -1, "lots", 2.5): write the copied booths.json with that capacity and
    # assert pytest.raises(ValueError, match="edgemind")
```

The `...` lines are a concrete recipe. Use `shutil.copytree(VENUES_DIR / "classroom_9x7", tmp_path / "classroom_9x7")`, edit the JSON, and run `monkeypatch.setattr(demo_venue, "VENUES_DIR", tmp_path)`.

- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_crowd_rules.py tests/test_demo_venue.py`. Expected: FAIL (`AttributeError` on `crowd_rules`, `ImportError` on `booth_capacity`).
- [ ] **Step 3: Implement** the interfaces above. `attendee_api.py` serialises booths field by field, so the new field changes no API output. Check this with `grep -n "capacity" backend/attendee_api.py` (expect no hits).
- [ ] **Step 4: Run them again.** Same command. Expected: PASS.
- [ ] **Step 5: Run the full suite** (including `tests/test_fog_imports.py`). Expected: green.
- [ ] **Step 6: Commit.** Message: `Crowd rules (spec draws, situation speed, wave and Poisson gaps) and optional booth capacity`.

---

### Task 3: Pure realism metrics

**Files:**
- Modify: `backend/crowd_metrics.py`
- Test: `tests/test_crowd_metrics.py` (new)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class AgentInfo`, with fields `tag: str`, `x: float`, `y: float`, `radius: float`, `phase: str`, `group: str | None`, `booth: str | None`, `goal_dist: float`, `walk_speed: float` and `cmd_speed: float`. Phases are `walk | follow | stay | wait | stop | gather | leave`. `group` is the leader's tag, which is also set on the leader itself. It is `None` for a solo person.
  - `Frame = tuple[float, list[AgentInfo]]`, holding `(t, agents)`.
  - `MOVING = ("walk", "follow", "leave")`.
  - `percentile(values: list[float], q: float) -> float`: linear interpolation, with `q` in 0–100. It returns `nan` for an empty list.
  - `speed_stats(frames) -> dict`, with keys `mean`, `sd`, `p5` and `p95`. It works per person: it takes the **median** measured speed over that person's "free-walking" samples, then summarises across people with ≥ 10 such samples. A sample is free walking when the phase is in `MOVING`, `cmd_speed >= 0.95 * walk_speed`, and `goal_dist >= 1.0`. Measured speed is the displacement between consecutive frames of the same tag ÷ Δt.
  - `accel_stats(frames) -> dict`, with keys `median` and `p95`. This is |v_k − v_{k−1}| / Δt, with finite-difference velocities, over triples of consecutive frames of a tag where either speed is ≥ 0.1 m/s.
  - `sharp_turns_per_min(frames, window_s=0.5) -> float`: counts events where the heading at t and the heading at t + 0.5 s differ by more than 90°, with speed ≥ 0.3 m/s at both ends. A person is not counted again within 0.5 s. The count is divided by the moving person-minutes (samples whose phase is in `MOVING` × Δt / 60).
  - `overlaps(frames, tol=0.01) -> int`: pair-frames whose distance is less than `r_i + r_j - tol`. The 1 cm tolerance absorbs rounding positions to the millimetre.
  - `stuck_agents(frames, window_s=20.0) -> int`: distinct tags that, for some 20 s window, are in `MOVING` with `goal_dist >= 0.5` at every sample and have a net displacement under 0.3 m.
  - `group_share(frames) -> float`: distinct tags ever seen with `group` set, divided by distinct tags.
  - `lognormal_cdf(x, median=45.0, sigma=0.6, lo=10.0, hi=240.0) -> float`: the CDF of the clipped lognormal, using `math.erf`.
  - `dwell_stats(stays: list[float]) -> dict`, with keys `n`, `median`, `log_sd`, and `ks` (the Kolmogorov–Smirnov D against `lognormal_cdf`).
  - `summarize(frames, stays, ms_per_step: list[float]) -> dict`, a flat dict with keys `speed_mean`, `speed_sd`, `speed_p5`, `speed_p95`, `accel_median`, `accel_p95`, `sharp_turns_per_min`, `overlaps`, `stuck`, `group_share`, `dwell_n`, `dwell_median`, `dwell_log_sd`, `dwell_ks`, `ms_per_step_mean`, `ms_per_step_p95` and `people_seen`.

- [ ] **Step 1: Write the failing tests** (synthetic frames, Δt = 0.1 s):

```python
from backend import crowd_metrics as cm
A = lambda tag, x, y, **k: cm.AgentInfo(tag, x, y, k.get("r", 0.2), k.get("phase", "walk"), k.get("group"),
                                       None, k.get("gd", 5.0), 1.0, 1.0)

def line(tag, v, n, phase="walk"):                      # straight walk at v m/s along x
    return [(i * 0.1, [A(tag, i * 0.1 * v, 1.0, phase=phase)]) for i in range(n)]

def test_straight_walk_has_no_accel_or_turns():
    f = line("a", 1.2, 100)
    assert cm.accel_stats(f)["p95"] < 1e-6 and cm.sharp_turns_per_min(f) == 0
    assert abs(cm.speed_stats(f)["mean"] - 1.2) < 1e-6

def test_u_turn_counts_one_sharp_turn():
    out = [(i * 0.1, [A("a", i * 0.1, 1)]) for i in range(20)]
    out += [((20 + i) * 0.1, [A("a", 1.9 - i * 0.1, 1)]) for i in range(20)]
    assert cm.sharp_turns_per_min(out) > 0
    assert round(cm.sharp_turns_per_min(out) * (39 * 0.1 / 60)) == 1

def test_overlap_uses_sum_of_radii():
    assert cm.overlaps([(0.0, [A("a", 0, 0, r=0.25), A("b", 0.4, 0, r=0.2)])]) == 1
    assert cm.overlaps([(0.0, [A("a", 0, 0, r=0.2), A("b", 0.4, 0, r=0.2)])]) == 0

def test_stuck_only_when_trying_to_move():
    still = [(i * 0.1, [A("a", 1, 1)]) for i in range(250)]                 # walk, goal 5 m away, not moving
    assert cm.stuck_agents(still) == 1
    standing = [(i * 0.1, [A("a", 1, 1, phase="stay")]) for i in range(250)]
    assert cm.stuck_agents(standing) == 0

def test_group_share():
    f = [(0.0, [A("a", 0, 0, group="a"), A("b", 1, 0, group="a"), A("c", 2, 0), A("d", 3, 0)])]
    assert cm.group_share(f) == 0.5

def test_dwell_ks_small_for_true_lognormal():
    import random
    from backend.crowd_rules import dwell
    rng = random.Random(3)
    s = cm.dwell_stats([dwell(rng) for _ in range(2000)])
    assert s["ks"] < 0.04 and abs(s["median"] - 45) < 3

def test_percentile_matches_linear_interpolation():
    assert cm.percentile([1, 2, 3, 4], 50) == 2.5 and cm.percentile([5], 95) == 5
```

- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_crowd_metrics.py`. Expected: FAIL (`AttributeError`).
- [ ] **Step 3: Implement** the interfaces in pure Python, using only `math`, `statistics` and `dataclasses`.
- [ ] **Step 4: Run them again.** Expected: PASS.
- [ ] **Step 5: Run the full suite.** Expected: green.
- [ ] **Step 6: Commit.** Message: `Realism metrics for the live crowd (speed, acceleration, sharp turns, overlaps, stuck, groups, dwell)`.

---

### Task 4: Model table, per-person variation and the speed controller

**Files:**
- Create: `backend/crowd_models.py`
- Modify: `backend/live_crowd.py`
- Test: `tests/test_live_crowd_behaviour.py` (new)

**Interfaces:**
- Consumes: `crowd_rules.*` and `crowd_metrics.AgentInfo` (Tasks 2 and 3).
- Produces, in `backend/crowd_models.py`:
  - `@dataclass(frozen=True) class ModelSpec`, with fields `name: str`, `make: Callable[[random.Random], object]` (it builds the jps model and draws `rng_seed=rng.getrandbits(63)` for AVM), `params: type` (the `*AgentParameters` class) and `varied: dict[str, float]` (per-agent parameter → its default).
  - `MODELS: dict[str, ModelSpec]`, with keys `"cfsm"`, `"avm"`, `"sfm"` and `"cfsm_v3"`. The varied parameters, with their jupedsim 1.4.3 defaults, are:
    - cfsm: `time_gap` 1.0.
    - avm: `time_gap` 1.06, `anticipation_time` 1.0, `reaction_time` 0.3, `strength_neighbor_repulsion` 8.0, `range_neighbor_repulsion` 0.1.
    - sfm: `reaction_time` 0.5, `agent_scale` 2000, `obstacle_scale` 2000, `force_distance` 0.08, `mass` 80.0.
    - cfsm_v3: `time_gap` 1.0, `strength_neighbor_repulsion` 8.0, `range_neighbor_repulsion` 0.1.
  - `agent_parameters(spec, rng, position, journey_id, stage_id, desired_speed, radius) -> object`: builds `spec.params(...)` with each varied value set by `crowd_rules.vary(default, rng)`, in sorted key order so draws are deterministic.
- Produces, in `backend/live_crowd.py`:
  - `DEFAULT_MODEL = "cfsm"` (Task 9 may change it).
  - `LiveCrowd(venue, people=25, seed=None, dt=SIM_DT, tag_prefix="S", model: str = DEFAULT_MODEL)`, which raises `ValueError(f"unknown model {model!r}; one of cfsm, avm, sfm, cfsm_v3")`.
  - `LiveCrowd.agents() -> list[AgentInfo]`, in the same order as `positions()`.
  - `LiveCrowd._target_speed(p) -> float`, the situation speed before ramping. It is named so tests can monkeypatch it.
  - `_Person` gains `walk: float`, `radius: float`, `cmd: float = 0.0` (the speed currently sent to jupedsim), `group: str | None = None`, `offset: tuple[float, float]`, `patience: float` and `rolled: set[str]`. The old `speed` field is removed, and `walk` replaces it.

Approach:
- Every agent uses the existing direct-steering stage. Change the target with `sim.agent(aid).target = ...` and the speed with `sim.agent(aid).model.desired_speed = v`. All four models support both (checked in jupedsim 1.4.3).
- The radius comes from `crowd_rules.radius`. `MIN_GAP` stays 0.5 m (≥ 0.25 + 0.25).
- Speed controller, run in `_tick` for every person with an agent:
  - `want = self._target_speed(p)`.
  - Braking: when `p.phase` is in `("walk", "follow", "leave")`, `want = min(want, max(BRAKE_FLOOR, sqrt(2 * DECEL * max(0, dist_to_final_goal - REACHED))))`. The final goal is `p.goal`, not the next waypoint.
  - Ramp: `p.cmd = min(want, p.cmd + ACCEL * dt)` when rising, and `max(want, p.cmd - DECEL * dt)` when falling.
  - Write `model.desired_speed` only when the value changes by more than 1e-4, for performance.
  - A newly added agent starts with `cmd = 0`.
- `_target_speed(p)` returns `situation_speed(p.walk, p.phase, near)`. Here `near` means the person is within 1.5 m (`Rect.distance_outside(x, y) <= BROWSE_ZONE_M`) of the presence strip of the booth they are walking to, or of any booth still in their plan. Standing phases (`stay`, `wait`, `stop`, `gather`) return 0 once at their spot. Tasks 6 and 7 add the other phases.
- `agents()` builds `AgentInfo`. `goal_dist` is `math.dist(pos, p.goal)`, and `cmd_speed` is `p.cmd`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_live_crowd_behaviour.py
import math, statistics, time
import pytest
jps = pytest.importorskip("jupedsim")
from backend.demo_venue import load_venue
from backend.live_crowd import LiveCrowd, SIM_DT
from backend.crowd_models import MODELS
from backend import crowd_rules as cr

def run(crowd, seconds, dt=0.2, every=None):
    for i in range(int(round(seconds / dt))):
        crowd.step(dt)
        if every: every(i * dt + dt, crowd.agents())

def test_unknown_model_rejected():
    with pytest.raises(ValueError, match="unknown model"):
        LiveCrowd(load_venue(), model="nope")

@pytest.mark.parametrize("model", sorted(MODELS))
def test_every_model_walks_the_room(model):
    v = load_venue(); crowd = LiveCrowd(v, people=10, seed=4, model=model)
    def check(t, agents):
        for a in agents:
            assert 0 < a.x < v.width and 0 < a.y < v.depth
            assert not any(o.contains(a.x, a.y) for o in v.obstacles)
            assert 0.18 <= a.radius <= 0.25
    run(crowd, 30, every=check)

def test_per_person_variation():
    crowd = LiveCrowd(load_venue(), people=30, seed=5); run(crowd, 70)
    a = crowd.agents()
    assert len(a) >= 20 and all(0.6 <= x.walk_speed <= 1.8 for x in a)
    assert statistics.pstdev(x.walk_speed for x in a) >= 0.12
    assert len({round(x.radius, 3) for x in a}) > 5

def test_speed_ramps_up_no_faster_than_accel():
    crowd = LiveCrowd(load_venue(), people=15, seed=6); last = {}
    for _ in range(1200):                                   # 60 s at SIM_DT
        crowd.step(SIM_DT)
        for a in crowd.agents():
            if a.tag in last:
                assert a.cmd_speed - last[a.tag] <= cr.ACCEL * SIM_DT + 1e-9
            last[a.tag] = a.cmd_speed

def test_same_seed_same_run_and_different_seed_differs():
    def trace(seed):
        c = LiveCrowd(load_venue(), people=12, seed=seed); return [c.step(0.2) for _ in range(300)]
    assert trace(7) == trace(7) and trace(7) != trace(8)

def test_sixty_people_within_budget():
    crowd = LiveCrowd(load_venue(), people=60, seed=9)
    crowd.step(90.0)                                        # wave in (Task 5)
    times = []
    for _ in range(200):
        t0 = time.perf_counter(); crowd.step(SIM_DT); times.append((time.perf_counter() - t0) * 1000)
    assert len(crowd.positions()) >= 50
    assert statistics.fmean(times) <= 15.0, statistics.fmean(times)
```

- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_live_crowd_behaviour.py`. Expected: FAIL (`ModuleNotFoundError: backend.crowd_models`). `test_sixty_people_within_budget` may fail its `>= 50` check until Task 5 adds the wave. Before Task 5, arrivals at 1–3 s gaps give about 45 people by 90 s, so for now mark that assert `# needs Task 5 wave`, use `>= 40`, and raise it to `>= 50` in Task 5.
- [ ] **Step 3: Implement** `crowd_models.py` and the `live_crowd.py` changes above. The existing tests in `tests/test_live_sim.py` must stay unchanged and green.
- [ ] **Step 4: Run them again.** Run `tests/test_live_crowd_behaviour.py` and `tests/test_live_sim.py`. Expected: PASS.
- [ ] **Step 5: Run the full suite**, then **verify-demo**. Expected: green, and exit code 0.
- [ ] **Step 6: Commit.** Message: `Live crowd: per-person speed, radius and model parameters; smooth speed ramp; model table (cfsm, avm, sfm, cfsm_v3)`.

---

### Task 5: Arrival wave and Poisson arrivals

**Files:**
- Modify: `backend/live_crowd.py`
- Test: `tests/test_live_crowd_behaviour.py` (append); `tests/test_live_crowd_behaviour.py::test_sixty_people_within_budget` (raise to `>= 50`)

**Interfaces:**
- Consumes: `crowd_rules.wave_gap` and `crowd_rules.arrival_gap`.
- Produces: `LiveCrowd._wave_end: float`. A wave is running while `self.time < self._wave_end`.

Approach:
- `_start_fresh(at)` sets `_wave_end = at + WAVE_S` and `_next_arrival = at`. That covers both startup and `reset`.
- `set_people(n)` with a higher target than before sets `_wave_end = self.time + WAVE_S`. A lower target leaves the wave alone.
- After each successful arrival, `_balance` sets the next gap:
  - during the wave: `wave_gap(rng, now, _wave_end, remaining)`, where `remaining = target - active` after this arrival;
  - after the wave: `arrival_gap(rng)`.
- If the door spot is not free, retry on the next tick, as today.
- Remove `ARRIVAL_GAP_S`.

- [ ] **Step 1: Write the failing tests**

```python
def test_wave_brings_target_within_sixty_seconds():
    crowd = LiveCrowd(load_venue(), people=30, seed=11); seen = set()
    run(crowd, 66, every=lambda t, a: seen.update(x.tag for x in a))
    assert len(seen) >= 30

def test_raising_people_starts_a_new_wave():
    crowd = LiveCrowd(load_venue(), people=5, seed=12); run(crowd, 70)
    crowd.set_people(25); run(crowd, 66)
    assert len(crowd.positions()) >= 22

def test_gaps_after_the_wave_are_at_least_0_3_s():
    crowd = LiveCrowd(load_venue(), people=10, seed=13); first = {}
    run(crowd, 400, dt=SIM_DT, every=lambda t, a: [first.setdefault(x.tag, t) for x in a])
    late = sorted(t for t in first.values() if t > 70)
    assert len(late) >= 5 and all(b - a >= 0.3 - SIM_DT - 1e-9 for a, b in zip(late, late[1:]))
```

- [ ] **Step 2: Run them.** Expected: `test_wave_brings_target_within_sixty_seconds` FAILS (about 30 people takes about 60 s at 1–3 s gaps, but people seen at 66 s falls below 30 for this seed). If it passes by chance, tighten the run to 62 s, which must FAIL before the change and PASS after.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them again,** together with the existing `test_set_people_and_reset` in `tests/test_live_sim.py`. Expected: PASS. That test's first-step `all(t == "S001")` still holds, because the second wave gap at target 3 is ≥ 15 s.
- [ ] **Step 5: Run the full suite**, then **verify-demo**. Expected: green, and 0. The "simulation crowd" group needs ≥ 5 people within 30 s. A 25-person wave gives about 12.
- [ ] **Step 6: Commit.** Message: `Live crowd: arrival wave (target within 60 s), then Poisson arrivals (mean 2 s, 0.3-8 s)`.

---

### Task 6: Booth visits: dwell, shuffle, capacity and patience, unplanned stops, waypoint jitter

**Files:**
- Modify: `backend/live_crowd.py`
- Test: `tests/test_live_crowd_behaviour.py` (append)

**Interfaces:**
- Consumes: `crowd_rules.dwell`, `patience`, `stop_duration`, `shuffle_gap`, `jitter_offset` and `STOP_PROB`; `demo_venue.booth_capacity`.
- Produces:
  - `LiveCrowd.stops: list[tuple[str, str, float]]`, recording `(tag, booth_id, seconds)` when an unplanned stop starts.
  - `LiveCrowd.skipped: list[tuple[str, str, float]]`, recording `(tag, booth_id, seconds_waited)` when patience runs out.
  - `LiveCrowd._jittered(pt, offset) -> tuple[float, float]`.
  - `LiveCrowd._occupancy(booth_id) -> int`: the people whose `booth == booth_id` and whose phase is `walk` or `stay`. People in `wait` do not count.
  - `reset()` also clears `stops` and `skipped`.

Approach:
- **Dwell.** `_stay` sets `stay_until = time + dwell(rng)`. Remove `STAY_S`.
- **Shuffle.** On entering `stay`, set `p.next_shuffle = time + shuffle_gap(rng)`. When it comes due, try up to 10 candidates. A candidate is `spot + (r cos a, r sin a)`, with `r ≤ SHUFFLE_M` and an angle drawn from the RNG. Accept the first one that passes `_in_area(booth, ...)` and `safe.contains`, and is at least `p.radius + q.radius + 0.1` from every other agent. Set the target to it. The phase stays `stay`, and `_target_speed` gives `0.55 × walk` while the person is more than 0.05 m from the shuffle spot. Then reschedule. The person keeps the same `stay_start`.
- **Capacity and patience.** In `_next_leg`, before routing to booth `b`, check `_occupancy(b) >= booth_capacity(b)`. If the booth is full:
  - set `phase = "wait"`, `p.booth = b` and `p.wait_until = time + p.patience`;
  - route to a queue spot: up to 30 random points in `safe` that lie outside the strip but within 1.0 m of it (`0 < distance_outside <= 1.0`); if none, use the current position.
  - Each tick while waiting: once `_occupancy(b) < cap`, set `phase = "walk"` and route to `_standing_point(b)`.
  - When `time >= wait_until`, append to `skipped`, then call `_next_leg` with `browse=False`.
  - Waiting people shuffle like staying people, but at their queue spot.
- **Unplanned stops.** In `_update`, for a person whose phase is `walk` and who is not in a group as a follower, check every booth `b` that is not in `p.rolled`, is not `p.booth`, and is within `BROWSE_ZONE_M` of its strip. Add `b` to `rolled`. With probability `STOP_PROB`:
  - set `phase = "stop"`, `stop_until = time + stop_duration(rng)` and target = the current position, and append to `stops`;
  - when the stop ends, restore `phase = "walk"` and re-route to `p.goal`.
  Each booth rolls once per person, so there is at most one stop per booth.
- **Waypoint jitter.** At arrival, set `p.offset = jitter_offset(rng)`. In `_route`, every intermediate waypoint (not the final goal) becomes `_jittered(wp, p.offset)`. That tries `wp + offset`, then `wp + offset/2`, then `wp`, and returns the first that `self.safe` contains. This keeps the 0.3 m clearance.
- `_unstick` treats `wait` like `walk`, using the queue spot as the goal.

- [ ] **Step 1: Write the failing tests**

```python
from dataclasses import replace
from backend.demo_venue import booth_capacity

def _units_staying(agents):
    out = {}
    for a in agents:
        if a.phase == "stay" and a.booth:
            out.setdefault(a.booth, set()).add(a.group or a.tag)
    return out

def test_dwell_is_lognormal():
    crowd = LiveCrowd(load_venue(), people=30, seed=21); stays = []
    for _ in range(2000):                                    # 400 s
        crowd.step(0.2); stays += [s for _, _, s in crowd.pop_finished()]
    assert len(stays) >= 40 and min(stays) >= 9.9 and max(stays) <= 300
    assert 33 <= statistics.median(stays) <= 60

def test_full_booths_make_people_wait_then_skip():
    v = load_venue(); v = replace(v, booths=[replace(b, capacity=1) for b in v.booths])
    crowd = LiveCrowd(v, people=20, seed=22)
    run(crowd, 240, every=lambda t, a: [None for b, u in _units_staying(a).items() if len(u) > 1 and
                                        pytest.fail(f"{b} over capacity at {t}: {u}")])
    assert crowd.skipped and all(w <= 30.5 for _, _, w in crowd.skipped)

def test_unplanned_stops_at_most_once_per_booth():
    crowd = LiveCrowd(load_venue(), people=40, seed=23); run(crowd, 300)
    keys = [(t, b) for t, b, _ in crowd.stops]
    assert keys and len(keys) == len(set(keys)) and all(5 <= s <= 20 for _, _, s in crowd.stops)

def test_standing_people_shuffle_inside_the_strip():
    v = load_venue(); booths = {b.id: b for b in v.booths}
    crowd = LiveCrowd(v, people=15, seed=24); start, moved = {}, set()
    def check(t, agents):
        for a in agents:
            if a.phase == "stay" and a.booth:
                b = booths[a.booth]
                assert b.area.distance_outside(a.x, a.y) <= 0.05 and not b.table.contains(a.x, a.y)
                s = start.setdefault((a.tag, a.booth), (t, a.x, a.y))
                if math.dist(s[1:], (a.x, a.y)) >= 0.05: moved.add((a.tag, a.booth))
    run(crowd, 300, every=check)
    assert len(moved) >= 5

def test_waypoint_jitter_stays_in_safe_area():
    from shapely.geometry import Point
    crowd = LiveCrowd(load_venue(), people=1, seed=25)
    for x in [0.5 + 0.5 * i for i in range(17)]:
        for y in [0.5 + 0.5 * j for j in range(13)]:
            if crowd.safe.contains(Point(x, y)):
                for off in [(0.3, 0.3), (-0.3, 0.3), (0.3, -0.3), (-0.3, -0.3)]:
                    jx, jy = crowd._jittered((x, y), off)
                    assert crowd.safe.contains(Point(jx, jy)) and math.dist((x, y), (jx, jy)) <= 0.43
```

- [ ] **Step 2: Run them.** Expected: FAIL. `stops`, `skipped` and `_jittered` are missing, and the dwell median is wrong (it is about 70 with uniform 20–120).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them again,** together with all of `tests/test_live_sim.py`. Expected: PASS. In particular, `test_crowd_visits_booths` still finds ≥ 60 % of early arrivals standing ≥ 20 s, because a shuffle never leaves the strip.
- [ ] **Step 5: Run the full suite**, then **verify-demo**. Expected: green, and 0.
- [ ] **Step 6: Commit.** Message: `Live crowd: lognormal dwell, shuffling, booth capacity with patience, unplanned stops, waypoint jitter`.

---

### Task 7: Groups

**Files:**
- Modify: `backend/live_crowd.py`
- Test: `tests/test_live_crowd_behaviour.py` (append), `tests/test_live_sim.py` (update `test_set_people_and_reset`)

**Interfaces:**
- Consumes: `crowd_rules.group_size`, `FOLLOW_M` and `MEMBER_STUCK_S`.
- Produces:
  - `_Person.group: str | None` holds the leader's tag (set on the leader too). `_Person.members: list[str]` is set on the leader only.
  - `LiveCrowd._door_queue: list[_Person]` holds members waiting to spawn.
  - `LiveCrowd.groups() -> dict[str, list[str]]` maps each leader to its current members. Tests use it.

Approach:
- **Arrival.** `g = min(group_size(rng), target - active)`. The leader spawns as today and holds the plan. Each of the `g - 1` members gets its own `walk`, `radius`, `patience` and model parameters, plus `offset` = a random point within 0.6 m of the leader. Members go into `_door_queue`. Each tick, at most one queued member spawns, when a door spot is free. Queued members count as active in `_balance`. A group shares one plan: members do not choose booths.
- **Following.** The member phase is `follow`. Every 5 ticks (0.25 s), the member's target becomes `leader position + offset`, snapped with `_snap`. If the member is more than 2.5 m from the leader, route to the leader with `routing.compute_waypoints`, at most once per second.
- **Follow speed** (from `_target_speed`):
  - when the member is more than `FOLLOW_M` from its slot: `min(1.8, max(p.walk, leader.cmd) * 1.2)`;
  - otherwise: `leader.cmd`;
  - 0 when the member is within 0.1 m of the slot and the leader is not moving.
  The leader's own target speed is multiplied by 0.7 while any non-queued member is more than `FOLLOW_M` from it. This keeps the group within 1.2 m.
- **At a booth.** When the leader starts `stay`, each member routes to its own `_standing_point(booth)` with `phase = "walk"` and `booth` set. The leader's `stay_until` is fixed only when every member is in `stay` at that booth or has been dropped: `stay_until = that time + group dwell`, where the dwell is drawn once by the leader. Members share the leader's `stay_until`. When it comes, every member ends its stay in the same tick (`_finished` gets one entry each) and goes back to `follow`. Waiting at a full booth: only the leader checks capacity and waits. Members follow.
- **Leaving.** The leader routes to the door. On reaching it, the leader switches to `gather` (standing, target = its position) until every member has been removed or dropped. Members in a leaving group route to their own door point and are removed on arrival. The leader is removed last.
- **Stuck member.** A member that has been more than `FOLLOW_M` from its slot with no 0.1 m progress for `MEMBER_STUCK_S` is dropped. It becomes solo: `group = None` and a copy of the leader's remaining plan, and it calls `_next_leg`. The leader removes it from `members`.
- **Unplanned stops.** Only leaders and solo people roll for them.
- **`place(tag)`** detaches the placed person. If it was a member, it becomes solo with a copy of the remaining plan. If it was the leader, the first member becomes the leader, inheriting the plan, phase, booth, `stay_until` and `members`, and the old leader becomes solo with a copy of the plan.
- **Lowering people.** Early leavers are chosen by unit: shuffle the units (a solo person or a whole group), then send whole units to `_leave` until `active <= target`. Queued members of a leaving group are dropped from `_door_queue`.
- **`reset`** clears `_door_queue` too.

- [ ] **Step 1: Write the failing tests** (in `tests/test_live_crowd_behaviour.py` unless noted)

```python
from backend import crowd_metrics as cm

def test_groups_arrive_share_and_stay_close():
    crowd = LiveCrowd(load_venue(), people=40, seed=31); frames = []; near = total = 0
    def rec(t, agents):
        nonlocal near, total
        frames.append((t, agents)); pos = {a.tag: a for a in agents}
        for a in agents:
            if a.phase == "follow" and a.group in pos and pos[a.group].phase == "walk":
                total += 1; near += math.dist((a.x, a.y), (pos[a.group].x, pos[a.group].y)) <= cr.FOLLOW_M
    run(crowd, 180, every=rec)
    assert 0.4 <= cm.group_share(frames) <= 0.8
    assert total > 100 and near / total >= 0.8

def test_group_members_end_a_stay_together():
    crowd = LiveCrowd(load_venue(), people=30, seed=32); ends = {}
    for i in range(1500):
        crowd.step(0.2)
        for tag, booth, _ in crowd.pop_finished():
            ends.setdefault((i, booth), set()).add(tag)
    assert any(len(tags) >= 2 for tags in ends.values())

def test_stuck_member_is_dropped_after_ten_seconds(monkeypatch):
    crowd = LiveCrowd(load_venue(), people=20, seed=33); run(crowd, 20)
    leader, members = next((l, m) for l, m in crowd.groups().items() if m)
    victim = members[-1]; real = LiveCrowd._target_speed
    monkeypatch.setattr(LiveCrowd, "_target_speed", lambda self, p: 0.0 if p.tag == victim else real(self, p))
    run(crowd, 14)
    assert victim not in crowd.groups().get(leader, []) and crowd.people[victim].group is None

def test_place_detaches_group_member_and_promotes_leader():
    crowd = LiveCrowd(load_venue(), people=20, seed=34); run(crowd, 25)
    leader, members = next((l, m) for l, m in crowd.groups().items() if len(m) >= 2)
    for _ in range(13):                                # a drag burst
        crowd.place(leader, 4.5, 2.0); crowd.step(0.05)
    g = crowd.groups()
    assert crowd.people[leader].group is None and members[0] in g and members[1] in g[members[0]]
    run(crowd, 30)                                      # no exception, everyone still routed

def test_lowering_people_removes_whole_groups():
    crowd = LiveCrowd(load_venue(), people=30, seed=35); run(crowd, 30)
    crowd.set_people(4); run(crowd, 120)
    active = [a for a in crowd.agents() if a.phase != "leave"]
    assert len(active) <= 4 and not crowd._door_queue

def test_reset_clears_door_queue_and_waiters():
    crowd = LiveCrowd(load_venue(), people=40, seed=36); run(crowd, 3)
    crowd.reset(); tags = [t for t, _, _ in crowd.step(0.2)]
    assert tags and set(tags) <= {"S001", "S002", "S003", "S004"}
    assert not crowd.skipped and all(p.tag <= "S004" for p in crowd._door_queue)

def test_sixty_people_no_overlap_no_stuck():
    crowd = LiveCrowd(load_venue(), people=60, seed=37); frames = []
    for i in range(1800):                               # 180 s at 0.1 s
        crowd.step(0.1); frames.append((i * 0.1, crowd.agents()))
    assert cm.overlaps(frames) == 0 and cm.stuck_agents(frames) == 0
```

In `tests/test_live_sim.py`, update `test_set_people_and_reset` so it keeps every assertion except that the first step after the reset now checks `tags and set(tags) <= {"S001", "S002", "S003"}`. A group of up to 3 may now arrive first, because the target is 3 and the group size is clipped to the target.

- [ ] **Step 2: Run them.** Expected: FAIL (`AttributeError: groups`, and the group share is 0).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them again,** together with all of `tests/test_live_sim.py` and the Task 4–6 tests. Expected: PASS, with `test_sixty_people_within_budget` still ≤ 15 ms. If `test_sixty_people_no_overlap_no_stuck` fails, use superpowers:systematic-debugging. Likely causes are the door queue spawn gap, the queue spots, and `gather` blocking the door: `gather` must stand at a door point at least 0.6 m from the door span's centre. Never loosen the assertion.
- [ ] **Step 5: Run the full suite**, then **verify-demo**. Expected: green, and 0. The "drag release" group drags a simulated person that may be a group member.
- [ ] **Step 6: Commit.** Message: `Live crowd: groups of 2-4 that share a plan and dwell, follow within 1.2 m, wait for each other, drop a stuck member`.

---

### Task 8: `scripts/crowd_realism.py` and the README subsection

**Files:**
- Create: `scripts/crowd_realism.py`
- Modify: `README.md`, appending one subsection only
- Test: `tests/test_crowd_realism.py` (new)

**Interfaces:**
- Consumes: `ClassicCrowd` (Task 1), `LiveCrowd(model=...)` and `MODELS` (Task 4), and `crowd_metrics.summarize`/`AgentInfo` (Task 3).
- Produces, in `scripts/crowd_realism.py`:
  - `SAMPLE_DT = 0.1`; `BUDGET_MS = 15.0`; `MARK_START = "<!-- crowd-realism:start -->"`; `MARK_END = "<!-- crowd-realism:end -->"`.
  - `classic_agents(crowd) -> list[AgentInfo]`: built from `crowd.people`, with `radius = 0.2`, `walk_speed = cmd_speed = p.speed`, `group = None`, `booth = p.booth` and `goal_dist = dist(pos, p.goal)`.
  - `run_once(model: str, seed: int, seconds: float, people: int) -> tuple[list[Frame], list[float]]`: steps `SAMPLE_DT`, collects frames and `pop_finished` stays. `model == "classic"` uses `ClassicCrowd`.
  - `perf(model: str, people: int, seed: int, warm_s: float = 90.0, ticks: int = 400) -> list[float]`: wall-clock ms per `step(SIM_DT)` after the warm-up.
  - `aggregate(per_seed: list[dict]) -> dict`: sums `overlaps`, `stuck`, `dwell_n` and `people_seen`, and takes the mean of the rest. It keeps `per_seed`.
  - `criteria(new: dict, old: dict) -> dict[str, bool]`, with keys:
    - `speed_sd`: `speed_sd >= 0.15`;
    - `accel_p95`: `accel_p95 < old accel_p95`;
    - `overlaps`: `== 0`;
    - `stuck`: `== 0`;
    - `dwell`: `abs(dwell_median - 45) <= 9 and dwell_ks <= 0.15`;
    - `perf`: `ms_per_step_mean <= 15`.
  - `choose_model(runs: dict[str, dict]) -> dict`, returning `{"chosen": str, "fallback": bool, "reason": str}`. This is the spec's rule plus the fallback:
    - the candidates are `avm`, `sfm` and `cfsm_v3` with `overlaps == 0`, `stuck == 0`, `ms_per_step_mean <= 15` and `accel_p95 < runs["cfsm"]["accel_p95"]`;
    - pick the lowest `accel_p95`, and on a tie, the fewest `sharp_turns_per_min`;
    - if there are no candidates, choose `"cfsm"` with `fallback: True` and a reason naming the reason each model failed.
  - `readme_block(report) -> str`: the markdown between the markers. It holds a line "Model: **<chosen>** (fallback: yes/no). <reason>." and a table with rows for each §4 measure and columns `Measure | Old crowd | New crowd (<chosen>) | Target | Met`. After that comes a one-line-per-model benchmark list: `accel p95`, `sharp turns/min`, `overlaps`, `stuck` and `ms/step`. It ends with the regeneration command.
  - `write_readme(path: Path, block: str) -> None`: replaces the text between the markers. If they are absent, it appends `\n## Crowd realism (live simulator)\n\n` + the markers + the block at the end of the file. It never touches other text.
  - `main(argv) -> int`, with flags `--seeds 3`, `--seconds 420`, `--people 40`, `--perf-people 60`, `--models classic,cfsm,avm,sfm,cfsm_v3`, `--out evaluation/crowd_realism.json`, `--readme README.md`, `--no-readme`, and `--quick` (sets seeds 1, seconds 60, people 10, perf ticks 40 and warm-up 20 s).
  - JSON layout: `{"schema_version": 1, "generated": iso8601, "config": {...}, "runs": {model: aggregate}, "criteria": {model: criteria(run, runs["classic"]) for every new model}, "model_choice": choose_model(runs)}`. Seeds are `1..N`, and each model uses the same seeds.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_crowd_realism.py
import json, importlib.util
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parent.parent

def _mod():
    spec = importlib.util.spec_from_file_location("crowd_realism", ROOT / "scripts" / "crowd_realism.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def _run(**kw):
    base = dict(overlaps=0, stuck=0, ms_per_step_mean=3.0, accel_p95=2.0, sharp_turns_per_min=1.0)
    return {**base, **kw}

def test_choose_model_prefers_smoothest_clean_model():
    m = pytest.importorskip("jupedsim") and _mod()
    runs = {"cfsm": _run(), "avm": _run(accel_p95=1.0), "sfm": _run(accel_p95=0.8, overlaps=2), "cfsm_v3": _run()}
    assert m.choose_model(runs)["chosen"] == "avm" and not m.choose_model(runs)["fallback"]

def test_choose_model_falls_back_to_cfsm():
    m = pytest.importorskip("jupedsim") and _mod()
    runs = {"cfsm": _run(), "avm": _run(accel_p95=2.5), "sfm": _run(accel_p95=0.5, stuck=1),
            "cfsm_v3": _run(accel_p95=1.0, ms_per_step_mean=20.0)}
    c = m.choose_model(runs)
    assert c["chosen"] == "cfsm" and c["fallback"] and "sfm" in c["reason"]

def test_quick_run_writes_report_and_readme_block(tmp_path):
    m = pytest.importorskip("jupedsim") and _mod()
    readme = tmp_path / "README.md"; readme.write_text("# Title\n\nkeep me\n", encoding="utf-8")
    out = tmp_path / "r.json"
    assert m.main(["--quick", "--models", "classic,cfsm", "--out", str(out), "--readme", str(readme)]) == 0
    rep = json.loads(out.read_text())
    assert set(rep["runs"]) == {"classic", "cfsm"} and "speed_sd" in rep["runs"]["cfsm"]
    assert rep["model_choice"]["chosen"] == "cfsm"
    text = readme.read_text(encoding="utf-8")
    assert text.startswith("# Title\n\nkeep me\n") and text.count(m.MARK_START) == 1
    m.main(["--quick", "--models", "classic,cfsm", "--out", str(out), "--readme", str(readme)])
    assert readme.read_text(encoding="utf-8").count(m.MARK_START) == 1          # replaced, not appended twice
```

`choose_model` with only `cfsm` present has no candidates, so it falls back to `cfsm`. That is correct.

- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest -q tests/test_crowd_realism.py`. Expected: FAIL (the file is not found).
- [ ] **Step 3: Implement** `scripts/crowd_realism.py`, with a docstring giving usage and the run time (about 10–15 minutes at the defaults). Do not run the full benchmark yet. Append the subsection to `README.md` by running `.venv/Scripts/python.exe scripts/crowd_realism.py --quick --out <scratch>/quick.json`. That writes the marked block, which Task 9 overwrites with the real numbers. Check `git diff README.md` and confirm it shows only appended lines.
- [ ] **Step 4: Run them again.** Expected: PASS.
- [ ] **Step 5: Run the full suite.** Expected: green.
- [ ] **Step 6: Commit** `scripts/crowd_realism.py`, `tests/test_crowd_realism.py` and the README hunk only. If `README.md` has the other agent's uncommitted edits, use `git add -p README.md` and stage only the crowd-realism hunk. Message: `crowd_realism.py: headless realism metrics for the old and new crowd, model choice, README block`.

---

### Task 9: Model benchmark, choice and record

**Files:**
- Create: `evaluation/crowd_realism.json` (generated)
- Modify: `backend/live_crowd.py` (`DEFAULT_MODEL`), `README.md` (the marked block only, regenerated)
- Test: `tests/test_crowd_realism.py` (append)

**Interfaces:**
- Consumes: everything above.
- Produces: `DEFAULT_MODEL` set to `report["model_choice"]["chosen"]`.

- [ ] **Step 1: Write the failing test**

```python
def test_default_model_is_the_recorded_choice_and_meets_the_spec():
    pytest.importorskip("jupedsim")
    from backend.live_crowd import DEFAULT_MODEL
    rep = json.loads((ROOT / "evaluation" / "crowd_realism.json").read_text())
    chosen = rep["model_choice"]["chosen"]
    assert DEFAULT_MODEL == chosen
    assert set(rep["runs"]) >= {"classic", "cfsm", "avm", "sfm", "cfsm_v3"}
    assert all(rep["criteria"][chosen].values()), rep["criteria"][chosen]
    assert rep["config"]["perf_people"] == 60 and rep["config"]["seeds"] >= 3
```

- [ ] **Step 2: Run it.** Expected: FAIL (`FileNotFoundError`).
- [ ] **Step 3: Run the benchmark** in the background. It takes about 10–15 minutes.

  `.venv/Scripts/python.exe scripts/crowd_realism.py`

  Read `evaluation/crowd_realism.json`:
  - **The chosen model meets every criterion.** Set `DEFAULT_MODEL` in `backend/live_crowd.py` to it.
  - **The chosen model fails a criterion** (for example `speed_sd < 0.15`, or `dwell` is off because the groups' gather time stretches stays). Stop and debug with superpowers:systematic-debugging. Fix the behaviour, not the thresholds or the metric definitions, then re-run the benchmark. You may tune the free parameters within spec ranges: `ACCEL`/`DECEL`, the follow cadence, and the queue spot distance.
  - **The fallback fires** (`fallback: true`). Keep `DEFAULT_MODEL = "cfsm"`. The criteria still have to hold, because smoothness then comes from the speed ramp.
- [ ] **Step 4: Run the test and the full suite.** Expected: PASS and green. That includes `test_sixty_people_within_budget` and `test_sixty_people_no_overlap_no_stuck`, which now use the chosen model.
- [ ] **Step 5: Run verify-demo.** Expected: 0.
- [ ] **Step 6: Commit** `evaluation/crowd_realism.json`, `backend/live_crowd.py`, `tests/test_crowd_realism.py` and the README block hunk (`git add -p`). Message: `Benchmark walking models on crowd realism; default to <chosen> (<one-line reason>)`.

---

## Self-review notes

- **Spec coverage:**

  | Spec section | Task |
  |---|---|
  | §3 walking-model benchmark and fallback | 8, 9 |
  | Per-person variation | 2, 4 |
  | Speed by situation | 2, 4, 6 |
  | Groups | 7 |
  | Booth visits | 6 |
  | Arrivals | 5 |
  | Routes | 6 |
  | Determinism | 4 |
  | §4 metrics, JSON and README | 3, 8, 9 |
  | §5 imports | 1 |
  | §5 protocol, prefix, noise and Reset | existing `test_live_sim.py` tests kept green in every task; Reset with groups in 7 |
  | §5 verify-demo | 4–7, 9 |
  | §5 existing tests kept | 5 and 7 update them, and they keep their assertions |
  | §6 smoothing | decided: none |

- **Fixed names:** `AgentInfo` field order, `MODELS` keys and `DEFAULT_MODEL` are used the same way in Tasks 3, 4, 7, 8 and 9.
