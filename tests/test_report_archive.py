"""ReportArchive.prune: the last 5 events stay; orphan folders (personal summaries but no event.json, e.g. from a
server that stopped before End event) are removed, except the live event of this server run."""
from backend.report_archive import ReportArchive, person_key

T0 = 1_800_000_000.0


def event(archive, mode, started):
    eid = archive.new_event_id(mode, started)
    archive.write(mode, eid, "event", {"meta": {"started": started, "ended": started + 60}, "attendance": {}})
    return eid


def test_prune_keeps_last_five_and_removes_orphans(tmp_path):
    old = ReportArchive(tmp_path)                       # an earlier server run
    ids = [event(old, "realtime", T0 + 100 * i) for i in range(7)]
    orphan = old.new_event_id("realtime", T0 + 1000)    # it stopped before End event: person files only
    old.write("realtime", orphan, person_key("A1"), {"tag": "A1"})

    now = ReportArchive(tmp_path)                       # this server run
    live = now.new_event_id("realtime", T0 + 2000)      # the live event: its summaries are written as people leave
    now.write("realtime", live, person_key("B1"), {"tag": "B1"})
    now.prune("realtime", keep=5)

    left = sorted(p.name for p in (tmp_path / "realtime" / "events").iterdir())
    assert left == sorted(ids[2:] + [live])
    assert [e["id"] for e in now.events("realtime")] == list(reversed(ids[2:]))


def test_prune_leaves_other_mode_alone(tmp_path):
    a = ReportArchive(tmp_path)
    orphan = a.new_event_id("simulation", T0)
    a.write("simulation", orphan, person_key("S1"), {"tag": "S1"})
    ReportArchive(tmp_path).prune("realtime", keep=5)
    assert (tmp_path / "simulation" / "events" / orphan).is_dir()
