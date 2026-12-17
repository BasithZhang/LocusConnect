"""The Startup Alley talk schedule (booths.json): content rules, one timetable for the panel and the crowd."""
import pytest

from backend import crowd_rules as cr
from backend.demo_venue import load_venue
from backend.talks import LANGUAGES, SIM_CLOCK_SPEED, Timetable, minutes, parse_schedule, schedule_json, timetable_of


def talk(start, end):
    cap = {k: ["line"] for k in LANGUAGES}
    return {"start": start, "end": end, "speaker": "S", "startup": "U", "title": "T", "captions": cap}


def startup():
    return next(b for b in load_venue().booths if b.id == "startup")


def test_every_booth_has_team_highlights_and_tags():
    for b in load_venue().booths:
        assert b.team and 2 <= len(b.highlights) <= 4 and b.tags, b.id


def test_schedule_is_a_full_day_of_short_slots_with_captions_in_three_languages():
    talks = startup().schedule
    assert len(talks) >= 12
    for t in talks:
        assert 15 <= t.end - t.start <= 20, (t.start, t.end)
        for lang in LANGUAGES:
            assert 6 <= len(t.captions[lang]) <= 10, (t.title, lang)
    assert talks[0].start <= 10 * 60 and talks[-1].end >= 15 * 60
    assert all(a.end <= b.start for a, b in zip(talks, talks[1:]))
    assert "zh" in talks[0].captions and any("\u4e00" <= ch <= "\u9fff" for ch in talks[0].captions["zh"][0])


def test_schedule_validation():
    assert parse_schedule("x", None) == ()
    for bad in ([talk("10:30", "10:00")], [talk("10:00", "10:15"), talk("10:10", "10:30")], [talk("25:00", "26:00")]):
        with pytest.raises(ValueError):
            parse_schedule("x", bad)
    missing = talk("10:00", "10:15")
    del missing["captions"]["id"]
    with pytest.raises(ValueError):
        parse_schedule("x", [missing])
    assert minutes("10:30") == 630


def test_schedule_json_round_trips():
    talks = startup().schedule
    assert parse_schedule("startup", schedule_json(talks)) == talks


def test_timetable_keeps_the_four_in_five_minute_rhythm():
    """16-minute talks every 20 minutes of the event clock, played 4x faster: 4 min of every 5 simulated minutes."""
    tt = timetable_of(load_venue())
    assert SIM_CLOCK_SPEED == 4.0
    assert tt.talk_end(0.0) == cr.talk_end(0.0) == cr.PITCH_TALK_S
    assert tt.talk_end(cr.PITCH_TALK_S - 10) == cr.talk_end(cr.PITCH_TALK_S - 10)   # nearly over: the next talk
    for t in (0, 60, 100, 230, 250, 299, 301, 600, 899):
        assert tt.talk_end(t) == cr.talk_end(t), t


def test_timetable_has_no_talk_in_the_lunch_break_or_after_the_last_one():
    tt = timetable_of(load_venue())
    lunch = tt.sim_s(12 * 3600 + 30 * 60)
    assert tt.talk_end(lunch) is None
    assert tt.talk_end(tt.sim_s(17 * 3600)) is None
    soon = tt.sim_s(13 * 3600 - 60)          # one clock minute before the 13:00 talk: wait for it
    assert tt.talk_end(soon) == tt.sim_s(13 * 3600 + 16 * 60)


def test_timetable_day_clock_starts_at_the_first_talk():
    tt = Timetable(parse_schedule("x", [talk("09:30", "09:45")]))
    assert tt.day_s(0) == 9.5 * 3600 and tt.day_s(60) == 9.5 * 3600 + 60 * SIM_CLOCK_SPEED
