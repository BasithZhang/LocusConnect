# Role apps: Organizer, Exhibitor, Attendee, with live stats and after-event reports

Date: 2026-12-17. Branch: `attendee-demo`. This is the last of four designs, after the package, natural crowd and density metrics designs.

## 1. Intent

The user wants "an app for different people":
- During the event, **organizers, exhibitors and attendees each see their own live stats online**.
- After the event, each gets their own analysis.
- Attendees see safety and environment.
- When an attendee leaves, they get their own stats.

The analyses cover crowd behaviour, exhibitors/booths, safety, layout and environment.

In the part switcher, the Live demo part becomes three apps: **Organizer / Exhibitor / Attendee**. All three run in both Simulation and Real-time.

## 2. The apps

| App | Page | Live during the event | After the event |
|---|---|---|---|
| **Organizer** | today's monitor, extended | Map, safety panel (density method, alerts, peak density, time above 2 and 4 /m²), environment, all booths at a glance, attendance now and so far, flows | Event report |
| **Exhibitor** | new, `/exhibitor` | Their booth only: visitors now, queue, count so far, passers-by vs stoppers, average dwell, new reviews and photos | Booth report |
| **Attendee** | today's phone page, extended | Booth content (as today), room busyness, crowded spots to avoid, nearest exit, environment as "Air: OK / Stuffy / Poor" with estimated CO₂ and temperature | Personal summary |

**Report contents**
- **Event report** (organizer):
  - **Attendance:** curve, peak and when, total visitors, average visit length.
  - **Crowd behaviour:** walking speeds, groups, entry and exit flows.
  - **Booths:** a table of visits, stoppers vs passers-by, average dwell, ratings, review and photo counts.
  - **Safety:** peak density and where, minutes above 2 and 4 /m², alerts list, estimated time to clear the room through the door.
  - **Layout:** busiest aisles, bottlenecks, unused space, booths whose crowds block each other.
  - **Environment:** CO₂ and temperature curves, minutes above 1000 and 1400 ppm.
- **Booth report** (exhibitor):
  - visitors, stoppers vs passers-by and conversion rate, dwell distribution, peak time;
  - ratings, reviews and photos;
  - a comparison with the average booth, and rank only as "top third / middle / bottom third".
- **Personal summary** (attendee): booths visited, time at each, total time, distance walked, their reviews and photos, and a link to download it.

**Event lifecycle**
- An event starts at Reset, or at the server's first start in a mode.
- **End event** on the organizer app freezes the stats, builds every report, and shows them. Live pages then show "Event ended. See report".
- Reset starts a new event. Past reports for that mode are kept, for the current event and the last 5, listed on the organizer app.
- An attendee's personal summary is built when they leave: their tag's presence ends near the door (within 1.0 m) and they then have no fresh positions for 5 s, or the simulator reports they left.
- In Simulation, a simulated person's summary is available on the phone page by picking their tag.

**Downloads:** each report is a page with a Download button, which saves a self-contained printable HTML file with inline CSS and SVG charts, plus a JSON file.

## 3. Access and privacy

- The organizer app shows QR codes and links:
  - one for the Attendee app (as today);
  - one per booth for the Exhibitor app: `/exhibitor?booth=<id>&code=<code>`.
- Codes are random, 6 characters, made per server start and kept for the event. The server checks the code on every exhibitor request and socket.
- There are no accounts or passwords; this is a demo, and the README says so.
- Each role gets a **role-filtered stream**:
  - **Attendee:** their own position, room totals, hotspot outlines and environment. No other people's positions.
  - **Exhibitor:** counts and averages for their booth, plus their reviews. No positions.
  - **Organizer:** everything, as today.
- The phone page moves from the full `/ws/demo` snapshot to the attendee stream. The organizer monitor keeps the full one.
- Reports follow the same rules. Exhibitor and event reports contain only counts and averages, never individual paths or tag ids.

## 4. Environment (estimated)

There are no sensors, so the values are estimated from occupancy and labelled "estimated" everywhere, with the assumptions shown.

**CO₂**, a well-mixed room:
- dC/dt = (N·G·10⁶ − Q·(C − C_out)) / V
- G = 0.0052 L/s per person. C_out = 420 ppm.
- V = width × depth × height. The height is a new `room.json` field, `height`, default 3.0 m.
- Q = ventilation, default 3 air changes per hour, adjustable on the organizer app.

**Temperature**, a first-order model:
- Each person adds 75 W of sensible heat.
- Ventilation and the walls pull the room toward 24 °C with a 20-minute time constant.

**Display bands:**

| CO₂ | Air |
|---|---|
| below 800 ppm | OK |
| 800–1400 ppm | Stuffy |
| above 1400 ppm | Poor |

The organizer gets an alert above 1400 ppm.

## 5. Constraints

- Plain HTML/CSS/JS with no CDN. Charts are inline SVG drawn in code. Single worker, 4 Hz snapshots.
- Stats are computed incrementally in the hub. Per-frame cost stays ≤ 10 ms at 60 people. Reports are built once at End event.
- Stats count every fresh position. Booth stats use the existing presence. Density and safety use the density module.
- verify-demo gets groups for:
  - an exhibitor page that refuses a wrong code;
  - an attendee page that gets no other positions;
  - End event → reports exist;
  - a personal summary after leaving.
- Pytest covers the stats, the environment model with known numbers, the report builders and the role filters.

## 6. Left to the builder

- Page layouts within the existing style.
- Chart forms.
- How aisles and unused space are computed. A sensible default is grid occupancy over time on the walkable area.
- The exact clearing-time estimate. A sensible default is door width × 1.3 people per metre per second.
- Report wording.
