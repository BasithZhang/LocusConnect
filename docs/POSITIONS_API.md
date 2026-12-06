# Getting positions for calculations (density, DBSCAN, …)

Everything runs on the local fog node (`start_windows.bat`, http://127.0.0.1:8000). Coordinates are **metres**.

## What kinds of positions exist

| Kind | What it is | Who may use it |
|---|---|---|
| **readings** | Raw simulated UWB readings: one per tag per measurement (2 Hz), with noise, outliers through bodies/buildings, dropouts and network delay. Each has `t_measured` and `arrival_t` (when it reached the fog node). | Fog-node algorithms (this is what real hardware would deliver) |
| **fixes** | What the fog node actually counts: per tag, the newest reading that has *arrived* by time t and is at most 1 s old. Tags without one are absent (no position is invented). | Fog-node algorithms: density, alerts, clustering |
| **truth** | Exact simulated positions of everyone (tagged or not), from JuPedSim. | **Evaluation only** (ground truth to score the algorithm), never as algorithm input |

## Venue runs (Venue Simulation page)

`GET /api/venue/positions?source=fixes|readings|truth&t=<seconds>` (t optional: current replay time)

```json
{"run": "hsinchu_bottleneck", "source": "fixes", "t": 160.0, "count": 880,
 "coords": "local metres, x east, y north (map.json bounds)",
 "positions": [{"tag": "T0001", "t_measured": 159.5, "age_s": 0.5, "x": -12.31, "y": 4.87, "zone": "S63_1"}, ...]}
```

`readings` entries also carry `arrival_t`; `truth` entries have `tag: null` for untagged people. `zone` is the
fog node's zone for that point. Zone polygons, areas, anchors and the layout: `GET /api/venue/map`. Live stream of
the fog node's results (counts, densities, alerts): `WS /ws/venue`.

```python
import requests
fixes = requests.get("http://127.0.0.1:8000/api/venue/positions", params={"source": "fixes", "t": 160}).json()
xy = [(p["x"], p["y"]) for p in fixes["positions"]]
# e.g. sklearn.cluster.DBSCAN(eps=1.0, min_samples=8).fit(xy)
truth = requests.get("http://127.0.0.1:8000/api/venue/positions", params={"source": "truth", "t": 160}).json()
```

## Real time (push, no polling)

`WS /ws/venue/positions?source=fixes|truth|both` sends one message per fog tick (4 per second) while the replay
runs, at whatever time, speed, run and crowd size the dashboard is on:

```json
{"type": "venue_positions", "run": "hsinchu_festival__packed", "t": 121.25, "running": true,
 "fixes": [{"tag": "T0001", "t_measured": 120.5, "age_s": 0.75, "x": -12.3, "y": 4.9, "zone": "S63_1"}, ...],
 "truth": [{"tag": "T0001", "x": -12.1, "y": 5.0, "zone": "S63_1"}, ...]}
```

Ready-made client: `scripts\live_positions.py` (prints counts; put the calculation in `on_positions`):

    .venv\Scripts\python.exe scripts\live_positions.py both

## 5-tag lab (Live Monitor)

`GET /api/state` (or `WS /ws`, 2 Hz): `tags` = the positions the fog node used (`id`, `x`, `y`, `cell` = grid cell "ix,iy" (see CELL_GRID_RULE.md); x/y null
when a reading is missing), `ground_truth` = exact positions. Room 12 x 6 m, origin top-left, y down.

## Offline / bulk (whole run at once)

The venue-sim run folders (`venue-sim/sim_out/<run>/`) hold the same data as files: `uwb_stream.csv` (readings),
`positions.csv` (truth), `zone_density.csv` (ground-truth density per zone and time). Formats: venue-sim
`DATA_FORMAT.md`. `stream_uwb.py` replays a run live over UDP / HTTP / MQTT.
