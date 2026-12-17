# Layout elements (doors, exits, cordons) and suggested layouts — design

Date: 2026-12-18. Status: approved by the user in conversation ("yes go ahead, allow moving the door too, adding more
exits, cordon areas, etc, like in the venue planner").

## Why

Stop & analyse gives text advice only. The user wants concrete better layouts they can see and try in the Live demo,
and the room is limited to about 65–75 people by counterflow at its single door. The user's venue-sim Studio
(Simulation/venue-sim, layout.geojson types: stage, booth, walkway, barrier, closed, obstacle, entrance, exit, area)
is the model for which elements exist.

## Part 1 — layout elements (Edit layout, the live crowd, the analysis)

New elements in a layout, besides booths and the stage:

| Element | Shape | Meaning |
|---|---|---|
| Door | a span on a wall (width ≥ 0.9 m) | role: `both` (default), `entrance` or `exit` |
| Barrier (cordon) | a line segment (polyline allowed) | nobody crosses it; e.g. a queue line or a one-way divider |
| Closed area | a rectangle | nobody enters (cordoned off) |
| Obstacle | a small rectangle | pillar, table, equipment |

- A layout has 1–4 doors, at least one usable as entrance and one as exit.
- Back-compat: the old single `door` key reads as one door with role `both`; the old `desk` key already reads as
  the stage.
- Edit layout: add, drag, resize and delete each element; set a door's role; the same checks as now plus: at least one
  entrance and one exit; every booth reachable from an entrance and from an exit; doors not blocked; barriers and
  closed areas do not seal a booth off; aisles ≥ 0.9 m.
- Live crowd: walkable area = room minus tables, stage, closed areas, obstacles and barriers (as thin obstacles).
  People arrive spread over the entrances (weighted by width) and leave by the exit that is nearest along the
  walkable path. Crowd levels, Max people, intentions and the ramp keep working.
- Drawing: organizer map, phone mini-map, layout planner, reports and the analysis map show doors with their role
  (arrow in / out / both), barriers as a dashed line, closed areas hatched.
- Density and the reference use the walkable area (closed areas excluded).
- Analysis: per-door flow in/out and queue at each door; door jams as a bottleneck kind.

## Part 2 — suggested layouts

- After Stop & analyse, the analysis view shows up to 3 suggested layouts. Each: a mini map with moved and added
  elements (arrows for moves, "new" marks for added doors and barriers) and the predicted change against the run
  (bottleneck time, stuck people, crowded time, door queue, max density), from short simulations.
- Candidate moves, driven by the analysis findings:
  - widen the worst aisle by shifting neighbouring booths;
  - move the busiest booth away from the door and the stage;
  - separate the two busiest booths;
  - move a door, or add a door (up to 4), and set entrance/exit roles to make one-way flow;
  - add a barrier (queue line at the busiest booth, divider for one-way flow);
  - close off a dead-end area where people get stuck.
- Then a small local search around those. Every candidate must pass the Edit layout checks. Booths keep their size.
- Scoring: the top ~4 candidates run a short headless simulation each at the same crowd level and Max people as the
  run, 2 seeds, fast-forward, one process at a time (the user's machine is weak), with progress shown. A few
  minutes in total.
- "Preview on map": a faint overlay of the suggestion on the Live demo map.
- "Use this layout": saves it as `suggested-<date>-<n>` through the layouts API (editable in Edit layout) and
  switches the Live demo to it; the crowd restarts at the entrances. Running and analysing again shows the change
  against the previous run.
- Organizer-only, like the rest of the layouts API.

## Non-goals

- Outdoor or multi-room venues; the large-scale Studio port is a separate, deferred item.
- Changing booth sizes or the room size.

## Left to the builder

- The search method and its budget, within "a few minutes" on a weak PC.
- Exact drawing style of the new elements, consistent with the current map.
