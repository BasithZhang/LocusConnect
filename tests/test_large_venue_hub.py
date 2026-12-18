"""The fog node on the 180 m festival ground: coordinates past 50 m, coarser grids, Max people per layout."""
from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import load_venue
from backend.density import FIELD_CELL, field_cell
from backend.density_geom import Room

FEST = "nycu_festival"


def _feed(hub, t, pts):
    pos = [{"tag": f"S{i}", "x": x, "y": y} for i, (x, y) in enumerate(pts)]
    for kind in ("simulated", "truth"):
        hub.ingest(IngestMessage(source="t", kind=kind, positions=pos, clock=t), t)


def test_positions_far_across_the_ground_are_taken(tmp_path):
    hub = DemoHub(load_venue(FEST), tmp_path, layout=FEST)
    _feed(hub, 100.0, [(150.0, 110.0)])
    hub.tick(100.0)
    assert any(t["x"] == 150.0 for t in hub.snapshot(100.0)["tags"])


def test_big_ground_gets_coarser_grids_classroom_keeps_its_own(tmp_path):
    assert field_cell(Room.from_venue(load_venue())) == FIELD_CELL
    assert field_cell(Room.from_venue(load_venue(FEST))) == 1.0
    hub = DemoHub(load_venue(FEST), tmp_path, layout=FEST)
    _feed(hub, 100.0, [(90.0 + i * 0.3, 100.0) for i in range(8)])
    hub.tick(100.0)
    snap = hub.snapshot(100.0)
    assert snap["heat"]["crowd"]["cell"] == 2.0
    assert snap["density"]["field"]["cell"] == 1.0
    assert len(snap["density"]["field"]["grid"]) * len(snap["density"]["field"]["grid"][0]) < 30000
    small = DemoHub(load_venue(), tmp_path / "c")
    small.tick(1.0)
    assert small.snapshot(1.0)["heat"]["crowd"]["cell"] == 0.5


def test_max_people_is_remembered_per_layout(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)
    assert hub.max_people == 100
    hub.set_venue(load_venue(FEST), FEST)
    assert hub.max_people == 200                        # the festival's own default (room.json "crowd")
    hub.set_max_people(250)
    hub.set_venue(load_venue(), "classroom_9x7")
    assert hub.max_people == 100
    hub.set_venue(load_venue(FEST), FEST)
    assert hub.max_people == 250
    again = DemoHub(load_venue(FEST), tmp_path, layout=FEST)   # after a restart too
    assert again.max_people == 250


def test_layout_switch_writes_the_ended_events_reports_off_the_caller(tmp_path):
    # a layout switch ends the running event; its report (with the analysis) is built on a worker thread, so the
    # switch returns at once instead of stalling the Live demo stream for seconds
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_mode("simulation")
    for i in range(40):
        t = 1000.0 + i * 0.5
        hub.ingest(IngestMessage(source="t", kind="simulated",
                                 positions=[{"tag": f"S{k}", "x": 1.0 + k * 0.3, "y": 2.0 + (i % 5) * 0.2, "t": t}
                                            for k in range(6)]), t)
        hub.tick(t)
    eid = hub._states["simulation"].event_id
    assert eid is not None
    hub.set_venue(load_venue(FEST), FEST, 1030.0, background=True)
    assert hub.layout == FEST
    new = hub._states["simulation"].event
    assert new is None or new.ended is None                     # the new layout starts afresh straight away
    for t in hub.report_threads:
        t.join(30)
    report = hub.archive.read("simulation", eid, "event")
    assert report is not None and "analysis" in report
    assert report["meta"]["layout"] == "classroom_9x7"          # drawn on the layout it ran on
