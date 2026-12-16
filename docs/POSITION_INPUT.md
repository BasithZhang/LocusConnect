# Position input (for the UWB adapter)

The attendee demo takes tag positions from one general input. The live
simulator uses it, and so does your UWB kit. You need no other code.

## Endpoints

| Transport | URL | Use |
|---|---|---|
| HTTP | `POST /api/positions/ingest` | simplest; one request per batch |
| WebSocket | `/ws/positions/ingest` | one connection, one JSON text frame per batch |

Default server: `http://127.0.0.1:8000` (`ws://127.0.0.1:8000/ws/...`). A kit on
another machine needs the server started on `0.0.0.0` (see `start_windows.bat`).

## Message

```json
{"source": "uwb-kit-1", "kind": "actual",
 "positions": [{"tag": "T1", "x": 3.42, "y": 2.10, "t": 1766000000.123}]}
```

- `source`: your sender's name, 1-64 chars. Alignment and the source list on
  the monitor are per source.
- `kind`: `"actual"` for a real kit. `"simulated"` and `"truth"` are for the
  simulator; do not use them for hardware.
- `positions`: up to 500 per message. Each has `tag` (1-32 chars), `x`, `y`
  (numbers, not strings, between -50 and 50) and optionally `t` and `quality`
  (0 to 1). Extra fields are rejected.
- Units are **metres**. Origin is the classroom's **top-left corner (the door
  wall)**, **x to the right, y down**. The room is 9 m x 7 m.
- Send about **5 Hz per tag**.

## Rules the hub applies

- **Freshness:** a position counts for **1 s after it arrives** (arrival
  time, not `t`). After that the tag has "no fix" and is never guessed. Keep
  sending, or the tag drops out.
- **Clock:** `t` (sender epoch seconds) only orders positions from one tag, so
  a delayed older one does not replace a newer one. If `|t - server time|` is
  over **5 s** it is ignored and the arrival time is used, so a kit with a wrong
  clock still works. A `t` in the future is clamped to the arrival time. You can
  leave `t` out.
- **Mode routing:** in Simulation mode only `simulated`/`truth` are used. In
  Real-time mode `actual` is used when the **Actual** toggle on the monitor is
  on, and `simulated`/`truth` when the **Simulated** toggle is on. Positions of an unused kind are still accepted (HTTP 200) but ignored; the
  monitor's source list shows them as "not used".
- **Source list:** a source stays on the monitor's status list for **30 s**
  after its last message, then drops off.
- **Alignment** (below) applies to every kind from that source.
- **Bad data:** one bad message is rejected as a whole and changes nothing.

## Replies and errors

| Case | HTTP | WebSocket |
|---|---|---|
| OK | 200 `{"accepted": n}` | frame `{"accepted": n}` |
| Invalid message (NaN or infinity, a string for x, out of range, unknown `kind`, unknown field, more than 500 positions, empty `source`/`tag`, bad JSON) | 422 `{"detail": [...]}` (FastAPI format) | frame `{"error": "invalid message: positions.0.x: ..."}`; the socket stays open |
| Binary frame | - | frame `{"error": "send JSON text frames"}` |

On the WebSocket the server may also send **commands** (`{"cmd": "reset"}`,
`{"cmd": "people", "n": 25}`, `{"cmd": "place", ...}`). They are for the
simulator. A plain position sender should ignore every frame that has `cmd`.
It may also ignore `accepted` and `error` frames and never read the socket: the
server keeps reading your frames anyway, and only holds the newest few replies
for you (older ones are dropped, never commands).

## Alignment (kit coordinates to room coordinates)

If your kit's coordinates are not already in room coordinates, the hub
transforms every position of a source before using it. It is set per source in
`venues/classroom_9x7/room.json`:

```json
"alignment": {
  "uwb-kit-1": {"dx": 1.2, "dy": 0.4, "rotation_deg": 90, "flip_y": false, "scale": 1.0}
}
```

All fields are optional (defaults `0, 0, 0, false, 1`). Order: multiply x and y
by `scale`, negate y if `flip_y`, rotate by `rotation_deg` (standard rotation
matrix `[c -s; s c]` on (x, y), about the origin), then add `dx`, `dy`. Restart the
server after editing the file. Sources without an entry are not changed.

**How to measure it.** Put a tag on three known spots that are not in a
line and are free floor (not on a table), for example spot 1 (1.0, 1.0), spot 2
(8.0, 6.0) and spot 3 (8.0, 1.0), measured with a tape from the top-left corner.
Read what the kit reports for each (average a few seconds). Call the true
points T1, T2, T3 and the reported ones R1, R2, R3.

