import pytest

from backend.attendee import DemoHub, IngestMessage, nearest_booth
from backend.density import DEFAULT_METHOD
from backend.demo_venue import load_venue
from density_sets import RF6

DT = 0.25


@pytest.fixture
def hub(tmp_path):
    h = DemoHub(load_venue(), tmp_path)
    h.set_mode("realtime")
    return h


@pytest.fixture
def grid_hub(hub):
    """The alert plumbing tests drive Grid with a group of six (k-NN, the default, needs seven, like the reference)."""
    hub.set_density("grid", 2.0)
    return hub


def send(hub, kind, tag, x, y, arrival):
    hub.ingest(IngestMessage(source="s", kind=kind, positions=[{"tag": tag, "x": x, "y": y}]), arrival)


def run(hub, t0, seconds, kinds=("actual",) * 6, sending=True):
    """Send the RF6 cluster (when `sending`) and tick + snapshot every 0.25 s; return the snapshots."""
    snaps = []
    for k in range(int(round(seconds / DT)) + 1):
        t = t0 + k * DT
        if sending:
            for i, ((x, y), kind) in enumerate(zip(RF6, kinds)):
                send(hub, kind, f"D{i}", x, y, t)
        hub.tick(t)
        snaps.append(hub.snapshot(t))
    return snaps


def events(snaps, kind):
    return [e for s in snaps for e in s["density"]["events"] if e["kind"] == kind]


def test_defaults_in_snapshot(hub):
    hub.tick(0.0)
    d = hub.snapshot(0.0)["density"]
    assert d["method"] == DEFAULT_METHOD == "knn" and d["threshold"] == 2.0
    assert [m["label"] for m in d["methods"]] == ["Grid", "Grid 1 m", "Lab grid", "DBSCAN", "KDE", "Voronoi", "k-NN"]
    assert d["alerts"] == [] and d["events"] == []
    assert d["field"]["cell"] == 0.25          # k-NN draws its field on the 0.25 m raster


def test_cluster_raises_one_alert_naming_the_booth(grid_hub):
    hub = grid_hub
    snaps = run(hub, 0.0, 2.5)
    (a,) = snaps[-1]["density"]["alerts"]
    assert a["people"] == 6 and a["booth_id"] == "roboforge" and len(a["outline"]) >= 3
    assert len(events(snaps, "alert")) == 1 and events(snaps, "alert")[0]["booth_id"] == "roboforge"


def test_alert_clears_when_people_leave(grid_hub):
    hub = grid_hub
    snaps = run(hub, 0.0, 3.0)
    t0 = 3.0 + DT
    after = run(hub, t0, 6.0, sending=False)
    clears = events(after, "clear")
    assert len(clears) == 1 and t0 + 3.75 - 1e-9 <= clears[0]["t"] <= t0 + 4.5
    assert after[-1]["density"]["alerts"] == []


def test_every_fresh_position_counts(grid_hub):
    hub = grid_hub
    hub.set_sources(True, True)
    snaps = run(hub, 0.0, 2.5, kinds=("actual",) * 3 + ("simulated",) * 3)
    (a,) = snaps[-1]["density"]["alerts"]
    assert a["people"] == 6


def test_set_density_validation(hub):
    for bad in (("foo", 2), ("kde", 0.5), ("kde", 7), ("kde", float("nan")), ("kde", True), ("kde", "3")):
        with pytest.raises(ValueError):
            hub.set_density(*bad)
    assert (hub.density_method, hub.density_threshold) == (DEFAULT_METHOD, 2.0)
    hub.set_density("kde", 3)
    assert (hub.density_method, hub.density_threshold) == ("kde", 3.0)


def test_method_change_clears_alerts_without_events(grid_hub):
    hub = grid_hub
    run(hub, 0.0, 3.0)
    hub.set_density("dbscan", 2.0)
    snaps = run(hub, 3.25, 1.5)
    assert all(s["density"]["alerts"] == [] for s in snaps)
    assert events(snaps, "clear") == [] and events(snaps, "alert") == []
    snaps = run(hub, 5.0, 1.0)
    assert len(events(snaps, "alert")) == 1 and snaps[-1]["density"]["method"] == "dbscan"


def test_reset_restores_the_default_and_two(hub):
    hub.set_density("voronoi", 4.0)
    hub.reset()
    assert (hub.density_method, hub.density_threshold) == (DEFAULT_METHOD, 2.0)
    hub.set_density("voronoi", 4.0)
    hub.set_mode("simulation")
    hub.reset()
    assert (hub.density_method, hub.density_threshold) == (DEFAULT_METHOD, 2.0)


def test_modes_keep_separate_alerts(grid_hub):
    hub = grid_hub
    run(hub, 0.0, 2.5)
    hub.set_mode("simulation")
    hub.tick(2.75)
    assert hub.snapshot(2.75)["density"]["alerts"] == []
    hub.set_mode("realtime")
    snaps = run(hub, 3.0, 0.0)
    assert len(snaps[-1]["density"]["alerts"]) == 1 and events(snaps, "alert") == []


def test_nearest_booth():
    v = load_venue()
    assert nearest_booth(v, 1.3, 5.4) == "roboforge"
    assert nearest_booth(v, 4.5, 2.0) == "startup"
