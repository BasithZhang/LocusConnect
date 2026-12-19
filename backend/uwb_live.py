"""The real LEAPS kit, live, from ANOTHER computer on the same Wi-Fi: the Live demo's Real-time input.

The other computer runs scripts/udp_transmitter.py (branch live-demo-transmit): one JSON per UDP packet on port 9999.
Read here: {"type": "tag", "tag_id", "label", "x", "y", "seq"}, and the anchors, which come as {"type": "config",
"node_id", "label", "payload": {"anchor": {"location": {x, y}}}} every 10 s (older version: {"type": "anchors",
"anchors": [{"id", "x", "y"}]}).

The kit's own coordinates are fitted to the room: its four anchors go onto the layout's four corner anchors (room.json
"anchors"), which turns, mirrors (the kit's y runs up, the room's down), moves and scales the stream along both walls.
A rectangle fits two ways, half a turn apart: the organizer names one anchor's corner once. Or the organizer places every
anchor where it really is (metres from the map's top-left corner; per layout). Both are kept in uwb-live.json.

LiveKit.feed runs before every hub tick, reads what arrived (never blocks) and hands it to hub.ingest. The port is open
in Real-time only. LOCUSCONNECT_UWB_PORT changes it; "off" turns this input off.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import socket
import time
from collections import deque
from pathlib import Path

CORNERS = ("top-left", "top-right", "bottom-right", "bottom-left")     # of the map, in room.json's anchor order
SOURCE = "LEAPS kit (Wi-Fi)"     # fitted here, so the saved alignment ("leaps..." / "uwb...") is not applied on top
RAW_SOURCE = "leaps-wifi"        # no anchors known: the saved alignment does the work
PORT = 9999
MAX_PACKETS = 500                # per frame
MAX_TAGS = 100
MAX_ANCHORS = 8
TIE_M = 0.15                     # two fits closer than this cannot be told apart by the anchors' shape
MISS_WARN_M = 0.3
SCALE_OK = (0.85, 1.18)
FRESH_S = 3.0
# The real kit pauses for seconds at a time and its readings jump (19 Dec 2026, 45 s of ID0132: 5 readings/s, gaps up to
# 4.2 s, steps up to 1.4 m). So a tag glides to its newest reading and stays put in a gap instead of vanishing. On that
# recording: jitter 30 -> 8 mm per frame, no more jumps, the same distance from the smoothed path.
HOLD_S = 5.0
GLIDE_S = 0.25                   # time constant
GLIDE_MPS = 2.5                  # at most this fast
LOSS_S = 15.0


# ------------------------------------------------------------------ the fit

def _solve(m, v):
    """The 3 x 3 linear system m x = v (Gauss with pivoting); None when singular."""
    a = [list(r) + [b] for r, b in zip(m, v)]
    for i in range(3):
        p = max(range(i, 3), key=lambda r: abs(a[r][i]))
        if abs(a[p][i]) < 1e-9:
            return None
        a[i], a[p] = a[p], a[i]
        for r in range(3):
            if r != i:
                f = a[r][i] / a[i][i]
                a[r] = [x - f * y for x, y in zip(a[r], a[i])]
    return [a[i][3] / a[i][i] for i in range(3)]


def _affine(src, dst):
    """Least squares x' = a x + b y + c, y' = d x + e y + f: ((a, b, c), (d, e, f)), or None."""
    rows = [(x, y, 1.0) for x, y in src]
    m = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    out = [_solve(m, [sum(r[i] * q[k] for r, q in zip(rows, dst)) for i in range(3)]) for k in (0, 1)]
    return None if None in out else (tuple(out[0]), tuple(out[1]))


def apply(t, x: float, y: float) -> tuple[float, float]:
    w = t[2][0] * x + t[2][1] * y + 1.0 if len(t) > 2 else 1.0
    w = w if w > 0.2 else 0.2         # far outside the anchors a bent map runs away: hold it
    return (t[0][0] * x + t[0][1] * y + t[0][2]) / w, (t[1][0] * x + t[1][1] * y + t[1][2]) / w


def _convex(q) -> bool:
    """Is q, in some order of its 4 points, not a triangle with a point inside? (src and dst are then checked as given)"""
    turns = [(q[(i + 1) % 4][0] - q[i][0]) * (q[(i + 2) % 4][1] - q[(i + 1) % 4][1])
             - (q[(i + 1) % 4][1] - q[i][1]) * (q[(i + 2) % 4][0] - q[(i + 1) % 4][0]) for i in range(4)]
    return all(v > 1e-6 for v in turns) or all(v < -1e-6 for v in turns)


def _exact(src, dst, flat):
    """The map that puts all 4 anchors exactly on their places (a plane seen at a slant: straight lines stay straight),
    so a tag at an anchor shows at that anchor. `flat`, the affine fit, when 4 points cannot give one."""
    if len(src) != 4:
        return flat
    mid = [sum(p[k] for p in src) / 4 for k in (0, 1)]
    order = sorted(range(4), key=lambda i: math.atan2(src[i][1] - mid[1], src[i][0] - mid[0]))
    s, d = [src[i] for i in order], [dst[i] for i in order]
    if not _convex(s) or not _convex(d):
        return flat
    rows = []
    for (x, y), (u, v) in zip(s, d):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    for i in range(8):
        p = max(range(i, 8), key=lambda r: abs(rows[r][i]))
        if abs(rows[p][i]) < 1e-9:
            return flat
        rows[i], rows[p] = rows[p], rows[i]
        for r in range(8):
            if r != i:
                f = rows[r][i] / rows[i][i]
                rows[r] = [a - f * b for a, b in zip(rows[r], rows[i])]
    h = [rows[i][8] / rows[i][i] for i in range(8)]
    t = (tuple(h[0:3]), tuple(h[3:6]), (h[6], h[7]))
    return t if all(t[2][0] * x + t[2][1] * y + 1 > 0.2 for x, y in s) else flat


def _shape_error(src, dst) -> float:
    """How far the corners' distances are from the room's (mean, m), without stretching: a 9 m wall is not a 7 m one."""
    k = [abs(math.dist(src[i], src[j]) - math.dist(dst[i], dst[j]))
         for i, j in itertools.combinations(range(len(src)), 2)]
    return sum(k) / len(k)


def fit(anchors: dict, corners, known: dict | None = None) -> dict:
    """The map from the kit to the room. `anchors` {id: (x, y)}: at least 3 (of more than 4, old entries included, the
    four that form the room best); `corners`: the room's 4 anchors, in CORNERS order; `known` {id: corner name}."""
    known = {i: CORNERS.index(c) for i, c in (known or {}).items() if i in anchors}
    if len(anchors) < 3:
        raise ValueError(f"{len(anchors)} of 4 anchors received.")
    found = []
    ids = sorted(anchors)[:MAX_ANCHORS]
    for group in itertools.combinations(ids, min(4, len(ids))):
        if not set(known) <= set(group):
            continue
        src = [anchors[i] for i in group]
        for perm in itertools.permutations(range(4), len(group)):
            if any(perm[group.index(i)] != c for i, c in known.items()):
                continue
            dst = [corners[c] for c in perm]
            t = _affine(src, dst)
            # the kit's y runs up and the room's down: a right fit mirrors (a negative determinant)
            if t is None or t[0][0] * t[1][1] - t[0][1] * t[1][0] > -1e-6:
                continue
            found.append({"t": t, "corner": {i: CORNERS[c] for i, c in zip(group, perm)},
                          "miss": max(math.dist(apply(t, *s), d) for s, d in zip(src, dst)),
                          "shape": _shape_error(src, dst),
                          "turn": math.degrees(math.atan2(t[1][0], t[0][0])) % 360})
    if not found:
        raise ValueError("The anchors are in one line, so they cannot be put in the room's corners.")
    top = min(f["shape"] + f["miss"] for f in found)
    near = [f for f in found if f["shape"] + f["miss"] <= top + TIE_M]
    best = min(near, key=lambda f: min(f["turn"], 360 - f["turn"]))       # cannot tell: the smaller turn
    sx, sy = _scales(best["t"])
    at = {i: corners[CORNERS.index(c)] for i, c in best["corner"].items()}
    best["t"] = _exact([anchors[i] for i in at], list(at.values()), best["t"])
    off = best["miss"] > MISS_WARN_M or not all(SCALE_OK[0] <= s <= SCALE_OK[1] for s in (sx, sy))
    return {**best, "ambiguous": len({tuple(sorted(f["corner"].items())) for f in near}) > 1,
            "scale": (sx, sy), "off": off, "at": at, "placed": False}


