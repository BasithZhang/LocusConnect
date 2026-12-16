# Natural crowd behaviour in the live simulator

Date: 2026-12-17. Branch: `attendee-demo`. Builds on `2026-12-17-demo-package-design.md` and comes before the density metrics and role apps.

## 1. Intent

The user tried JuPedSim and found it doesn't look natural: everyone moves at the same pace, and people start, stop and turn like robots. The live simulated crowd should look like people at a tech-convention booth event. The density methods (next design) are also scored on this crowd. A robotic crowd would give misleading scores, so this comes first.

Today (`backend/live_crowd.py`):
- First-order `CollisionFreeSpeedModel`: no inertia, instant starts and stops.
- One speed per person, uniform 0.8–1.25 m/s, constant for the whole visit.
- One fixed radius of 0.2 m.
- No groups.
- Uniform stays of 20–120 s, standing perfectly still.
- Arrivals every 1–3 s.
- A 25 % chance of a wander between booths.

## 2. Goals and non-goals

Goals:
- Varied pace.
- Smooth acceleration and turning.
- Groups.
- Browsing behaviour around booths.
- Natural standing.
- Arrival waves.
- Varied routes.
- Measured with numbers, not just by eye.

Non-goals:
- Evacuation drills.
- Multi-room venues.
- Changing the UWB error model.
- Changing the attendee/booth data model.

Anti-goal: anything that breaks real-time at 60 people (20 Hz step, 4 Hz snapshots), or that changes how real tags and test tags behave.

## 3. Behaviour

**Walking model**
- Benchmark `AnticipationVelocityModel`, `SocialForceModel` and `CollisionFreeSpeedModelV3` (all in jupedsim 1.4.3) on the realism metrics (§4), and keep the best.
- Record the choice and the numbers in the report and the README.
- Fallback: if none beats the current model on smoothness without overlaps or stuck agents, keep `CollisionFreeSpeedModel` and add the rest of this design.

**Per-person variation**, drawn at arrival:

| Value | Distribution |
|---|---|
| Walking speed | normal(1.25, 0.20), clipped to 0.6–1.8 m/s |
| Browsing speed | the person's walking speed × 0.55 |
| Radius | uniform 0.18–0.25 m |
| Patience | how long a person waits at a full booth: uniform 5–30 s |
| Other model parameters | varied about ±20 % around their defaults, where the model allows per-agent values |

**Speed by situation**
- **Within 1.5 m of a booth front:** browsing speed, with a 20 % chance of an unplanned stop of 5–20 s. Each booth can give a person at most one unplanned stop.
- **Leaving:** walking speed × 1.1.

**Groups**
- 40 % of arrivals come as a group. Group size is 2 (60 %), 3 (30 %) or 4 (10 %).
- A group shares one booth plan and one dwell time.
- Members walk near the leader, within 1.2 m, with a small offset each.
- The group waits until all members are at a booth or at the door before moving on.
- If a member is stuck for more than 10 s, the group continues without it.

**Booth visits**
- Dwell is lognormal: median 45 s, σ 0.6, clipped to 10–240 s.
- People stand at a random spot inside the booth's presence strip, not at one point.
- Every 5–15 s, a standing person shuffles to a new spot within 0.3 m.
- A booth over its capacity is skipped after the person's patience runs out. Capacity is a new optional field in `booths.json`; the default is the strip area ÷ 0.8 m².

**Arrivals**
- A wave when the sim starts: the target count arrives within 60 s.
- After that, arrivals keep the count near the target with Poisson timing: mean gap 2 s, range 0.3–8 s.

**Routes**
- Waypoints get ±0.3 m of jitter per person, so streams spread out.
- Routing keeps the existing 0.3 m clearance.

**Determinism:** everything is drawn from the sim's seeded RNG, so a seed reproduces a run.

## 4. Realism metrics

`scripts/crowd_realism.py` runs the sim headless for N seeds. It reports these numbers for the old and new behaviour, written to `evaluation/crowd_realism.json` and a README table:

| Measure | New crowd must… |
|---|---|
| Walking speed: mean, sd, 5th–95th percentile | have sd ≥ 0.15 m/s |
| Acceleration: median and 95th percentile | have a lower 95th percentile than the old crowd |
| Sharp turns per minute (>90° within 0.5 s while moving) | — |
| Overlaps (two people closer than the sum of their radii) | have 0 |
| Stuck agents | have 0 |
| Share of people in groups | — |
| Dwell distribution | match the lognormal |
| Sim ms per step at 60 people | stay within budget, at most 15 ms |

## 5. Constraints

- `backend/app.py` and the other fog-node modules never import jupedsim or numpy; `live_crowd.py` is used only by the simulator process.
- The live_sim command protocol, the tag prefix, noise and Reset keep working.
- verify-demo passes. Existing live_crowd tests are updated, not deleted, and they still assert: arrivals reach the target, booths get visited, people leave by the door, and nobody stands inside a table.

## 6. Left to the builder

- Exact group-following mechanics.
- How a stage or waypoint is set per model.
- How the shuffle is scheduled.
- Model parameter defaults within the ranges above.
- Whether rendering gets light smoothing for truth dots only. UWB dots are never smoothed, because the density metrics measure them raw.
