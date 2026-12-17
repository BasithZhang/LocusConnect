# Booth details, attendee privacy, crowd level, door move — design (approved 2026-12-17)

User request: "add more details per booth, if start up alley, whos talking right now? maybe live translation, idk. attendees should not see each other and simulation give me a choice to control the current situation, easy, crowded, etc. but dont make it sudden. gradually until its crowded when i choose crowded. also make it so the door is on the right of the stage/desk when ur facing on it". Approved as proposed ("yes go ahead, move the door too").

## Approaches
- Booth details: extend `venues/classroom_9x7/booths.json` with optional fields (chosen) vs a separate content file. Chosen: same file, optional keys, so venue stays one unit.
- Live translation: real speech-to-text/translation (needs an external service and a microphone; out of scope, and sends audio off-box) vs scripted demo captions (chosen), clearly labelled "demo captions".
- Crowd level: instant target change (rejected: "dont make it sudden") vs a ramped target (chosen).
- Picking a simulated identity: phone picker listing everyone (current; rejected — attendees see each other) vs organizer-side "Open as this visitor" links (chosen).

## 1. Booth details
- Optional booth keys: `team` (string), `highlights` (list of 2–4 short strings), `tags` (list). Startup Alley gets `schedule`: list of `{start "HH:MM", end "HH:MM", speaker, startup, title, captions: {en: [lines], zh: [lines], id: [lines]}}` covering the event day (made-up content, 15–20 min slots).
- Booth card (attendee phone booth view, exhibitor app header, demo map booth popover): description, team, highlights, next demo with countdown, live queue / wait estimate (existing stats), offer, busyness now.
- Startup Alley: "Now speaking: <startup> — <title> (<speaker>), until HH:MM" and "Up next". Clock = sim clock in Simulation (event day mapped from event start), wall clock in Real-time.
- Live captions panel for the current talk: language picker English / 中文 / Bahasa Indonesia, lines advance on a timer from the scripted captions; labelled "Demo captions — not live speech". No external calls.

## 2. Attendees do not see each other
- The phone (`/phone.html`, `/api/attendee/people`) never lists other people in any mode. `/api/attendee/people` returns no list (Simulation too) or is removed.
- Simulation identity: Live demo and organizer pages (organizer-gated) offer "Open as this visitor" (link with tag + its personal key/token as needed) for a selected simulated person; also "Open as a random visitor".
- Phone shows only: own dot, booths, crowd warnings as shaded hotspot areas, air, way out. No other dots, names, tags or counts per person beyond aggregate busyness.

## 3. Crowd level (Simulation)
- Selector: Quiet ≈10, Easy ≈20, Busy ≈40, Crowded ≈60 (People slider stays as fine control; picking a level sets its target).
- Gradual: rising target raises the arrival rate (shorter Poisson gaps, within spec clip 0.3–8 s) so the room reaches the level over ~2–3 min; falling target lets people leave naturally (raise leave probability / shorten dwell end) — no instant removals. The opening wave rule applies only at sim start/reset.
- UI: "Filling up… 34 → 60" / "Emptying… 58 → 20" indicator; protocol carries `level` and `target`.

## 4. Door on the right of the desk
- Desk stays at the top wall `[3.5,0.3,5.5,1.1]`. Facing the desk from inside the room (map top = desk wall, not mirrored), the right is +x. Door moves from x 0.5–1.5 to x 7.5–8.5 (`room.json` `door: [7.5, 8.5]`).
- NestSense becomes the door booth. All door-dependent code/tests (entry spots, gather spot, leave detection ≤1.0 m of door, wave tests, stuck bound, density sets/fixtures, verify scripts) updated; seeds may be re-measured, never assertions loosened.
- Re-run `scripts/crowd_realism.py` and `scripts/density_compare.py` and regenerate their committed JSON + README blocks.
- `data/` is never edited; if recordings assume the old door, note it in README.

## Constraints
- Spec §3a intuitive UI and the UWB noise switch everywhere still apply. Privacy rules (R-1, R-2) still apply.
- Runs after the `smooth-paths` work merges (same files).