def _scales(t) -> tuple[float, float]:
    """Room metres per kit metre along the room's width and depth."""
    a, b, d, e = t[0][0], t[0][1], t[1][0], t[1][1]
    det = abs(a * e - b * d)
    return det / math.hypot(d, e), det / math.hypot(a, b)


def fit_placed(anchors: dict, places: dict) -> dict:
    """The map that puts each anchor where the organizer says it is. `places` {id: (x, y) in the room}, at least 3."""
    ids = sorted(i for i in places if i in anchors)
    if len(ids) < 3:
        raise ValueError(f"{len(ids)} of the {len(places)} placed anchors received.")
    src, dst = [anchors[i] for i in ids], [tuple(places[i]) for i in ids]
    t = _affine(src, dst)
    if t is None or abs(t[0][0] * t[1][1] - t[0][1] * t[1][0]) < 1e-6:
        raise ValueError("The anchors are in one line: place at least three that are not.")
    swapped = t[0][0] * t[1][1] - t[0][1] * t[1][0] > 0      # the order round the room runs the other way
    return {"t": _exact(src, dst, t), "corner": {}, "miss": max(math.dist(apply(t, *s), d) for s, d in zip(src, dst)),
            "shape": _shape_error(src, dst), "scale": _scales(t), "ambiguous": False, "off": False, "swapped": swapped,
            "at": dict(zip(ids, dst)), "placed": True}


