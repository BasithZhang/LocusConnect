"""I2: a /ws/positions/ingest client that never reads its replies must not stop the server reading its frames."""
from __future__ import annotations

import asyncio
import json

import pytest

from backend import attendee_api
from backend.app import create_app


class StuckSocket:
    """A websocket whose peer never reads: send_json blocks forever after `room` sends (a full TCP buffer)."""

    def __init__(self, frames: list[str], room: int = 2):
        self.incoming: asyncio.Queue = asyncio.Queue()
        for f in frames:
            self.incoming.put_nowait({"type": "websocket.receive", "text": f})
        self.room = room
        self.sent: list[dict] = []
        self.received = 0

    async def accept(self):
        pass

    async def receive(self):
        m = await self.incoming.get()
        self.received += 1
        return m

    async def send_json(self, item):
        if len(self.sent) >= self.room:
            await asyncio.Event().wait()      # never completes
        self.sent.append(item)


def frame(i: int) -> str:
    return json.dumps({"source": "kit", "kind": "actual",
                       "positions": [{"tag": f"T{i}", "x": 1.0, "y": 1.0}]})


def test_unread_replies_never_stall_reading(tmp_path, monkeypatch):
    monkeypatch.setattr(attendee_api, "SEND_TIMEOUT_S", 0.05)
    app = create_app(evaluation_dir=tmp_path / "e", attendee_dir=tmp_path / "a")
    asyncio.run(asyncio.wait_for(_stuck_client(app.state.attendee), timeout=10))


async def _stuck_client(hub):
    stream = attendee_api.DemoStream(hub)
    sock = StuckSocket([frame(i) for i in range(200)])
    task = asyncio.create_task(attendee_api.serve_ingest(sock, hub, stream))
    await asyncio.sleep(0.5)                  # well past the send timeout
    try:
        assert sock.received >= 200, f"server stopped reading after {sock.received} frames"
        assert not task.done(), "server dropped the connection"
        sock.incoming.put_nowait({"type": "websocket.receive", "text": frame(999)})
        await asyncio.sleep(0.1)
        assert sock.received >= 201
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_outbox_drops_acks_before_commands():
    box = attendee_api.Outbox()
    for i in range(500):
        box.put({"accepted": i})
    for i in range(10):
        box.put({"cmd": "place", "n": i})
    for i in range(500):
        box.put({"accepted": i})
    items = []
    while (item := box.get_nowait()) is not None:
        items.append(item)
    cmds = [m for m in items if "cmd" in m]
    assert [m["n"] for m in cmds] == list(range(10))     # every command, in order
    assert len([m for m in items if "accepted" in m]) <= attendee_api.MAX_ACKS
    assert items[0].get("cmd") == "place"                # commands go first
