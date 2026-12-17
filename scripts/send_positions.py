#!/usr/bin/env python3
"""Send positions to the fog node's general input without UWB hardware (standard library only).

    python scripts/send_positions.py --walk                       # a loop past every booth, stopping 8 s at each
    python scripts/send_positions.py --csv path.csv --tag T01     # replay columns t,x,y (header row) at real speed
    python scripts/send_positions.py --walk --once --noise 0      # one round, exact positions

Every 0.2 s (--rate 5) it POSTs {"source": "script", "kind": "actual", "positions": [{"tag", "x", "y"}]} to
<url>/api/positions/ingest, with Gaussian noise (sigma 0.10 m per axis, --noise; 0 turns it off). It leaves out "t", so
the server stamps each position on arrival and a wrong clock on this computer cannot matter. A position counts for 1 s,
which is why it keeps sending. In the dashboard, switch to Real-time and turn Actual on to see the tag.

--walk: door, then the middle of each booth's presence strip in booths.json order, then the door again, at 1.2 m/s
with 8 s standing at each booth (presence needs 4 s inside). Where a straight line would pass within 0.25 m of a table
(or the stage), the route bends around the corners of that table instead, so the path never enters a table. The
presence-strip centre of an island booth would fall on its table, so a point in the strip in front of it is used. It
repeats until Ctrl+C (--once: one round).

--csv: rows are replayed relative to the first t (seconds), interpolated to --rate, then it stops.

Exit status: 0 on a normal end or Ctrl+C; 1 when the server rejects a message (422 and other HTTP errors) or cannot be
reached (one line on stderr); 2 for a bad argument or CSV file.
"""
from __future__ import annotations

import argparse
import csv
import heapq
import io
import json
import math
import random
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "http://127.0.0.1:8000"
DEFAULT_VENUE = ROOT / "venues" / "classroom_9x7"
SPEED = 1.2        # m/s walking
DWELL_S = 8.0      # standing time at each booth
MARGIN_M = 0.25    # clearance kept from tables when planning a route
EPS = 1e-9

Rect = tuple[float, float, float, float]
Point = tuple[float, float]
Sample = tuple[float, float, float]  # (seconds since start, x, y)


class SendError(Exception):
    """The server rejected a message or could not be reached."""


class CsvError(ValueError):
    """The CSV file is not usable."""


# ------------------------------------------------------------------ venue and route

DOOR_IN_M = 0.5   # the walk starts and ends this far inside the door, at its middle


@dataclass(frozen=True)
class Stop:
    id: str
    point: Point


@dataclass(frozen=True)
class Layout:
    width: float
    depth: float
    door: Point
    obstacles: list[Rect]
    stops: list[Stop]


def _inside(r: Rect, p: Point) -> bool:
    return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]


def stop_point(area: Rect, table: Rect) -> Point:
    """The middle of the presence strip; when that falls on the table (the island), the middle of the strip in front
    of the table's long side instead (the widest of the four strips)."""
    c = ((area[0] + area[2]) / 2, (area[1] + area[3]) / 2)
    if not _inside(table, c):
        return c
    strips = [(area[0], area[1], area[2], table[1]), (area[0], table[3], area[2], area[3]),
              (area[0], area[1], table[0], area[3]), (table[2], area[1], area[2], area[3])]
    best = max(strips, key=lambda s: (s[2] - s[0]) * (s[3] - s[1]))
    return ((best[0] + best[2]) / 2, (best[1] + best[3]) / 2)


def load_layout(venue_dir: Path = DEFAULT_VENUE) -> Layout:
    room = json.loads((Path(venue_dir) / "room.json").read_text(encoding="utf-8"))
    booths = json.loads((Path(venue_dir) / "booths.json").read_text(encoding="utf-8"))["booths"]
    obstacles: list[Rect] = []
    if room.get("stage") or room.get("desk"):          # "desk": layouts from before the rename
        obstacles.append(tuple(float(v) for v in (room.get("stage") or room["desk"])))
    stops = []
    for bid, b in booths.items():
        table = tuple(float(v) for v in b["table"])
        area = tuple(float(v) for v in b["area"])
        obstacles.append(table)
        stops.append(Stop(bid, stop_point(area, table)))
    d0, d1 = float(room["door"][0]), float(room["door"][1])  # door = x range on the wall y = 0
    return Layout(float(room["width"]), float(room["depth"]), ((d0 + d1) / 2, DOOR_IN_M), obstacles, stops)


def _grow(r: Rect, m: float) -> Rect:
    return (r[0] - m, r[1] - m, r[2] + m, r[3] + m)


def _crosses(a: Point, b: Point, r: Rect) -> bool:
    """True when the segment passes through the open interior of the rectangle (touching an edge is fine)."""
    t0, t1 = 0.0, 1.0
    for p0, d, lo, hi in ((a[0], b[0] - a[0], r[0], r[2]), (a[1], b[1] - a[1], r[1], r[3])):
        if abs(d) < EPS:
            if not (lo + EPS < p0 < hi - EPS):
                return False
        else:
            ta, tb = (lo - p0) / d, (hi - p0) / d
            if ta > tb:
                ta, tb = tb, ta
            t0, t1 = max(t0, ta), min(t1, tb)
            if t0 >= t1 - EPS:
                return False
    return True