# ------------------------------------------------------------------ the input

def _num(*v) -> bool:
    return all(isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a) and abs(a) <= 500
               for a in v)


def read_packet(raw: bytes) -> tuple[list, tuple | None]:
    """(anchors [(id: the last 4 hex digits, as on the kit, label, x, y)], tag (name, x, y, seq) or None) of one packet. Anything else: ([], None)."""
    try:
        m = json.loads(raw)
    except (ValueError, RecursionError):
        return [], None
    if not isinstance(m, dict):
        return [], None
    if m.get("type") == "tag":
        name = str(m.get("label") or m.get("tag_id") or "").strip()[:32]
        return [], (name, float(m["x"]), float(m["y"]), m.get("seq")) if name and _num(m.get("x"), m.get("y")) else None
    if m.get("type") == "anchors" and isinstance(m.get("anchors"), list):
        items = [(a.get("id"), a.get("label"), a) for a in m["anchors"] if isinstance(a, dict)]
    elif m.get("type") == "config" and isinstance(m.get("payload"), dict) and isinstance(m["payload"].get("anchor"), dict):
        items = [(m.get("node_id"), m.get("label"), m["payload"]["anchor"].get("location"))]
    else:
        return [], None
    return [(str(i).lower()[-4:], str(n or i)[:32], float(p["x"]), float(p["y"])) for i, n, p in items
            if i and isinstance(p, dict) and _num(p.get("x"), p.get("y"))], None


def port_setting() -> int | None:
    v = os.environ.get("LOCUSCONNECT_UWB_PORT", "").strip().lower()
    if v in ("off", "0", "no"):
        return None
    return int(v) if v.isdigit() and int(v) < 65536 else PORT


