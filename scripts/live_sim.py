"""Live crowd simulator for the Live demo: a fake UWB system that feeds the fog node's general input.

    python scripts/live_sim.py --url ws://127.0.0.1:8000/ws/positions/ingest --people 25 [--seed S] [--dry-run SECONDS]

Steps a JuPedSim crowd (backend/live_crowd.py) in real time. Every SEND_DT (0.05 s: 20 Hz) it sends, on one WebSocket:
  * {"source": "live-sim", "kind": "simulated", "positions": [...]}: UWB readings (backend/uwb_model.LeapsUwbModel;
    with noise On the error, dropouts and outliers fitted to LEAPS recordings at the UWB update rate, 10 Hz nominal
    (about 8 Hz effective) or 20 Hz, the "uwb_rate" command; with noise Off the exact positions, every SEND_DT)
    that have *arrived* by then, each with t = its measurement time (the model's z error is not sent: the ingest is 2D);
  * {"source": "live-sim", "kind": "truth", "positions": [...]}: the exact positions, each with the person's
    "intent" (pitch / talker / browser / goal / social), so the Live demo can show the crowd's variety.
  * "left": [...] on the first simulated message of a send: people who left by the door, sent only once their last
    in-flight UWB reading has been sent, so a late reading never brings them back.
Every message carries "clock": the simulator's own time. Fast-forward (speed {n}: 1, 2, 5 or 10) steps the crowd
n times faster than real time; the clock then runs ahead of the wall clock and the fog node's Simulation clock follows
it (backend/sim_clock.py), so a slow computer that cannot keep up is measured, not hidden.
Messages hold at most 500 positions. The socket's {"accepted": n} / {"error": ...} replies are read and ignored;
messages with a "cmd" key are obeyed: place {tag, x, y}, people {n}, noise {on}, uwb_rate {hz}, speed {n}, reset.
A computer too slow for SEND_DT steps (behind by more than a step at x1) steps 2 x SEND_DT at a time, so the crowd keeps
real time and only the update rate drops (the hub shows it); fast-forward always steps 2 x SEND_DT. About 30 % of finished booth visits
(stood >= 20 s) post a canned review to POST /api/demo/review; the hub decides (409 = it saw no visit; ignored).

--exit-on-stdin-eof: exit as soon as stdin closes. The fog node (backend/sim_process.py) starts the simulator with a
stdin pipe and this flag, so the simulator never outlives it; a run from a terminal leaves it off.

--dry-run SECONDS: no network; simulate that many seconds as fast as possible and print the messages as JSON lines.
--headless SECONDS [--speed N]: no network; run paced like the live run for that many wall seconds and print the
achieved speed-up as JSON (how fast this computer can fast-forward).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.demo_venue import DemoVenue, load_venue  # noqa: E402
from backend.live_crowd import LiveCrowd  # noqa: E402
from backend.uwb_model import LeapsUwbModel, Reading  # noqa: E402

SOURCE = "live-sim"
SEND_DT = 0.05           # 20 Hz: the crowd step and the truth stream (the UWB readings follow their own rate)
TAG_Z = 1.1              # the tag is worn this high (m)
SPEEDS = (1, 2, 5, 10)
CHUNK = 500
RESYNC_S = 1.0           # wall clock this far off the send grid -> re-base the grid on it
BODY_M = 0.4             # a person this close to the tag-anchor line is "between"
REVIEW_PROB = 0.3
REVIEW_MIN_STAY_S = 20.0
REVIEW_TEXTS = [
    "Great demo, really clear explanation.",
    "Loved the hands-on part!",
    "Friendly team, learned a lot.",
    "Impressive tech, would try it again.",
    "Short queue and a good walkthrough.",
    "Cool idea, curious where it goes next.",
    "The live demo sold it for me.",
    "Nice booth, helpful staff.",
    "Useful for my project, thanks!",
    "Fun to play with, well presented.",
    "Solid product, slick demo.",
    "Worth the stop, very approachable.",
]


def bodies_between(x: float, y: float, others: list[tuple[float, float]], anchors) -> int:
    """People within BODY_M of the straight line from the tag to each anchor, summed over the anchors."""
    n = 0
    b2 = BODY_M * BODY_M
    for ax, ay, *_ in anchors:
        lo_x, hi_x = min(x, ax) - BODY_M, max(x, ax) + BODY_M   # nobody outside this box is within BODY_M
        lo_y, hi_y = min(y, ay) - BODY_M, max(y, ay) + BODY_M
        dx, dy = ax - x, ay - y
        L2 = dx * dx + dy * dy
        for ox, oy in others:
            if ox < lo_x or ox > hi_x or oy < lo_y or oy > hi_y:
                continue
            u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((ox - x) * dx + (oy - y) * dy) / L2))
            ex, ey = ox - (x + u * dx), oy - (y + u * dy)
            if ex * ex + ey * ey < b2:
                n += 1
    return n


def bodies_between_full(pts: list[tuple[float, float]], which: list[int], anchors) -> list[int]:
    """bodies_between for the people `which` (indices into pts), all at once with numpy: the same count, without a
    Python loop over every pair. Every (tag, person, anchor) triple: the reference for bodies_between_all."""
    import numpy as np
    if not which:
        return []
    P = np.asarray(pts, dtype=float)                       # (n, 2)
    T = P[which]                                           # (m, 2) the tags measured now
    b2 = BODY_M * BODY_M
    total = np.zeros(len(which), dtype=int)
    for ax, ay, *_ in anchors:
        d = np.array([ax, ay], dtype=float) - T            # (m, 2) tag -> anchor
        L2 = (d * d).sum(1)                                # (m,)
        rel = P[None, :, :] - T[:, None, :]                # (m, n, 2) other - tag
        with np.errstate(divide="ignore", invalid="ignore"):
            u = np.where(L2[:, None] == 0, 0.0, (rel * d[:, None, :]).sum(2) / L2[:, None])
        u = np.clip(u, 0.0, 1.0)
        e = rel - u[:, :, None] * d[:, None, :]
        near = (e * e).sum(2) < b2                         # (m, n)
        near[np.arange(len(which)), which] = False         # not the tag's own body
        total += near.sum(1)
    return total.tolist()


RANGING_ANCHORS = 4        # a tag's position is solved from its nearest anchors, not from every anchor of the venue


def bodies_between_near(pts: list[tuple[float, float]], which: list[int], anchors, k: int = RANGING_ANCHORS) -> list[int]:
    """Bodies on the lines from each tag of `which` to its k nearest anchors. A classroom has 4 anchors, so this is
    bodies_between_all there. On the NYCU grounds (55 anchors, some 180 m away) counting every anchor's line made
    almost every reading an outlier in a big crowd; a real tag ranges with the anchors around it."""
    import numpy as np
    if not which:
        return []
    if len(anchors) <= k:
        return bodies_between_all(pts, which, anchors)
    P = np.asarray(pts, dtype=float)
    W = np.asarray(which, dtype=np.int64)
    A = np.asarray([(a[0], a[1]) for a in anchors], dtype=float)
    T = P[W]
    near = np.argpartition(np.hypot(T[:, None, 0] - A[None, :, 0], T[:, None, 1] - A[None, :, 1]), k - 1, axis=1)[:, :k]
    rel = P[None, :, :] - T[:, None, :]
    rel2 = (rel * rel).sum(2)
    total = np.zeros(len(W), dtype=np.int64)
    for j in range(k):
        d = A[near[:, j]] - T
        L2 = np.maximum((d * d).sum(1), 1e-12)[:, None]
        dot = rel[:, :, 0] * d[:, None, 0] + rel[:, :, 1] * d[:, None, 1]
        u = np.clip(dot / L2, 0.0, 1.0)
        hit = rel2 - 2 * u * dot + u * u * L2 < BODY_M * BODY_M
        hit[np.arange(len(W)), W] = False
        total += hit.sum(1)
    return total.tolist()


def bodies_between_all(pts: list[tuple[float, float]], which: list[int], anchors) -> list[int]:
    """bodies_between for the people `which` (indices into pts): bodies_between_full's counts, with the pairs pruned
    first. For one anchor a, a body o can be within BODY_M of the segment from tag t to a only if |o - a| <= |t - a| +
    BODY_M and the angle between o and t seen from a is at most asin(BODY_M / |o - a|) (any angle when |o - a| <=
    BODY_M). On the NYCU grounds (55-56 anchors, 200 people) the full (tags x people x anchors) product was the
    simulator's main cost, about 40 ms a send; the pairs left are tested with the very same arithmetic, so the counts
    (and the noise drawn from them) are the same. First written for scripts/density_sweep.py."""
    import numpy as np
    if not which:
        return []
    P = np.asarray(pts, dtype=float)
    W = np.asarray(which, dtype=np.int64)
    T = P[W]
    m, n = len(W), len(P)
    b2 = BODY_M * BODY_M
    total = np.zeros(m, dtype=np.int64)
    for ax, ay, *_ in anchors:
        d = np.array([ax, ay], dtype=float) - T                     # tag -> anchor
        L2 = d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1]
        ro = np.hypot(P[:, 0] - ax, P[:, 1] - ay)
        rt = np.hypot(T[:, 0] - ax, T[:, 1] - ay)
        tho = np.arctan2(P[:, 1] - ay, P[:, 0] - ax)
        tht = np.arctan2(T[:, 1] - ay, T[:, 0] - ax)
        with np.errstate(invalid="ignore", divide="ignore"):
            win = np.where(ro <= BODY_M * 1.001 + 1e-9, 4.0, np.arcsin(np.minimum(1.0, BODY_M / ro)) * 1.001 + 1e-7)
        order = np.argsort(tht, kind="stable")
        ext = np.concatenate([tht[order] - 2 * np.pi, tht[order], tht[order] + 2 * np.pi])
        ext_idx = np.concatenate([order, order, order])
        lo = np.searchsorted(ext, tho - win, side="left")
        hi = np.searchsorted(ext, tho + win, side="right")
        hi = np.minimum(hi, lo + m)                               # a full turn at most: each tag once
        cnt = hi - lo
        if cnt.sum() == 0:
            continue
        oi = np.repeat(np.arange(n), cnt)
        offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        ti = ext_idx[np.repeat(lo, cnt) + offs]
        keep = (ro[oi] <= rt[ti] + BODY_M * 1.001 + 1e-9) & (oi != W[ti])
        oi, ti = oi[keep], ti[keep]
        if not len(oi):
            continue
        rel = P[oi] - T[ti]
        dd, l2 = d[ti], L2[ti]
        with np.errstate(divide="ignore", invalid="ignore"):
            u = np.where(l2 == 0, 0.0, (rel * dd).sum(1) / l2)
        u = np.clip(u, 0.0, 1.0)
        e = rel - u[:, None] * dd
        near = (e * e).sum(1) < b2
        total += np.bincount(ti[near], minlength=m)
    return total.tolist()


def _seg_dist(px, py, x0, y0, x1, y1) -> float:
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    return math.hypot(px - (x0 + u * dx), py - (y0 + u * dy))


def http_base(url: str) -> str:
    """ws://host:port/... -> http://host:port (wss -> https)."""
    parts = urlsplit(url)
    scheme = "https" if parts.scheme in ("wss", "https") else "http"
    return f"{scheme}://{parts.netloc}"


