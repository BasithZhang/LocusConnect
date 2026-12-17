import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")) as c:
        yield c


def control(client, **body):
    return client.post("/api/demo/control", json=body)


def test_density_control_validation(client):
    r = control(client, action="density", method="kde", threshold=3)
    assert r.status_code == 200 and r.json()["density"] == {"method": "kde", "threshold": 3.0}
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
    assert control(client, action="density", method="knn", threshold=4).status_code == 200
    r = control(client, action="reset")
    assert r.status_code == 200 and r.json()["density"] == {"method": "grid", "threshold": 2.0}
