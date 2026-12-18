"""Per-mode attendee data: append-only JSONL files plus a photos/ folder.

One ModeStore per mode directory (data/attendee/simulation, data/attendee/realtime). Files are only
appended to by this single process (one uvicorn worker), and read once at start-up; after that the
in-memory copy is the source of truth for reads.
"""
from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import asdict, replace
from pathlib import Path

from backend.presence import Visit

_FILES = ("visits.jsonl", "reviews.jsonl", "photos.jsonl", "hidden.jsonl")
_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _new_id() -> str:
    return uuid.uuid4().hex


_REVIEW_KEYS = {"id", "tag", "kind", "booth_id", "stars", "text", "t"}
_PHOTO_KEYS = {"id", "tag", "kind", "booth_id", "t"}


class ModeStore:
    def __init__(self, dir: Path):
        self.dir = Path(dir)
        self._load()

    # ---------- files ----------
    def _path(self, name: str) -> Path:
        return self.dir / name

    @property
    def photos_dir(self) -> Path:
        return self.dir / "photos"

    def _append(self, name: str, record: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self._path(name), "a", encoding="utf-8") as f:
            f.write(json.dumps(record, separators=(",", ":")) + "\n")

    def _read(self, name: str) -> list[dict]:
        p = self._path(name)
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # torn line after a crash
            if isinstance(rec, dict):
                out.append(rec)
        return out

    def _load(self) -> None:
        self._visits: dict[tuple[str, str, float], Visit] = {}
        self._counts: dict[str, int] = {}                   # booth -> visits, kept as visits come in: the full
        self._kinds: dict[tuple[str, str], tuple[float, str]] = {}   # frame reads these, never every visit
        self._by_tag: dict[str, list[tuple[str, str, float]]] = {}     # tag -> its visit keys (the phone's My visits)
        for r in self._read("visits.jsonl"):
            try:
                v = Visit(str(r["tag"]), str(r["kind"]), str(r["booth_id"]), float(r["start"]),
                          None if r.get("end") is None else float(r["end"]))
            except (KeyError, TypeError, ValueError):
                continue
            self._index(v)
        # a record missing a key the snapshot reads would make every frame raise: skip it like a torn line
        self._reviews = [r for r in self._read("reviews.jsonl") if _REVIEW_KEYS <= r.keys()]
        self._photos = [r for r in self._read("photos.jsonl") if _PHOTO_KEYS <= r.keys()]
        self._hidden = {str(r["id"]) for r in self._read("hidden.jsonl") if "id" in r}

    # ---------- visits ----------
    def add_visit(self, visit: Visit) -> None:
        """Record a visit; calling it again for the same (tag, booth, start) updates it (e.g. its end)."""
        v = replace(visit)
        self._index(v)
        self._append("visits.jsonl", asdict(v))

    def _index(self, v: Visit) -> None:
        key = (v.tag, v.booth_id, v.start)
        if key not in self._visits:
            self._by_tag.setdefault(v.tag, []).append(key)
            self._counts[v.booth_id] = self._counts.get(v.booth_id, 0) + 1
            self._kinds[(v.tag, v.booth_id)] = (v.start, v.kind)    # the newest visit of this tag to this booth
        elif self._kinds.get((v.tag, v.booth_id), (None,))[0] == v.start:
            self._kinds[(v.tag, v.booth_id)] = (v.start, v.kind)
        self._visits[key] = v

    def visit_counts(self) -> dict[str, int]:
        """Visits per booth (a copy). A long-used demo stores tens of thousands of visits; copying them all twice a
        second to count them stalled the Live demo stream by 100-250 ms."""
        return dict(self._counts)

    def visits_of(self, tag: str, since: float | None = None) -> list[dict]:
        """This tag's visits (booth_id, start, end), oldest first; with since, those that started at or after it."""
        out = [self._visits[k] for k in self._by_tag.get(tag, ())]
        out = [v for v in out if since is None or v.start >= since]
        out.sort(key=lambda v: v.start)
        return [{"booth_id": v.booth_id, "start": v.start, "end": v.end} for v in out]

    def visit_kind(self, tag: str, booth_id: str) -> str | None:
        """The kind of this tag's newest visit to this booth, or None if it never visited."""
        k = self._kinds.get((tag, booth_id))
        return None if k is None else k[1]

    def visits(self) -> list[Visit]:
        return [replace(v) for v in self._visits.values()]

    # ---------- reviews and photos ----------
    def add_review(self, tag: str, kind: str, booth_id: str, stars: int, text: str, t: float) -> dict:
        rec = {"type": "review", "id": _new_id(), "tag": tag, "kind": kind, "booth_id": booth_id,
               "stars": int(stars), "text": text, "t": float(t)}
        self._append("reviews.jsonl", rec)
        self._reviews.append(rec)
        return dict(rec)

    def add_photo(self, tag: str, kind: str, booth_id: str, jpeg: bytes, t: float) -> dict:
        rec = {"type": "photo", "id": _new_id(), "tag": tag, "kind": kind, "booth_id": booth_id,
               "t": float(t), "bytes": len(jpeg)}
        self.photos_dir.mkdir(parents=True, exist_ok=True)
        (self.photos_dir / f"{rec['id']}.jpg").write_bytes(jpeg)
        self._append("photos.jsonl", rec)
        self._photos.append(rec)
        return dict(rec)

    def reviews(self, include_hidden: bool = False) -> list[dict]:
        return [dict(r) for r in self._reviews if include_hidden or r["id"] not in self._hidden]

    def photos(self, include_hidden: bool = False) -> list[dict]:
        return [dict(r) for r in self._photos if include_hidden or r["id"] not in self._hidden]

    def photo_path(self, id: str) -> Path | None:
        """The stored JPEG for a photo id, or None (unknown id, or not a well-formed id)."""
        if not isinstance(id, str) or not _ID_RE.match(id):
            return None
        p = self.photos_dir / f"{id}.jpg"
        return p if p.is_file() else None

    def hide(self, item_id: str) -> None:
        self._append("hidden.jsonl", {"id": item_id})
        self._hidden.add(item_id)

    def is_hidden(self, item_id: str) -> bool:
        return item_id in self._hidden

    # ---------- reset ----------
    def clear(self) -> None:
        """Delete this mode's files and photos (only this mode's directory is touched)."""
        for name in _FILES:
            self._path(name).unlink(missing_ok=True)
        if self.photos_dir.exists():
            shutil.rmtree(self.photos_dir)
        self._load()