class LiveKit:
    def __init__(self, hub, file: Path, port: int | None = None):
        self.hub, self.file, self.port = hub, file, port
        self.sock: socket.socket | None = None
        self.error: str | None = None
        self._retry = 0.0
        self.anchors: dict[str, tuple[float, float]] = {}
        self.labels: dict[str, str] = {}
        self.sender: str | None = None
        self.tags: dict[str, dict] = {}
        self.glide: dict[str, tuple[float, float]] = {}    # where each tag is shown (room metres)
        self._fed: float | None = None
        self.seqs: deque[tuple[float, int]] = deque(maxlen=4000)      # every packet's number, to see what got lost
        self.times: deque[float] = deque(maxlen=2000)      # arrival of the tag packets, for the rate
        self.fit: dict | None = None
        self.why: str | None = None
        self._key = None
        self.known: dict[str, str] = {}
        self.places: dict[str, dict[str, tuple[float, float]]] = {}      # layout -> anchor id -> where it is (m)
        try:
            d = json.loads(file.read_text(encoding="utf-8"))
            self.known = {str(k): v for k, v in d.get("corner", {}).items() if v in CORNERS}
            self.places = {str(n): {str(i): (float(x), float(y)) for i, (x, y) in p.items()}
                           for n, p in d.get("places", {}).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    # -------------------------------------------------------- the port
    def _open(self) -> None:
        if self.sock is not None or self.port is None or time.monotonic() < self._retry:
            return
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            s.bind(("", self.port))
            s.setblocking(False)
            self.sock, self.error = s, None
        except OSError:
            s.close()
            self.error = f"UDP port {self.port} is used by another program on this computer. Close it."
            self._retry = time.monotonic() + 3.0

    def close(self) -> None:
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def feed(self, now: float) -> None:
        """Before every tick: what arrived since the last one."""
        if self.hub.mode != "realtime":
            self.close()
            return
        self._open()
        if self.sock is None:
            return
        for _ in range(MAX_PACKETS):
            try:
                raw, addr = self.sock.recvfrom(65535)
            except ConnectionResetError:
                continue
            except OSError:              # nothing more waiting
                break
            self._packet(raw, addr[0])
        self._refit()
        t = time.monotonic()
        dt = 0.0 if self._fed is None else min(0.5, t - self._fed)
        self._fed = t
        held = {k: (v["x"], v["y"]) for k, v in self.tags.items() if t - v["at"] <= HOLD_S}
        self.glide = {k: p for k, p in self.glide.items() if k in held}
        if not held:
            return
        if self.fit:
            goal = {k: apply(self.fit["t"], *v) for k, v in held.items()}
            source = SOURCE
        elif "uwb" in self.hub.venue.alignment:
            goal, source = held, RAW_SOURCE
        else:
            return                       # nobody knows where this is in the room
        pos = []
        for k, (gx, gy) in goal.items():
            x, y = self.glide.get(k, (gx, gy))
            d = math.hypot(gx - x, gy - y)
            if d > 1e-9:
                m = min(d * (1.0 - math.exp(-dt / GLIDE_S)), GLIDE_MPS * dt) / d
                x, y = x + (gx - x) * m, y + (gy - y) * m
            self.glide[k] = (x, y)
            pos.append((k, x, y))
        from backend.attendee import IngestMessage
        ok = [{"tag": k, "x": round(x, 3), "y": round(y, 3)} for k, x, y in pos if _num(x, y)]
        if ok:
            self.hub.ingest(IngestMessage(source=source, kind="actual", positions=ok), now)
            if source == SOURCE:         # smoothed here already: the hub's own filter would only add delay
                st = self.hub._st
                for p in ok:
                    if p["tag"] not in st.dragging:
                        st.display.reset(p["tag"], p["x"], p["y"], now)

    def _packet(self, raw: bytes, sender: str) -> None:
        anchors, tag = read_packet(raw)
        m = re.search(rb'"seq":\s*(\d{1,12})\b', raw)
        if m:
            self.seqs.append((time.monotonic(), int(m.group(1))))
        for i, label, x, y in anchors:
            if i in self.anchors or len(self.anchors) < MAX_ANCHORS:
                self.anchors[i], self.labels[i], self.sender = (x, y), label, sender
        if tag is None:
            return
        name, x, y, seq = tag
        old = self.tags.get(name)
        if old is None and len(self.tags) >= MAX_TAGS:
            return
        if old and isinstance(seq, int) and isinstance(old["seq"], int) and 0 <= old["seq"] - seq < 50:
            return                       # arrived twice or out of order
        t = time.monotonic()
        self.tags[name] = {"x": x, "y": y, "seq": seq, "at": t}
        self.times.append(t)
        self.sender = sender

    def _refit(self) -> None:
        corners = [(a[0], a[1]) for a in self.hub.venue.anchors[:4]]
        places = self.places.get(self.hub.layout)
        key = (tuple(sorted(self.anchors.items())), tuple(corners), tuple(sorted(self.known.items())),
               tuple(sorted(places.items())) if places else None)
        if key == self._key:
            return
        self._key = key
        try:
            if places:
                self.fit, self.why = fit_placed(self.anchors, places), None
                return
            if len(corners) < 4:
                raise ValueError("This layout has no four corner anchors.")
            f = fit(self.anchors, corners, self.known)
            if f["off"] and self.known:          # a corner saved for another set-up: start over
                g = fit(self.anchors, corners)
                f = f if g["off"] else g
            self.fit, self.why = f, None
        except ValueError as e:
            self.fit, self.why = None, str(e)

    # -------------------------------------------------------- the organizer's side
    def set_corner(self, anchor: str, corner: str) -> None:
        if anchor not in self.anchors:
            raise ValueError("There is no such anchor in the stream.")
        if corner not in CORNERS:
            raise ValueError("corner must be one of " + ", ".join(CORNERS))
        room = [(a[0], a[1]) for a in self.hub.venue.anchors[:4]]
        if fit(self.anchors, room, {anchor: corner})["off"] and not fit(self.anchors, room)["off"]:
            raise ValueError("That anchor cannot hang there: the long and short walls would be swapped. "
                             "Try the corner diagonally across from the one shown, or check the anchor.")
        self.known = {anchor: corner}    # one anchor settles it; an older choice could contradict it
        self.places.pop(self.hub.layout, None)
        self._refit()
        self._save()

    def set_places(self, places: dict | None) -> None:
        """Where each anchor is in this layout's room (None: back to the corners, found automatically)."""
        if places is None:
            self.places.pop(self.hub.layout, None)
        else:
            v, out = self.hub.venue, {}
            for i, p in places.items():
                if i not in self.anchors:
                    raise ValueError(f"There is no anchor {i} in the stream.")
                if not (isinstance(p, (list, tuple)) and len(p) == 2 and _num(*p)
                        and 0 <= p[0] <= v.width and 0 <= p[1] <= v.depth):
                    raise ValueError(f"{self.labels[i]}: x must be from 0 to {v.width:g} m and y from 0 to {v.depth:g} m.")
                out[i] = (round(float(p[0]), 3), round(float(p[1]), 3))
            fit_placed(self.anchors, out)          # or ValueError
            self.places[self.hub.layout] = out
        self._refit()
        self._save()

    def _save(self) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({"corner": self.known, "places": self.places}), encoding="utf-8")
        except OSError:
            pass                         # works until the next start

    def lost(self) -> float | None:
        """The share of the sender's packets that did not arrive in the last LOSS_S."""
        t = time.monotonic()
        n = [s for at, s in self.seqs if t - at <= LOSS_S]
        if len(n) < 20 or any(b < a - 50 for a, b in zip(n, n[1:])):      # too few, or the sender was restarted
            return None
        return max(0.0, 1.0 - len(set(n)) / (max(n) - min(n) + 1))

    def my_ip(self) -> str | None:
        """This computer's address as the sender sees it (nothing is sent)."""
        if not self.sender:
            return None
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((self.sender, 9))
                return s.getsockname()[0]
            except OSError:
                return None

    def status(self) -> dict:
        t, f = time.monotonic(), self.fit
        fresh = [x for x in self.times if t - x <= FRESH_S]
        r2 = lambda v: round(v, 2)  # noqa: E731
        anchors = []
        for i, (x, y) in sorted(self.anchors.items()):
            at = f["at"].get(i) if f else None
            anchors.append({"id": i, "label": self.labels[i], "kit": [r2(x), r2(y)],
                            "corner": f["corner"].get(i) if f else None, "room": at and [r2(at[0]), r2(at[1])]})
        tags = [{"tag": k, "kit": [r2(v["x"]), r2(v["y"])], "age": r2(t - v["at"]),
                 "room": [r2(c) for c in apply(f["t"], v["x"], v["y"])] if f else None}
                for k, v in sorted(self.tags.items()) if t - v["at"] <= 30]
        return {"enabled": self.port is not None, "port": self.port, "listening": self.sock is not None,
                "error": self.error, "sender": self.sender, "receiving": bool(fresh),
                "lost": (lambda v: None if v is None else round(v, 3))(self.lost()), "my_ip": self.my_ip(),
                "hz": round(len(fresh) / FRESH_S, 1), "anchors": anchors, "tags": tags, "corners": list(CORNERS),
                "why": self.why, "fit": f and {"scale": [round(s, 3) for s in f["scale"]], "miss_m": r2(f["miss"]),
                                               "ambiguous": f["ambiguous"], "off": f["off"], "placed": f["placed"],
                                               "swapped": f.get("swapped", False), "differs_m": r2(f["shape"])}}
