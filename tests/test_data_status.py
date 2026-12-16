import json

from fastapi.testclient import TestClient

from backend import data_status as module
from backend.app import create_app
from backend.data_status import data_status


def _touch(path, text="{}"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_data_status_missing_folder(tmp_path):
    assert data_status(tmp_path / "none") == {"present": False, "venue_runs": 0, "insight_runs": 0, "live_runs": 0,
                                              "jupedsim_replays": 0}


def test_data_status_partial_tree(tmp_path):
    for name in ("meta", "map", "insights"):
        _touch(tmp_path / "venues" / "a" / f"{name}.json")
    _touch(tmp_path / "venues" / "b" / "meta.json")
    _touch(tmp_path / "jupedsim" / "dispersed.json", json.dumps({}))
    _touch(tmp_path / "jupedsim" / "dispersed.part.json")
    assert data_status(tmp_path) == {"present": True, "venue_runs": 1, "insight_runs": 1, "live_runs": 0,
                                     "jupedsim_replays": 1}


def test_data_status_route(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "DATA_DIR", tmp_path / "none")
    body = TestClient(create_app(evaluation_dir=tmp_path)).get("/api/data-status").json()
    assert body["present"] is False


def test_validation_without_data_is_a_valid_empty_result(monkeypatch, tmp_path):
    from backend import results, simulator
    monkeypatch.setattr(simulator, "REPLAY_DIR", tmp_path / "none")
    monkeypatch.setattr(module, "DATA_DIR", tmp_path / "none")
    results.validation.cache_clear()
    results.cell_size_comparison.cache_clear()
    try:
        response = TestClient(create_app(evaluation_dir=tmp_path / "evaluation")).get("/api/validation")
        assert response.status_code == 200
        body = response.json()
        assert body["runs"] == []
        assert body["summary"]["UWB model"]["runs"] == 0 and body["summary"]["UWB model"]["accuracy"] is None
        assert all(r["accuracy"] is None for r in body["cell_sizes"])
    finally:  # do not leave the empty result cached for the other tests
        results.validation.cache_clear()
        results.cell_size_comparison.cache_clear()
