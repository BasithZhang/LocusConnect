# Attendee Demo: position-aware phone + organizer monitor (design)

Date: 2026-12-16. Status: approved 2026-12-16 (reset control added at approval).

## 1. Intent

Show what LocusConnect means for one attendee. A person carries a UWB tag and walks around an event. Their phone
knows which booth they are at and shows that booth's content; they can rate and review the booth and post a photo
of themselves there. At the same time the organizer sees the person (or crowd) moving, where they went (heatmap),
which booths they visited, and the reviews and photos arriving.

It must work in two modes the presenter can switch between at any time:

- **Simulation:** a crowd simulated *live* (not a pre-recorded replay) in the room, with the phone following one
  simulated person.
- **Real-time:** positions from real UWB tags. The UWB kit is not chosen yet and nobody knows yet how its positions
  will reach the fog node, so this mode is built around a **general position input** plus a **test tag** moved by
  hand, and it can fall back to, or mix in, simulated people.

The demo is presented on a projector or laptop in a classroom, so it must look good at any screen shape.

## 2. Goals

1. One page with a **Simulation | Real-time** switch, a **phone panel** and a **monitor panel**.
2. A stand-alone **phone page** that a real phone on the same Wi-Fi can open.
3. **Booth content by position:** standing at a booth opens its card on the phone.
4. **Reviews and photos only from visitors:** a review or photo is accepted only for a booth the tag actually visited.
5. **Heatmap** of where a single tag went; crowd density when there are many.
6. **Real-time source options:** actual tags only, simulated people only (no position data yet), or both at once.
7. A **general position input** any future UWB system (or adapter) can send to, documented.
8. A new venue: a **9 m × 7 m classroom** set up as a small tech convention, with named booths.

## 3. Non-goals

- An adapter for a specific UWB kit (comes later, once the kit is known; the general input is designed so the
  adapter is small).
- User accounts, logins, internet hosting, or a database server.
- Running the live simulation for the big venues (NYCU festival, Hsinchu alleys); the classroom is the demo venue.
- Content moderation beyond the organizer hiding a review or photo.

## 4. Anti-goals (would make it a failure even if it works)

- Breaking Basith's pages, the 20-case evaluation, or any existing test.
- Simulation reviews, photos or visits showing up in Real-time, or the reverse.
- Simulated positions shown as if they were real tags (the monitor must always mark which are which).
- A layout that falls apart on the projector (4:3 or 16:9) or on a phone.
- Keeping trails or photos around silently. The project is about *privacy-preserving* crowd density: trails exist
  only for tags shown in the demo and are cleared with one button; photos are taken only by the user's own action.

## 5. Constraints

- Runs on the existing fog node (FastAPI, single worker, 127.0.0.1 or LAN), started by `start_windows.bat`.
- Frontend stays plain HTML/CSS/JS in `dist/`, no build step, no CDN, no internet needed during a demo.
- `data/` is git-ignored, so anything that must be committed (the classroom venue, booth content) lives outside
  `data/` (see §8). Runtime data (reviews, photos, visits) goes under `data/attendee/<mode>/` and stays ignored.
- All existing tests keep passing; new behaviour gets tests.

## 6. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | New **Attendee Demo** page (`#demo`) plus a stand-alone phone page, backed by a new **positions hub** in the fog node | New code beside Crowd Companion; a few small drawing helpers are duplicated or shared. Cleanest two-panel layout and the hub is exactly where real UWB plugs in. |
| B | Extend the existing Crowd Companion page | Less new code, but that page is dense, tied to recorded runs throughout, and laid out as a dashboard panel. |
| C | Separate app/server | Cleanest separation, but duplicates maps and booths and splits the one fog node in two, against the project's fog-computing story. |

The user picked A.

## 7. How it works

### 7.1 Positions hub (fog node, new `backend/attendee.py`)

One place all positions enter, whatever made them:

- **Input:** `POST /api/positions/ingest` and `WS /ws/positions/ingest` (same message, for high-rate senders):

  ```json
  {"source": "uwb-kit-1", "kind": "actual",
   "positions": [{"tag": "T01", "x": 3.42, "y": 5.10, "t": 1765872000.123, "quality": 0.9}]}
  ```

  - `x`, `y` in **room metres**, origin at the classroom's top-left corner (door wall), x to the right, y down: the
    same convention as the 12 × 6 m lab. `t` is Unix seconds from the sender; if missing, the arrival time is used.
  - `kind` is `actual` (real tags and the test tag) or `simulated` (the live simulator). The hub keeps the kind on
    every tag and never mixes them up.
  - Optional per-source **alignment** (offset, rotation, flip, scale), stored in the venue file, so a real kit's own
    coordinates can be lined up with the room without changing the kit.
- **What the fog node counts:** per tag, the newest position that has arrived and is at most 1 s old (the existing
  venue rule). A tag with nothing newer is shown as "no fix" and is never guessed.
- **Output:** `WS /ws/demo?mode=…` pushes a snapshot at 4 Hz: tags (id, kind, x, y, age, current booth), booth
  states (people at each booth), new visits, new reviews/photos, source status (which sources are sending, last
  message age), and heatmap updates (§7.6).
- **Ground truth (simulation only):** the simulator may also send exact positions marked `truth`; they are drawn on
  the monitor as an optional overlay and never used for booth presence.

### 7.2 Modes and source toggles

A switch at the top of the page: **Simulation | Real-time**.

| Mode | Positions used | Phone follows |
|---|---|---|
| Simulation | Live simulated crowd | One simulated person ("You"), chosen from a list; drag them on the monitor to take over by hand |
| Real-time, **Actual** | Real tags + test tag | The tag picked on the phone |
| Real-time, **Simulated** (no position data yet) | Live simulated crowd | As in Simulation |
| Real-time, **Actual + Simulated** | Both at once | The tag picked on the phone (usually the real one) |

- **The mode is one setting for the whole fog node**, set by the presenter's switch (the user wants to "just switch").
  Every client follows it: the monitor, the phone panel and any stand-alone phone page. The hub holds the active
  mode's state only. Input is routed by mode: in Simulation only `kind: simulated` (and `truth`) input is used; real
  input that arrives is counted in the source status ("1 actual source sending, not used in Simulation") but not
  stored. In Real-time, `simulated` input is used only when the Simulated toggle is on.
- In Real-time the source is two toggles, **Actual** and **Simulated**, and at least one must be on.
- **Simulation vs Real-time keep separate data:** `data/attendee/simulation/` and `data/attendee/realtime/` each hold
  their own visits, reviews and photos. In Real-time with Simulated on, simulated people's visits and reviews are
  stored with `kind: simulated` and the monitor can hide them; the real person's are `actual`.
- Switching mode clears nothing.
- **Reset** (top bar, asks for confirmation) puts the current mode back to a fresh start: wipes that mode's visits,
  reviews, photos and trails, removes test tags, and in Simulation (or with Simulated on) restarts the live crowd from
  an empty room. The other mode's data is untouched. An **Auto-reset on mode switch** toggle next to it (off by
  default) does the same reset to the mode being switched to, for back-to-back demos. *(Added by the user at approval.)*

### 7.3 Live simulator (new `scripts/live_sim.py`)

A small separate program that behaves like a fake UWB system:

- **People:** JuPedSim (1.4.x), stepped in real time. People come in through the door, visit 2–5 booths (chosen by
  booth popularity and a random interest), stay 20–120 s at each, browse in between, and leave; new people keep
  arriving so the room holds a steady crowd (default 25, adjustable 1–60). It runs until stopped.
- **UWB error:** borrows venue-sim's model (`simulate.py`, `uwb_stream`): 4 anchors at the room corners, Gaussian
  noise (σ ≈ 0.15 m), occasional blocked links when bodies are in the way (larger error), dropouts, and 50–300 ms
  network delay; 5 Hz per tag.
- **Output:** sends the noisy positions to the hub's input as `kind: simulated` (and exact positions as `truth`),
  exactly as a real kit would, so Simulation genuinely tests the real-time path.
- **Simulated reviews:** some simulated visitors leave a star rating and a short canned review after a visit, so the
  monitor feed is alive. They never post photos.
