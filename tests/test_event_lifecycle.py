import json

import pytest

from backend.attendee import DemoHub, EventEnded, IngestMessage
from backend.demo_venue import load_venue
from backend.report_archive import EVENT_ID_RE, person_key
from backend.reports import find_private

EDGE = (1.3, 2.8)
STEP = 0.25
T0 = 1_800_000_000.0


@pytest.fixture
def hub(tmp_path):
    h = DemoHub(load_venue(), tmp_path)
    h.set_mode("realtime")
    return h


def stay(hub, where: dict, t0: float, seconds: float, kind="actual") -> float:
    """Ingest every tag at its spot and tick every STEP for `seconds`; returns the last time."""
    t = t0
    for i in range(int(round(seconds / STEP))):
        t = t0 + i * STEP
        if where:
            hub.ingest(IngestMessage(source="t", kind=kind, positions=[
                {"tag": k, "x": x, "y": y} for k, (x, y) in where.items()]), t)
        hub.tick(t)
    return t


def quiet(hub, t0, seconds):
    return stay(hub, {}, t0, seconds)


def files(tmp_path, mode, eid):
    return sorted(p.name for p in (tmp_path / mode / "events" / eid).glob("*.json"))


def test_first_tick_starts_an_event_per_mode(hub):
    hub.tick(T0)
    ev = hub.snapshot(T0)["event"]
    assert EVENT_ID_RE.match(ev["id"]) and ev["ended"] is None and ev["mode"] == "realtime"
    hub.set_mode("simulation")
    hub.tick(T0 + 1)
    ev2 = hub.snapshot(T0 + 1)["event"]
    assert ev2["id"] != ev["id"] and ev2["mode"] == "simulation"


def test_end_event_builds_reports_and_freezes(hub, tmp_path):
    t = stay(hub, {"A": EDGE, "B": (1.2, 2.5), "C": (1.4, 3.2)}, T0, 8)
    eid = hub.end_event(t + 0.1)
    names = files(tmp_path, "realtime", eid)
    assert "event.json" in names
    assert sum(n.startswith("booth-") for n in names) == len(load_venue().booths)
    assert sum(n.startswith("person-") for n in names) == 3
    snap = hub.snapshot(t + 0.2)
    assert snap["event"]["ended"] is not None and snap["event"]["report"].endswith(f"/{eid}.html")
    stay(hub, {"D": (5.0, 5.0)}, t + 1, 3)
    assert hub.snapshot(t + 5)["stats"]["attendance"]["so_far"] == 3
    edge = json.loads((tmp_path / "realtime" / "events" / eid / "booth-edgemind.json").read_text("utf-8"))
    assert edge["visitors"] == 3


def test_end_event_twice_is_refused(hub):
    t = stay(hub, {"A": EDGE}, T0, 2)
    hub.end_event(t)
    with pytest.raises(EventEnded):
        hub.end_event(t + 1)


def test_end_event_with_nobody_is_refused(hub):
    quiet(hub, T0, 2)
    with pytest.raises(EventEnded):
        hub.end_event(T0 + 3)


def test_reset_ends_running_event_and_keeps_its_reports(hub, tmp_path):
    t = stay(hub, {"A": EDGE}, T0, 6)
    old = hub.snapshot(t)["event"]["id"]
    hub.reset()
    assert hub.archive.events("realtime")[0]["id"] == old
    assert hub.archive.events("realtime")[0]["ended_by"] == "reset"
    assert "event.json" in files(tmp_path, "realtime", old)
    hub.tick(t + 2)
    assert hub.snapshot(t + 2)["event"]["id"] != old


def test_reset_without_people_keeps_no_empty_event(hub):
    quiet(hub, T0, 2)
    hub.reset()
    assert hub.archive.events("realtime") == []


def test_keeps_current_and_last_five(hub):
    t = T0
    for i in range(7):
        t = stay(hub, {f"P{i}": EDGE}, t + 2, 2)
        hub.reset()
    t = stay(hub, {"Q": EDGE}, t + 2, 2)
    assert len(hub.archive.events("realtime")) == 5
    current = hub.snapshot(t)["event"]["id"]
    assert current not in [e["id"] for e in hub.archive.events("realtime")]