def _chunks(source: str, kind: str, positions: list[dict]) -> list[dict]:
    if not positions:
        return [{"source": source, "kind": kind, "positions": []}]
    return [{"source": source, "kind": kind, "positions": positions[i:i + CHUNK]}
            for i in range(0, len(positions), CHUNK)]


class LiveSim:
    """Crowd + UWB model + the delay queue; no I/O, so it is the same for live and dry runs."""

    def __init__(self, venue: DemoVenue, people: int = 25, seed: int | None = None, tag_prefix: str = "S"):
        self.venue = venue
        self.crowd = LiveCrowd(venue, people=people, seed=seed, tag_prefix=tag_prefix)
        self.uwb = LeapsUwbModel(venue.anchors, seed=None if seed is None else seed + 1)
        self.uwb.exact_rate_hz = 1.0 / SEND_DT       # noise Off: the exact position on every step
        self.rng = random.Random(None if seed is None else seed + 2)
        self.in_flight: list[Reading] = []
        self._pending_left: list[str] = []   # left the room; reported once their last in-flight reading has arrived
        self.reviews: list[dict] = []
        self._grid: float | None = None  # time of the last send on the SEND_DT grid
        self.speed = 1                   # fast-forward factor
        self.ahead = 0.0                 # how far the simulator's clock runs ahead of the wall (gained by fast-forward)

    def set_speed(self, n: int) -> None:
        if isinstance(n, bool) or n not in SPEEDS:
            raise ValueError(f"speed must be one of {SPEEDS}")
        self.speed = n

    def sim_now(self, wall_now: float, dt: float = SEND_DT) -> float:
        """The simulator's clock for this step. x1: the wall clock plus what fast-forward gained. Faster: exactly one
        step after the last one, however long the step took, so a slow step slows the simulated time, not the crowd."""
        if self.speed == 1 or self._grid is None:
            return wall_now + self.ahead
        t = self._grid + dt
        self.ahead = t - wall_now
        return t

    def grid_time(self, now: float, dt: float = SEND_DT) -> float:
        """Send time on a fixed grid (base + k * SEND_DT), so timer jitter never makes two sends < SEND_DT apart
        (which the UWB rate limit would drop). Re-based on `now` when the wall clock is > RESYNC_S off."""
        t = now if self._grid is None else self._grid + dt
        if abs(now - t) > RESYNC_S:
            t = now
        self._grid = t
        return t

    def advance(self, wall_now: float, dt: float = SEND_DT) -> list[dict]:
        """Step dt (SEND_DT; 2 x SEND_DT on a computer that fell behind), measure every tag at the grid time for
        `wall_now`, return the messages to send then."""
        now = self.grid_time(self.sim_now(wall_now, dt), dt)
        exact = self.crowd.step(dt)
        pts = [(x, y) for _, x, y in exact]
        # between two UWB readings of a tag, skip its line-of-sight count
        due = [i for i, (tag, _x, _y) in enumerate(exact) if self.uwb.due(tag, now)]
        counts = bodies_between_near(pts, due, self.venue.anchors) if not self.uwb.exact else [0] * len(due)
        for i, n in zip(due, counts):
            tag, x, y = exact[i]
            r = self.uwb.measure(tag, x, y, now, n, z=TAG_Z)
            if r is not None:
                self.in_flight.append(r)
        arrived = sorted((r for r in self.in_flight if r.t_arrive <= now), key=lambda r: r.t_measured)
        self.in_flight = [r for r in self.in_flight if r.t_arrive > now]
        self._collect_reviews()
        self._pending_left += self.crowd.pop_left()
        waiting = {r.tag for r in self.in_flight}
        released = [t for t in self._pending_left if t not in waiting]
        self._pending_left = [t for t in self._pending_left if t in waiting]
        sim = [{"tag": r.tag, "x": r.x, "y": r.y, "t": round(r.t_measured, 3)} for r in arrived]
        intents, groups = self.crowd.intents(), self.crowd.group_of()
        truth = [{"tag": t, "x": x, "y": y, "t": round(now, 3), "intent": intents.get(t),
                  **({"group": groups[t]} if groups.get(t) else {})} for t, x, y in exact]
        sim_msgs = _chunks(SOURCE, "simulated", sim)
        if released:
            sim_msgs[0]["left"] = released
        out = sim_msgs + _chunks(SOURCE, "truth", truth)
        for m in out:
            m["clock"] = round(now, 3)
        return out

    def _collect_reviews(self) -> None:
        for tag, booth, stood in self.crowd.pop_finished():
            if stood >= REVIEW_MIN_STAY_S and self.rng.random() < REVIEW_PROB:
                self.reviews.append({"tag": tag, "booth_id": booth, "stars": self.rng.randint(3, 5),
                                     "text": self.rng.choice(REVIEW_TEXTS)})

    def take_reviews(self) -> list[dict]:
        out, self.reviews = self.reviews, []
        return out

    def command(self, msg: dict) -> None:
        """Obey a hub command; anything else (accepted / error replies, unknown commands) is ignored."""
        cmd = msg.get("cmd")
        try:
            if cmd == "place":
                x, y = float(msg["x"]), float(msg["y"])
                if math.isfinite(x) and math.isfinite(y):
                    self.crowd.place(str(msg["tag"]), x, y)
            elif cmd == "people":
                self.crowd.set_people(int(msg["n"]))
            elif cmd == "noise":
                if type(msg["on"]) is not bool:
                    raise TypeError("on must be a bool")
                self.uwb.exact = not msg["on"]
            elif cmd == "uwb_rate":
                self.uwb.set_rate(msg["hz"])
            elif cmd == "speed":
                self.set_speed(msg["n"])
            elif cmd == "reset":
                self.crowd.reset()
                self.uwb.forget()
                self.in_flight.clear()
                self.reviews.clear()
                self._pending_left.clear()
        except (KeyError, TypeError, ValueError):
            pass


