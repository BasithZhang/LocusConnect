"""Live demo recordings: record the Live demo (Simulation or Real-time, LEAPS CSV replays included) and save it as a
Venue replay run, so it plays, scrubs and is analysed in Venue replay like a large-scale run.

While recording, every hub frame adds:
  * the estimated positions (each tag's newest position, once per new measurement) as readings, stamped with the
    hub's clock: simulated time in Simulation (so a x5 run records event time), the computer's time in Real-time;
  * in Simulation, the exact positions with each person's intention and group (Real-time has none: measured only);
  * changes of the UWB noise setting and the fast-forward speed.

Files go to recordings/.partial/<id>/ while recording and become recordings/<name>/ on Stop, in the format of
data/venues/<run>/ (backend/venue.py reads both): meta.json, map.json (the room's rectangles as polygons, y flipped so
the replay looks like the Live demo's map), readings.bin, truth.bin, truth_zones.bin, coverage.bin, booths.json.
Recording stops by itself at MAX_EVENT_S of event time or MAX_BYTES on disk, when the mode or the layout changes;
it then waits for a name. recordings/ is git-ignored and never under data/. Standard library only.
"""
from __future__ import annotations

import json
import shutil
import struct
import uuid
from array import array
from datetime import datetime, timezone
from pathlib import Path

from backend import venue as venue_mod
from backend.crowd_rules import INTENTIONS

MAX_EVENT_S = 60 * 60.0          # a recording stops by itself after an hour of event time ...
MAX_BYTES = 200 * 1024 * 1024    # ... or 200 MB on disk
DT = 0.25                        # exact positions are resampled to one frame per DT seconds (Venue replay's truth)
LOCATION = "Live demo recording"
READING = struct.Struct("<ffIff")      # arrival_t, t, tag, x, y
TRUTH_HEAD = struct.Struct("<fI")      # partial file only: frame time, count
TRUTH_ROW = struct.Struct("<Iff")
NO_INTENT_NOTE = ("A Real-time recording has measured positions only, with no intentions, so what each kind of "
                  "visitor got is left out.")


class RecordingError(Exception):
    """Refused (HTTP 409): nothing is recording, already recording, nothing recorded or the name is taken."""


def valid_name(name) -> str:
    if not isinstance(name, str) or not venue_mod.REC_NAME_RE.match(name):
        raise ValueError("Name the recording with a-z, 0-9, _ and - only (1-64 characters).")
    return name


def recording_dir(name: str) -> Path:
    root = venue_mod.recordings_dir().resolve()
    d = (root / valid_name(name)).resolve()
    if d.parent != root:                      # belt and braces: the name pattern already rules this out
        raise ValueError("Bad recording name.")
    return d


