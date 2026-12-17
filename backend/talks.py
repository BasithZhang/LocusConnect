"""The Startup Alley talk timetable (booths.json "schedule"): the one source of truth for the "Now speaking" panel and
for the pitch listeners of the live crowd.

A talk has a start and an end ("HH:MM", event-day clock) and scripted demo captions per language (not live speech).
The Simulation plays the day faster than real time: `SIM_CLOCK_SPEED` event-clock seconds pass per simulated second,
starting at the first talk. At 4x a 16-minute talk is 4 simulated minutes and a 20-minute slot is 5, the old rhythm
of one talk every 5 minutes. Real-time uses the computer's own clock (speed 1).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SIM_CLOCK_SPEED = 4.0
LANGUAGES = ("en", "zh", "id")
LANGUAGE_NAMES = {"en": "English", "zh": "中文", "id": "Bahasa Indonesia"}
PITCH_MIN_LEFT_S = 45.0      # a listener arriving with less than this (simulated seconds) of a talk left waits for the next
PITCH_WAIT_S = 180.0         # ... but only when that talk starts within this; otherwise the booth is an ordinary stop
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def minutes(text: str) -> int:
    m = _HHMM.match(text) if isinstance(text, str) else None
    if not m:
        raise ValueError(f"time must be HH:MM, got {text!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


@dataclass(frozen=True)
class Talk:
    start: int                      # minutes since midnight
    end: int
    speaker: str
    startup: str
    title: str
    captions: dict                  # language -> tuple of caption lines


def parse_schedule(booth_id: str, raw) -> tuple[Talk, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"booth {booth_id}: schedule must be a list")
    talks, last = [], -1
    for i, s in enumerate(raw):
        where = f"booth {booth_id}: schedule[{i}]"
        try:
            start, end = minutes(s["start"]), minutes(s["end"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{where}: {error}") from error
        if end <= start or start < last:
            raise ValueError(f"{where}: talks must be in order, each ending after it starts")
        last = end
        caps = s.get("captions") or {}
        for lang in LANGUAGES:
            lines = caps.get(lang)
            if not isinstance(lines, list) or not lines or not all(isinstance(x, str) and x for x in lines):
                raise ValueError(f"{where}: captions.{lang} must be a list of lines")
        talks.append(Talk(start, end, str(s["speaker"]), str(s["startup"]), str(s["title"]),
                          {lang: tuple(caps[lang]) for lang in LANGUAGES}))
    return tuple(talks)


def schedule_json(talks) -> list[dict]:
    hh = lambda m: f"{m // 60:02d}:{m % 60:02d}"  # noqa: E731
    return [{"start": hh(t.start), "end": hh(t.end), "speaker": t.speaker, "startup": t.startup, "title": t.title,
             "captions": {k: list(v) for k, v in t.captions.items()}} for t in talks]


class Timetable:
    """Talks on the event-day clock, seen from simulated seconds since the start of the run."""

    def __init__(self, talks, speed: float = SIM_CLOCK_SPEED):
        self.talks = tuple(talks)
        self.speed = float(speed)
        self.day_start_s = self.talks[0].start * 60.0 if self.talks else 0.0

    def __bool__(self) -> bool:
        return bool(self.talks)

    def day_s(self, sim_s: float) -> float:
        """Event-day clock (seconds since midnight) at `sim_s` simulated seconds into the run."""
        return self.day_start_s + sim_s * self.speed

    def sim_s(self, day_s: float) -> float:
        return (day_s - self.day_start_s) / self.speed

    def talk_end(self, sim_s: float) -> float | None:
        """Simulated second at which the talk a listener arriving at `sim_s` stays for ends; None when there is no talk
        on now or soon (the booth is then an ordinary stop). A talk nearly over means the next one, if it is near."""
        d = self.day_s(sim_s)
        for k, t in enumerate(self.talks):
            if d >= t.end * 60.0:
                continue
            if d >= t.start * 60.0:
                if (t.end * 60.0 - d) / self.speed >= PITCH_MIN_LEFT_S:
                    return self.sim_s(t.end * 60.0)
                nxt = self.talks[k + 1] if k + 1 < len(self.talks) else None
                if nxt is not None and (nxt.start * 60.0 - d) / self.speed <= PITCH_WAIT_S:
                    return self.sim_s(nxt.end * 60.0)
                return None
            if (t.start * 60.0 - d) / self.speed <= PITCH_WAIT_S:
                return self.sim_s(t.end * 60.0)
            return None
        return None


def timetable_of(venue, booth_id: str = "startup") -> Timetable | None:
    for b in venue.booths:
        if b.id == booth_id and b.schedule:
            return Timetable(b.schedule)
    return None