def post_review(base: str, review: dict) -> None:
    """POST /api/demo/review; any non-2xx (409 = the hub saw no visit) or network error is ignored."""
    req = urllib.request.Request(base + "/api/demo/review", data=json.dumps(review).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=3):
            pass
    except (urllib.error.URLError, OSError, ValueError):
        pass


def dry_run(sim: LiveSim, seconds: float, out=sys.stdout) -> None:
    base = time.time()
    for i in range(int(round(seconds / SEND_DT))):
        for m in sim.advance(base + (i + 1) * SEND_DT):
            out.write(json.dumps(m) + "\n")
    out.flush()


class Pacer:
    """When the next step is due: every SEND_DT / speed wall seconds. Far behind (a slow computer at a high speed)
    it resyncs instead of bursting, so the achieved speed drops rather than the crowd jumping."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.next_t = clock()

    def behind(self) -> bool:
        """More than a step late: the computer cannot keep SEND_DT steps."""
        return self.clock() - self.next_t > SEND_DT

    def wait_s(self, speed: int, dt: float = SEND_DT) -> float:
        self.next_t += dt / speed
        wait = self.next_t - self.clock()
        if wait < -1.0:
            self.next_t = self.clock()
        return max(0.0, wait)


def step_dt(speed: int, pacer: Pacer) -> float:
    """SEND_DT at x1 while the computer keeps up; 2 x SEND_DT (10 Hz) under fast-forward, where twice the steps would
    only slow the achieved speed, or at x1 on a computer that fell behind (the crowd keeps real time)."""
    return 2 * SEND_DT if speed > 1 or pacer.behind() else SEND_DT


def run_headless(sim: LiveSim, wall_s: float, clock=time.monotonic, sleep=time.sleep) -> dict:
    """Run paced like the live run for `wall_s` wall seconds without network; returns the simulated seconds and the
    achieved speed-up."""
    pacer = Pacer(clock)
    start = clock()
    first = last = None
    while clock() - start < wall_s:
        dt = step_dt(sim.speed, pacer)
        msgs = sim.advance(time.time()) if dt == SEND_DT else sim.advance(time.time(), dt)
        for m in msgs:
            json.dumps(m)                     # the live run serialises every message too
        last = msgs[0]["clock"]
        first = last if first is None else first
        sim.take_reviews()
        sleep(pacer.wait_s(sim.speed, dt))
    wall = clock() - start
    sim_s = 0.0 if first is None else last - first + SEND_DT
    return {"speed": sim.speed, "wall_s": round(wall, 3), "sim_s": round(sim_s, 3),
            "achieved": round(sim_s / wall, 2) if wall > 0 else None, "people": len(sim.crowd.people)}


async def run_live(sim: LiveSim, url: str) -> None:
    import websockets

    loop = asyncio.get_running_loop()
    base = http_base(url)
    state: dict = {"ws": None}

    async def connection() -> None:
        while True:
            try:
                async with websockets.connect(url) as ws:
                    print(f"live-sim: connected to {url}", file=sys.stderr, flush=True)
                    state["ws"] = ws
                    async for raw in ws:  # keep reading: replies and commands share the hub's queue
                        try:
                            msg = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        if isinstance(msg, dict) and "cmd" in msg:
                            try:
                                sim.command(msg)
                            except Exception as error:  # noqa: BLE001 - one bad command must not end the crowd
                                print(f"live-sim: command {msg.get('cmd')!r} failed: {error!r}", file=sys.stderr,
                                      flush=True)
            except (OSError, asyncio.TimeoutError, websockets.exceptions.WebSocketException) as error:
                print(f"live-sim: {type(error).__name__}: {error}; retrying", file=sys.stderr, flush=True)
            state["ws"] = None
            await asyncio.sleep(1.0)

    reader = asyncio.create_task(connection())
    pacer = Pacer()
    try:
        while True:
            speed = getattr(sim, "speed", 1)
            dt = step_dt(speed, pacer)
            try:
                messages = sim.advance(time.time()) if dt == SEND_DT else sim.advance(time.time(), dt)
            except Exception as error:  # noqa: BLE001 - log and keep the crowd going
                print(f"live-sim: advance failed: {error!r}", file=sys.stderr, flush=True)
                messages = []
            ws = state["ws"]
            if ws is not None:
                try:
                    for m in messages:
                        await ws.send(json.dumps(m))
                except websockets.exceptions.ConnectionClosed:
                    pass
            for review in sim.take_reviews():
                loop.run_in_executor(None, post_review, base, review)
            wait = pacer.wait_s(speed, dt)
            await asyncio.sleep(wait)        # 0 when behind: still yields, so commands are read
    finally:
        reader.cancel()


def exit_on_stdin_eof(stdin=None) -> threading.Thread:
    """Watch stdin on a daemon thread and end the process when it reaches EOF (the parent closed it or died)."""
    stream = stdin if stdin is not None else sys.stdin

    def watch() -> None:
        try:
            while stream.buffer.read(4096) if hasattr(stream, "buffer") else stream.read(4096):
                pass
        except (OSError, ValueError):
            pass
        print("live-sim: stdin closed; exiting", file=sys.stderr, flush=True)
        os._exit(0)

    thread = threading.Thread(target=watch, name="live-sim-stdin-watch", daemon=True)
    thread.start()
    return thread


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="ws://127.0.0.1:8000/ws/positions/ingest")
    ap.add_argument("--people", type=int, default=25)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--tag-prefix", default="S",
                    help="start of every tag id (must start with S); the fog node gives each run its own")
    ap.add_argument("--no-noise", action="store_true", help="start with exact positions (no UWB error)")
    ap.add_argument("--venue", default="classroom_9x7")
    ap.add_argument("--venue-dir", default=None,
                    help="a layout folder (room.json + booths.json), e.g. one saved by Edit layout; overrides --venue")
    ap.add_argument("--dry-run", type=float, default=None, metavar="SECONDS")
    ap.add_argument("--speed", type=int, default=1, choices=SPEEDS, help="fast-forward factor at start")
    ap.add_argument("--headless", type=float, default=None, metavar="SECONDS",
                    help="no network: run paced for that many wall seconds and print the achieved speed-up")
    ap.add_argument("--exit-on-stdin-eof", action="store_true",
                    help="exit when stdin closes (used when the fog node runs the simulator)")
    args = ap.parse_args(argv)
    if args.exit_on_stdin_eof:
        exit_on_stdin_eof()
    venue = load_venue(args.venue, folder=Path(args.venue_dir) if args.venue_dir else None)
    sim = LiveSim(venue, people=args.people, seed=args.seed, tag_prefix=args.tag_prefix)
    if args.no_noise:
        sim.command({"cmd": "noise", "on": False})
    sim.set_speed(args.speed)
    if args.headless is not None:
        print(json.dumps(run_headless(sim, args.headless)))
        return 0
    if args.dry_run is not None:
        dry_run(sim, args.dry_run)
        return 0
    try:
        asyncio.run(run_live(sim, args.url))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
