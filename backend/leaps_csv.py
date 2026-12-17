"""LEAPS / Qorvo tag-stream CSV (the UWB kit's MQTT location frames saved as CSV): parse and validate.

Columns (header row, any order): seq, received_at, network_id, tag_id, label, x, y, z, quality, hz,
device_timestamp_us, topic. Only tag_id, x and y are required; the time is device_timestamp_us (microseconds) when
present, else received_at (HH:MM:SS.mmm, counted forward past midnight). Frames come back sorted by time, t in seconds
from the first frame. x and y are the kit's own frame (unknown origin): backend/alignment.py maps them onto the room.

A file is refused when it is larger than MAX_BYTES, has more than MAX_ROWS rows, lacks a needed column, has a tag id
that is not 1-32 characters of letters, digits, _ or -, or has more than BAD_SHARE of unusable rows (non-numeric, not
finite, |x| or |y| over 50 m). A few unusable rows are skipped.
"""
from __future__ import annotations

import csv
import io
import math
import re
from typing import NamedTuple

MAX_BYTES = 2_000_000
MAX_ROWS = 50_000
MAX_TAGS = 16
BAD_SHARE = 0.2
LIMIT_M = 50.0            # the ingest's own bound on x and y
TAG_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


class LeapsFrame(NamedTuple):
    t: float      # seconds from the first frame
    tag: str
    x: float
    y: float
    z: float | None


def _clock_s(text: str) -> float:
    h, m, s = text.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _num(text) -> float:
    v = float(text)
    if not math.isfinite(v):
        raise ValueError
    return v


def parse(data: bytes | str) -> list[LeapsFrame]:
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_BYTES:
            raise ValueError(f"The file is too large (over {MAX_BYTES // 1_000_000} MB).")
        try:
            data = bytes(data).decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError("The file is not UTF-8 text.") from error
    if len(data) > MAX_BYTES:
        raise ValueError(f"The file is too large (over {MAX_BYTES // 1_000_000} MB).")
    data = data.lstrip("﻿")
    if not data.strip():
        raise ValueError("The file is empty.")
    reader = csv.DictReader(io.StringIO(data))
    cols = {c.strip() for c in (reader.fieldnames or []) if c}
    missing = [c for c in ("tag_id", "x", "y") if c not in cols]
    if missing or not ({"device_timestamp_us", "received_at"} & cols):
        need = missing or ["device_timestamp_us or received_at"]
        raise ValueError(f"Not a LEAPS tag stream: missing column {', '.join(need)}.")
    use_device = "device_timestamp_us" in cols
    raw: list[tuple[float, str, float, float, float | None]] = []
    bad = total = 0
    prev_clock = None
    day = 0.0
    for r in reader:
        total += 1
        if total > MAX_ROWS:
            raise ValueError(f"Too many rows (over {MAX_ROWS}).")
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items() if k is not None}
        tag = r.get("tag_id", "")
        if not TAG_RE.match(tag):
            raise ValueError("A tag id must be 1-32 letters, digits, _ or -.")
        try:
            x, y = _num(r["x"]), _num(r["y"])
            if abs(x) > LIMIT_M or abs(y) > LIMIT_M:
                raise ValueError
            z = None
            if r.get("z"):
                z = _num(r["z"])
            if use_device and r.get("device_timestamp_us"):
                t = int(r["device_timestamp_us"]) / 1e6
            else:
                c = _clock_s(r["received_at"])
                if prev_clock is not None and c + 43200 < prev_clock:
                    day += 86400.0            # past midnight
                prev_clock = c
                t = c + day
        except (ValueError, KeyError, TypeError):
            bad += 1
            continue
        raw.append((t, tag, x, y, z))
    if total == 0:
        raise ValueError("The file has a header but no rows.")
    if not raw:
        raise ValueError("The file has no usable rows.")
    if bad > BAD_SHARE * total:
        raise ValueError(f"{bad} of {total} rows are unusable (not numbers, or over 50 m).")
    raw.sort(key=lambda f: f[0])
    t0 = raw[0][0]
    frames = [LeapsFrame(round(t - t0, 6), tag, x, y, z) for t, tag, x, y, z in raw]
    if len(tags_of(frames)) > MAX_TAGS:
        raise ValueError(f"More than {MAX_TAGS} tags.")
    if duration(frames) > 6 * 3600:
        raise ValueError("The recording is longer than 6 hours: check the timestamps.")
    return frames


def tags_of(frames: list[LeapsFrame]) -> list[str]:
    return sorted({f.tag for f in frames})


def duration(frames: list[LeapsFrame]) -> float:
    return frames[-1].t - frames[0].t if frames else 0.0
