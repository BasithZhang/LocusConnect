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
