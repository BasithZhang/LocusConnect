# Phase 2 — verification and handoff

Historical evidence for baseline `35a4d03`. Current Phase3 research and regression evidence is in `PHASE3_QA.md`.

Date: 18 October 2026. Scope: local, noise-free simulation MVP. This report records engineering checks, **not** HW3 research evaluation or design approval.

## Prepared workflow

The Python position source generates exactly five timestamped tags at 2 Hz. The local Python fog processor validates observed positions, assigns half-open zones, calculates occupancy/density, and records state transitions. FastAPI serves the existing three-page dashboard plus REST controls and a WebSocket stream. Browser JavaScript renders backend values; the original browser simulator is archived and not loaded.

No external credentials, physical hardware, database, frontend compilation or cloud service is required. Install/run commands and limits are in the root README. The single in-memory session is shared across browsers, with one backend worker; process restart starts a new session.

## Completed checks

| Command/check | Result |
|---|---|
| Original handoff SHA-256 verification | 14/14 original files match; originals preserved in `reference/phase1/` |
| `./scripts/install.sh` | Passed; pinned runtime/dev dependencies installed and repeat execution succeeded |
| `.venv/bin/python -m pip check` | Passed; no broken dependencies |
| `.venv/bin/python -m pytest -q` | **66 passed**, zero failed/skipped/expected-failure tests |
| `node --check dist/app.js` | Passed |
| `.venv/bin/python checks/verify-browser.py --base-url http://127.0.0.1:8000` | **13 groups passed**, zero uncaught page errors; `screenshots/browser-report.json` has `failed: null` |
| `.venv/bin/python checks/verify-restart.py` | **3 groups passed**; actual child backend process stop/restart and delayed-response race, report in `restart-report.json` |
| Research CSV integrity | Byte-for-byte identical to handoff; 20 plans, 10 normal + 10 congested, zero executed |

Python tests cover known occupancy/density and full-precision strict threshold/equality; x=4, x=10, x=12, y=6 and near-boundary coordinates; invalid/missing/nonfinite/bool/string coordinates and malformed IDs; separate truth/observed data; deterministic continuous movement for all three presets over two cycles; exact 24 s keyframes; playback/control reset semantics; transition-only events and bounded history; source/receive/process timestamps; session and instance identities; API rejection without mutation; actual ASGI background source and paused WebSocket heartbeats.

One upstream dependency warning remains: Starlette TestClient deprecates its `httpx` transport in favor of `httpx2`. It does not fail tests or runtime readiness. It is not hidden or converted into a passing assertion.

## Browser evidence

Chromium 154.0.8037.57 runs headless against the ordinary local FastAPI server; source is **not inlined**, and browser clocks/source speed are not accelerated. Desktop viewport: **1440×1000**; phone viewport: **390×1000**. Screenshots use full-page capture, so saved image height can exceed the viewport.

Real playback reaches 24 s at 2 Hz for each scenario before pausing:

| Preset | A / B / C | Peak and active threshold |
|---|---|---|
| Dispersed | 2 / 2 / 1 | 0.08 displayed, no exceeded zone |
| Convergence | 3 / 2 / 0 | A = 0.125, displayed 0.13; A exceeded |
| Narrow Passage | 1 / 1 / 3 | C = 0.25; C exceeded |

The browser checks displayed zone values and SVG positions against actual received backend snapshots, pause-preserved source timestamps, Resume/Reset and event clearing, keyboard marker selection, native threshold-step rejection and backend Apply/reset, 20 CSV rows still Not run yet, and responsive navigation/map scrolling. Controls require a confirmed fresh stream.

Network watchdog checks intentionally drop WebSocket traffic while paused, freeze delivered source frames while allowing transport heartbeats, and close/reconnect a socket. These are **engineering fault injections**, not noise/delay research runs. Stale/Disconnected keep last values explicitly historical and disable controls. A separate initial-load fault uses aborted API requests and a refused local WebSocket destination: unknown values remain unknown, with zero invented markers. The restart check creates and terminates only its own test server, proving that lower revisions from a new backend instance recover without reload and a held HTTP reply from the previous instance cannot confirm or overwrite new state.

Screenshots:

- `screenshots/live-dispersed-desktop.png`
- `screenshots/live-convergence-desktop.png`
- `screenshots/live-narrow-desktop.png`
- `screenshots/experiments-desktop.png`, `screenshots/configuration-desktop.png`
- `screenshots/live-mobile.png`, `screenshots/experiments-mobile.png`, `screenshots/configuration-mobile.png`
- `screenshots/stale-desktop.png`, `screenshots/disconnected-desktop.png`, `screenshots/unavailable-mobile.png`

## Findings resolved during QA

- Backend instance identity now scopes revision ordering, so a server restart does not leave a browser rejecting every new frame. A late control receipt from a retired instance cannot display a false success confirmation.
- WebSocket sends release the source lock and have a timeout, preventing a slow subscriber from blocking processing/controls. Heartbeat publication is independent of inbound client messages.
- The y-axis arrow was removed because the rotated arrow contradicted downward-increasing y. Map geometry is unchanged.
- Linux Chromium rendered some original Unicode control/peak/gear icons as missing glyphs or colored emoji; small monochrome inline SVGs replace them, preserving the layout and palette.
- The threshold operator stays on one line in the number field; the input can shrink on phones.
- An early browser assertion queried the floor plan before hash navigation completed; the harness now waits for the page to be visible. Another harness issue was Playwright's synchronous close of an unopened mock WebSocket hanging its callback; initial-unavailability QA now uses an actual refused socket. These were harness failures; the affected checks were rerun, not reported as initially passing.
- Screenshot capture scrolls to the top first so a fixed sidebar is captured at the correct viewport position.

## Remaining limits

No 20-case research execution, explicit noise/delay distributions and event windows, measured confusion matrix/accuracy/recall/false alerts, density MAE, browser-render acknowledgement/latency measurement, DBSCAN, physical UWB, radio positioning accuracy, assistive-technology audit or physical projector review is claimed. Future research requires complete fixtures and actual runs. Targets shown in Experiments are targets; no achieved values are populated.

This repository contains the Phase 2 implementation and its recorded verification evidence. GitHub source publication does not establish a published cloud environment or restoration in a fresh task. Cloud `install_script` and `start_skill` save status is recorded separately in `ENVIRONMENT_SETUP.md`.
