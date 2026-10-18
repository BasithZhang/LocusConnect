# Phase 3 verification

The evaluation implementation is frozen for a real controlled browser study. This initial source commit has no completed research run; later evidence commits record the actual run and outcomes.

Engineering checks so far: 124 tests (66 original Phase2,44 fixture,14 evaluation), JavaScript syntax and pinned dependency check passed. Independent fixture audit recomputed all180 frames and10clean crossing windows without production classifier. A real Chromium smoke run verified viewer registration, accepted visible-panel ACKs, demo-control409, cancel and empty latest; this temporary cancelled smoke is not research evidence.

Run steps: `scripts/start.sh`, then `.venv/bin/python scripts/run-evaluation.py`. All20 fixed cases run at real2Hz, approximately135seconds. The result is not required to reach its targets for this runner to finish successfully; actual misses and late acknowledgements remain failures.

Required outstanding evidence before readiness: final real20-case study, raw artifact re-audit, fresh-checkout pinned install/start, full Python regression plus actual browser/restart checks, and source/screenshot inspection. Cloud snapshot publication/restoration remains separate from GitHub source updates.
