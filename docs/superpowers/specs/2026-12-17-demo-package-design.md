# One coherent package: three workspaces and cleanup

Date: 2026-12-17. Branch: `attendee-demo`.  An earlier draft of this file removed Basith's lab and the venue replay. The user rejected that: **keep all three parts, remove only unused files, and keep the parts separate in the UI so you switch between them.**

## 1. Intent

The user wants this branch to be **one coherent package** of the group's three parts:
- the **Live demo** (attendee demo, simulated and real);
- the **Venue replay** (recorded crowd movement over a venue);
- the **Research lab** (Basith's simulator, crowd model and evaluation).

Every file has a purpose, and unused files are removed. The three parts are clearly separated: you pick what you want to do, then see only that part's pages. The user also asked for better density methods, a more natural crowd and role-based reports. Those are separate designs (§4).

## 2. Workspace switcher

Today one left sidebar lists every page under three captions. That is replaced with a **workspace switcher**:

```
┌─────────────────────────────────────────────────────────────┐
│ LocusConnect   [ Live demo ] [ Venue replay ] [ Research lab ] │
├──────────────┬──────────────────────────────────────────────┤
│ (this        │                                              │
│ workspace's  │   page                                       │
│ pages only)  │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

- **Live demo** (default; `/` opens it): Monitor, with a link to open the Phone page.
- **Venue replay:** Venue Simulation, Crowd Insights, Live Operations, Crowd Companion.
- **Research lab:** Live Monitor, Experiments & Results, Architecture.
- The left panel shows only the current workspace's pages. A workspace with one page may hide the panel.
- The choice is in the URL hash (for example `#demo`, `#venue`, `#live`), so reload and links keep the place. Old hashes still work and select their workspace.
- The workspace name, a one-line "what this is for" and its needs are shown at the top of each workspace. For example, Venue replay says it needs the `data/` folder.
- **Without `data/`:** pages that need it show a clear "data folder not found" message with how to get it. They do not break, and the other workspaces are unaffected.

Pages and their behaviour stay as they are; this is navigation and grouping, not a rewrite.

## 3. Cleanup: remove only unused files

The rule: a file stays if any of the three workspaces, their tests, their checks or the README uses it. Everything else is removed.

Before deleting anything, the builder makes an inventory (`docs/INVENTORY.md`, committed). For each top-level script, check, doc, dist file and backend module it records the workspace that uses it, or "unused" and the evidence (no imports, no references from entry points, tests, checks, start scripts or docs). Only "unused" files are removed. Likely candidates to check, not a decided list: one-off study scripts, duplicate or superseded docs, phase QA notes, old screenshots, superseded specs and plans.

Also:
- `checks/verify-browser.py` finds Chromium only through `chromium` on PATH and fails on Windows. Fix it to use Playwright's own Chromium, as `verify-demo.py` does, or remove it if unused.
- Tests: the full suite passes with `data/`. Without `data/`, tests that need it are **skipped with a reason**, never failed. Today 19 fail without it; that goes to 0.
- README: one README for the package, with a short section per workspace (what it is for, how to open it, what it needs) and the existing demo section.

## 3a. Intuitive UI and Noise everywhere (applies to this and all later designs)

The user asked that the UI be intuitive, and that UWB noise can be toggled everywhere.

**Intuitive UI** (every design in this series):
- Every control has a visible label, and a tooltip saying what it does.
- Each part and page opens with a one-line "what this is for" and a short "how to use" hint that can be dismissed. Dismissal is remembered in localStorage.
- Controls live in the same place on every page: mode and part at the top, actions in one toolbar, settings grouped.
- Empty states say what to do next, for example "No people yet. Press Start simulation or connect a tag."
- No jargon without a tooltip: σ, NLOS, DBSCAN, KDE and the like each get a one-sentence plain explanation.
- Each step ends with a usability pass. A reviewer opens every page at 1920×1080 and 1280×800 and checks the rules above, as part of the step's review.

**Noise everywhere:** a **UWB noise On/Off** switch, worded and placed the same way, on every page that shows simulated UWB positions:
- the Live demo (already built);
- the Venue replay, which switches between the noisy UWB track and the true track where the recording has both;
- the Research lab simulator (Basith's `simulator.py` noise), where its code allows.

Where a page has no true track to switch to, the switch is shown disabled with a tooltip saying why. The inventory step records, per page, whether noise can be toggled and how.

## 4. Later work (separate designs)

This design covers the package only: inventory, removal of unused files, the part switcher, "data folder not found" handling and the README. Three follow-on designs build on it, in this order:
1. `2026-12-17-natural-crowd-design.md`: natural crowd behaviour in the live simulator.
2. `2026-12-17-density-metrics-design.md`: five density methods, alerts and a metrics comparison.
3. `2026-12-17-role-apps-reports-design.md`: Organizer, Exhibitor and Attendee apps with live stats and after-event reports.

## 5. Constraints

- Basith's `requirements.txt` stays unchanged. `backend/` never imports numpy or jupedsim, except `live_crowd.py`, which is used only by the simulator process.
- Plain HTML/CSS/JS, no CDN. Single worker, 4 Hz snapshots.
- Everything the three workspaces do today keeps working. `verify-demo.py` passes.

## 6. Order and left to the builder

Order:
1. Inventory.
2. Removal of unused files; tests green with `data/`, and skips (no failures) without it.
3. Part switcher, "data folder not found" messages, README.

Left to the builder: the switcher's exact look within the existing styles, and the exact README wording.
