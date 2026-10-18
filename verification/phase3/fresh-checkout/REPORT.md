# Independent fresh checkout verification

Verified source commit `426eda2817c146913869ed21492ed6ae0ece1888` in independent `/tmp/locusconnect-phase3-fresh-20261018-a`, cloned locally with `--no-hardlinks --branch main`. Initial checkout was clean, with no virtualenv and no new research artifacts. This is a new checkout on the same cloud machine, not proof of cloud snapshot publication or restoration.

- `./scripts/install.sh`: **exit0**, fresh Python3.12.14 venv installed exact pinned runtime/development requirements with normal package/TLS verification.
- `pytest -q`: **124 passed**, zero failed/skipped, **exit0**, 4.25s. One existing Starlette/httpx deprecation warning.
- `pip check`: **exit0**, no broken requirements. A nonblocking pip cache ownership warning was emitted.
- `node --check dist/app.js`: **exit0** (Node24.19.0).
- Own server on8013 used fresh empty `LOCUSCONNECT_EVALUATION_DIR`; health/state/evaluation status/latest all returned200. No completed study loaded.
- Original full browser harness: **13 groups passed**, **exit0**, zero uncaught page errors, Chromium154.0.8037.57. The successful command used an exception-only Python trace wrapper around the unchanged original harness/assertions, saved alongside evidence; no diagnostic exception occurred. All three real24s scenarios, correct source rendering, pause/resume/reset, thresholds, research-not-run state, stale/disconnect/reconnect, mobile overflow and unavailable backend were exercised.
- Restart harness: **3 groups passed**, **exit0**; owns separate temporary ports/processes.

## Diagnosed attempts

The first browser invocation used a relative custom `--output`, causing screenshot metadata `Path.relative_to(ROOT)` to reject that argument (exit1). Absolute output corrected this invocation issue. The first absolute invocation then failed after two groups: its immediate snapshot comparison read the previous WS relay frame after the UI had truthfully accepted a newer HTTP Pause reply. A short independent natural-timing diagnostic confirmed relay frame1/revision256/running versus acknowledged backend frame2/revision258/paused and DOM frame2. This is a QA synchronization race, not an invented position or rollback in the UI. Initial failed output, JSON, screenshot and natural race trace are preserved.

`verify-browser-pause-sync.patch` is the proposed helper-only correction: wait at most2s for the actual paused WS snapshot to match the acknowledged instance/session/frame/revision, then run every original rendering assertion unchanged. It was applied only to the disposable clone after the successful full original-harness run. A redundant full rerun of that patch was intentionally stopped (exit143) after two groups when the parent requested no further full repetition; it is not claimed as completed. The parent will validate the helper using targeted synchronization checks. Production backend, frontend and fixtures remained unchanged throughout.

An early pytest command started before asynchronous installation finished and returned `No module named pytest`; after installation finished, the complete124-test run passed. A guessed `/api/evaluation` request returned404; documented `/api/evaluation/status` and `/api/evaluation/latest` were then verified200. These preliminary outcomes are recorded separately in `commands.json`, not counted as passing checks.

## Evidence and scope

`commands.json` records exact commands, commit, versions, requirement hashes and underlying exits. `logs/` includes installation/Python/dependency/syntax/browser/restart/server logs. `browser/browser-report.json` plus11 PNGs are the completed13-group browser run; original screenshot metadata paths point back to the fresh clone and copied files retain their basenames. `restart-report.json` records the3 completed restart groups. `diagnostics/` preserves the failed absolute invocation and natural pause race.

All validation browser data is engineering QA, **zero research experiments**. The parent's separate authoritative study on8012 and its results were not touched. The only main checkout writes from this verifier are this `verification/phase3/fresh-checkout/` evidence folder. Own8013 server and restart processes were stopped; no other services were stopped. No commit or push was performed.
