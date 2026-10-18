# Phase 3 — measured controlled simulation and verification

18 October 2026. Actual run: **17:32:55–17:35:05 Asia/Taipei** (raw artifacts use UTC). Scope: a small, repeatable five-tag simulation; no physical UWB, radio accuracy or real-world safety validation.

## Actual research run

Run **`4f383311-bd33-48cf-a7cd-5b2ddcb3b358`** executed all20 frozen fixtures through the existing Python fog and real Chromium dashboard at2Hz, without fake clocks or synthesized ACKs. Runtime source commit: **`426eda2817c146913869ed21492ed6ae0ece1888`**. Browser Chromium154.0.8037.57, headless,1440×1000 viewport. Panel Threshold events stayed in the viewport; ACKs came from the application's reviewed double-rAF protocol. Run completed in130.424seconds.

| Quantity | Actual result and denominator |
|---|---|
| Cases | 20 completed:10 Normal,10 Congested |
| Confusion | TP10,TN10,FP0,FN0 |
| Classification accuracy | 100% (20/20 observation-frame case labels) |
| Recall | 100% (10/10 congested cases) |
| False-alert rate | 0% (0/10 normal cases at declared observation points) |
| Density MAE | **0.0023662551440329217 participants/m²**,540 zone-frame pairs |
| Noise-free mismatches | 0; explicit known occupancy/density/outside references, noise=none cases |
| Known ground-truth EXCEEDED crossings | 10; every declared crossing retained in denominator |
| Acknowledged within2s | **10/10**,0late,0missing |
| Matched ACK latency | mean **0.30235569960000247s**,max **0.3607715709999866s**,n10 |
| HW3 numeric targets for this run | Classification≥90% attained;≥90% crossings≤2s attained |

Classification is measured once percase at predefined frame8, **not**100% accuracy of every noisy frame or a claim of no transient false alerts. Density error includes all observed frames and exposes noisy discrepancies. N09/C09 retain their declared noise; reference vs observed occupancy can differ while the case-level class still agrees. These20 prescribed cases and one fixed seed per variant do not establish generalized performance under other distributions or hardware.

## Fixed inputs and traceability

`evaluation/fixtures.json` was frozen before execution, SHA256 **`fa84e8e65dc22b00be51d310c0535ab0ebe184cf657c5279ac10dc1a101e5f9f`**. Exactly180 explicit frames, nine percase, five identities each. All Ccases begin below threshold. Every trajectory/ref boundary/window was manually audited independently without the production classifier. Maximum movementstep0.15m per0.5s. Final clean counts/classes match all20 original CSV rows; original CSV bytes remain unchanged.

N09/C09: Gaussian sigma0.05m, seeds109/909, independent x/y/tag/frame and unclipped. N10/C10: uniform delay0.10–0.35s, seeds110/910. Other cases noise/delay none. No seed/fixture adjustment was made after seeing achieved metrics.

Immutable run directory: `evaluation/runs/4f383311-bd33-48cf-a7cd-5b2ddcb3b358/`. It contains copied fixtures, manifest, raw `frames.jsonl`, case/crossing/metric results and run summary. Raw trace has **180 frames,260 successful publications,180 unique frame/revision ACKs**. Manifest hashes allfive data artifacts and allnine backend/frontend runtime source files. Aggregate runtime source SHA256: `afa0f7f3aea2bb567428c2e3837707f6ba68f036aa1226a87c32a91f2983ce81`.

Manifest `git_dirty:true` honestly records newly generated untracked run files; runtime source hashes match the committed frozen source. Later documentation, regression-helper synchronization and evidence files do not change those measured backend/frontend bytes. Original run artifacts are not edited after completion.

## Measurement semantics

Latency starts at the corresponding clean crossing update's **actual backend monotonic receipt**; scheduled source time and injected transport delay are not substituted. All known clean crossings count. The earliest eligible observed EXCEEDED onset in each fixed frame window matches one-to-one, then a valid selected-viewer ACK must carry that still-active onset and zone. Old cleared history, early/preexisting alerts, unmatched/missing/late events cannot improve the numerator. Backend validates live socket identity, UUIDs, revision/frame/session/instance and actually published render token. Duplicate ACKs are idempotent.

Browser ACKs require DOM updated, two requestAnimationFrame callbacks, same current context and token, fresh live connection, visible Live document and entire alert panel in the viewport. This is an **instrumented visible-render proxy**, not certified physical paint time or human perception. JSON proves token/receipt consistency; actual DOM visibility relies on browser checks and reviewed client protocol. No cross-machine monotonic-clock subtraction is used.

## Verification

- **124 Python tests passed**: original66 Phase2,44 fixture and14 evaluation checks. These engineering tests are separate from the20 actual research cases.
- Pinned install, `pip check`, JS syntax passed; only upstream Starlette TestClient/httpx deprecation warning remains.
- Independent reviewer reconstructed all620 raw rows, observed geometry/densities/event histories, reference crossings, causal publication/ACK evidence, all summary arithmetic and hashes without importing production classifier/aggregator. See `phase3/independent-audit.md`.
- Offline repeatable audit: `.venv/bin/python checks/verify-study.py evaluation/runs/4f383311-bd33-48cf-a7cd-5b2ddcb3b358` passed.
- Actual study browser: six verification groups passed, zero uncaught page errors. The20 completed rows and metrics render in existing Experiments; allsix artifact links resolve. Desktop1440 and phone390 preserve allthree pages with no document horizontal overflow. Wide map/table scroll inside their containers.
- Server was stopped/restarted after the actual study. The demo returned to ready/Dispersed/frame0 and the same20-case result loaded from disk; all source/artifact hashes remained unchanged. Fresh browser rendering confirmed persisted results and completed control state. See `phase3/persistence-check.json`.
- Fresh independent checkout install/start and full original browser/restart regression: see `phase3/fresh-checkout/REPORT.md` and `commands.json` for final details. It uses an empty isolated evaluation directory, preserving the original not-run assertions rather than deleting research data.

Evidence: `phase3/evaluation-browser-report.json`, `phase3/run-result.json`, `phase3/results-desktop.png`, `phase3/results-desktop-viewport.png`, `phase3/results-mobile-viewport.png`, and allthree mobile-page screenshots. Full-page image height can exceed the viewport. The desktop image was refreshed after terminal status propagation so it shows Completed rather than a previous poll's Running label.

## Findings resolved and limits

The original browser QA helper could compare newer HTTP-confirmed paused DOM state to an older WebSocket relay frame before the next0.5s heartbeat. A natural reproduction captured DOM/backend frame2 revision258 paused versus relay frame1 revision256 running; this was a harness synchronization race, not incorrect application state. Exact snapshot assertions remain; the helper now waits for the actual acknowledged paused snapshot to reach the real stream. A targeted live-browser synchronization check validates this helper. Relative/custom screenshot paths are also normalized; final default/absolute evidence remains unchanged. Early custom-output invocation and race-failure logs are retained with fresh-checkout evidence, followed by the passing full regression.

The measurement review also corrected target comparison to≥90% rather than100%, included frontend source in provenance, and ensured only the current active onset can be acknowledged. These fixes preceded the frozen actual run. A temporary cancelled browser smoke checked registration/ACK/control locking; it was not included as a completed research run.

No DBSCAN, hardware access, radio accuracy, physical projector/assistive-technology audit, public deployment, authentication or generalized crowd-safety claims. A fresh checkout is tested; cloud snapshot restoration in a new task remains unverified. GitHub source publication and cloud environment draft/publication are distinct; current setup save status is in `ENVIRONMENT_SETUP.md`.