def _rect(r, depth):
    """A Rect (y down, as the Live demo draws it) as a closed ring in Venue replay's metres (y up)."""
    x0, y0, x1, y1 = r.x0, depth - r.y1, r.x1, depth - r.y0
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def venue_map(venue) -> dict:
    """The classroom (or a saved layout) as Venue replay geometry: rectangles become polygons."""
    W, D = float(venue.width), float(venue.depth)
    room = [[0.0, 0.0], [W, 0.0], [W, D], [0.0, D], [0.0, 0.0]]
    obstacles = [_rect(o, D) for o in venue.obstacles]
    tables = [_rect(b.table, D) for b in venue.booths]
    zones = []
    for b in venue.booths:
        a = b.area
        zones.append({"id": b.id, "name": b.name, "area_m2": round((a.x1 - a.x0) * (a.y1 - a.y0), 2),
                      "rings": [{"outer": _rect(a, D), "holes": []}], "local": ""})
    zones.append({"id": "room", "name": "Rest of the room", "area_m2": round(W * D, 2),
                  "rings": [{"outer": room, "holes": []}], "local": ""})
    layout = [{"id": b.id, "type": "booth", "part": "footprint", "name": b.name,
               "rings": [{"outer": t, "holes": []}]} for b, t in zip(venue.booths, tables)]
    for i, dr in enumerate(venue.doors):
        x0, y0, x1, y1 = dr.segment
        nx, ny = dr.normal
        pts = [(x0, y0), (x1, y1), (x1 + 0.5 * nx, y1 + 0.5 * ny), (x0 + 0.5 * nx, y0 + 0.5 * ny)]
        ring = [[x, D - y] for x, y in pts + pts[:1]]
        kind = {"both": "entrance", "entrance": "entrance", "exit": "exit"}[dr.role]
        layout.append({"id": "door" if i == 0 else f"door{i + 1}", "type": kind, "part": "footprint",
                       "name": "Door" if len(venue.doors) == 1 else f"Door {i + 1}",
                       "rings": [{"outer": ring, "holes": []}]})
    return {
        "bounds": [0.0, 0.0, W, D],
        "walkable": [{"outer": room, "holes": obstacles}],
        "buildings": [{"outer": o, "holes": []} for o in obstacles],
        "zones": zones,
        "layout": layout,
        "anchors": [{"id": f"A{i + 1}", "x": float(a[0]), "y": D - float(a[1]), "h": float(a[2]) if len(a) > 2 else 2.5,
                     "range": 15.0} for i, a in enumerate(venue.anchors)],
        "coverage": {"cell_m": 1.0, "xs": [], "ys": []}, "basemaps": [], "basemap": None, "landmarks": [],
    }


def _zone_index(zones):
    boxes = []
    for z in zones:
        ring = z["rings"][0]["outer"]
        boxes.append((ring[0][0], ring[0][1], ring[2][0], ring[2][1]))

    def of(x, y):
        for k, (x0, y0, x1, y1) in enumerate(boxes):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return k
        return -1
    return of


