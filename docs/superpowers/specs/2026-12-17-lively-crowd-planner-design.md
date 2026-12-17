# Lively crowd, intentions, layout planner, fast-forward, stop analysis, large scale — design (approved 2026-12-17)

User words: "there's no dynamic feel to the simulation. people always keep distance which does not happen on actual" … "make it close up to persons body about 40cm yes [chat in aisle, turn back, hurry or dawdle, pause to look around, group members drift apart briefly and regroup] add groups. intentions, then go out, some will just listen to startup alley, talk to exhibitors some just looks around etc" … "[layout planner] yes then if simulation a speed up sequence. and then when i stop analysis of bottlenecks, etc. apply this to large scale scenario too".

Builds on and runs after: smooth-paths (10 Hz, interpolation, follower easing) and `2026-12-17-booths-privacy-crowd-level-door-design.md` (door right of desk, crowd level ramp, booth details, attendee privacy).

## Approaches
- Closeness: keep spacing rules and only tune the walking model (rejected — spacing rules are the main cause) vs body-based spacing everywhere (chosen).
- Behaviour: random one-off events (rejected — not "intentions") vs an intention (persona) per visitor that drives the plan, plus small random behaviours on top (chosen).
- Planner: reuse the Venue Studio (OSM/outdoor scale, separate tool) vs an in-demo editor for the indoor room (chosen; Studio stays for big venues).
- Speed-up: render fewer frames vs run the sim faster than real time with stats on sim time (chosen).

## 1. Close to the body (~40 cm)
- People may stand and pass with centre-to-centre distance down to ~0.40 m (shoulder contact). Body radius range becomes 0.17–0.21 m (sum 0.34–0.42). No overlap (overlaps == 0 stays hard).
- Standing at booth fronts ~0.4 m²/person (capacity = strip area / 0.4). Group members stand 0.45–0.7 m apart. Spot search needs only body clearance (r_a + r_b + 0.02).
- Walking model neighbour repulsion range/strength lowered so people pass at 0.3–0.5 m gaps in busy aisles. Tune within model limits; record values.
- Spec targets that assumed the old spacing (stuck bound, capacity tests) are re-measured; stuck may rise — report honestly, never loosen overlaps or no-teleport.

## 2. Intentions (personas), then leave
Assigned at arrival (solo or per group; group shares it). Shares are defaults, editable in one table:
- **Pitch listener (~20%)** — goes to Startup Alley, stays for the current talk (until its end, from the schedule), maybe one booth, then leaves.
- **Exhibitor talker (~25%)** — 1–3 booths, long dwell (talking with exhibitor; lognormal median ~90 s), then leaves.
- **Browser / looker (~30%)** — many booths, short glances (median ~15 s), wanders, often pauses.
- **Goal-directed (~15%)** — 1–2 specific booths, walks briskly, leaves.
- **Social (~10%)** — meets others, chats in aisles, slow pace.
After the plan is done → walk out the door (existing leave logic).

## 3. Lively behaviours (on top of intentions)
- Chat in the aisle: two acquaintances/group members stop 20–90 s near the aisle edge (not blocking the door zone); others flow past.
- Turn back: after passing a booth, ~10% go back to it.
- Hurry/dawdle: per-person pace factor drifts over time (0.7–1.3× within the spec speed clip).
- Look around: short pauses 2–6 s, heading turns.
- Group drift: members drift up to ~3 m for 10–40 s (e.g., one looks at another booth) then regroup.
- All within no-teleport (≤0.3 m/tick), overlaps == 0, door never blocked.

## 4. Layout planner in the Live demo ("Edit layout")
- Mode on the Live demo map (organizer-only): drag/resize booths (table + visitor area), add/remove booths, move door (on a wall) and desk, rename. Snap 0.1 m.
- Live validation: aisle narrower than 0.9 m warned (red band), booth overlap or blocked door refused, unreachable booth warned.
- Save as a named layout under `venues/<name>/` (room.json + booths.json, same schema); list/switch layouts; switching restarts the crowd on the new layout. The original classroom layout stays read-only.
- Studio (`Simulation/venue-sim`) stays the planner for large outdoor venues.

## 5. Fast-forward (Simulation)
- Speed control ×1 / ×2 / ×5 / ×10: the sim steps faster than real time; stats, dwell, alerts, air and reports use sim time. Display interpolates; at high speed the map may drop frames but stays smooth. Phones/exhibitor apps show "Simulation running at ×N".
- CPU-bounded: if a step can't keep up, the effective speed is shown (e.g., "×10 requested, ×6 achieved").

## 6. Stop → analysis
- A "Stop & analyse" action (Simulation) ends the run (= End event) and opens the analysis: bottlenecks (aisle cells with high density × low speed), dwell heatmap, booth blocking pairs, stuck/near-stuck spots, crowded time, per-intention outcomes (did pitch listeners get a seat, did talkers reach their booths), and layout suggestions in plain words (e.g., "aisle between EdgeMind and Startup Alley under 1 m and busy 40% of the time").
- Same analysis in the end-event report HTML/JSON.

## 7. Large scale
- Venue replay part (in repo): run the same bottleneck/stop analysis over replayed large-scenario frames and show it on the replay pages + downloadable report.
- Venue Studio (`Simulation/venue-sim`, not a git repo, outside this repo): port intentions (map to its existing `PERSONAS`), closeness (~40 cm), and the lively behaviours into `simulate.py`, keeping its existing behaviour switchable. Before any edit, make a full backup copy `Simulation/venue-sim-backup-2026-12-17/` (excluding `cache/`). Its exported runs then flow into Venue replay as today.

## Order (one job at a time — the user's machine is limited)
smooth-paths → fast-tests → booth details/privacy → crowd level + door → closeness + intentions + lively behaviours → layout planner → fast-forward + stop analysis → large-scale (replay analysis, then venue-sim port) → benchmarks once → final review.