- **Started and stopped by the fog node** as a child process when Simulation (or the Simulated toggle) is turned on.
- **Dependency:** JuPedSim goes in a new optional `requirements-sim.txt` (wheel available for the dashboard's Python
  3.13), installed by `start_windows.bat`; Basith's pinned `requirements.txt` is unchanged. If JuPedSim is missing,
  the page says how to install it, and Real-time with Actual still works.
- **Taking over a person:** dragging the followed person on the monitor (or on the phone) moves *that same simulated
  person*: while dragging, the dragged position replaces theirs (still `kind: simulated`, same tag id), and on release
  the simulator puts the agent at the release point and it carries on walking from there. Visits made while dragging
  belong to that person, so the phone can review the booth it was dragged to. *(Builder-check question; settled as
  the designer's call.)*

### 7.4 Test tag (Real-time without hardware)

- On the monitor, **Add test tag** places a tag that can be dragged with the mouse or a finger, or moved with the
  arrow keys at walking speed. Its positions go through the same input as `kind: actual`, `source: test`, with a
  little noise added so it behaves like a real tag.
- On the phone page, the same can be done from the phone (drag yourself on the map), so one person can demo alone.
- `scripts/send_positions.py` replays a CSV or a scripted walk into the input, to test a sender outside the browser.

### 7.5 Booth presence and visits

- Each booth has a **presence area**: the strip in front of its table, by default 1.0 m deep and as wide as the
  table plus 0.3 m each side (the island: 1.0 m around it). A tag is **at the booth** after 4 s inside it; if it is
  in two areas, the one it is deepest in wins. It **leaves** after 3 s more than 0.5 m outside the area (hysteresis,
  so UWB noise does not flicker). This leaves the middle of the aisles counted as "walking", not at a booth.
- These are starting values stored per booth in the venue file (`presence` block) and tuned once the room is set
  up; tests check the rule with whatever values the file holds. *(Designer's call after the builder check: the
  first draft's 1.5 m around the whole table covered almost the whole classroom.)*
- Each stay becomes a **visit** (tag, kind, booth, start, end), saved per mode.
- **On the phone:** arriving at a booth opens its card automatically (with a small "You're at …" banner); leaving
  folds it back to the map. Tapping any booth on the map also opens its card, marked "not visited yet" if so.

### 7.6 Heatmap

- A **Heatmap** toggle on the monitor: **Followed person** (default) | **Crowd** | **Off**. With a single tag only
  the Followed person map is offered. *(Designer's call; the user's request was the single-person heatmap.)*
- **Followed person:** the monitor paints
  where that tag has been, on 0.25 m cells, weighted by time spent, so lingering spots glow; the path line is drawn
  on top. It builds up live.
- **Crowd:** the monitor shows crowd density (people per m² on 0.5 m cells, smoothed), with the followed tag's
  trail on top.
- The hub keeps trails for the current mode (last 30 min) and sends heatmap updates; **Reset** and a separate
  **Clear trails** button empty them.

### 7.7 Reviews and photos

- On a booth's card: **Rate & review** (1–5 stars, text up to 280 characters) and **Add photo** (phone camera or
  gallery, via the browser's file input with camera capture).
- **Only visitors:** the server accepts a review or photo only if that tag has a visit to that booth in this mode
  (in progress or finished). Otherwise the button explains "Visit this booth first".
- Photos are resized in the browser to at most 1600 px, JPEG, ≤ 2 MB, and saved as
  `data/attendee/<mode>/photos/<id>.jpg` with tag, booth and time.
- **Organizer:** the monitor's feed shows reviews and photos as they arrive, each with a **Hide** button. Booth cards
  show the average stars and the latest reviews and photos (hidden ones excluded).

### 7.8 Screens

**Attendee Demo page (`#demo`)**, new nav entry under *During the event*:

```
┌─ [ Simulation | Real-time ]  Sources: [x] Actual [ ] Simulated   ● 2 sources live   [Reset] [ ] Auto-reset ─┐
│ ┌────────────┐ ┌────────────────────────────────────────────────────────────────────────────────┐ │
│ │   Phone    │ │  Monitor: classroom map, booths, tags (solid = actual, hollow = simulated),    │ │
│ │ (390×844   │ │  heatmap layer, truth overlay toggle, test tag                                 │ │
│ │  frame,    │ ├──────────────────────────────┬─────────────────────────────────────────────────┤ │
│ │  scaled)   │ │ Booths: people now, visits,  │ Live feed: visits, reviews, photos (Hide)      │ │
│ └────────────┘ │ avg stars                    │                                                 │ │
└──────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Layout rules:** the phone keeps a phone shape (about 9:19.5) and scales to the available height. Wide screens
  (16:9, 16:10) put phone and monitor side by side; 4:3 projectors shrink the monitor's lower row into tabs; narrow
  or portrait screens stack the phone above the monitor. Checked at 1920×1080, 1280×800, 1024×768 and 390×844.
- **Phone screens:** *Map* (you-are-here dot, booths, "near you" list), *Booth card* (name, what they show,
  demo times, offer, average stars, reviews, photos, Rate & review, Add photo), *My visits*. The header shows the mode
  and, in Simulation, "Simulated person".
- **Stand-alone phone page:** `/phone?mode=realtime&tag=T01` (or a tag picker if no tag is given), the same phone
  view full-screen. The monitor shows a QR code with the LAN address for it. Serving on the LAN needs the server bound
  to `0.0.0.0` (opt-in setting in `start_windows.bat`; the default stays 127.0.0.1).

## 8. The classroom venue: "Classroom Tech Expo" (9 m × 7 m)

- **Room:** 9 m wide (x) by 7 m deep (y), door at the front left (on the y = 0 wall, x 0.5–1.5 m), a presenter
  desk at the front. Four UWB anchors at the corners, 2.5 m high (positions editable to match the real room).
- **Booths:** seven, modelled on the themes of a tech convention such as Computex Taipei, with made-up exhibitor
  names (no real brands). Six along the walls (about 1.6 m × 0.8 m tables), one island in the middle, leaving
  ≥ 1.2 m aisles:

  | Booth | Theme | Shows |
  |---|---|---|
  | EdgeMind AI | Edge AI | On-device vision model counting people in real time |
  | RoboForge | Robotics | Small robot arm sorting parts |
  | Immersa XR | AR / VR | Headset walkthrough of a smart campus |
  | ChipCraft Labs | Semiconductors | Wafer samples and a chip-design game |
  | NestSense IoT | Smart home / IoT | Sensor kit controlling lights and air quality |
  | GreenCompute | Green tech | Solar-powered micro data centre |
  | Startup Alley (island) | Startups | Four student startups pitching in rotation |

  Each booth has a description, demo times, an offer (for example a sticker or a raffle stamp) and a category, in
  the same shape as the existing `booths.json` so Crowd Companion conventions carry over.
- **Files:** `venues/classroom_9x7/room.json` (walls, door, desk, anchors, alignment) and
  `venues/classroom_9x7/booths.json`, committed (outside the ignored `data/`). Both are plain JSON, editable by hand.

## 9. Delivery order

1. **Simulation, complete:** classroom venue files, positions hub, live simulator, Attendee Demo page with phone and
   monitor, booth presence, heatmap, reviews and photos, stand-alone phone page.
2. **Real-time:** Actual / Simulated toggles, test tag (monitor, phone, script), alignment setting, source status,
   `docs/POSITION_INPUT.md` describing the input for whoever writes the UWB adapter.

The classroom comes in step 1 because the live simulation needs a room; it is the only demo venue.

## 10. Testing

- Unit tests: input validation, the 1 s freshness rule, alignment, presence and hysteresis (including noisy
  positions near two booths), visit-gated reviews and photos, per-mode separation, clearing.
- API tests: ingest over HTTP and WebSocket, `/ws/demo` snapshots, photo upload limits.
- Simulator test: runs headless for a few seconds without a server (writes to a list) and produces plausible
  positions inside the room.
- Browser checks (Playwright, like `checks/verify-browser.py`): both modes, the four screen sizes, no overflow, no
  page errors, a review submitted after a visit.
- The existing suite (366 tests) still passes.

## 11. Left to the builder

- Internal structure of `backend/attendee.py` and the frontend files, and how much of Crowd Companion's drawing code
  to share.
- Exact colours and styling, within the existing dashboard design tokens.
- The JuPedSim model choice and parameters, as long as people walk plausibly between booths.
- The QR code generator (a small vendored script, since there is no CDN).
