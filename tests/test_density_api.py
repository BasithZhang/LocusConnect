import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee"),
                    client=("127.0.0.1", 50000)) as c:   # the organizer's own computer (loopback)
        yield c


def control(client, **body):
    return client.post("/api/demo/control", json=body)


def test_density_control_validation(client):
    r = control(client, action="density", method="kde", threshold=3)
    assert r.status_code == 200 and r.json()["density"] == {"method": "kde", "threshold": 3.0, "cell_m": 1.0}
    for m in ("grid_1m", "lab_grid"):     # merged into the one Grid: offline baselines only
        assert control(client, action="density", method=m, threshold=2).status_code == 422
    assert control(client, action="density", method="voronoi", threshold=2.5).status_code == 200
    for bad in ({"method": "kde", "threshold": 0.5}, {"method": "kde", "threshold": 7},
                {"method": "kde", "threshold": True}, {"method": "kde", "threshold": "3"},
                {"method": "foo", "threshold": 2}, {"method": "kde"},
                {"method": "kde", "threshold": 2, "on": True}):
        assert control(client, action="density", **bad).status_code == 422, bad
    r = client.post("/api/demo/control", content=b'{"action":"density","method":"kde","threshold":NaN}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert client.app.state.attendee.density_method == "voronoi"


def test_reset_action_restores_density(client):
    assert control(client, action="density", method="kde", threshold=4).status_code == 200
    r = control(client, action="reset")
    assert r.status_code == 200 and r.json()["density"] == {"method": "combined", "threshold": 5.0, "cell_m": 1.0}


def test_density_methods_route(client, monkeypatch, tmp_path):
    import backend.app as app_module
    monkeypatch.setattr(app_module, "DENSITY_METHODS_JSON", tmp_path / "missing.json")
    r = client.get("/api/density-methods")
    assert r.status_code == 404 and r.json() == {"detail": "Run scripts/density_compare.py first."}
    path = tmp_path / "d.json"
    path.write_text('{"schema_version": 1}', encoding="utf-8")
    monkeypatch.setattr(app_module, "DENSITY_METHODS_JSON", path)
    r = client.get("/api/density-methods")
    assert r.status_code == 200 and r.json() == {"schema_version": 1}
    monkeypatch.setattr(app_module, "DENSITY_METHODS_5_JSON", tmp_path / "missing.json")
    assert client.get("/api/density-methods?level=5").status_code == 404          # each level has its own file
    assert client.get("/api/density-methods?level=3").status_code == 422
