"""Crowd Companion / Live Operations: live.json consistency, the report endpoints and the app-tips study."""
import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import ROOT, create_app
from backend.venue import VENUE_DIR, run_ids

RUNS = [r for r in run_ids() if (VENUE_DIR / r / "live.json").exists()]
pytestmark = pytest.mark.skipif(not RUNS, reason="no live data (scripts/venue_live.py)")


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_runs_list_only_runs_with_live_data(client):
    assert {r["id"] for r in client.get("/api/companion/runs").json()} == set(RUNS)
    assert client.get("/api/companion/data", params={"run": "no_such_run"}).status_code == 404


@pytest.mark.parametrize("run", RUNS)
def test_live_data_is_consistent(client, run):
    d = client.get("/api/companion/data", params={"run": run}).json()
    n = len(d["times"])
    assert d["times"] == sorted(d["times"]) and d["times"][0] == 0
    for key in ("zone_frames", "zone_estimate_frames", "sensor_frames", "booth_frames", "cell_frames", "global_frames"):
        assert len(d[key]) == n, key
    for f in d["zone_frames"]:
        assert len(f) == len(d["zones"])
        for z in f:
            people, dens, crowded, pressure, wbgt, db, co2, pm = z
            assert people >= 0 and dens >= 0 and crowded >= 0 and pressure >= 0
            assert 10 < wbgt < 40 and 30 < db < 130 and co2 >= 400 and pm > 0
    for f in d["cell_frames"]:
        assert len(f) % 3 == 0 and all(c >= 2 for c in f[2::3])          # cells with 2+ people
    for f, g in zip(d["booth_frames"], d["global_frames"]):
        assert len(f) == len(d["booths"])
        assert all(q <= near for near, q, _ in f)                        # queuing people are near the booth
        assert g[0] >= 0 and g[1] >= 0 and g[2] >= 0
    grid = d["grid"]
    assert len(base64.b64decode(grid["walk"])) * 8 >= grid["w"] * grid["h"]
    for z in d["zones"]:
        if z["sensor_weights"]:
            assert sum(z["sensor_weights"]) == pytest.approx(1, abs=1e-3)
    for tr in d["tracks"]:
        assert len(tr["xy"]) == n
    for b in d["booths"]:
        assert b["name"] and b["category"] and isinstance(b["menu"], list)
    f = d["forecast"]
    if f:
        assert len(f["crowded_cells"]) == n and len(f["zone_people"]) == len(d["zones"])
        assert f["method"] in f["check"]["crowded_cells_mae"]
        assert f["check"]["crowded_cells_mae"][f["method"]] == min(v for v in f["check"]["crowded_cells_mae"].values() if v is not None)


def test_reports_round_trip_and_validation(client):
    run = next(r for r in RUNS if json.loads((VENUE_DIR / r / "live.json").read_text(encoding="utf-8"))["booths"])
    path = ROOT / "data" / "companion" / f"{run}.jsonl"
    saved = path.read_text(encoding="utf-8") if path.exists() else None
    try:
        if path.exists():
            path.unlink()
        base = {"run": run, "t": 60, "x": 1.5, "y": 2.5, "visitor": "V01"}
        assert client.post("/api/companion/report", json={**base, "run": "no_such_run", "kind": "help"}).status_code == 404
        assert client.post("/api/companion/report", json={**base, "kind": "rating"}).status_code == 422       # no booth/stars
        assert client.post("/api/companion/report", json={**base, "kind": "rating", "booth": "booth_1", "stars": 9}).status_code == 422
        assert client.post("/api/companion/report", json={**base, "kind": "panic"}).status_code == 422
        for stars in (4, 2):
            assert client.post("/api/companion/report", json={**base, "kind": "rating", "booth": "booth_1", "stars": stars}).status_code == 200
        assert client.post("/api/companion/report", json={**base, "kind": "issue", "topic": "Spill", "text": "near stage"}).status_code == 200
        assert client.post("/api/companion/report", json={**base, "kind": "help"}).status_code == 200
        assert client.post("/api/companion/report", json={**base, "kind": "queue"}).status_code == 422          # needs a booth
        for kind in ("view", "save", "save", "queue", "order", "redeem"):
            assert client.post("/api/companion/report", json={**base, "kind": kind, "booth": "booth_2"}).status_code == 200
        r = client.get("/api/companion/reports", params={"run": run}).json()
        assert r["actions"]["booth_2"] == {"view": 1, "save": 2, "queue": 1, "order": 1, "redeem": 1}
        r["reports"] = [x for x in r["reports"] if x["kind"] in ("rating", "issue", "help")]
        assert len(r["reports"]) == 4
        assert r["ratings"]["booth_1"] == {"n": 2, "mean": 3.0}
        assert {x["kind"] for x in r["reports"]} == {"rating", "issue", "help"}
        assert client.delete("/api/companion/reports", params={"run": run}).json() == {"cleared": True}
        assert client.get("/api/companion/reports", params={"run": run}).json()["reports"] == []
    finally:
        if saved is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(saved, encoding="utf-8")
        elif path.exists():
            path.unlink()


def test_app_tips_study(client):
    path = ROOT / "evaluation" / "app_tips_study.json"
    if not path.exists():
        pytest.skip("run scripts/app_tips_study.py")
    s = client.get("/api/app-tips-study").json()
    base = next(r for r in s["runs"] if r["share"] == 0)
    for r in s["runs"]:
        assert 0 <= r["crowded_cells_mean"] <= r["crowded_cells_peak"]
        assert sum(r["crowded_by_activity"].values()) == pytest.approx(1, abs=0.01)
        assert len(r["series"]["t"]) == len(r["series"]["crowded_cells"])
        if r is not base:
            assert r["vs_none"]["crowded_cells_mean"] == pytest.approx(r["crowded_cells_mean"] / base["crowded_cells_mean"] - 1, abs=1e-3)
