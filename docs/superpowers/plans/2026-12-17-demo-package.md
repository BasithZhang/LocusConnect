# Demo Package (three parts, cleanup, switcher, noise everywhere) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn branch `attendee-demo` into one package of three parts (Live demo, Venue replay, Research lab) with a part switcher, "data folder not found" handling, a UWB noise switch on every page that shows simulated UWB positions, plainer UI, only used files, a test suite that skips (never fails) without `data/`, and one README.

**Architecture:** The hash stays the page id (`#demo`, `#venue`, `#live`, ...); a new `dist/workspaces.js` maps each page to its part, and `app.js`'s `showPage()` uses it to mark the current part in a top-bar switcher and hide the other parts' sidebar links. A new `backend/data_status.py` reports what `data/` holds; pages that need it show one shared "data folder not found" panel. A shared `dist/noise-switch.js` renders the same "UWB noise On/Off" control everywhere, driving the existing `fog_input` (`uwb` / `truth`) of the lab simulator and venue replay, the insights `sources.uwb` / `sources.truth` data, or shown disabled with a reason. A shared `dist/ui-help.js` adds how-to hints, tooltips and a jargon glossary.

**Tech Stack:** Python 3.13, FastAPI + uvicorn (single worker), pytest 8.4, Playwright 1.62 (its own Chromium), plain HTML/CSS/JS in `dist/` (no build, no CDN).

**Spec:** `docs/superpowers/specs/2026-12-17-demo-package-design.md` (binding; §2 switcher, §3 cleanup, §3a intuitive UI and noise everywhere, §5 constraints).

## Global Constraints

- Keep all three parts: **Live demo**, **Venue replay**, **Research lab**. Remove only files the inventory marks "unused" with evidence.
- "A file stays if any of the three workspaces, their tests, their checks or the README uses it. Everything else is removed."
- Basith's `requirements.txt` stays unchanged. `backend/` never imports numpy or jupedsim, except `live_crowd.py`, which is used only by the simulator process.
- Plain HTML/CSS/JS, no CDN. Single worker, 4 Hz snapshots.
- Everything the three workspaces do today keeps working. `verify-demo.py` passes.
- Pages and their behaviour stay as they are; this is navigation and grouping, not a rewrite.
- `/` opens Live demo. Old hashes still work and select their workspace.
- Without `data/`: pages that need it show a clear "data folder not found" message with how to get it; other workspaces are unaffected.
- Tests: full suite passes with `data/`; without `data/`, tests that need it are skipped with a reason, never failed (today 19 fail; target 0).
- Every control has a visible label and a tooltip; each part and page has a one-line "what this is for" and a dismissible "how to use" hint remembered in localStorage; jargon (σ, NLOS, DBSCAN, KDE and the like) gets a one-sentence plain tooltip; empty states say what to do next.
- One **UWB noise On/Off** switch, worded and placed the same way, on every page that shows simulated UWB positions; disabled with a tooltip saying why where there is no true track.
- Never move, rename or delete `data/` (git-ignored). Another agent may be committing to `dist/demo.js`, `dist/testtag.js`, `backend/attendee_api.py`, `checks/verify-demo.py`, `README.md`: pull/rebase before each task and keep edits to those files minimal.
- Every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Deep links with a query (`#portal?run=nycu_festival&booth=B1`, `#operations?...`) select the Venue replay part and keep the query, so the portal still opens the booth — test in Task 4 (`test_old_hashes_select_their_part`).
2. A `data/` folder that exists but lacks what a page needs (no `data/venues/`, runs without `insights.json` / `live.json`) shows a "what to do next" message naming the missing piece, not "data folder not found" and not a broken page — test in Task 4 (`test_data_status_partial_tree`, `test_partial_data_says_what_is_missing`).
3. An empty or unknown hash (`/`, `#`, `#nonsense`) lands on the Live demo with the demo running, never a blank page — test in Task 4 (`test_root_opens_live_demo`, `test_unknown_hash_opens_live_demo`).
4. A noise switch click the server rejects (409 while the lab evaluation runs, 422) leaves the switch showing the server's real state and says why — test in Task 5 (`test_rejected_noise_change_reverts`).
5. localStorage that throws (private mode, blocked storage) still shows hints and lets you dismiss them for the session, and the switcher still works — test in Task 6 (`test_hints_work_when_storage_throws`).

---

## How to run things (referenced by every task)

**Full suite with `data/`** (from the repo root, PowerShell):

```powershell
.venv\Scripts\python.exe -m pytest -q
```
Expected: `N passed, M skipped` and no `failed`/`error`.

**Full suite without `data/`** (a clean export of HEAD has no `data/` because it is git-ignored; nothing is moved):

```bash
REPO="$(pwd)"; T="$(mktemp -d)"; git archive HEAD | tar -x -C "$T"
cd "$T" && "$REPO/.venv/Scripts/python.exe" -m pytest -q -p no:cacheprovider -rs; cd "$REPO"; rm -rf "$T"
```
Expected: no `failed`; every data-dependent skip reason names `data/...`. (Recon on 2026-12-17: 19 failed, 343 passed, 62 skipped.)

**verify-demo** (for every task that touches `dist/`): needs JuPedSim in `.venv`. PowerShell terminal 1:

```powershell
$dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid()); New-Item -ItemType Directory $dir | Out-Null
$env:LOCUSCONNECT_PORT = "8014"; $env:LOCUSCONNECT_ATTENDEE_DIR = $dir
.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8014
```
Terminal 2: `.venv\Scripts\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8014`
Expected: exit code 0, every group `pass` in `verification/demo/report.json`. Stop the server (and its `live_sim` child) afterwards. Commit the refreshed `verification/demo/` output with the task.

**verify-browser** (Research lab check, after Task 2): same as above but also `$env:LOCUSCONNECT_EVALUATION_DIR = <another new empty temp dir>` and port 8015, then `.venv\Scripts\python.exe checks/verify-browser.py --base-url http://127.0.0.1:8015 --output $env:TEMP\lc-vb`. Expected: 13 `PASS` lines, last `PASS Zero uncaught page errors`, exit code 0.

---

### Task 1: Inventory (`docs/INVENTORY.md`)

**Files:**
- Create: `docs/INVENTORY.md`

**Interfaces:**
- Produces: `docs/INVENTORY.md` with (a) a file table whose Verdict column is exactly `keep` or `unused`, (b) a "Pages and UWB noise" table. Task 2 deletes exactly the `unused` rows; Task 5 implements the noise table.

- [ ] **Step 1: Collect the entry-point evidence** (one-off commands, nothing committed but the inventory)
  - Backend modules actually loaded: `.venv\Scripts\python.exe -c "import sys, backend.app; print(sorted(m for m in sys.modules if m.startswith('backend')))"`, plus `backend.live_crowd` (imported by `scripts/live_sim.py`, spawned by `backend/sim_process.py`).
  - Dashboard assets: every `src=`/`href=` in `dist/index.html` and `dist/phone.html`, plus string paths inside `dist/*.js` (`img/...`, `vendor/...`).
  - Scripts and checks: references from `start_windows.bat`, `scripts/start.sh`, `scripts/install.sh`, `backend/*.py` (subprocess calls, file paths), `tests/`, `checks/`, `README.md`, `docs/`.
  - Runtime readers of committed data: `backend/evaluation.py` (`evaluation/latest.json`, `evaluation/runs/<id>/`), `backend/app.py` (`evaluation/noise_study.json`, `evaluation/app_tips_study.json`), `backend/fixtures.py` (`evaluation/fixtures.json`, `PLANNED_TEST_CATALOG.csv`). An `evaluation/runs/<id>/` is used iff its id appears in `evaluation/latest*.json`, a kept doc or the README.
  - Reverse references for every tracked file outside `data/`: `git grep -l -F <basename>` and `git grep -l -F <path>`, excluding the file itself and excluding `evaluation/runs/*/manifest.json|run.json` (those list source hashes, not uses).
- [ ] **Step 2: Apply the decision rule to a fixed point.** A reference counts only if the referring file is itself `keep`. Start from the entry points (backend app, `dist/index.html`, `dist/phone.html`, start scripts, tests, checks, README); README references count if they sit in a section Task 6 keeps (Live demo/Attendee Demo, Venue replay, Research lab including the "Phase 3 controlled study" text, Running, Data, Tests, Documentation). Repeat until no verdict changes. Generated evidence folders may be one row (e.g. `verification/phase3/fresh-checkout/**`) with the evidence for the whole folder.
- [ ] **Step 3: Write `docs/INVENTORY.md`** with columns `Path | Part (Live demo / Venue replay / Research lab / Package) | Used by (evidence: file:line or command) | Verdict`. Cover every top-level script, check, doc, `dist/` file, backend module, `verification/`, `reference/`, `design/`, `requirements/`, `evaluation/` item and top-level file. Recon's **likely `unused` candidates, to be confirmed or rejected by the evidence, not pre-decided:** `docs/architecture.png`, `docs/planned_architecture.png` (copies of `dist/img/*`, no references found), `PHASE2_WORK_PROMPT.txt`, `SOURCE_VERSION.json`, `reference/phase1/**`, `design/**`, `requirements/PHASE1_REVIEW_AND_PHASE2_ADDENDUM.md`, `verification/install-validation.txt`, `verification/phase3/fresh-checkout/**`, `verification/PHASE1_QA.md`, `evaluation/runs/<id>/` folders not referenced by `evaluation/latest*.json`. Recon showed these as **used** (keep unless evidence says otherwise): every `backend/*.py` (`results.py` via `app.py:629`), every `dist/*` file, `scripts/qr_decode_check.py` (`checks/verify-qr.py`), `scripts/live_positions.py` (`docs/POSITIONS_API.md`), `scripts/noise_study.py`, `scripts/app_tips_study.py`, `scripts/venue_insights.py`, `scripts/venue_live.py`, `scripts/run-evaluation.py`, `verification/screenshots/` (default output of `checks/verify-browser.py`), `verification/demo/`.
- [ ] **Step 4: Add the "Pages and UWB noise" table** (`Page (hash) | Part | Shows simulated UWB positions? | Noise switch | How`), filled from recon:

| Page | Part | Positions? | Switch | How |
| --- | --- | --- | --- | --- |
| Monitor `#demo` (+ `/phone.html`) | Live demo | yes | enabled (built: `#demo-noise`) | `/api/demo/control` action `noise`; phone follows the demo's state, no own switch |
| Live Monitor `#live` | Research lab | yes | enabled for JuPedSim replays; disabled for scripted runs ("exact paths, no UWB track") | `/api/control` `fog_input` `uwb`/`truth` (`simulator.Session.set_fog_input`) |
| Experiments & Results `#experiments` | Research lab | no (tables, σ study) | none | — |
| Architecture & configuration `#configuration` | Research lab | no | none | — |
| Venue Simulation `#venue` | Venue replay | yes | enabled when a run is loaded (every run has `truth.bin` and `readings.bin`) | `/api/venue/control` `fog_input` |
| Crowd Insights `#insights` | Venue replay | yes (booth map from positions) | enabled iff `insights.json` has `sources.uwb` | client-side: render `sources.uwb` vs `sources.truth` |
| Exhibitor portal `#portal` | Venue replay | booth numbers from positions | enabled iff `sources.uwb` | client-side, same as Insights |
| Live Operations `#operations` | Venue replay | yes (zone map) | disabled: "live view computed from exact positions only" | `live.json` from `scripts/venue_live.py` has no UWB track |
| Crowd Companion `#companion` | Venue replay | yes (you-are-here) | disabled, same reason | same |

- [ ] **Step 5: Commit**

```bash
git add docs/INVENTORY.md
git commit -m "Inventory every file by the part that uses it, and the noise switch per page

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Remove unused files; make `verify-browser.py` and `verify-restart.py` use Playwright's Chromium

**Files:**
- Delete: exactly the `unused` rows of `docs/INVENTORY.md`
- Modify: `checks/verify-browser.py` (line ~119 launch, ~129 `goto`, ~285 `goto`, docstring), `checks/verify-restart.py` (line ~59 launch, ~62 `goto`), `docs/INVENTORY.md` (add a "Removed in" note)

**Interfaces:**
- Consumes: Task 1's verdicts.
- Produces: `checks/verify-browser.py` runnable on Windows against a server with an empty `LOCUSCONNECT_EVALUATION_DIR`, opening `#live` explicitly (Task 4 makes `/` open the Live demo).