def route(a: Point, b: Point, layout: Layout, margin: float = MARGIN_M) -> list[Point]:
    """Waypoints from a (excluded) to b (included) that keep `margin` from every table: the straight line when it is
    clear, otherwise the shortest path through the corners of the tables grown by `margin`."""
    grown = [_grow(r, margin) for r in layout.obstacles]
    clear = lambda p, q: not any(_crosses(p, q, g) for g in grown)  # noqa: E731
    if clear(a, b):
        return [b]
    nodes: list[Point] = [a, b]
    for g in grown:
        for c in ((g[0], g[1]), (g[2], g[1]), (g[2], g[3]), (g[0], g[3])):
            inside_room = 0.05 <= c[0] <= layout.width - 0.05 and 0.05 <= c[1] <= layout.depth - 0.05
            if inside_room and not any(h[0] + EPS < c[0] < h[2] - EPS and h[1] + EPS < c[1] < h[3] - EPS for h in grown):
                nodes.append(c)
    dist = {0: 0.0}
    prev: dict[int, int] = {}
    heap = [(0.0, 0)]
    while heap:
        d, i = heapq.heappop(heap)
        if i == 1:
            break
        if d > dist.get(i, math.inf):
            continue
        for j in range(len(nodes)):
            if j != i and clear(nodes[i], nodes[j]):
                nd = d + math.dist(nodes[i], nodes[j])
                if nd < dist.get(j, math.inf):
                    dist[j], prev[j] = nd, i
                    heapq.heappush(heap, (nd, j))
    if 1 not in prev:
        return [b]  # no clear route (cannot happen in this venue): go straight rather than stop
    path, i = [], 1
    while i != 0:
        path.append(nodes[i])
        i = prev[i]
    return path[::-1]


# ------------------------------------------------------------------ sample generators (pure, no clock)

def walk_timeline(layout: Layout, speed: float = SPEED, dwell: float = DWELL_S) -> list[tuple[float, float, Point, Point]]:
    """One round as segments (t_start, t_end, from, to): walking legs and standing stops (from == to)."""
    segs = []
    t, pos = 0.0, layout.door
    for target, stand in [(s.point, dwell) for s in layout.stops] + [(layout.door, 0.0)]:
        for wp in route(pos, target, layout):
            dur = math.dist(pos, wp) / speed
            if dur > 0:
                segs.append((t, t + dur, pos, wp))
                t += dur
            pos = wp
        if stand:
            segs.append((t, t + stand, pos, pos))
            t += stand
    return segs


def walk_samples(layout: Layout, rate: float = 5.0, speed: float = SPEED, dwell: float = DWELL_S,
                 once: bool = False):
    """Yield (t, x, y) at `rate` Hz: door, each booth's stop in order (standing `dwell` s), back to the door; repeating
    forever unless `once`. t counts seconds from the start and never resets."""
    segs = walk_timeline(layout, speed, dwell)
    total = segs[-1][1]
    dt = 1.0 / rate
    k = 0
    while True:
        t = k * dt
        if once and t > total + EPS:
            if t - dt < total - EPS:
                yield (total, *segs[-1][3])   # the last step may fall short of the door: end exactly on it
            return
        tr = min(t, total) if once else t % total
        for t0, t1, p, q in segs:
            if tr <= t1 + EPS:
                break
        f = 0.0 if t1 <= t0 else min(1.0, max(0.0, (tr - t0) / (t1 - t0)))
        yield (t, p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)
        k += 1


