"""Venue replay analysis (backend/venue_analysis.py): bottlenecks, stuck spots, where people stood and crowded time
over a replayed large-scenario run, on grid cells over the venue's walkable polygons; its API and reports."""
import json

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from tests.data_marks import needs_data
from tests.venue_fixture import DURATION, RUN_ID, make_run, use_runs


@pytest.fixture
def runs(tmp_path, monkeypatch):
    make_run(tmp_path)
    make_run(tmp_path, "synthetic_personas", personas=True)
    use_runs(monkeypatch, tmp_path)
    return tmp_path


def analyse(run_id=RUN_ID):
    from backend.venue import VenueRun
    from backend.venue_analysis import analyse_run
    return analyse_run(VenueRun.get(run_id))


def test_walkable_cells_follow_the_polygons(runs):
    from backend.venue import VenueRun
    from backend.venue_analysis import Site
    site = Site(VenueRun.get(RUN_ID))
    assert site.free(5, 5) and site.free(20, 1) and site.free(20, 19)
    assert not site.free(20, 10)                     # inside the building (a hole of the walkable area)
    assert not site.free(-1, 5) and not site.free(39.5, 10)   # outside, and on the stage
    assert site.aisle(20, 1) and not site.aisle(36, 10)       # the stage audience is not a walkway
    assert site.free(3, 17.4) and not site.aisle(3, 17.4)     # nor is a stall's front
    assert site.blocker(3, 19) == "Tea Stall"                 # stalls are named from booths.json
    w = site.width(20.0, 1.0)
    assert w["width_m"] == pytest.approx(2.0, abs=0.15)
    assert "a building" in w["sides"]


def test_bottleneck_is_the_packed_slow_lane(runs):
    a = analyse()
    assert a["bottlenecks"], a
    b = a["bottlenecks"][0]
    assert b["place"] == "South lane"
    assert b["width_m"] == pytest.approx(2.0, abs=0.3)
    assert b["speed_mps"] < 0.4 and b["density"] > 1.0
    assert 10 <= b["at"][0] <= 30 and b["at"][1] <= 2
    assert all(x["place"] != "West square" for x in a["bottlenecks"])   # free walkers are not a bottleneck
    assert b["near"].startswith("walkway") and "South lane" in b["near"] and not b["open"]


def test_stuck_counts_walkway_spells_but_not_the_stage_audience(runs):
    st = analyse()["stuck"]
    assert st["stuck"] == 3          # the three in the north lane; the stage audience and the stall visitors are not
    assert st["spots"][0]["place"] == "North lane"
    assert st["spots"][0]["longest_s"] == pytest.approx(DURATION, abs=1.0)


def test_dwell_and_crowded_time(runs):
    a = analyse()
    d = a["dwell"]
    places = [t["where"] for t in d["top"]]
    assert any("East square" in p for p in places) and any("North lane" in p for p in places)
    assert sum(c[2] for c in d["cells"]) > 0
    c = a["crowded"]
    assert c["peak"] == 36 and c["crowded_s"] == pytest.approx(DURATION, abs=1.0)
    assert c["above2_s"] > 0 and c["peak_density"] >= 2


def test_intentions_only_with_personas(runs):
    a = analyse()
    assert a["intentions"]["available"] is False and "persona" in a["intentions"]["note"].lower()
    p = analyse("synthetic_personas")["intentions"]
    assert p["available"] is True
    rows = {r["persona"]: r for r in p["rows"]}
    assert rows["focused"]["people"] == 20 and rows["fan"]["label"] == "Stage fan"
    assert rows["fan"]["stopped_share"] == 1.0 and rows["enthusiast"]["stopped_share"] == 1.0
    assert rows["typical"]["stopped_share"] == 0.0 and rows["typical"]["avg_time_s"] == pytest.approx(DURATION, abs=1.5)


def test_open_areas_are_not_called_walkways():
    from backend.venue_analysis import _walkway
    assert _walkway(["a building", "the edge of the site"], "Plaza", 40.0) == "open area in Plaza"
    assert _walkway(["the edge of the site", "the edge of the site"], "Lane 3", 4.0) == "walkway in Lane 3"
    assert _walkway(["a building", "Tea Stall"], "Lane 3", 2.0) == "walkway between a building and Tea Stall in Lane 3"


def test_suggestions_are_plain_and_private(runs):
    a = analyse()
    text = " ".join(a["suggestions"])
    assert "South lane" in text and "North lane" in text
    assert "T00" not in json.dumps(a)                # never a tag id


def test_api_and_reports(runs, tmp_path):
    client = TestClient(create_app(evaluation_dir=tmp_path / "ev"))
    r = client.get(f"/api/venue/analysis?run={RUN_ID}")
    assert r.status_code == 200
    body = r.json()
    assert body["run"] == RUN_ID and body["analysis"]["bottlenecks"]
    assert body["report"]["html"] == f"/reports/venue/{RUN_ID}.html"
    assert client.get("/api/venue/analysis?run=nope").status_code == 404
    html = client.get(f"/reports/venue/{RUN_ID}.html")
    assert html.status_code == 200 and "Venue run analysis" in html.text and "Download JSON" in html.text
    assert "South lane" in html.text and "<svg" in html.text
    dl = client.get(f"/reports/venue/{RUN_ID}.html?download=1")
    assert "attachment" in dl.headers["content-disposition"] and "<script" not in dl.text
    js = client.get(f"/reports/venue/{RUN_ID}.json?download=1")
    assert "attachment" in js.headers["content-disposition"] and js.json()["analysis"]["stuck"]["stuck"] == 3
    assert client.get(f"/reports/venue/{RUN_ID}.txt").status_code == 404
    assert client.get("/reports/venue/..%2Fx.html").status_code == 404


@needs_data("venues")
def test_real_run_analysis_has_every_section():
    from backend.venue import VenueRun, run_ids
    from backend.venue_analysis import analyse_run
    rid = "hsinchu_bottleneck__light" if "hsinchu_bottleneck__light" in run_ids() else run_ids()[0]
    a = analyse_run(VenueRun.get(rid))
    assert {"bottlenecks", "dwell", "stuck", "crowded", "intentions", "suggestions"} <= set(a)
    assert a["crowded"]["peak"] > 0 and a["suggestions"]
    for b in a["bottlenecks"]:
        assert b["width_m"] > 0 and b["near"]


def test_talk_suggestion_names_the_layouts_own_stage_booth():
    """On a layout whose talks run at another booth (the NYCU expo's Main stage), the advice names that booth."""
    from backend.analysis import _suggestions
    a = {"bottlenecks": [], "blocking": [], "stuck": {"spots": []}, "crowded": {"above2_s": 0, "periods": [], "peak": 0},
         "planner": {"warnings": []}, "duration_s": 60,
         "intentions": [{"intent": "pitch", "people": 5, "booth": "Main stage",
                         "outcome": {"label": "heard a talk at Main stage", "share": 0.2}}]}
    try:
        text = " ".join(_suggestions(a, None))
    except KeyError as missing:                       # the fixture lacks a section another rule reads: name it
        raise AssertionError(f"test fixture needs {missing}") from None
    assert "Main stage more standing room" in text and "Startup Alley" not in text