def test_leaving_by_door_builds_personal_summary(hub, tmp_path):
    t = stay(hub, {"W": EDGE}, T0, 8)
    t = stay(hub, {"W": (1.0, 0.5)}, t + STEP, 2)
    assert hub.summary_url("W") is None
    t = quiet(hub, t + STEP, 5.25)
    t = quiet(hub, t + STEP, 0.5)
    url = hub.summary_url("W")
    eid = hub.snapshot(t)["event"]["id"]
    assert url == f"/reports/me/realtime/{eid}/W.html"
    data = hub.archive.read("realtime", eid, person_key("W"))
    assert [b["booth_id"] for b in data["booths"]] == ["edgemind"]


def test_sim_left_report_builds_summary(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)    # Simulation mode
    t = stay(hub, {"S001": EDGE}, T0, 6, kind="simulated")
    hub.ingest(IngestMessage(source="live-sim", kind="simulated", positions=[], left=["S001"]), t + 0.1)
    hub.tick(t + 0.25)
    assert hub.summary_url("S001") is not None


def test_summary_rebuilt_when_person_returns_and_leaves_again(hub):
    t = stay(hub, {"R": EDGE}, T0, 6)
    t = stay(hub, {"R": (1.0, 0.5)}, t + STEP, 1)
    t = quiet(hub, t + STEP, 6)
    eid = hub.snapshot(t)["event"]["id"]
    first = hub.archive.read("realtime", eid, person_key("R"))["total_s"]
    t = stay(hub, {"R": EDGE}, t + STEP, 10)
    assert hub.summary_url("R") is None
    t = stay(hub, {"R": (1.0, 0.5)}, t + STEP, 1)
    t = quiet(hub, t + STEP, 6)
    assert hub.summary_url("R") is not None
    assert hub.archive.read("realtime", eid, person_key("R"))["total_s"] > first


def test_quiet_away_from_door_is_not_left_but_summarised_at_end(hub):
    t = stay(hub, {"Z": (6.0, 3.0), "Y": EDGE}, T0, 6)
    t = quiet(hub, t + STEP, 30)
    assert hub.summary_url("Z") is None
    eid = hub.end_event(t + 1)
    assert hub.summary_url("Z") is not None
    ev = hub.archive.read("realtime", eid, "event")
    assert ev["attendance"]["total_visitors"] == 2
    z = hub.archive.read("realtime", eid, person_key("Z"))
    assert z["total_s"] >= 30          # counted as present until the end


def test_modes_have_separate_events(hub):
    t = stay(hub, {"A": EDGE}, T0, 2)
    hub.set_mode("simulation")
    t = stay(hub, {"S1": EDGE}, t + 1, 2, kind="simulated")
    sim_id = hub.snapshot(t)["event"]["id"]
    hub.set_mode("realtime")
    hub.end_event(t + 1)
    hub.set_mode("simulation")
    snap = hub.snapshot(t + 2)
    assert snap["event"]["id"] == sim_id and snap["event"]["ended"] is None


def test_ventilation_validation_and_kept_across_reset(hub):
    hub.tick(T0)
    hub.set_ventilation(6)
    assert hub.snapshot(T0)["env"]["ach"] == 6
    hub.reset()
    hub.tick(T0 + 1)
    assert hub.snapshot(T0 + 1)["env"]["ach"] == 6
    with pytest.raises(ValueError):
        hub.set_ventilation(0.4)


def test_restart_starts_new_event_keeps_archive(hub, tmp_path):
    t = stay(hub, {"A": EDGE}, T0, 2)
    eid = hub.end_event(t)
    again = DemoHub(load_venue(), tmp_path)
    again.set_mode("realtime")
    again.tick(t + 5)
    assert [e["id"] for e in again.archive.events("realtime")] == [eid]
    assert again.snapshot(t + 5)["event"]["id"] != eid


def test_event_and_booth_files_hold_no_tags(hub, tmp_path):
    t = stay(hub, {"A1": EDGE, "B2": (1.2, 2.4)}, T0, 8)
    eid = hub.end_event(t)
    for p in (tmp_path / "realtime" / "events" / eid).glob("*.json"):
        if p.name.startswith("person-"):
            continue
        data = json.loads(p.read_text("utf-8"))
        assert find_private(data, {"A1", "B2"}) == [], p.name


def test_reset_keeps_reports_out_of_mode_store_clear(hub, tmp_path):
    t = stay(hub, {"A": EDGE}, T0, 6)
    eid = hub.end_event(t)
    hub.reset()
    assert (tmp_path / "realtime" / "events" / eid / "event.json").exists()
