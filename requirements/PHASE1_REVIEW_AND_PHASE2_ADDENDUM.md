# LocusConnect Phase 1 — Independent Review and Phase 2 Addendum

Date: 2026-10-18  | Source: user-supplied `LocusConnect_Phase1_Handoff_Package.zip`

## Decision
**GO to Phase 2** (with small quality fixes). Phase 1 is an effective browser-only interactive visual prototype. It is **not** the local fog/MVP or completed HW3 experiment.

## Independent checks completed
- Read `README.md`, `PHASE1_DESIGN_REFERENCE.md`, `PHASE1_QA.md`, Phase 0 spec, source scripts/styles, `PHASE2_WORK_PROMPT.txt`, 20-case CSV, and source metadata.
- SHA-256 matched for all 14 files listed in `SOURCE_VERSION.json`.
- `node --check dist/model.js`, `node --check dist/app.js`: passed.
- `node checks/verify-model.cjs`: all 9 check groups passed.
- `node checks/verify-ui.cjs`: DOM harness passed.
- Independent CSV audit: exactly 20 cases (10 Normal, 10 Congested), correct occupancy totals, density calculations, and class labels (strict >0.10); zero reference data mismatches.
- Chromium visual inspection using *inlined local source* (a managed runtime restriction blocked `file://` and `localhost` navigation). At 1440 px, three pages rendered, CSS/SVG present; at 390 px, no document-level horizontal overflow and map has intentional horizontal scrolling. Zero uncaught page errors in this local test.
- Browser interactions: five clickable markers, navigation, threshold 0.15 Apply-and-reset, scenario switch, pause/resume, and planned results table.
- Chromium fake-clock replay to t=24.0 seconds: convergence 3/2/0 and Zone A threshold event (0.125 shown as 0.13), narrow 1/1/3, as specified. Screenshots available separately.

## Required for Phase 2 (not Phase 1 defects)
1. Build actual local Python simulator and fog node; frontend rendering must use backend-sourced state, no duplicate density truth in JavaScript.
2. Add actual per-frame event timestamp, backend receive timestamp, frame ID, connection state, freshness, outside/invalid statuses, and precise threshold event transitions.
3. Keep ground-truth coordinates separate from observed data for planned noise/delay tests.
4. Implement actual Python noise-free boundary/zone tests; retain 20 research test catalog rows as **not executed** until real controlled test cases run.
5. Preserve the exact Phase 1 visual structure and Scientific Light + Navy tokens rather than rebuilding unrelated pages.

## Minor design/engineering adjustments suggested
- **Axis labeling:** the current rotated `y (m) →` SVG text visually points upward despite y increasing downward. Correct the y-axis indicator (or remove arrow) to match the top-left origin and documented coordinate convention.
- **Presentation legibility:** several helper texts/tables are 10–12 px; increase key map labels/zone readings/alert text as needed for classroom projection. No need to add more cards or pages.
- **Single catalog source:** 20 planned cases occur in both `dist/app.js` and `evaluation/PLANNED_TEST_CATALOG.csv`. In Phase 2, derive table display from one schema/data file to avoid drift.
- **Offline QA:** run ordinary browser checks on the final development server and confirm both projector-sized 1440×1000 and phone-sized ~390 px views. Current Chromium review used inlined source, not the private live deployment URL.
- **Evaluation completeness:** planned cases currently list occupancy but not complete explicit initial coordinates, noise parameters, delay distributions, and event time windows. Add these fixtures before claiming tests are executed.

## Scope guardrails
No real-time backend, WebSocket, true fog connection, physical UWB, radio accuracy validation, or research metrics are evidenced by the Phase 1 package. The `MOCK` disclosure and `Not run yet` research results are correct and must stay until actual integration and evaluation.

## Recommended next action
Proceed to **Codex / Phase 2** using the complete Phase 1 ZIP, especially `PHASE2_WORK_PROMPT.txt`, HW3, Phase 0 spec, design reference, CSV, and this addendum. Prioritize the real local backend and five-tag integration, then repeat actual browser verification. Do not begin Phase 3 evaluation harness just to increase features.