def parse_csv(text: str) -> list[Sample]:
    """Rows of a CSV with a header holding t, x and y (any order, extra columns ignored). Raises CsvError naming the
    line of the first bad row."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header:
        raise CsvError("the CSV file is empty")
    names = [h.strip().lower() for h in header]
    try:
        it, ix, iy = names.index("t"), names.index("x"), names.index("y")
    except ValueError:
        raise CsvError("the CSV header must have columns t, x and y (found: " + ", ".join(header) + ")") from None
    rows: list[Sample] = []
    for row in reader:
        line = reader.line_num
        if not any(c.strip() for c in row):
            continue
        try:
            vals = (float(row[it]), float(row[ix]), float(row[iy]))
        except (ValueError, IndexError):
            raise CsvError(f"line {line}: expected numbers in t, x and y, got {','.join(row)!r}") from None
        if not all(math.isfinite(v) for v in vals):
            raise CsvError(f"line {line}: t, x and y must be finite numbers")
        if rows and vals[0] < rows[-1][0]:
            raise CsvError(f"line {line}: t goes backwards ({vals[0]} after {rows[-1][0]})")
        rows.append(vals)
    if not rows:
        raise CsvError("the CSV file has a header but no rows")
    return rows


def csv_samples(rows: list[Sample], rate: float = 5.0):
    """Yield (t, x, y) at `rate` Hz relative to the first row, linearly interpolated, up to the last row."""
    t0 = rows[0][0]
    span = rows[-1][0] - t0
    dt = 1.0 / rate
    i = 0
    k = 0
    while True:
        t = k * dt
        if t > span + EPS:
            break
        while i + 1 < len(rows) - 1 and rows[i + 1][0] - t0 <= t:
            i += 1
        a = rows[i]
        b = rows[i + 1] if i + 1 < len(rows) else a
        ta, tb = a[0] - t0, b[0] - t0
        f = 0.0 if tb <= ta else min(1.0, max(0.0, (t - ta) / (tb - ta)))
        yield (t, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)
        k += 1
    if span > 0 and abs(span - (k - 1) * dt) > EPS:   # the final row itself, when it is between two steps
        yield (span, rows[-1][1], rows[-1][2])


# ------------------------------------------------------------------ sending

def build_message(tag: str, source: str, kind: str, x: float, y: float) -> dict:
    return {"source": source, "kind": kind, "positions": [{"tag": tag, "x": round(x, 3), "y": round(y, 3)}]}


def post_http(url: str):
    """A post function for run(): POSTs the message as JSON to <url>/api/positions/ingest."""
    endpoint = url.rstrip("/") + "/api/positions/ingest"

    def post(message: dict) -> None:
        req = urllib.request.Request(endpoint, json.dumps(message).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                r.read()
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8", "replace")).get("detail")
            except Exception:  # noqa: BLE001 - any unreadable body: the status alone will do
                detail = None
            if isinstance(detail, list) and detail and isinstance(detail[0], dict):
                detail = detail[0].get("msg")
            raise SendError(f"the server rejected the message (HTTP {e.code})" + (f": {detail}" if detail else "")) from None
        except (urllib.error.URLError, OSError) as e:
            raise SendError(f"cannot reach {endpoint}: {getattr(e, 'reason', e)}") from None

    return post


def run(samples, post, *, tag: str, source: str = "script", kind: str = "actual", noise: float = 0.10,
        rng: random.Random | None = None, clock=time.monotonic, sleep=time.sleep) -> int:
    """Send each (t, x, y) when the clock reaches its time; returns how many were sent. Raises SendError."""
    rng = rng or random.Random()
    start = clock()
    n = 0
    for t, x, y in samples:
        wait = start + t - clock()
        if wait > 0:
            sleep(wait)
        if noise > 0:
            x, y = x + rng.gauss(0.0, noise), y + rng.gauss(0.0, noise)
        post(build_message(tag, source, kind, x, y))
        n += 1
    return n


def main(argv=None, *, post=None, clock=time.monotonic, sleep=time.sleep, out=None, err=None, rng=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    ap = argparse.ArgumentParser(description="Send positions to the fog node (no UWB hardware needed).")
    ap.add_argument("--url", default=DEFAULT_URL, help="fog node address (default %(default)s)")
    ap.add_argument("--tag", default="T01", help="tag id to send as (default %(default)s)")
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--csv", metavar="FILE", help="replay a CSV with a header and columns t,x,y, then stop")
    what.add_argument("--walk", action="store_true", help="walk past every booth, stopping 8 s at each, until Ctrl+C")
    ap.add_argument("--once", action="store_true", help="with --walk: one round, then stop")
    ap.add_argument("--source", default="script", help="source name (default %(default)s)")
    ap.add_argument("--kind", default="actual", choices=["actual", "simulated", "truth"], help="default %(default)s")
    ap.add_argument("--noise", type=float, default=0.10, help="Gaussian sigma in metres per axis; 0 = off (default 0.10)")
    ap.add_argument("--rate", type=float, default=5.0, help="messages per second (default 5)")
    ap.add_argument("--venue", default=str(DEFAULT_VENUE), help="venue folder with room.json and booths.json")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    if not (0 < a.rate <= 50) or a.noise < 0 or not math.isfinite(a.noise):
        print("error: --rate must be between 0 and 50 and --noise must be 0 or more", file=err)
        return 2
    if a.once and not a.walk:
        print("error: --once only goes with --walk", file=err)
        return 2
    try:
        if a.csv:
            try:
                text = Path(a.csv).read_text(encoding="utf-8-sig")
            except OSError as e:
                raise CsvError(f"cannot read {a.csv}: {e.strerror or e}") from None
            samples = csv_samples(parse_csv(text), a.rate)
            what_text = f"replaying {a.csv}"
        else:
            samples = walk_samples(load_layout(Path(a.venue)), a.rate, once=a.once)
            what_text = "walking past every booth" + (" once" if a.once else " (Ctrl+C to stop)")
    except (CsvError, OSError, KeyError, ValueError) as e:
        print(f"error: {e}", file=err)
        return 2
    print(f"Sending as {a.tag} ({a.source}, {a.kind}) to {a.url}: {what_text}.", file=out)
    try:
        n = run(samples, post or post_http(a.url), tag=a.tag, source=a.source, kind=a.kind, noise=a.noise,
                rng=rng, clock=clock, sleep=sleep)
    except SendError as e:
        print(f"error: {e}", file=err)
        return 1
    except KeyboardInterrupt:
        print("Stopped.", file=out)
        return 0
    print(f"Done: {n} positions sent.", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
