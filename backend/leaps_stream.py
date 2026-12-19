"""LEAPS RTLS MQTT Tag Data Extractor integrated into LocusConnect.

Subscribes to the local LEAPS Mosquitto broker (`leaps/<network>/node/uplink/#`),
extracts live tag position packets and node metadata, and broadcasts events to
FastAPI Server-Sent Events (SSE) clients.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sqlite3
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Set

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover - optional when running simulation-only tests
    mqtt = None


DEFAULT_DB_PATH = Path(
    os.getenv(
        "LEAPS_CENTER_DB",
        r"C:\Users\USER\Downloads\leaps-docker-windows\leaps_center_hub\leaps_center\leaps-center-web.db",
    )
)


def _safe_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _format_device_ts(ts_raw: Any) -> Optional[str]:
    ts_us = _safe_int(ts_raw)
    if ts_us is None or ts_us <= 0:
        return None
    try:
        dt = datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc).astimezone()
        return dt.strftime("%H:%M:%S.%f")[:-3]
    except (OSError, OverflowError, ValueError):
        return None


@dataclass
class TagPacket:
    seq: int
    network_id: str
    tag_id: str
    label: str
    x: float
    y: float
    z: float
    quality: Optional[int]
    device_timestamp_us: Optional[int]
    device_time: Optional[str]
    received_at: str
    received_ts: float
    topic: str
    raw_payload: Dict[str, Any] = field(repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class LeapsStreamHub:
    """Thread-safe fan-out from MQTT background thread to asyncio SSE queues.

    Serializes each event once to compact UTF-8 SSE bytes and skips cross-thread
    wakeups entirely when no SSE clients are connected.
    """

    def __init__(self) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._clients: Set[asyncio.Queue[bytes]] = set()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def has_clients(self) -> bool:
        return bool(self._clients)

    def publish_from_thread(self, event: Dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or loop.is_closed() or not self._clients:
            return
        frame = f"data: {json.dumps(event, separators=(',', ':'))}\n\n".encode("utf-8")
        try:
            loop.call_soon_threadsafe(self._enqueue, frame)
        except RuntimeError:
            pass

    def _enqueue(self, frame: bytes) -> None:
        for q in tuple(self._clients):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(frame)
            except asyncio.QueueFull:
                pass

    def subscribe(self) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=250)
        self._clients.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[bytes]) -> None:
        self._clients.discard(q)


class LeapsTagExtractor:
    """Extracts and buffers live LEAPS tag position and node telemetry from MQTT."""

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        network_id: Optional[str] = None,
        max_history: int = 500,
        db_path: Optional[Path] = DEFAULT_DB_PATH,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.host = host if host is not None else os.getenv("LEAPS_MQTT_HOST", "localhost")
        self.port = int(port if port is not None else os.getenv("LEAPS_MQTT_PORT", "1883"))
        self.username = username if username is not None else os.getenv("LEAPS_MQTT_USER", "leaps")
        self.password = password if password is not None else os.getenv("LEAPS_MQTT_PASS", "leaps")
        self.network_id = (network_id if network_id is not None else os.getenv("LEAPS_NETWORK_ID", "+")).strip() or "+"
        self.max_history = max_history
        self.db_path = db_path
        self.on_event = on_event

        self._lock = threading.Lock()
        self._seq = 0
        self._connected = False
        self._last_error: Optional[str] = None
        self._available = mqtt is not None
        self._started = False

        self._tags: Dict[str, Dict[str, Any]] = {}
        self._anchors: Dict[str, Dict[str, Any]] = {}
        self._node_meta: Dict[str, Dict[str, Any]] = {}
        self._history: Deque[Dict[str, Any]] = deque(maxlen=max_history)
        self._rate_windows: Dict[str, Deque[float]] = {}
        self._client: Any = None

        if self.db_path and self.db_path.exists():
            self._seed_from_db(self.db_path)

    def _build_client(self) -> Any:
        if mqtt is None:
            self._last_error = "paho-mqtt is not installed. Run: pip install paho-mqtt"
            return None
        client_id = f"locusconnect-leaps-{os.getpid()}-{int(time.time() * 1000) % 1000000}"
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
        if self.username:
            client.username_pw_set(self.username, self.password)
        client.on_connect = self._handle_connect
        client.on_disconnect = self._handle_disconnect
        client.on_message = self._handle_message
        client.reconnect_delay_set(min_delay=1, max_delay=10)
        return client

    def _seed_from_db(self, db_path: Path) -> None:
        """Read-only seed of known anchors/tags from LEAPS Center SQLite DB."""
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            rows = con.execute(
                "SELECT node_hex_id, label, nodetype, last_seen, rawconfig, network_id "
                "FROM networknode ORDER BY last_seen DESC"
            ).fetchall()
            con.close()
        except Exception:
            return

        seen_labels: set[str] = set()
        for node_hex_id, label, nodetype, _last_seen, rawconfig, net_id in rows:
            clean_label = label or node_hex_id
            if clean_label in seen_labels:
                continue
            seen_labels.add(clean_label)

            cfg: Dict[str, Any] = {}
            if rawconfig:
                try:
                    cfg = json.loads(rawconfig)
                except json.JSONDecodeError:
                    cfg = {}

            node_id = str(node_hex_id).lower()
            self._node_meta[node_id] = {
                "node_id": node_id,
                "label": clean_label,
                "nodetype": nodetype,
                "network_id": net_id or "0fff",
            }

            if nodetype in ("ANCHOR", "ANCHOR_GATEWAY"):
                anchor_cfg = cfg.get("anchor") or {}
                loc = anchor_cfg.get("location") or {}
                x = _safe_float(loc.get("x"))
                y = _safe_float(loc.get("y"))
                z = _safe_float(loc.get("z"))
                if x is not None and y is not None:
                    self._anchors[node_id] = {
                        "node_id": node_id,
                        "label": clean_label,
                        "nodetype": nodetype,
                        "initiator": bool(anchor_cfg.get("initiator", False)),
                        "x": x,
                        "y": y,
                        "z": z if z is not None else 0.0,
                        "quality": _safe_int(loc.get("quality")),
                        "network_id": net_id or "0fff",
                        "present": None,
                    }

    def start(self) -> None:
        if os.getenv("LOCUSCONNECT_DISABLE_LEAPS", "").lower() in ("1", "true", "yes"):
            with self._lock:
                self._last_error = "LEAPS MQTT listener disabled by LOCUSCONNECT_DISABLE_LEAPS"
            return
        if self._started:
            return
        self._client = self._build_client()
        if self._client is None:
            return
        self._started = True
        try:
            self._client.connect_async(self.host, self.port, keepalive=30)
            self._client.loop_start()
        except Exception as exc:
            with self._lock:
                self._connected = False
                self._last_error = str(exc)

    def stop(self) -> None:
        client = self._client
        self._client = None
        self._started = False
        if client is not None:
            try:
                client.disconnect()
                client.loop_stop()
            except Exception:
                pass
        with self._lock:
            self._connected = False

    def reconfigure(
        self,
        host: str,
        port: int,
        username: str = "",
        password: str = "",
        network_id: str = "+",
    ) -> Dict[str, Any]:
        self.stop()
        with self._lock:
            self.host = host.strip()
            self.port = int(port)
            self.username = username
            self.password = password
            self.network_id = network_id.strip() or "+"
            self._last_error = None
        self.start()
        return self.get_state()

    def _emit(self, event: Dict[str, Any]) -> None:
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass

    def _handle_connect(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        failed = getattr(reason_code, "is_failure", reason_code != 0)
        with self._lock:
            self._connected = not failed
            self._last_error = str(reason_code) if failed else None

        if not failed:
            topic_prefix = f"leaps/{self.network_id}"
            client.subscribe(f"{topic_prefix}/node/uplink/#", qos=0)
            client.subscribe(f"{topic_prefix}/gateway/uplink/status/+", qos=0)

        self._emit(
            {
                "type": "mqtt_status",
                "connected": not failed,
                "error": self._last_error,
                "host": self.host,
                "port": self.port,
                "network_id": self.network_id,
            }
        )

    def _handle_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        with self._lock:
            self._connected = False
            self._last_error = str(reason_code) if reason_code else None
        self._emit(
            {
                "type": "mqtt_status",
                "connected": False,
                "error": self._last_error,
                "host": self.host,
                "port": self.port,
                "network_id": self.network_id,
            }
        )

    def _handle_message(self, client: Any, userdata: Any, msg: Any) -> None:
        parts = msg.topic.split("/")
        if len(parts) < 6 or parts[0] != "leaps":
            return

        network_id = parts[1]
        scope = parts[2]
        direction = parts[3]
        kind = parts[4]
        node_id = parts[5].lower()

        if scope != "node" or direction != "uplink":
            return

        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        if kind == "location":
            self._process_location(network_id, node_id, msg.topic, payload)
        elif kind == "config":
            self._process_config(network_id, node_id, payload)
        elif kind == "status":
            self._process_status(network_id, node_id, payload)

    def _process_location(
        self,
        network_id: str,
        node_id: str,
        topic: str,
        payload: Dict[str, Any],
    ) -> None:
        loc = payload.get("location")
        if not isinstance(loc, dict):
            return

        x = _safe_float(loc.get("x"))
        y = _safe_float(loc.get("y"))
        z = _safe_float(loc.get("z"))
        if x is None or y is None:
            return
        if z is None:
            z = 0.0

        now = time.time()
        received_at = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        device_ts = _safe_int(payload.get("timestamp"))

        with self._lock:
            self._seq += 1
            seq = self._seq

            meta = self._node_meta.get(node_id, {})
            label = meta.get("label") or f"ID{node_id.upper()}"

            win = self._rate_windows.setdefault(node_id, deque(maxlen=40))
            win.append(now)
            hz = 0.0
            if len(win) >= 2:
                span = win[-1] - win[0]
                if span > 0:
                    hz = round((len(win) - 1) / span, 1)

            packet = TagPacket(
                seq=seq,
                network_id=network_id,
                tag_id=node_id,
                label=label,
                x=round(x, 4),
                y=round(y, 4),
                z=round(z, 4),
                quality=_safe_int(loc.get("quality")),
                device_timestamp_us=device_ts,
                device_time=_format_device_ts(device_ts),
                received_at=received_at,
                received_ts=now,
                topic=topic,
                raw_payload=payload,
            )
            pkt_dict = packet.to_dict()
            pkt_dict["hz"] = hz

            existing = self._tags.get(node_id, {})
            existing.update(
                {
                    "node_id": node_id,
                    "label": label,
                    "network_id": network_id,
                    "x": pkt_dict["x"],
                    "y": pkt_dict["y"],
                    "z": pkt_dict["z"],
                    "quality": pkt_dict["quality"],
                    "hz": hz,
                    "seq": seq,
                    "device_timestamp_us": device_ts,
                    "device_time": pkt_dict["device_time"],
                    "received_at": received_at,
                    "received_ts": now,
                    "packet_count": existing.get("packet_count", 0) + 1,
                }
            )
            self._tags[node_id] = existing
            self._history.append(pkt_dict)

        self._emit({"type": "tag_location", "packet": pkt_dict, "tag": dict(existing)})

    def _process_config(
        self,
        network_id: str,
        node_id: str,
        payload: Dict[str, Any],
    ) -> None:
        label = payload.get("label") or f"ID{node_id.upper()}"
        anchor_snap = None
        with self._lock:
            meta = self._node_meta.setdefault(node_id, {"node_id": node_id})
            meta["label"] = label
            meta["network_id"] = network_id
            meta["uwb_mode"] = payload.get("uwb_mode")

            if "anchor" in payload and isinstance(payload["anchor"], dict):
                anchor_cfg = payload["anchor"]
                loc = anchor_cfg.get("location") or {}
                ax = _safe_float(loc.get("x"))
                ay = _safe_float(loc.get("y"))
                az = _safe_float(loc.get("z"))
                meta["nodetype"] = "ANCHOR"
                if ax is not None and ay is not None:
                    anchor = self._anchors.setdefault(node_id, {"node_id": node_id})
                    anchor.update(
                        {
                            "node_id": node_id,
                            "label": label,
                            "nodetype": anchor.get("nodetype", "ANCHOR"),
                            "initiator": bool(anchor_cfg.get("initiator", False)),
                            "x": ax,
                            "y": ay,
                            "z": az if az is not None else 0.0,
                            "quality": _safe_int(loc.get("quality")),
                            "network_id": network_id,
                        }
                    )
                    anchor_snap = dict(anchor)
            elif "tag" in payload:
                meta["nodetype"] = "TAG"
                tag = self._tags.get(node_id)
                if tag:
                    tag["label"] = label

        if anchor_snap:
            self._emit({"type": "anchor_update", "anchor": anchor_snap})

    def _process_status(
        self,
        network_id: str,
        node_id: str,
        payload: Dict[str, Any],
    ) -> None:
        status_fields = {
            "present": payload.get("present"),
            "downlink": payload.get("downlink"),
            "batt": payload.get("batt"),
            "temp": payload.get("temp"),
        }
        updated_tag = None
        updated_anchor = None

        with self._lock:
            meta = self._node_meta.setdefault(node_id, {"node_id": node_id})
            meta.update(status_fields)

            if node_id in self._tags:
                self._tags[node_id].update(status_fields)
                updated_tag = dict(self._tags[node_id])
            if node_id in self._anchors:
                self._anchors[node_id].update(status_fields)
                updated_anchor = dict(self._anchors[node_id])

        if updated_tag:
            self._emit({"type": "tag_status", "tag": updated_tag})
        elif updated_anchor:
            self._emit({"type": "anchor_update", "anchor": updated_anchor})

    def get_state(self, history_limit: int = 250) -> Dict[str, Any]:
        with self._lock:
            if history_limit <= 0:
                hist: List[Dict[str, Any]] = []
            elif len(self._history) > history_limit:
                hist = list(self._history)[-history_limit:]
            else:
                hist = list(self._history)
            return {
                "available": self._available,
                "connected": self._connected,
                "error": self._last_error,
                "broker": {
                    "host": self.host,
                    "port": self.port,
                    "username": self.username,
                    "network_id": self.network_id,
                },
                "network_id": self.network_id,
                "total_packets": self._seq,
                "tags": [dict(t) for t in self._tags.values()],
                "anchors": [dict(a) for a in self._anchors.values()],
                "history": hist,
            }

    def get_latest(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "connected": self._connected,
                "total_packets": self._seq,
                "tags": {tid: dict(data) for tid, data in self._tags.items()},
            }

    def get_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._history)

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()
