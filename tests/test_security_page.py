from fastapi.testclient import TestClient

from backend.app import create_app


def test_standalone_security_page_is_served_with_julien_and_map(tmp_path):
    app = create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        page = client.get("/security.html")
        script = client.get("/security.js")

    assert page.status_code == 200
    assert "Julien".encode() in page.content
    assert b'id="security-map"' in page.content
    assert script.status_code == 200
    assert b"/ws/security" in script.content
    assert b"/ws/demo" not in script.content
