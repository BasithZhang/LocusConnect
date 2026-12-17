"""Seed a real test server over HTTP (browser tests): Real-time, actual only, tags standing at a spot, End event."""
import json
import time
import urllib.request


def call(base, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"},
                                 method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def control(base, **body):
    return call(base, "/api/demo/control", body)


def post(base, where: dict, seconds: float, step: float = 0.25):
    end = time.time() + seconds
    while time.time() < end:
        call(base, "/api/positions/ingest", {"source": "test", "kind": "actual",
                                             "positions": [{"tag": t, "x": x, "y": y} for t, (x, y) in where.items()]})
        time.sleep(step)


def realtime(base):
    control(base, action="mode", mode="realtime")
    control(base, action="sources", actual=True, simulated=False)


def seeded_event(base, tags=("RP1", "RP2"), spot=(1.3, 2.8), seconds=5.5):
    realtime(base)
    control(base, action="reset")
    post(base, {t: (spot[0], spot[1] + 0.25 * i) for i, t in enumerate(tags)}, seconds)
    status, body = control(base, action="end_event")
    assert status == 200, body
    return body["event"]
