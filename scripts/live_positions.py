"""Receive venue positions in real time from the fog node (example for teammates' algorithms).

    .venv\\Scripts\\python.exe scripts\\live_positions.py            UWB fixes (what the fog node uses)
    .venv\\Scripts\\python.exe scripts\\live_positions.py both       UWB fixes + true positions (for scoring)

Start the dashboard first (start_windows.bat) and press Start on the Venue Simulation page.
One message arrives per fog tick (4 per second) while the replay runs; nothing arrives while it is paused.
Replace on_positions() with your own calculation (density, DBSCAN clusters, ...).
"""
import asyncio
import json
import sys

import websockets

URL = "ws://127.0.0.1:8000/ws/venue/positions?source="


def on_positions(msg):
    fixes = msg.get("fixes", [])
    xy = [(p["x"], p["y"]) for p in fixes]                      # UWB positions, metres
    line = f"{msg['run']}  t={msg['t']:6.1f} s  UWB fixes: {len(xy):5d}"
    if "truth" in msg:
        line += f"  true people: {len(msg['truth']):5d}"
    # e.g. from sklearn.cluster import DBSCAN; labels = DBSCAN(eps=1.0, min_samples=8).fit(xy).labels_
    print(line)


async def main(source):
    async with websockets.connect(URL + source, max_size=None) as ws:
        async for raw in ws:
            on_positions(json.loads(raw))


if __name__ == "__main__":
    try:
        asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "fixes"))
    except KeyboardInterrupt:
        pass
