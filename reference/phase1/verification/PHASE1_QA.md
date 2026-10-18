# Phase 1 verification

**Date:** 18 October 2026  
**Scope:** Engineering checks for the visual preview. **These are not the 20 HW3 research experiments.**

## Completed checks

`node --check dist/model.js` and `node --check dist/app.js` completed successfully.

`node checks/verify-model.cjs` completed successfully: **9 engineering check groups** covering boundary assignment and invalid/outside handling; strict unrounded threshold comparison including equality; all three 24-second keyframes; exactly five distinct tags and count/density consistency across sampled movement; deterministic repeatable paths with bounded movement steps; playback/reset contracts; transition-only alerts and clearing; threshold reconfiguration/reset policy.

For all three scenarios, every 0.5 s sample over two cycles was checked for valid five-tag occupancy and density. Expected keyframe counts were 2/2/1, 3/2/0, and 1/1/3. This verifies the browser demo model, not a physical UWB system or a Python fog node.

`node checks/verify-ui.cjs` completed successfully in a minimal DOM harness. It executed the actual `app.js` and checked: three-page routing, exactly five marker groups, live displayed keyframe counts for each scenario, elapsed time, pause/reset behavior, tag selection, threshold validation/reset, and continued not-run status for all 20 planned research cases.

Static inspection confirmed local script/style references, a fixed 12×6 m map, three zone areas totaling 72 m², explicit MOCK/SIMULATION disclosure, empty evaluation values, and no camera, external font, account, cloud DB, or network data request. No npm installation is required.

## Verification limits

**No real browser visual QA or screenshots were performed.** The supported `control-browser` skill is unavailable in this environment; the Sites managed-preview instructions prohibit substituting another browser-control path. The DOM harness does not verify actual CSS layout, SVG paint, focus behavior, contrast, browser-native number-input validation, device rendering, or projector readability.

Responsive CSS and keyboard/focus semantics are implemented, but require human browser review before visual sign-off. A successful private deployment confirms hosting, not all rendering or interaction details. User screenshot steps are in the design reference.

No Python backend, WebSocket delivery, physical equipment, radio accuracy, network freshness, backend latency, or HW3 research metric has been tested or claimed. Accuracy, recall, false-alert rate, density MAE, and displayed-alert latency remain **Not run yet**.

## Review focus

Open all three pages at the presentation resolution. Confirm visible five-marker count, density/occupancy legibility, Start/Pause/Reset usability, table scrolling, threshold validation, and the two concentrated keyframes. Inspect at approximately 390 px wide. If browser review identifies a visual or runtime defect, fix it before declaring the design approved.