1. **Mirror check.** Compute the cross product of (P2 - P1) and (P3 - P1),
   which is `(x2-x1)*(y3-y1) - (y2-y1)*(x3-x1)`, once for T and once for R. If
   the two have different signs, the kit is mirrored: set `flip_y: true`,
   **negate the reported y of R1, R2 and R3**, and use those negated points
   below. If the signs are the same, set `flip_y: false` and use R as is. (Two
   spots cannot show this: a mirrored kit fits two points with some rotation
   and is then wrong everywhere else.)
2. `scale` = |T2 - T1| / |R2 - R1|.
3. `rotation_deg` = `atan2` of (T2 - T1), minus `atan2` of (R2 - R1), in
   degrees (using the negated R1 and R2 if `flip_y`).
4. `dx, dy` = T1 minus the result of scaling R1 (the negated R1 if `flip_y`) and rotating it by
   `rotation_deg` (this matches the order in `apply`: scale, flip, rotate,
   translate).
5. Check: put the full alignment on R3 (the third spot). It should land on T3
   within the kit's noise. Then walk a tag along a wall and watch the monitor.

If the kit is already in metres with the same axes and only offset, just set
`dx` and `dy` (true minus reported).

## Examples

Python (standard library only):

```python
import json, time, urllib.request

URL = "http://127.0.0.1:8000/api/positions/ingest"

def send(positions, source="uwb-kit-1"):
    body = json.dumps({"source": source, "kind": "actual", "positions": positions}).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=2) as r:   # HTTPError (422) on a bad message
        return json.load(r)

while True:
    send([{"tag": "T1", "x": 3.42, "y": 2.10, "t": time.time()}])
    time.sleep(0.2)   # 5 Hz
```

curl (bash):

```bash
curl -X POST http://127.0.0.1:8000/api/positions/ingest \
  -H "Content-Type: application/json" \
  -d '{"source":"uwb-kit-1","kind":"actual","positions":[{"tag":"T1","x":3.42,"y":2.10}]}'
```

curl (PowerShell: use `curl.exe`, and put the JSON in a single-quoted
here-string so the quotes survive):

```powershell
$body = @'
{"source":"uwb-kit-1","kind":"actual","positions":[{"tag":"T1","x":3.42,"y":2.10}]}
'@
$body | curl.exe -X POST http://127.0.0.1:8000/api/positions/ingest `
  -H "Content-Type: application/json" --data-binary "@-"
```

Check it worked: open the dashboard `#demo`, switch to **Real-time**, turn
**Actual** on, and open **Source status**. `uwb-kit-1` should show
`actual · 0.2 s ago · used`, and the tag appears as a solid dot on the map.

## No hardware? Use the test tag or scripts/send_positions.py

Both send positions as `source: "test"` or `"script"`, `kind: "actual"`, with
Gaussian noise (sigma 0.10 m per axis) every 0.2 s, so the fog node treats them
like a real kit. They show up only in **Real-time with Actual on**.

**Test tag (in the browser).** On `#demo`, switch to Real-time, turn Actual on
and press **Add test tag**. You get `TEST1`, `TEST2`, ... as solid dots by the
door. Drag one with the mouse or a finger, or select it (click its chip) and
hold the arrow keys: it walks at 1.2 m/s. The faint dashed ring is its true
position; the solid dot is what the server reports. Press the **×** on a chip
to remove it. The first test tag is followed automatically, so the phone panel
shows it. On the phone page (`phone.html`, or the panel in the monitor), the
**Move me** switch (Real-time only) lets you drag your own dot on the phone map.

**Script (from a terminal, standard library only):**

```bash
# Walk past all 7 booths, 8 s at each, until Ctrl+C
python scripts/send_positions.py --walk

# One round only, as tag T01, exact positions (no noise)
python scripts/send_positions.py --walk --once --noise 0 --tag T01

# Replay a recorded path (header row t,x,y; t in seconds) at real speed, then stop
python scripts/send_positions.py --csv path.csv --tag T02

# A server on another computer
python scripts/send_positions.py --walk --url http://192.168.0.20:8000
```

The `--walk` route goes door, then the middle of each booth's presence strip in
`booths.json` order, then back to the door, going round the tables. It
stops with a one-line error (exit status 1) if the server rejects a message
(HTTP 422) or cannot be reached.