- [ ] **Step 1: `git rm -r`** every `unused` path; nothing else.
- [ ] **Step 2: Fix the Chromium launch** in both checks to the `verify-demo.py` pattern: `executable_path=shutil.which('chromium') or shutil.which('chromium-browser')` (None falls back to Playwright's own Chromium); delete the `RuntimeError('Chromium is required...')` branch.
- [ ] **Step 3: Open the lab page explicitly:** every `page.goto(base_url, ...)` becomes `page.goto(base_url.rstrip('/') + '/#live', ...)` in both checks.
- [ ] **Step 4: Document the server it needs** in `verify-browser.py`'s docstring: an otherwise idle server started with `LOCUSCONNECT_EVALUATION_DIR` set to a new empty folder (its "All 20 CSV cases ... remain unexecuted" step needs no completed run; the committed `evaluation/latest.json` otherwise fills the catalog), and `LOCUSCONNECT_ATTENDEE_DIR` to a new empty folder.
- [ ] **Step 5: Run verify-browser** as in "How to run things". Expected: 13 `PASS` lines, exit 0. (Recon: with only Steps 2 and 4 applied it already passes all 13 on Windows.)
- [ ] **Step 6: Run the full suite with `data/`.** Expected: no failures (a removed file that a test needed means the inventory was wrong: restore it and fix the row).
- [ ] **Step 7: Commit**

```bash
git add -A checks docs/INVENTORY.md
git commit -m "Remove files no part uses; verify-browser and verify-restart use Playwright's Chromium

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Tests that need `data/` skip with a reason

**Files:**
- Create: `tests/data_marks.py`
- Modify: `tests/test_jupedsim_replay.py`, `tests/test_cell_size.py`, `tests/test_model.py`

**Interfaces:**
- Produces: `needs_data(*paths: str) -> pytest.MarkDecorator` in `tests/data_marks.py` (import as `from data_marks import needs_data`; pytest's default prepend import mode puts `tests/` on `sys.path`). `paths` are relative to `data/`. The mark skips when any is missing, with reason `"needs data/<first missing path> (the data folder is not in git; see README, Data)"`. Task 5 reuses it.

The 19 tests that fail without `data/` (recon, clean export of the working tree): 15 in `test_jupedsim_replay.py` (all 8 `test_replay_files_are_five_tag_frames_with_truth_kept_apart[*]`, 2 `test_five_person_uwb_stream_...`, 2 `test_replay_raises_and_clears_...`, `test_fog_uses_observed_not_ground_truth`, `test_missing_reading_is_reported_invalid_not_invented`, `test_api_accepts_replay_scenarios_and_reports_missing_data`); 3 in `test_cell_size.py` (`test_mixed_room_has_doors_and_people_outside_but_never_invalid_positions`, `test_missing_jupedsim_size_plays_five_until_generated`, `test_venue_organizer_zones_hold_every_red_cell`); 1 in `test_model.py` (`test_threshold_change_reestablishes_baseline_without_events`).

- [ ] **Step 1: Write the helper's own test** in `tests/test_data_marks.py`:

```python
def test_needs_data_skips_with_the_missing_path(tmp_path, monkeypatch):
    import data_marks
    monkeypatch.setattr(data_marks, "DATA", tmp_path)
    mark = data_marks.needs_data("jupedsim/narrow.json")
    assert mark.args[0] is True
    assert mark.kwargs["reason"].startswith("needs data/jupedsim/narrow.json")
    (tmp_path / "jupedsim").mkdir(); (tmp_path / "jupedsim" / "narrow.json").write_text("[]")
    assert data_marks.needs_data("jupedsim/narrow.json").args[0] is False
```
- [ ] **Step 2: Run it.** `.venv\Scripts\python.exe -m pytest tests/test_data_marks.py -q` → FAIL (`No module named 'data_marks'`).
- [ ] **Step 3: Implement `tests/data_marks.py`** with module constant `DATA = Path(__file__).resolve().parents[1] / "data"` read at call time.
- [ ] **Step 4: Mark the 19 tests.**
  - `test_jupedsim_replay.py`: module `pytestmark = needs_data(*sorted({f"jupedsim/{replay_path(s).name}" for s in REPLAYS}))` (the eight 5-person replays; `replay_path` from `backend.simulator`).
  - `test_cell_size.py`: `@needs_data("jupedsim/mixed.json", "jupedsim/corridor_mixed.json")` on the mixed-room test; `@needs_data("jupedsim/mixed.json")` on the missing-size test; `@needs_data("venues/nycu_festival/meta.json", "venues/nycu_festival/map.json")` on the organizer-zones test.
  - `test_model.py`: `@needs_data("jupedsim/corridor_convergence_n20.json")`.
- [ ] **Step 5: Run the full suite with `data/`** → no failures, the same passed count as before plus 2 (the new helper test).
- [ ] **Step 6: Commit first, then run the suite without `data/`** (it exports HEAD). Expected: `0 failed`; skip reasons for the 19 start with `needs data/`. If any test still fails, mark it the same way in a follow-up commit.

```bash
git add tests/data_marks.py tests/test_data_marks.py tests/test_jupedsim_replay.py tests/test_cell_size.py tests/test_model.py
git commit -m "Skip, with a reason, the tests that need the data folder

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Part switcher, hash routing, "data folder not found"

**Files:**
- Create: `backend/data_status.py`, `dist/workspaces.js`, `tests/test_data_status.py`, `tests/test_parts_ui.py`
- Modify: `backend/app.py` (one route), `dist/index.html` (sidebar + top bar + script order), `dist/app.js` (`pages`, `showPage`), `dist/styles.css`, `dist/live-extras.js` (JuPedSim option when replays missing), `dist/venue.js`, `dist/insights.js`, `dist/operations.js`, `dist/companion.js` (call the shared panel)

**Interfaces:**
- Produces (backend): `data_status(data_dir: Path | None = None) -> dict` in `backend/data_status.py`, module constant `DATA_DIR = ROOT / "data"` read at call time when `data_dir` is None. Returns `{"present": bool, "venue_runs": int, "insight_runs": int, "live_runs": int, "jupedsim_replays": int}`: venue run = a `venues/<id>/` dir with `meta.json` and `map.json`; insight/live run = such a run with `insights.json` / `live.json`; replays = `jupedsim/*.json` not ending in `.part.json`. Route `GET /api/data-status` → `data_status()`. No numpy import.
- Produces (frontend): `window.LocusParts` from `dist/workspaces.js` (loaded before `app.js`):
  - `PARTS: Array<{id: 'demo'|'venue'|'lab', name: string, purpose: string, needs: string, pages: string[]}>` with ids/names `demo` "Live demo" pages `['demo']`; `venue` "Venue replay" pages `['venue','insights','operations','companion','portal']`; `lab` "Research lab" pages `['live','experiments','configuration']`.
  - `partOf(page: string) -> 'demo'|'venue'|'lab'`; `resolve(hash: string) -> {page: string, part: string}` (strip `#` and `?query`; alias `architecture` → `configuration`; unknown/empty → `demo`).
  - `dataStatus() -> Promise<object|null>` (cached fetch of `/api/data-status`; null on network error).
  - `showDataMissing(pageEl: Element, what: string) -> void` renders/updates one `.data-missing` panel at the top of the page: heading **"Data folder not found"** when `present` is false, else **"No <what> in data/ yet"**; body says the folder is not in git, put the group's `data/` folder in the repo root next to `backend/` (or generate it with venue-sim, see README "Data"), then reload.
- `app.js`: `pages` gets `demo: 'Monitor'` and `configuration: 'Architecture & configuration'`; `showPage()` uses `LocusParts.resolve`, and for an empty/unknown hash calls `history.replaceState(null, '', '#demo')` so later deferred scripts (`demo.js` `onRoute`) see `#demo`.

Markup decisions (`dist/index.html`):
- Top bar: replace the breadcrumb's "Workspace" with `<nav class="part-switcher" aria-label="Parts">` holding three links `a[data-part=demo|venue|lab]` ("Live demo" → `#demo`, "Venue replay" → `#venue`, "Research lab" → `#live`), current one `aria-current="page"`; each part link's `href` is updated to the last page visited in that part (sessionStorage key `locus.part.<id>`, wrapped in try/catch). Below the top bar a `#part-intro` line: part name, purpose, "Needs: ..." (Venue replay: "the data/ folder (venue recordings, not in git)"; Research lab: "nothing for scripted runs; JuPedSim replays need data/jupedsim"; Live demo: "nothing; the simulated crowd uses JuPedSim (requirements-sim.txt), real tags use the Phone page on the same Wi-Fi"). When `dataStatus().present` is false, the Venue replay "Needs" line is marked missing.
- Sidebar: keep the `.sidebar` element (verify-demo's Presentation group asserts it is visible before Presentation). One nav, every link carries `data-part`; links of other parts get `hidden`. Live demo shows "Monitor" (`#demo`) and "Phone page" (`phone.html`, `target="_blank"`, `data-part="demo"`). Remove the three old captions.
- Page index labels ("01 / 07") go; per-part order is the sidebar's.

- [ ] **Step 1: Write the backend tests** in `tests/test_data_status.py`:
  - `test_data_status_missing_folder(tmp_path)`: `data_status(tmp_path / "none") == {"present": False, "venue_runs": 0, "insight_runs": 0, "live_runs": 0, "jupedsim_replays": 0}`.
  - `test_data_status_partial_tree(tmp_path)`: `venues/a/{meta,map,insights}.json`, `venues/b/meta.json` only, `jupedsim/dispersed.json`, `jupedsim/dispersed.part.json` → `{"present": True, "venue_runs": 1, "insight_runs": 1, "live_runs": 0, "jupedsim_replays": 1}`.
  - `test_data_status_route(monkeypatch, tmp_path)`: monkeypatch `backend.data_status.DATA_DIR` to `tmp_path / "none"`; `TestClient(create_app(evaluation_dir=tmp_path)).get("/api/data-status").json()["present"] is False`.
- [ ] **Step 2: Run them** → FAIL (`No module named 'backend.data_status'`).
- [ ] **Step 3: Implement `backend/data_status.py` and the route.** Run → PASS.
- [ ] **Step 4: Write the browser tests** in `tests/test_parts_ui.py`. Module fixture `server`: set `os.environ` `LOCUSCONNECT_SIM_CMD=off` and `LOCUSCONNECT_ATTENDEE_DIR=<tmp>` (restore after), start `uvicorn.Server(uvicorn.Config(create_app(evaluation_dir=<tmp>), host="127.0.0.1", port=<free port>, log_level="warning"))` in a daemon thread, wait for `server.started`, yield the base URL, then `should_exit = True` and join. Module fixture `browser`: `pytest.importorskip("playwright.sync_api")`, launch `chromium` (no `executable_path`), `pytest.skip(f"Chromium cannot launch: {e}")` on failure (as `tests/test_qr_vectors.py` does). Each test opens a new page, records `pageerror`s and asserts none at the end.
  - `test_root_opens_live_demo`: `goto(base + "/")` → `location.hash == "#demo"`, `#page-demo` visible, `.part-switcher [data-part="demo"]` has `aria-current="page"`, visible sidebar link texts `== ["Monitor", "Phone page"]`.
  - `test_unknown_hash_opens_live_demo`: `#nonsense` and `#` → as above.
  - `test_each_part_shows_only_its_pages` parametrized: `("#venue", "venue", ["Venue Simulation", "Crowd Insights", "Live Operations", "Crowd Companion"])`, `("#live", "lab", ["Live Monitor", "Experiments & Results", "Architecture & configuration"])`.
  - `test_old_hashes_select_their_part` parametrized over `live, experiments, configuration, architecture, venue, insights, operations, companion, demo, portal?run=x&booth=y`: the matching `#page-*` is the only visible page, the right part is current, and for portal `location.hash` still contains `run=x&booth=y`.
  - `test_part_switch_remembers_last_page`: from `#venue` click sidebar "Crowd Insights", click part "Research lab" (→ `#live`), click part "Venue replay" → `#insights`.
  - `test_part_intro_names_needs`: `#venue` → `#part-intro` contains "Venue replay" and "data/".
  - `test_missing_data_shows_data_folder_not_found(monkeypatch, tmp_path)`: monkeypatch `backend.data_status.DATA_DIR` to `tmp_path / "none"`; for each of `#venue, #insights, #operations, #companion, #portal?run=x&booth=y` → a visible `.data-missing` containing "Data folder not found" and "data/"; then `#live` → `#tag-markers .tag-point` count 5 once loaded (scripted default, no Start needed) and the "JuPedSim + UWB" option of `#source-select` is `disabled` with a title containing "data/jupedsim"; `#demo` → `#page-demo` visible, no `.data-missing`.
  - `test_partial_data_says_what_is_missing(monkeypatch, tmp_path)`: DATA_DIR = an empty existing folder → `#insights` shows `.data-missing` with "No" and "data/" but not "Data folder not found".
- [ ] **Step 5: Run them** → FAIL (no `.part-switcher`).
- [ ] **Step 6: Implement** `dist/workspaces.js`, the `index.html` changes (load `workspaces.js` first, before `app.js`), `app.js` `pages`/`showPage`, styles for `.part-switcher`, `#part-intro`, `.data-missing` in `dist/styles.css` using the existing tokens. In `venue.js`, `insights.js`, `operations.js` (both Operations and Portal), `companion.js`: before their existing "no runs" messages, `await LocusParts.dataStatus()` and call `showDataMissing(page, 'venue recordings' | 'insights' | 'live data')` when the needed count is 0; keep the existing messages for other cases. In `live-extras.js`: when `jupedsim_replays === 0`, disable the JuPedSim option(s) with title `"Needs data/jupedsim, which was not found. See README, Data."`.
- [ ] **Step 7: Run `tests/test_parts_ui.py`** → PASS; run the full suite with `data/` → no failures; run it without `data/` → `0 failed`.
- [ ] **Step 8: Run verify-demo** → exit 0 (Presentation still hides `.sidebar` and `.topbar`, which now holds the switcher). Run verify-browser → 13 PASS.
- [ ] **Step 9: Commit**

```bash
git add backend/data_status.py backend/app.py dist tests/test_data_status.py tests/test_parts_ui.py verification/demo
git commit -m "Part switcher (Live demo, Venue replay, Research lab) and a data-folder-not-found message

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: UWB noise switch on every page that shows simulated UWB positions

**Files:**
- Create: `dist/noise-switch.js`, `tests/test_noise_switch_ui.py`
- Modify: `dist/index.html` (load `noise-switch.js` before the page scripts; remove the `#venue-input` select and the `jps_exact` option of `#source-select`), `dist/live-extras.js`, `dist/venue.js`, `dist/insights.js`, `dist/operations.js`, `dist/companion.js`, `dist/styles.css`, `dist/demo.js` (label text only), `docs/INVENTORY.md` (noise table: mark done)

**Interfaces:**
- Consumes: `needs_data` (Task 3), the `server`/`browser` fixture pattern of `tests/test_parts_ui.py` (Task 4; move the two fixtures into `tests/conftest.py` so both modules share them), `LocusParts.dataStatus()` (Task 4).
- Produces: `window.LocusNoise.create(opts) -> {el: HTMLElement, set(on: boolean): void, setEnabled(enabled: boolean, reason?: string): void}` with `opts = {id: string, on: boolean, enabled: boolean, reason?: string, onChange: (on: boolean) => Promise<boolean> | boolean}`. Markup: `<div class="noise-switch" id="<id>" role="group" aria-label="UWB noise" title="…"><span class="noise-switch-label">UWB noise</span><button type="button" data-noise="on" aria-pressed>On</button><button type="button" data-noise="off" aria-pressed>Off</button></div>`. Enabled title (same as the demo's): "On: simulated UWB error (jitter, blocked links, dropouts, delay). Off: exact positions." Disabled: both buttons `disabled`, the group `aria-disabled="true"`, title = reason. A click calls `onChange(on)`; if it resolves false the switch returns to the previous state.

Placement and wiring (one switch per page, in the page's control bar where the old Positions control was, else at the right end of that bar):
- `#live` → `#live-noise` in `#playback-controls`. `#source-select` keeps `scripted` / `jps`. Enabled only for `jps*` scenarios; On → `POST /api/control {action:'fog_input', fog_input:'uwb'}`, Off → `'truth'`; state from the snapshot's `fog_input`. Disabled reason for scripted: "Scripted runs move people on exact paths, so there is no UWB track to switch. Choose Positions: JuPedSim + UWB."
- `#venue` → `#venue-noise` replacing the `#venue-input` label; `/api/venue/control` `fog_input`; state from snapshot `fog_input`; disabled with "Load a venue run first." while no run is loaded. Keep the existing feedback sentences.
- `#insights` → `#insights-noise` replacing `#ins-src`; On = `src 'uwb'`, Off = `'truth'`; keep the stored preference (`pref('src')`) and today's default (Off/truth); disabled with "This run's insights were computed from exact positions only." when `data.sources.uwb` is absent.
- `#portal` → `#portal-noise` in the portal header; same rule as Insights, rendering `ins.sources[src]` instead of the fixed `sources.truth`; the "Counts from exact simulated positions" note follows the source.
- `#operations` → `#ops-noise` and `#companion` → `#cc-noise`, at the right end of their run bar, always disabled with "This replay's live view was computed from exact positions only (scripts/venue_live.py), so there is no UWB track to switch to."
- `#demo`: keep `#demo-noise` and its behaviour; change only its visible label `Noise` → `UWB noise` and `aria-label` to `UWB noise`, and add class `noise-switch` so it shares the look.

- [ ] **Step 1: Write the browser tests** in `tests/test_noise_switch_ui.py`:
  - `test_switch_is_worded_the_same_everywhere` parametrized over `#demo, #live` (no data needed) and, with `needs_data("venues")`, `#venue, #insights, #operations, #companion`: exactly one visible `.noise-switch` in the current page; its text matches `UWB noise\s*On\s*Off`; `aria-label == "UWB noise"`; non-empty `title`.
  - `test_lab_switch_disabled_for_scripted`: `#live` with the default scripted scenario → `#live-noise[aria-disabled="true"]`, title contains "exact paths".
  - `test_lab_switch_drives_fog_input` (`needs_data("jupedsim/convergence.json")`): POST `/api/control {action:'scenario', scenario:'jps_convergence'}`, open `#live`, click `#live-noise [data-noise=off]` → `GET /api/state` has `fog_input == 'truth'` and Off is `aria-pressed=true`; click On → `'uwb'`.
  - `test_venue_switch_drives_fog_input` (`needs_data("venues/nycu_festival/meta.json")`): load `nycu_festival` via `/api/venue/control`, open `#venue`, Off → `/api/venue/state` `fog_input == 'truth'`.
  - `test_insights_switch_changes_source` (`needs_data("venues/nycu_festival/insights.json")`): `#insights`, choose run `nycu_festival`, On → the `.ins-notice` ("UWB fixes") is visible; Off → it is gone.
  - `test_replay_live_pages_explain_why_disabled` (`needs_data("venues/nycu_festival/live.json")`): `#operations` and `#companion` switches `aria-disabled="true"`, title contains "exact positions only".
  - `test_rejected_noise_change_reverts` (`needs_data("jupedsim/convergence.json")`): with scenario `jps_convergence`, `page.route("**/api/control", lambda r: r.fulfill(status=409, body='{"detail":"Demo controls are locked during evaluation."}', content_type="application/json"))`, click Off → On stays `aria-pressed=true` and the page's feedback text contains "locked".
- [ ] **Step 2: Run them** → FAIL (no `.noise-switch` on `#live`).
- [ ] **Step 3: Implement** `dist/noise-switch.js` and the wiring above; `.noise-switch` styles in `dist/styles.css` copy the look of `.demo-seg.demo-seg-sm`.
- [ ] **Step 4: Run `tests/test_noise_switch_ui.py`** → PASS; full suite with `data/` → no failures; without `data/` → `0 failed`.
- [ ] **Step 5: Run verify-demo** (its noise groups use `#demo-noise [data-noise=...]`, unchanged) → exit 0. Run verify-browser → 13 PASS.
- [ ] **Step 6: Commit**

```bash
git add dist tests docs/INVENTORY.md verification/demo
git commit -m "One UWB noise On/Off switch on every page that shows simulated positions

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: How-to hints, tooltips, glossary, empty states, usability pass, README

**Files:**
- Create: `dist/ui-help.js`, `tests/test_ui_help.py`, `checks/verify-parts.py`, `verification/parts/` (screenshots + `report.json`)
- Modify: `dist/index.html` (load `ui-help.js` last; a "?" button in the top bar), `dist/styles.css`, `dist/demo.js` (empty-state text only), `README.md`, `docs/INVENTORY.md` (add `checks/verify-parts.py`, `dist/ui-help.js`, `dist/noise-switch.js`, `dist/workspaces.js`, `backend/data_status.py` as keep)

**Interfaces:**
- Consumes: `LocusParts` (Task 4), the shared test fixtures (Task 5).
- Produces: `window.LocusHelp` with
  - `GLOSSARY: Record<string, string>` — at least `σ` ("Sigma: the typical size of the position error, in metres."), `NLOS` ("Non-line-of-sight: a wall or body blocks the radio path between a tag and an anchor, so the distance reads too long."), `DBSCAN` ("A clustering method that groups points lying close together; not part of this evaluation."), `KDE` ("Kernel density estimate: a smooth crowd-density map made by spreading each person over a small area."), `MAE` ("Mean absolute error: the average size of the difference from the true value."), `F1` ("One score from 0 to 1 combining how many real crowding cases were caught and how many alerts were right."), `UWB` ("Ultra-wideband: short-range radio tags and wall anchors that locate each person to about half a metre."), `fog node` ("The local computer at the venue that counts people per cell and raises alerts; positions never leave it.").
  - `annotate(root: Element) -> void`: wraps whole-word occurrences of glossary terms in text nodes with `<abbr class="term" title="…">`, skipping text inside `abbr, button, select, option, input, textarea, script, style, code, svg`; idempotent. Run on load, on every `hashchange`, and from a debounced (200 ms) `MutationObserver` on `#main-content`.
  - `HINTS: Record<pageId, string>` one "how to use" sentence per page id of `LocusParts.PARTS`; `showHints() -> void` adds `<aside class="howto" data-hint="<page>">` with a "Hide" button (`title="Hide this hint"`) under each `.page-heading`; dismissal stored in localStorage `locus.hint.<page>` = `"1"`, all access in try/catch (falls back to an in-memory set). The top-bar "?" button (`#show-hints`, title "Show the how-to hints again") clears the keys and shows them.
  - `TOOLTIPS: Record<cssSelector, string>` and `applyTooltips(root: Element) -> void`: sets `title` on matching controls that have none (run with `annotate`).
- Empty states: Live demo sources list `li.is-empty` → "Nothing is sending positions. Turn on the simulated crowd or add a test tag."; check the other empty states (`venue.js`, `insights.js`, `operations.js`, `companion.js`, portal without params) each name the next action; reword any that do not.
- `checks/verify-parts.py --base-url URL [--output verification/parts]`: for every page of every part (from `LocusParts.PARTS`, portal via a run/booth from `/api/venue/insights/runs` when present) at 1920×1080 and 1280×800: no page errors, no document horizontal overflow, every visible control has a title (rule below); screenshot `<part>-<page>-<w>x<h>.png`; `report.json`; exit 0 only if all pass. Launch Chromium as `verify-demo.py` does.

Control-title rule (used by the test and the check): every visible `button, select, input:not([type=hidden]), textarea, a.button` in `.topbar` and the current page has a non-empty `title` on itself, its `<label>`, or its nearest `[role=group]`.

- [ ] **Step 1: Write the browser tests** in `tests/test_ui_help.py`:
  - `test_every_control_has_a_tooltip` parametrized over `#demo, #live, #experiments, #configuration`, and with `needs_data("venues")` `#venue, #insights, #operations, #companion`: the control-title rule holds (list offenders in the assert message).
  - `test_hint_dismissal_is_remembered`: `#live` → `.howto[data-hint=live]` visible; click Hide; reload → hidden; click `#show-hints` → visible.
  - `test_hints_work_when_storage_throws`: `page.add_init_script("Storage.prototype.setItem = () => { throw new Error('blocked') }; Storage.prototype.getItem = () => { throw new Error('blocked') }")`; `#live` → hint visible, Hide hides it, no page errors, the part switcher still navigates to `#venue`.
  - `test_jargon_has_plain_tooltips`: `#experiments` (noise study rendered from the committed `evaluation/noise_study.json`) → an `abbr.term` with text `σ` and a title starting "Sigma"; `#configuration` → `abbr.term` `DBSCAN`.
  - `test_demo_empty_state_says_what_to_do` (server runs with `LOCUSCONNECT_SIM_CMD=off`, so nothing sends): `#demo` → the sources list `li.is-empty` contains "add a test tag".
- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement** `dist/ui-help.js`, styles for `.howto`, `abbr.term` (dotted underline, `cursor: help`), the "?" button, the empty-state wording, and the `TOOLTIPS` entries until `test_every_control_has_a_tooltip` passes. Tooltips say what the control does, not its label again.
- [ ] **Step 4: Run `tests/test_ui_help.py`** → PASS; full suite with `data/` → no failures; without `data/` → `0 failed`.
- [ ] **Step 5: Write `checks/verify-parts.py`, run it** against a server started as for verify-demo (port 8016, empty attendee dir, `data/` present) → exit 0, 2 × (number of pages) screenshots in `verification/parts/`.
- [ ] **Step 6: Usability pass.** Open every screenshot (and the live pages at both sizes) and check spec §3a: visible label + tooltip on every control; one-line purpose and a dismissible hint per part/page; part and mode at the top, actions in one toolbar, settings grouped; empty states name the next action; jargon has tooltips; the UWB noise switch looks and reads the same on every page. Fix what fails in this task; record the pass (date, viewports, findings, fixes) under a `usability_pass` key in `verification/parts/report.json`.
- [ ] **Step 7: Rewrite `README.md`** as one package README: intro; Running; **Live demo** (what it is for, how to open: `/` or `#demo`, Phone page at `/phone.html`, needs: nothing / JuPedSim for the simulated crowd; then the existing "Attendee Demo" section moved here unchanged except for page names); **Venue replay** (purpose, `#venue` / `#insights` / `#operations` / `#companion` / portal links, needs `data/`; the current "Simulation data (not in git)" text becomes the "Data" subsection, including what the page shows when it is missing); **Research lab** (purpose, `#live` / `#experiments` / `#configuration`, needs nothing for scripted runs, `data/jupedsim` for replays; the "Phase 3 controlled study" text moves here); **UWB noise switch** (the noise table from `docs/INVENTORY.md`, short); **Tests** (new numbers from Step 4, "without `data/`: 0 fail, data-dependent tests are skipped with a reason"); **Browser checks** (`verify-demo.py`, `verify-browser.py` with the empty `LOCUSCONNECT_EVALUATION_DIR`, `verify-parts.py`, `verify-qr.py`, `verify-restart.py`; all use Playwright's own Chromium, `python -m playwright install chromium`); **Documentation** (only links that exist after Task 2; add `docs/INVENTORY.md`); Scope. Check every link resolves: `git ls-files` contains each linked path.
- [ ] **Step 8: Run verify-demo** → exit 0 (the hint adds height above the demo; its layout and Presentation groups must still pass). Run verify-browser → 13 PASS.
- [ ] **Step 9: Commit**

```bash
git add dist tests/test_ui_help.py checks/verify-parts.py verification/parts verification/demo README.md docs/INVENTORY.md
git commit -m "How-to hints, tooltips and a glossary on every page; one README with a section per part

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## Self-review notes

- Spec §2: switcher, per-part pages, hash routing, old hashes, part intro + needs, data-missing → Task 4. §3: inventory → Task 1; removal and `verify-browser.py` → Task 2; tests skip → Task 3; README → Task 6. §3a: labels/tooltips/hints/jargon/empty states/usability pass → Task 6; noise everywhere + inventory per page → Tasks 1 and 5. §5 constraints → Global Constraints; verify-demo runs in Tasks 4–6.
- Names used across tasks: `needs_data` (T3 → T5, T6), `data_status` / `/api/data-status` / `DATA_DIR` (T4), `LocusParts.{PARTS, partOf, resolve, dataStatus, showDataMissing}` (T4 → T5, T6), `LocusNoise.create` (T5), `LocusHelp.{GLOSSARY, annotate, HINTS, showHints, TOOLTIPS, applyTooltips}` (T6).
