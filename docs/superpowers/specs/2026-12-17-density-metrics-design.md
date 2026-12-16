# Crowd density methods, alerts and metrics

Date: 2026-12-17. Branch: `attendee-demo`. Comes after `2026-12-17-natural-crowd-design.md`, because the methods are scored on that crowd.

## 1. Intent

The user wants crowd density detected by better methods than the fixed grids tried so far, with all five selectable. They also want "testing for metrics too to properly compare everything": every method, including the grid rules already in use, is scored the same way, on the same runs, against the same reference. The README then states with numbers which method works best here and at what cost.

## 2. Methods, picker and alerts (Live demo)

Five methods, chosen with a **Method** dropdown next to the Crowd heatmap control. **Grid** stays the default.

| Method | Density measure | Main parameter (default) | Hotspot = |
|---|---|---|---|
| Grid | people in cell ÷ cell area (today, 0.5 m) | cell size 0.5 m | a cell at or above the threshold with at least 2 people |
| DBSCAN | groups people within eps (at least min_people). Density = group size ÷ area of the group's hull, buffered by 0.5 m | eps 1.0 m, min_people 3 | a group at or above the threshold |
| KDE | a Gaussian per person (σ, cut at 3σ). The field integrates to the people count | σ 0.7 m | a connected region above the threshold |
| Voronoi | each person's cell (clipped to the room, minus tables, within a 2 m radius). Density = 1 ÷ cell area | max radius 2 m | a connected region above the threshold |
| k-NN | k ÷ (π r²), where r is the distance to the k-th nearest person | k 4 | a connected region above the threshold |

KDE, Voronoi and k-NN hotspots need at least 2 people inside. All methods are pure Python with a bucket index for neighbours; no new dependency. Budget: ≤ 20 ms per frame for 60 people on the slowest method, checked by a test.

**Alerts** (new in the demo):
- **Threshold:** 2 people/m², adjustable 1–6.
- **Timing:** a hotspot alerts after 2 s above the threshold and clears after 3 s below. Hotspots are matched frame to frame within 1.5 m.
- **Display:** an outline on the map with "6 people · 3.0 /m²", and a Live feed item "Crowded near RoboForge" naming the nearest booth.
- **Scope:** alerts work in both modes and count every fresh position. That includes the real tag, test tags and the simulated crowd layer.
- **Reset:** method and threshold are global like Noise, and return to Grid / 2 at Reset and on restart.

The organizer app (`2026-12-17-role-apps-reports-design.md`) later moves these controls into its safety panel. The density module's interface does not change.

## 3. Metrics: comparing everything

`scripts/density_compare.py` scores every method on the same runs.

**Runs**
- The live crowd model with the natural behaviour, run headless.
- 3 crowd sizes (20, 40, 60), 5 seeds each, 10 minutes of event time each.
- **Two conditions, both reported (user request):** UWB noise **On** (the error model) and **Off** (true positions). Every score in the table appears for both conditions, side by side.
- A `--quick` flag runs 1 seed and 2 minutes, for tests and CI.

**Methods compared**
- The five demo methods with their defaults.
- Two baselines:
  - "Lab grid": Basith's rule, 1 m cells, 5 people per m² (`backend/model.py`).
  - "Grid 1 m": the same cells at the demo threshold.

**One shared reference.** Every method is scored against the same truth, so the scores can be compared across methods. The reference is the true local density on the true positions, defined independently of any method: for each person, the number of people within 1.0 m divided by π·1² m². A reference hotspot is a connected group of people whose reference density is at or above the threshold, for at least 2 s.

**Scores per method**

| Score | What it measures |
|---|---|
| Precision, recall and F1 | Alert hotspots compared with reference hotspots. A match is centroid within 1.5 m with overlapping time. |
| False alarms per minute | Alerts with no matching reference hotspot. |
| Alert delay | Seconds from the start of a reference hotspot to the alert, median and 95th percentile. |
| Density error | Mean absolute error of the method's density at each person's position against the reference, in /m². |
| Noise robustness | F1 with noise On divided by F1 with noise Off, for the same method. |
| Flicker | Alert on/off changes per minute. |
| Cost | ms per frame at 60 people, median and 95th percentile. |

Every score is reported as mean ± sd over seeds, per crowd size.

**Outputs**
- `evaluation/density_methods.json`.
- A README table with the defaults and a one-line verdict per method, worded "on these simulated runs" with no claim beyond them.
- A Research lab page, "Density methods", showing the table and a chart from the JSON. It is read-only, and it shows a hint if the JSON is missing.

**Tests**
- Each method on hand-built point sets with a known answer: an empty room, one person, a tight cluster of 6 people, and two clusters.
- The reference density on hand-built sets.
- The scorer on synthetic alert and reference timelines with known precision, recall and delay.
- `--quick` finishes and writes a valid JSON.

## 4. Constraints

- Pure Python in `backend/` with no new dependency. The compare script may use the simulator's environment (jupedsim, numpy) because it runs the sim.
- Budget: ≤ 20 ms per frame for 60 people, for every method.
- verify-demo passes and gets a group for the method picker and an alert appearing.

## 5. Left to the builder

- Hull and clipping geometry.
- Colour scales.
- Parameter ranges in the UI.
- The chart form on the Density methods page.
- How runs are parallelised.
