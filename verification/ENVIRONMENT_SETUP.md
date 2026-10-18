# Reusable cloud setup — Phase 3

Current checkout: `/workspace/LocusConnect`, Python3.12, pinned `.venv` dependencies. Install via `scripts/install.sh`, start one loopback server via `scripts/start.sh`. Chromium is available for optional actual-browser study/QA; no npm runtime, new credentials or network domains are needed.

The existing `install_script` remains valid and was preserved: install pinned development dependencies and run Python tests. **Phase3 `start_skill` is confirmed saved in a new draft**: includes actual latest-results readiness, repeatable20-case browser study, immutable evidence preservation, offline audit, and isolated empty-directory Phase2 regression. Repository membership, secrets, runtime variables and network policy were preserved. The tool returned `status:saved`, `requires_publish:true`.

The prior saved configuration was read before editing. This new draft has not been applied/published by this task. Review/save the updated startup instructions in environment settings and Publish there to snapshot the new Phase3 filesystem. A successful draft save does not execute scripts or publish. Fresh-checkout install/start has separate evidence; restoration in a new cloud task has not been tested.

Retain evaluation/runs plus evaluation/latest.json with source and dependencies. Server processes restart after restoration; running a demo does not overwrite research artifacts. Every cloud task is already isolated; do not create Git worktrees unless explicitly requested. Details and real measurements are in PHASE3_QA.md and the root README.
