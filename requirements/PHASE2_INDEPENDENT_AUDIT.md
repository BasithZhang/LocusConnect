# LocusConnect — Phase 2 Independent Audit

**Audit date:** 18 October 2026  
**Input:** `LocusConnect-main.zip` supplied by the user  
**Scope:** Phase 2 local Python simulator, fog backend, WebSocket/API, browser dashboard source, and HW3 midterm-facing functionality.  
**Decision:** **PASS for Phase 2 local MVP / midterm-functionality readiness, with a bounded verification caveat.** Continue to Phase 3; do not rebuild Phase 2 or add unrelated product features.

## 1. Independently executed checks

| Check | Observed result | Interpretation |
|---|---|---|
| Archive extraction/structure | 79 entries; source, design references, tests, verification, requirements | Package is complete enough for local review |
| Python tests | `python -m pytest -q`: **66 passed** | All included backend unit/API tests passed again |
| JavaScript syntax | `node --check dist/app.js`: **passed** | Syntax is valid; not proof of every browser interaction |
| Source manifest integrity | **19/19** files matched `SOURCE_VERSION.json` SHA-256 | Reviewed code matches its embedded manifest |
| CSV cases | **20**, with **10 Normal / 10 Congested**, all `Not run yet` | Planned catalog is consistent, not executed results |
| CSV mathematics | All rows sum to 5 tags incl. `outside`; density and reference class agree with area and 0.10 strict `>` threshold | Reference metadata is mathematically consistent |
| Live HTTP | `/`, `/app.js`, `/api/health`, `/api/state`, `/api/catalog`, `/api/control`: operational on a real localhost Uvicorn process | Actual server responds independently of test client |
| WebSocket smoke | Initial snapshot, heartbeat while ready, real frame progression | Real network stream works |
| Dispersed | 5 tags, A/B/C **2/2/1**, no EXCEEDED event | Independent live network check passed |
| Convergence | At frame 48 / 24 s, A/B/C **3/2/0**, Zone A `EXCEEDED` | Independent real 2 Hz network replay passed |
| Narrow Passage | At frame 48 / ~24 s, A/B/C **1/1/3**, Zone C `EXCEEDED` | Independently checked via real HTTP runtime polling |
| API control edge cases | Threshold 0.105, 0, 0.51 rejected without revision mutation; threshold 0.15 accepted, resetting time/history | Independent real HTTP check passed |

The included `verification/PHASE2_QA.md` additionally records **13 browser QA groups** and **3 restart QA groups** passing in its original environment, with accompanying JSON reports and screenshots. I inspected the desktop/mobile screenshot files. **Those browser groups were not independently rerun in this audit:** Chromium in the review environment rejects localhost navigation with `net::ERR_BLOCKED_BY_ADMINISTRATOR`. This is an execution-environment restriction; not evidence of an application bug. Hence, distinguish packaged QA evidence from independent browser reproduction.

The global interpreter's `pip check` showed a pre-existing `moviepy`/`Pillow` version conflict unrelated to this project's declared dependencies. The project-specific pinned `.venv` installation was reported as successful in the package, but was not recreated independently here; this global-environment warning should not be falsely attributed to the project.

## 2. Architecture and contract

- `backend/simulator.py`: deterministic five-ID position generator, 2 Hz, 48 s loop, three scenarios; distinct clean `ground_truth` and `observed` copies (both clean in Phase 2).
- `backend/model.py`: single authoritative zone-assignment/density classifier; room `[0,12) × [0,6)` with A 24 m², B 36 m², C 12 m²; half-open boundary handling; nonfinite/invalid coordinates segregated.
- `backend/app.py`: single session, one worker, FastAPI, HTTP control and catalog endpoints, outbound WebSocket updates/heartbeats.
- `dist/app.js`: source renders received backend snapshots, not independent browser density simulation; connection freshness, stale/disconnected/historical labels, and controls are implemented.
- User-facing claim is explicitly simulation-only; physical UWB and real-world crowd-safety validation are not claimed.

The documented configuration `D > 0.10 participants/m²` is an **experimental classification rule**, not a safety threshold.

## 3. UI review based on packaged screenshots and source

The desktop layout preserves the Phase 1 Scientific Light + Navy structure and three pages. On the convergence screenshot, Zone A's three markers, occupancy `3`, displayed density `0.13`, coral zone shade, threshold counter, and one logged `EXCEEDED` event are consistent. The mobile screenshot shows responsive stacking and intentionally horizontally scrollable floor plan rather than forced compression. The Experiments page labels all 20 cases `Not run yet` and displays targets rather than invented achievements. Configuration explains geometry, strict threshold, source settings, and privacy limitations.

Small presentation concern: fine-print metadata and some table text may be difficult to read on a classroom projector; validate at actual projection distance before the final demo. No redesign is required.

## 4. Remaining work — explicitly **not Phase 2 failures**

1. **Executable evaluation fixtures:** The 20-row CSV currently describes scenarios and reference labels; most cases lack exact five-tag coordinates, trajectories/crossing windows, noise parameters, and delay distributions. These are essential to run the final experiment reproducibly.
2. **Real research metrics:** The current app has no executed case results or confusion matrix, density MAE, recall/false alert calculation, or run artifact traceability. Engineering tests cannot be substituted for research cases.
3. **Visible-alert latency:** Timestamps/event fields exist, but the specified ≤2 s dashboard-visible target needs a defined end-to-end measurement procedure and browser-render acknowledgement, and misses/late responses must count as failures.
4. **Optional exploration:** DBSCAN can be added if it gives interpretable five-tag results; physical UWB experiments remain conditional on confirmed access. Neither should block completion of core Phase 3 evaluation.
5. **Operational/environment check:** The package reports that cloud environment settings were saved but not published/restored. A fresh-checkout install/start and the original full browser/restart tests should be run before declaring deployment/reproducibility fully checked.

## 5. Minor engineering recommendations

- Preserve the strict distinction between `SIMULATION` and physical UWB. If a hardware adapter is later added, avoid exposing fine-grained real participant trajectories or identifiers beyond authorized clients without an explicit privacy plan.
- Keep the app bound to loopback (`127.0.0.1`) unless access controls are designed; the present single shared session has no authentication by design.
- If event histories exceed 100 transitions, consider distinguishing total session event count from the bounded retained event list; not important for current three-scenario demo.
- Keep zone sizes, CSV reference values, and threshold labels synchronized when Phase 3 introduces executable fixtures.

## 6. Recommended Codex Phase 3 task

> Continue the **existing Phase 2 repository** without rewriting its architecture or visual design. Build a reproducible evaluation runner using five virtual tags and the 20 planned cases (10 normal / 10 congested). For each case, predefine complete ground-truth five-tag coordinates/trajectories, observation timestamps, controlled noise/delay parameters, threshold-crossing event windows, and expected labels. Feed observed data through the existing Python fog processor, not a duplicate classifier. Save case-level outputs and calculate density MAE, confusion matrix, accuracy, recall, false-alert rate, and dashboard-visible alert response with a documented browser acknowledgement protocol and monotonic timing. Missing/late alerts are failures. Display measured results in the existing Experiments & Results page with reproducible evidence and clear limitations. Do not invent achieved metrics or add auth/cloud/hardware/AI forecasting. Preserve Phase 2 and its 66 tests; add tests for the research harness and rerun the browser/restart QA in the original work environment.

**Gate:** Phase 2 can be treated as complete for its stated MVP scope. Final HW3 success criteria remain unevaluated until Phase 3 actually executes the controlled experiments.
