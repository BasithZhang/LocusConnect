"""Crowd Insights: GET /api/venue/insights(/runs) and the consistency of scripts/venue_insights.py output."""
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.venue import VENUE_DIR, run_ids

RUNS = [r for r in run_ids() if (VENUE_DIR / r / "insights.json").exists()]
pytestmark = pytest.mark.skipif(not RUNS, reason="no insights computed (scripts/venue_insights.py)")


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_runs_list_only_runs_with_insights(client):
    listed = client.get("/api/venue/insights/runs").json()
    assert {r["id"] for r in listed} == set(RUNS)
    assert all(r["location"] and r["behaviour"] for r in listed)


def test_unknown_run_is_404(client):
    assert client.get("/api/venue/insights", params={"run": "no_such_run"}).status_code == 404


@pytest.mark.parametrize("run", RUNS)
def test_booth_numbers_are_consistent(client, run):
    d = client.get("/api/venue/insights", params={"run": run}).json()
    rules = d["rules"]
    assert rules["visit_s"] < rules["engaged_s"]
    for src, s in d["sources"].items():
        booths = s["booths"]
        assert sorted(b["rank"] for b in booths) == list(range(1, len(booths) + 1))
        for b in booths:
            # every visitor is a passer-by and every engaged person a visitor
            assert 0 <= b["engaged"] <= b["visitors"] <= b["passers"]
            if b["passers"]:
                assert b["engagement_rate"] == pytest.approx(b["engaged"] / b["passers"], abs=1e-3)
            assert b["tier"] in ("prime", "standard", "low")
            if b["dwell_median"] is not None:
                assert rules["visit_s"] <= b["dwell_median"] <= b["dwell_p90"]
        # rank 1 has the most visitors
        if booths:
            top = next(b for b in booths if b["rank"] == 1)
            assert top["visitors"] == max(b["visitors"] for b in booths)
            assert sum(s["dwell_hist"]) == sum(b["sessions"] for b in booths)
            assert s["journeys"]["mean_booths"] >= 0


@pytest.mark.parametrize("run", RUNS)
def test_zone_and_gate_report_are_consistent(client, run):
    d = client.get("/api/venue/insights", params={"run": run}).json()
    z, g = d["zones"], d["gates"]
    assert 0 < z["peak_on_site"] <= z["people"]
    assert max(g["on_site"]) <= z["peak_on_site"]
    for zone in z["zones"]:
        assert zone["peak"] >= zone["mean"] >= 0
        assert zone["max_crowded_cells"] <= z["max_crowded_cells"]
    # every person is either inside at the start or arrives (through a gate or elsewhere)
    arrived = sum(x["total"] for x in g["in"]) + g["in_other"]
    assert arrived + g["already_inside"] == z["people"]
    if "evacuation" in z:
        assert z["evacuation"]["people"] > 0
