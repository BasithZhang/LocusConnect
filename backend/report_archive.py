"""Report JSON on disk, per mode and event: <attendee root>/<mode>/events/<event_id>/{event,booth-<id>,person-<hash>}.json.

Ids and names are checked against strict patterns before any path is built, so nothing from a URL can reach outside
the archive folder. Person files are named by a hash of the tag, never the tag itself. Writes are atomic.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

EVENT_ID_RE = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")
BOOTH_ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
NAME_RE = re.compile(r"^(event|booth-[a-z0-9_-]{1,64}|person-[0-9a-f]{16})$")
MODES = ("simulation", "realtime")


def person_key(tag: str) -> str:
    return "person-" + hashlib.sha256(tag.encode("utf-8")).hexdigest()[:16]


class ReportArchive:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._reserved: dict[str, set[str]] = {}   # ids handed out here whose folders do not exist yet

    def _events_dir(self, mode: str) -> Path:
        return self.root / mode / "events"

    def _dir(self, mode: str, event_id: str) -> Path | None:
        if mode not in MODES or not isinstance(event_id, str) or not EVENT_ID_RE.match(event_id):
            return None
        return self._events_dir(mode) / event_id

    def new_event_id(self, mode: str, started: float) -> str:
        base = time.strftime("%Y%m%d-%H%M%S", time.localtime(started))
        eid, n = base, 1
        while (self._events_dir(mode) / eid).exists() or eid in self._reserved.get(mode, set()):
            n += 1
            eid = f"{base}-{n}"
        self._reserved.setdefault(mode, set()).add(eid)
        return eid

    def write(self, mode: str, event_id: str, name: str, data: dict) -> None:
        d = self._dir(mode, event_id)
        if d is None or not NAME_RE.match(name):
            raise ValueError("bad report id or name")
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, d / f"{name}.json")
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def read(self, mode: str, event_id: str, name: str) -> dict | None:
        d = self._dir(mode, event_id)
        if d is None or not isinstance(name, str) or not NAME_RE.match(name):
            return None
        p = d / f"{name}.json"
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def names(self, mode: str, event_id: str) -> list[str]:
        d = self._dir(mode, event_id)
        if d is None or not d.is_dir():
            return []
        return sorted(p.stem for p in d.glob("*.json") if NAME_RE.match(p.stem))

    def events(self, mode: str) -> list[dict]:
        root = self._events_dir(mode) if mode in MODES else None
        if root is None or not root.is_dir():
            return []
        out = []
        for d in root.iterdir():
            if not d.is_dir() or not EVENT_ID_RE.match(d.name):
                continue
            ev = self.read(mode, d.name, "event")
            if ev is None:
                continue
            m = ev.get("meta", {})
            out.append({"id": d.name, "started": m.get("started"), "ended": m.get("ended"),
                        "ended_by": m.get("ended_by"), "people": ev.get("attendance", {}).get("total_visitors", 0)})
        out.sort(key=lambda e: (e["started"] or 0, e["id"]), reverse=True)
        return out

    def prune(self, mode: str, keep: int = 5, protect: str | None = None) -> None:
        """Keep the newest `keep` ended events. Orphan folders (personal summaries but no event.json: the server
        stopped before End event) are removed too, except ids handed out by this archive, i.e. live events."""
        doomed = [e["id"] for e in self.events(mode)[keep:]]
        root = self._events_dir(mode) if mode in MODES else None
        if root is not None and root.is_dir():
            live = self._reserved.get(mode, set())
            doomed += [d.name for d in root.iterdir() if d.is_dir() and EVENT_ID_RE.match(d.name)
                       and not (d / "event.json").exists() and d.name not in live]
        for eid in doomed:
            if eid != protect:
                d = self._dir(mode, eid)
                if d is not None:
                    shutil.rmtree(d, ignore_errors=True)
