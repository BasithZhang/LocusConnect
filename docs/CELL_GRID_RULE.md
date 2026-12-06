# Crowding rule: square grid cells (replaces zones A / B / C)

The Live Monitor no longer uses the three zones A (x 0–4), B (4–10) and C (10–12). The fog node now divides the
12 m × 6 m lab into square cells and counts the people in each cell. The Venue Simulation page applies the same rule
by default.

| Item | Rule |
| --- | --- |
| Cell size | 0.5, **1** (default), 1.5 or 2 m, chosen on the Live Monitor (*Grid cell*) or the Venue page. Each size divides the room evenly (288 / 72 / 32 / 18 cells). |
| Cell of a position | `(floor(x / size), floor(y / size))`, id `"ix,iy"`. Left and top cell edges are inclusive. A tag at x = 12 or y = 6 is outside. |
| Density of a cell | people in the cell ÷ size² (persons/m²) |
| Alert | a cell holds **at least** `threshold` people. The default is 5 people per 1 m² cell (5 persons/m²). |
| Threshold | A density in persons/m² (default 5, whole numbers 2–20, Configuration page). A cell alerts when it holds at least ⌈threshold × cell area⌉ people: at 5 persons/m², 2 / 5 / 12 / 20 / 45 people for 0.5 / 1 / 1.5 / 2 / 3 m cells. A cell cut short by the far wall uses its real area. |
| Events | One EXCEEDED / CLEARED event per cell-state transition, from the positions the fog node received. Baseline frames raise no event. |

Participants: every Live Monitor movement can run with 5, 10, 15 or 20 people (*People* menu).
- **Scripted runs:** with 5 people they follow the original exact paths. Larger crowds start one per cell and, in
  Convergence and Narrow passage, pack 5 to a cell into the N/5 cells around the gathering spot. Paths turn at
  corridor centre lines, so nobody crosses a partition.
- **JuPedSim runs:** each size has its own run in `data/jupedsim/<name>_n<N>.json`, made by
  `venue-sim/make_lab_gather.py` and `venue-sim/make_lab_people.py`.

## API (lab)

- **Snapshot** (`GET /api/state`, `WS /ws`):
  - tags carry `cell` (`"ix,iy"`, `outside` or `invalid`) instead of `zone`;
  - `cells` lists the occupied cells only (`id, x, y, size, occupancy, density, threshold, exceeded`), fullest first;
  - also `peak` (people in the fullest cell), `peak_cell`, `exceeded` (number of cells at the threshold), `cell_m`,
    `cell_sizes`, `threshold` (people per cell), `people`;
  - events carry `cell` instead of `zone`.
- **Controls** (`POST /api/control`):
  - `{action: "cell_size", cell_size: 0.5 | 1 | 1.5 | 2}`;
  - `{action: "configure", threshold: 2–20}` (whole number);
  - `{action: "people", people: 5 | 10 | 15 | 20}`.
- **Venue** (`POST /api/venue/control`):
  - `{action: "cell_size", cell_size}`;
  - `{action: "cell_n", cell_n}`;
  - the named-zone rule is still reachable with `{action: "alert_mode", alert_mode: "zones"}`.

## Controlled evaluation (20 cases)

- **Catalog and fixtures** are regenerated for the cell rule by `scripts/make_fixtures.py`, producing
  `evaluation/fixtures.json` (schema 2) and `evaluation/PLANNED_TEST_CATALOG.csv`.
- **Cases:**
  - N01–N10 never put 5 people in one 1 m cell;
  - C01–C10 each fill one cell with 5;
  - N04 / N05 / C07 / C08 test the x = 6 and y = 3 cell edges;
  - N06 / N07 test the right and bottom edges;
  - N09 / C09 add noise; N10 / C10 add delay.
- **Fixed settings:** the evaluation always runs on 1 m cells with threshold 5, and restores the demo settings
  afterwards.
- **Reference counts:** frames carry `reference_cells` (`{"ix,iy": count}`).
- **ACKs** report `active_cells`.
- **Density MAE** is the mean |observed − clean| people per cell, over every cell occupied in either frame.
- **Earlier results:** runs made under the zone rule stay in `evaluation/runs/`. The pointer to the last one is
  kept as `evaluation/latest_zone_rule_v1.json`.

## What the results show

- **True positions:** the fog node reproduces the reference exactly (100 %).
- **UWB model on 1 m cells:** the lab UWB model's median error is about 0.46 m, half a cell. Five people standing in
  one 1 m² cell are reported spread over 2–4 neighbouring cells, so recall is low. The per-size comparison on the
  Experiments page shows this trade-off: small cells react to small groups but suffer from the noise; large cells
  absorb the noise but need a large crowd before they reach 5 persons/m².

## Typed sizes, any crowd, the mixed room, organizer zones (update)

- **Cell size** is typed:
  - 0.25–6 m on the Live Monitor; 0.25–20 m on the Venue page.
  - The threshold is a density (persons/m², default 5). The people a cell needs scale with its area:
    ⌈5 × area⌉, so a 2 m cell needs 20.
  - A cell cut short by the far wall uses its real area.
- **Participants** are typed (1–99).
  - Scripted movements are generated for any number.
  - A JuPedSim run of a new size is simulated on request by `venue-sim/make_lab_run.py`, which takes a few seconds.
    The 5-person run plays until it is ready.
  - Set `LOCUSCONNECT_VENUE_SIM` if venue-sim is not at `../Simulation/venue-sim`.
- **Mixed movement** (JuPedSim only, open lab and corridor room):
  - An entrance in the north long wall and an exit in the south long wall, at different places along the wall.
  - About 30 % of people stand, 20 % browse, and the rest come in. Some of those linger 10–30 s, some pass
    straight through; both leave by the exit.
  - People not in the room yet, or already gone, are exported just outside their door and counted as **outside**.
  - The doors are drawn on the map.
- **Organizer zones** (Venue page):
  - Named areas: main-stage audience, stall rows, entrances, exits, and the rest of the floor as Zone 1, 2, …
    (at most 20).
  - Each zone shows its people and how many red cells it holds. The zone list and the alert name zones first,
    then cells. Clicking a zone zooms to it.
  - The zones are generated by `venue-sim/make_org_zones.py` into `data/venues/<run>/org_zones.json`. That file
    is plain JSON, so zones can be edited by hand now, and the planning editor can write it later.