class Recorder:
    """One recording at a time, fed by DemoStream.frame (capture after every hub tick)."""

    def __init__(self, hub):
        self.hub = hub
        self.state = "idle"            # idle | recording | full (stopped by itself; waits for a name)
        self.reason = ""
        self._dir: Path | None = None
        self._clean_partials()

    # ------------------------------------------------------------ control

    @staticmethod
    def _partial_root() -> Path:
        return venue_mod.recordings_dir() / ".partial"

    def _clean_partials(self) -> None:
        """Leftovers of a recording that was never named (the server stopped): removed at start."""
        root = self._partial_root()
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)

    def start(self, now: float) -> dict:
        if self.state != "idle":
            raise RecordingError("Already recording. Stop it first.")
        hub = self.hub
        self._dir = self._partial_root() / uuid.uuid4().hex
        self._dir.mkdir(parents=True)
        self._readings = open(self._dir / "readings.bin", "wb")
        self._truth = open(self._dir / "truth_raw.bin", "wb")
        self.mode, self.layout, self.venue = hub.mode, hub.layout, hub.venue
        self.depth = float(hub.venue.depth)
        self.t0 = now
        self.t = 0.0
        self.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.bytes = 0
        self.n_readings = 0
        self.frames = 0
        self.max_people = 0
        self.tags: dict[str, int] = {}
        self.intent: dict[int, str] = {}
        self.group: dict[int, str] = {}
        self._seen: dict[str, float] = {}
        self._last_arrival = 0.0
        self.noise = [[0.0, bool(hub.noise)]]
        self.speed = [[0.0, int(hub.speed)]]
        self.state, self.reason = "recording", ""
        return self.status()

    def status(self, now: float | None = None) -> dict:
        out = {"state": self.state, "reason": self.reason}
        if self.state != "idle":
            out.update(mode=self.mode, elapsed=round(self.t, 2), bytes=self.bytes, people=len(self.tags),
                       max_s=MAX_EVENT_S, max_bytes=MAX_BYTES)
        return out

    def _halt(self, reason: str) -> None:
        self.state, self.reason = "full", reason
        self._close_files()

    def _close_files(self) -> None:
        for f in (getattr(self, "_readings", None), getattr(self, "_truth", None)):
            if f is not None and not f.closed:
                f.close()

    def discard(self) -> None:
        if self.state == "idle":
            raise RecordingError("Nothing is recording.")
        self._close_files()
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
        self._dir, self.state, self.reason = None, "idle", ""

    # ------------------------------------------------------------ every frame

    def _index(self, tag: str) -> int:
        k = self.tags.get(tag)
        if k is None:
            k = self.tags[tag] = len(self.tags)
        return k

    def capture(self, now: float) -> None:
        if self.state != "recording":
            return
        hub = self.hub
        if hub.mode != self.mode:
            self._halt("The mode changed, so the recording stopped. Name it to keep it.")
            return
        if hub.venue is not self.venue:
            self._halt("The layout changed, so the recording stopped. Name it to keep it.")
            return
        t = max(self.t, now - self.t0)
        if t > MAX_EVENT_S + 1e-9:
            self._halt(f"The recording reached its limit of {MAX_EVENT_S / 60:g} min of event time and stopped. "
                       "Name it to keep it.")
            return
        self.t = t
        D = self.depth
        st = hub._st
        rows = []
        for tag, r in st.latest.items():
            if not hub._fresh(r, now) or self._seen.get(tag) == r.t:
                continue
            self._seen[tag] = r.t
            arrival = max(self._last_arrival, min(t, r.arrival - self.t0))
            rows.append((arrival, min(arrival, r.t - self.t0), self._index(tag), r.x, D - r.y))
        rows.sort()
        if rows:
            self._last_arrival = rows[-1][0]
            self._readings.write(b"".join(READING.pack(*row) for row in rows))
            self.n_readings += len(rows)
            self.bytes += READING.size * len(rows)
        if self.mode == "simulation":
            truth = []
            for tag, r in st.truth.items():
                if not hub._fresh(r, now):
                    continue
                k = self._index(tag)
                if r.intent and k not in self.intent:
                    self.intent[k] = r.intent
                if r.group and k not in self.group:
                    self.group[k] = r.group
                truth.append(TRUTH_ROW.pack(k, r.x, D - r.y))
            self._truth.write(TRUTH_HEAD.pack(t, len(truth)) + b"".join(truth))
            self.bytes += TRUTH_HEAD.size + TRUTH_ROW.size * len(truth)
            self.max_people = max(self.max_people, len(truth))
        self.frames += 1
        if bool(hub.noise) != self.noise[-1][1]:
            self.noise.append([round(t, 2), bool(hub.noise)])
        if int(hub.speed) != self.speed[-1][1]:
            self.speed.append([round(t, 2), int(hub.speed)])
        if self.bytes >= MAX_BYTES:
            self._halt(f"The recording reached its limit of {MAX_BYTES / 1024 / 1024:g} MB and stopped. "
                       "Name it to keep it.")

    # ------------------------------------------------------------ stop: write the run

    def stop(self, name: str) -> dict:
        valid_name(name)
        if self.state == "idle":
            raise RecordingError("Nothing is recording.")
        dest = recording_dir(name)
        if dest.exists():
            raise RecordingError(f"A recording named {name} already exists. Choose another name.")
        if self.frames == 0:
            raise RecordingError("Nothing was recorded yet. Wait a moment, or discard it.")
        self._close_files()
        d = self._dir
        mp = venue_map(self.venue)
        zone_of = _zone_index(mp["zones"])
        nz = len(mp["zones"])
        duration = round(self.t, 3)
        n_times = int(duration / DT + 1e-9) + 1
        has_truth = self.mode == "simulation"
        truth, zone_counts = bytearray(), array("H")
        raw = (d / "truth_raw.bin").read_bytes() if has_truth else b""
        frames, off = [], 0
        while off < len(raw):                      # (time, offset of rows, count)
            ft, n = TRUTH_HEAD.unpack_from(raw, off)
            frames.append((ft, off + TRUTH_HEAD.size, n))
            off += TRUTH_HEAD.size + TRUTH_ROW.size * n
        j = -1
        for i in range(n_times):
            g = i * DT
            while j + 1 < len(frames) and frames[j + 1][0] <= g + 1e-6:
                j += 1
            counts = [0] * nz
            if j >= 0:
                _, o, n = frames[j]
                truth += struct.pack("<I", n) + raw[o:o + TRUTH_ROW.size * n]
                for k, x, y in TRUTH_ROW.iter_unpack(raw[o:o + TRUTH_ROW.size * n]):
                    z = zone_of(x, y)
                    if z >= 0:
                        counts[z] += 1
            else:
                truth += struct.pack("<I", 0)
            zone_counts.extend(counts)
        tag_ids = [None] * len(self.tags)
        for tag, k in self.tags.items():
            tag_ids[k] = tag
        mode_label = "Simulation" if has_truth else "Real-time"
        people = self.max_people if has_truth else len(self.tags)
        meta = {
            "schema_version": 1, "run": venue_mod.REC_PREFIX + name, "title": f"{name} (Live demo, {mode_label})",
            "venue": self.venue.name, "location": LOCATION, "behaviour": name, "crowd_size": mode_label,
            "people": people, "tags": len(self.tags), "duration_s": duration, "sample_interval_s": DT,
            "times": n_times, "readings": self.n_readings, "zones": nz, "tag_ids": tag_ids,
            "anchors": len(mp["anchors"]), "default_threshold": 1.5, "min_alert_area_m2": 0.0,
            "description": (f"Recorded in the Live demo ({mode_label}) on {self.started_at}, "
                            f"{self.venue.name}, {duration / 60:.1f} min of event time."
                            + ("" if has_truth else " Measured positions only.")),
            "source": "Live demo recording (backend/recordings.py)",
            "has_truth": has_truth,
            "recording": {"name": name, "mode": self.mode, "layout": self.layout, "recorded_at": self.started_at,
                          "noise": self.noise, "speed": self.speed, "has_truth": has_truth, "flip_y": True,
                          "room": {"width": float(self.venue.width), "depth": float(self.venue.depth)}},
        }
        if has_truth and self.intent:
            meta["personas"] = [self.intent.get(k) for k in range(len(tag_ids))]
            meta["persona_labels"] = {k: v["label"] for k, v in INTENTIONS.items()}
            meta["groups"] = [self.group.get(k) for k in range(len(tag_ids))]
        elif not has_truth:
            meta["personas_note"] = NO_INTENT_NOTE
        (d / "truth.bin").write_bytes(bytes(truth))
        (d / "truth_zones.bin").write_bytes(zone_counts.tobytes())
        (d / "coverage.bin").write_bytes(b"")
        (d / "booths.json").write_text(json.dumps({"booths": {b.id: {"name": b.name} for b in self.venue.booths}}),
                                       encoding="utf-8")
        (d / "map.json").write_text(json.dumps(mp), encoding="utf-8")
        (d / "truth_raw.bin").unlink(missing_ok=True)
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")      # last: the run is complete
        dest.parent.mkdir(parents=True, exist_ok=True)
        d.rename(dest)
        venue_mod.forget_run(meta["run"])
        self._dir, self.state, self.reason = None, "idle", ""
        return {"id": meta["run"], "name": name, "mode": self.mode, "duration_s": duration, "people": people}


# ------------------------------------------------------------------ saved recordings

def list_recordings() -> list[dict]:
    out = []
    for name in venue_mod.recording_names():
        d = venue_mod.recordings_dir() / name
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rec = meta.get("recording") or {}
        out.append({"id": venue_mod.REC_PREFIX + name, "name": name, "mode": rec.get("mode"),
                    "recorded_at": rec.get("recorded_at"), "duration_s": meta.get("duration_s"),
                    "people": meta.get("people"), "layout": rec.get("layout"),
                    "bytes": sum(p.stat().st_size for p in d.iterdir() if p.is_file())})
    return out


def delete_recording(name: str) -> None:
    d = recording_dir(name)
    if not (d / "meta.json").exists():
        raise FileNotFoundError(name)
    shutil.rmtree(d)
    venue_mod.forget_run(venue_mod.REC_PREFIX + name)
