# Phase 1 design reference

**Product:** LocusConnect Crowd Monitor · Group 9  
**Prepared:** 18 October 2026  
**State:** Implemented visual prototype, ready for user/team review. No professor/team design approval or research success is claimed.  
**Priority:** HW3 PDF → Phase 0 design specification → this implementation reference.

## Page hierarchy

Exactly three hash routes: `#live`, `#experiments`, `#configuration`. Global chrome contains the navy navigation, current page breadcrumb, SIMULATION badge, and MOCK browser-preview badge. Desktop is primary; navigation becomes horizontal on smaller screens.

**Live Monitor:** heading and provenance notice → four compact KPIs → dominant SVG map beside zone analytics → threshold events → frame provenance. Scenario controls sit directly below the map. Clicking or keyboard-activating a numbered marker shows its anonymous ID, coordinates, and zone. The map is an XY schematic, with uniform zone-density shading rather than an inferred continuous density field.

**Experiments & Results:** explicit not-run notice → 20-case study plan and HW3 targets → empty performance measurements → expandable measurement definitions → all 20 planned cases. The case table contains planned clean-reference occupancy, outside count, reference class, and a not-run result. No Run Tests button or automatic playback-to-results conversion is provided.

**Configuration:** fixed room/zone geometry beside the adjustable mock threshold → proposed three-stage local pipeline → simulation settings and scope/privacy notes. No polygon editor, authentication, hardware console, cloud DB, or unrelated operations controls.

## Visual tokens

| Token | Value | Role |
|---|---|---|
| Background | `#F4F7FB` | Workspace |
| Surface | `#FFFFFF` | Cards and top bar |
| Navy | `#132A46` | Sidebar |
| Primary text | `#172B45` | Main content |
| Muted text | `#66788F` | Secondary labels |
| Border | `#DCE5EF` | Structural separation |
| Blue | `#2563EB` | Five tag markers and primary actions |
| Teal | `#0E9488` | Density below threshold |
| Amber | `#D97706` | Attention / experimental context |
| Coral | `#DC5A40` | Threshold exceeded |

Typography: system sans-serif (Inter if already installed, then platform defaults), body 14 px, page title 30 px desktop, panel title 16 px, KPI number 30 px. Secondary labels generally 10-12 px. No remotely loaded fonts or images. Main card radius 12 px; controls 6 px; desktop sidebar 218 px; panel gap 18-20 px. Full values are preserved for logic; densities display two decimal places.

Responsive behavior: ≤1190 px compacts the rail and controls; ≤1000 px moves navigation above content; ≤780 px stacks the map and analytics and changes KPI layout to 2×2; ≤440 px simplifies annotations. Below 780 px the map keeps a minimum width of 640 px and can be scrolled horizontally, preserving marker/label size; a visible scroll hint and the complete analytics below support small screens. Wide data tables scroll inside their own container. `design-tokens.json` and `dist/styles.css` preserve exact values.

Color is paired with text. Threshold events explicitly say exceeded/cleared. Native labeled buttons, selects, inputs, a skip link, visible focus, semantic tables, and keyboard-selectable SVG markers are present. Accessibility behavior has not been tested with a browser or assistive technology.

## Component inventory

| Component | Source anchor | Responsibility |
|---|---|---|
| App shell / navigation | `.app-shell`, `[data-page]` | Three routes and active state |
| Source / mock badges | `.topbar-badges` | Persistent source and prototype disclosure |
| Summary row | `.kpi-grid` | Five tags, three zones, peak density, exceeded count |
| Floor plan | `#floor-map` | 12×6 m room; A/B/C; 1 m grid |
| Tag markers / selection | `#tag-markers`, `#tag-detail` | Five numbered positions; selected coordinate detail |
| Density shading | `#shade-A/B/C` | Uniform per-zone density fill and exceeded color |
| Playback controls | `#scenario-select`, Start/Pause/Reset | Repeatable scenario session |
| Zone analytics | `#zone-cards`, `.zone-summary` | Occupancy, area, density, status, outside/invalid totals |
| Active alert / transition log | `#active-alert`, `#event-log` | Current threshold state and recent events |
| Provenance strip | `.provenance`, `#freshness` | Honest browser-frame age and absent fog connection |
| Research metrics | `.metric-grid`, `.metric-definitions` | Empty results, targets, and denominators |
| Planned catalog | `#test-catalog` | 10 normal + 10 congested planned cases |
| Geometry / threshold form | `.geometry-table`, `#threshold-form` | Fixed boundaries; adjustable browser-only threshold |
| Proposed pipeline / scope | `.pipeline`, `.settings-list` | Future local fog architecture and limits |

## Mock-interaction inventory

| Interaction | Implemented preview behavior | Phase 2 responsibility |
|---|---|---|
| Navigation | Switches the three local routes | Preserve hierarchy and styling |
| Start / Resume | Advances simulated time in 0.5 s frames | Control the real Python simulator |
| Pause | Freezes time and state; displays Paused | Pause the source without reporting disconnection |
| Reset | First frame; zero time; empty demo log; current threshold retained | Reset simulator/session consistently |
| Scenario change | Known initial state and cleared session | Apply deterministic preset in backend |
| Tag selection | Highlights one of five markers and updates coordinates | Render received tag fields |
| Threshold Apply | Validates 0.01-0.50 in 0.01 steps; resets session | Set and evaluate threshold on backend |
| Density / alerts | Computed by one browser demo model, rendered as one snapshot | Backend becomes the single source of truth |
| Frame freshness | Actual age of last browser demo update; Ready/Paused when appropriate | Age from received backend frames; actual connection state |
| Performance / experiments | Placeholders and plan only | Populate from actual controlled runs |

Frames are deterministic from seed 9. Each scenario repeats every 48 simulated seconds: dispersed movement first, gradual transition from 6-18 s, target region at 18-28 s, return at 28-42 s, then initial-region movement. Reference at 24 s: dispersed **2/2/1**, convergence **3/2/0**, narrow **1/1/3**. Small periodic in-zone movement remains present. Sampling at 2 Hz produces gradual paths; no direct keyframe teleporting.

Threshold logic is strict `density > threshold` on unrounded values. x=4→B; x=10→C; x=12 or y=6→outside; invalid coordinates are separate. Default is **0.10 participants/m²**, explicitly experimental. Reset/reconfiguration recalculates the first-frame active state without recording a movement event. A later change in zone exceedance produces one EXCEEDED or CLEARED event. The log retains up to 100 transitions and displays the latest eight. Playback never populates research results.

All zone bars share a fixed visual maximum of **5/12 participants/m²** (all five tags in the smallest zone), not a success target. Shading opacity uses the same maximum, while coral/teal state uses the configured threshold. A rounded value alone must never decide exceedance.

The test catalog stays at its declared 0.10 baseline even when the live preview threshold changes. The catalog is a future experimental plan, not an executed test suite. Labels come from clean positions; noise/delay can change future observed labels. Classification case counts, density zone-frame pairs, and threshold-crossing events are separate denominators.

## Exact source and later transfer

Preserve **all four files in `dist/`**, not just a screenshot. `model.js` is an explicitly temporary browser demo producer. `app.js` renders its snapshot; replace the producer with actual local fog output in Phase 2. React/TypeScript + Python FastAPI remains a recommended next-stage stack, not a requirement already implemented here.

Carry `design-tokens.json`, this reference, the HW3 PDF, Phase 0 spec, planned catalog, and QA notes into the repository. The source is maintained with this Site; do not create another independent production website. Preserve the visible no-backend labels until an actual backend exists.

## Screenshots to capture during user review

No browser screenshots were generated in this environment. For an accurate visual baseline, capture at 1440×1000 or the presentation computer's native resolution:

1. Live / Dispersed, paused near 24 s: all five markers, counts **2/2/1**, no exceeded zone.
2. Live / Convergence, paused near 24 s: **3/2/0**, A=**0.13**, visible threshold event.
3. Live / Narrow Passage, paused near 24 s: **1/1/3**, C=**0.25**.
4. Experiments: targets, not-run metric cards, and catalog; include a second lower-page capture if needed.
5. Configuration: geometry, strict threshold form, and proposed pipeline.
6. One 390 px mobile-width capture, after checking that navigation and controls remain usable.

Use those captures to approve or adjust the design; this document does not presume visual sign-off. Keep screenshots alongside the source files so Phase 2 can reproduce this exact design.
