"""Headless LEAPS MQTT -> Wi-Fi UDP Full-Node JSON Transmitter.

Subscribes to all LEAPS MQTT uplink topics on the laptop's local Mosquitto
broker (mqtt://localhost:1883):
  - leaps/<net>/node/uplink/#     (location, config, status, iot, stats, ...)
  - leaps/<net>/gateway/uplink/#  (gateway status, config, ...)

Forwards EVERY MQTT node & gateway message in full (including tag names/labels,
full config JSON, status JSON, anchor positions, RF/network settings, and raw
topic/payload) over Wi-Fi via UDP broadcast (or unicast with --target).

Receiving devices need NO Docker, NO LEAPS framework, and NO MQTT client—only
a UDP socket on the same Wi-Fi network.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import signal
import socket
import sqlite3
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import paho.mqtt.client as mqtt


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


def _detect_local_ip() -> str:
    """Return the laptop's primary outbound LAN/Wi-Fi IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _compute_broadcast(ip: str, prefix: int = 24) -> str:
    try:
        net = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
        return str(net.broadcast_address)
    except ValueError:
        return "255.255.255.255"


def _now_str() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def _sanitize_json(obj: Any) -> Any:
    """Preserve all JSON fields cleanly while guarding against NaN/Inf floats."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else str(obj)
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json(v) for v in obj]
    return obj


class UdpFullTransmitter:
    """Forwards full LEAPS MQTT node/gateway telemetry over Wi-Fi UDP."""

    def __init__(
        self,
        mqtt_host: str,
        mqtt_port: int,
        mqtt_user: str,
        mqtt_pass: str,
        network_id: str,
        targets: List[Tuple[str, int]],
        bind_ip: str = "",
        db_path: Optional[Path] = DEFAULT_DB_PATH,
        embed_meta: bool = True,
        snapshot_interval: float = 10.0,
        quiet: bool = False,
    ) -> None:
        self.mqtt_host = mqtt_host
        self.mqtt_port = mqtt_port
        self.mqtt_user = mqtt_user
        self.mqtt_pass = mqtt_pass
        self.network_id = network_id.strip() or "+"
        self.targets = targets
        self.bind_ip = bind_ip
        self.db_path = db_path
        self.embed_meta = embed_meta
        self.snapshot_interval = snapshot_interval
        self.quiet = quiet

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if self.bind_ip:
            self._sock.bind((self.bind_ip, 0))

        self._lock = threading.Lock()
        self._seq = 0
        self._sent_packets = 0
        self._sent_bytes = 0
        self._last_stats = time.time()
        self._last_snapshot = 0.0
        self._running = True

        # Cached full MQTT state per node_id / gateway_id
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._gateways: Dict[str, Dict[str, Any]] = {}
        self._rate_windows: Dict[str, Deque[float]] = {}

        if self.db_path and self.db_path.exists():
            self._seed_from_db(self.db_path)

        client_id = f"leaps-wifi-tx-{os.getpid()}-{int(time.time()) % 100000}"
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        if self.mqtt_user:
            self._client.username_pw_set(self.mqtt_user, self.mqtt_pass)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=10)

    def _seed_from_db(self, db_path: Path) -> None:
        """Read-only seed of full node configs/labels from LEAPS Center DB."""
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            rows = con.execute(
                "SELECT node_hex_id, label, nodetype, last_seen, rawconfig, network_id "
                "FROM networknode ORDER BY last_seen DESC"
            ).fetchall()
            con.close()
        except Exception as exc:
            print(f"[DB] Could not seed from {db_path}: {exc}", flush=True)
            return

        seen_labels: set[str] = set()
        seeded = 0
        for node_hex_id, label, nodetype, _last_seen, rawconfig, net_id in rows:
            clean_label = label or node_hex_id
            # Deduplicate stale entries that share the same label (e.g. old dc17 gateway record)
            if clean_label in seen_labels:
                continue
            seen_labels.add(clean_label)

            cfg: Dict[str, Any] = {}
            if rawconfig:
                try:
                    cfg = _sanitize_json(json.loads(rawconfig))
                except json.JSONDecodeError:
                    cfg = {}

            node_id = str(node_hex_id).lower()
            net = net_id or "0fff"
            self._nodes[node_id] = {
                "node_id": node_id,
                "network_id": net,
                "label": cfg.get("label") or clean_label,
                "nodetype": nodetype,
                "config": cfg or None,
                "config_topic": f"leaps/{net}/node/uplink/config/{node_id}",
                "status": None,
                "status_topic": None,
            }
            seeded += 1
        print(f"[DB] Seeded {seeded} full node configs from LEAPS Center DB", flush=True)

    def _next_seq(self) -> int:
        with self._lock:
            self._seq += 1
            return self._seq

    def _send_json(self, obj: Dict[str, Any]) -> None:
        data = json.dumps(_sanitize_json(obj), separators=(",", ":")).encode("utf-8")
        for addr in self.targets:
            try:
                self._sock.sendto(data, addr)
                with self._lock:
                    self._sent_packets += 1
                    self._sent_bytes += len(data)
            except OSError as exc:
                if not self.quiet:
                    print(f"[UDP ERROR] sendto {addr}: {exc}", flush=True)

    def _broadcast_cached_snapshots(self) -> None:
        """Send one full config/status packet per cached node & gateway."""
        sent_at = _now_str()
        with self._lock:
            nodes = [dict(n) for n in self._nodes.values()]
            gateways = [dict(g) for g in self._gateways.values()]

        for node in nodes:
            if node.get("config"):
                self._send_json(
                    {
                        "type": "config",
                        "seq": self._next_seq(),
                        "scope": "node",
                        "kind": "config",
                        "network_id": node["network_id"],
                        "node_id": node["node_id"],
                        "label": node["label"],
                        "nodetype": node.get("nodetype"),
                        "topic": node["config_topic"],
                        "sent_at": sent_at,
                        "payload": node["config"],
                    }
                )
            if node.get("status"):
                self._send_json(
                    {
                        "type": "status",
                        "seq": self._next_seq(),
                        "scope": "node",
                        "kind": "status",
                        "network_id": node["network_id"],
                        "node_id": node["node_id"],
                        "label": node["label"],
                        "nodetype": node.get("nodetype"),
                        "topic": node["status_topic"],
                        "sent_at": sent_at,
                        "payload": node["status"],
                    }
                )

        for gw in gateways:
            for kind, info in gw.items():
                if not isinstance(info, dict) or "payload" not in info:
                    continue
                self._send_json(
                    {
                        "type": f"gateway_{kind}",
                        "seq": self._next_seq(),
                        "scope": "gateway",
                        "kind": kind,
                        "network_id": info["network_id"],
                        "node_id": info["node_id"],
                        "topic": info["topic"],
                        "sent_at": sent_at,
                        "payload": info["payload"],
                    }
                )

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        failed = getattr(reason_code, "is_failure", reason_code != 0)
        if failed:
            print(f"[MQTT] Connection failed: {reason_code}", flush=True)
            return
        node_topic = f"leaps/{self.network_id}/node/uplink/#"
        gw_topic = f"leaps/{self.network_id}/gateway/uplink/#"
        client.subscribe(node_topic, qos=0)
        client.subscribe(gw_topic, qos=0)
        print(f"[MQTT] Connected to {self.mqtt_host}:{self.mqtt_port}", flush=True)
        print(f"[MQTT] Subscribed: {node_topic} , {gw_topic}", flush=True)

        # Immediately announce known node configs once connected
        if self.snapshot_interval > 0:
            self._broadcast_cached_snapshots()
            self._last_snapshot = time.time()

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None) -> None:
        print(f"[MQTT] Disconnected ({reason_code}) - auto-reconnecting...", flush=True)

    def _on_message(self, client, userdata, msg) -> None:
        parts = msg.topic.split("/")
        if len(parts) < 6 or parts[0] != "leaps":
            return

        network_id = parts[1]
        scope = parts[2]      # "node" or "gateway"
        direction = parts[3]  # "uplink"
        kind = parts[4]       # "location", "config", "status", "iot", ...
        node_id = parts[5].lower()

        if direction != "uplink" or scope not in ("node", "gateway"):
            return

        try:
            raw_text = msg.payload.decode("utf-8")
            payload = _sanitize_json(json.loads(raw_text))
        except (UnicodeDecodeError, json.JSONDecodeError):
            # Forward non-JSON payloads verbatim (e.g. raw binary/base64 text)
            self._send_json(
                {
                    "type": f"{scope}_{kind}" if scope == "gateway" else kind,
                    "seq": self._next_seq(),
                    "scope": scope,
                    "kind": kind,
                    "network_id": network_id,
                    "node_id": node_id,
                    "topic": msg.topic,
                    "sent_at": _now_str(),
                    "raw": msg.payload.decode("utf-8", errors="replace"),
                }
            )
            return

        if scope == "gateway":
            self._handle_gateway(network_id, kind, node_id, msg.topic, payload)
        elif kind == "location":
            self._handle_location(network_id, node_id, msg.topic, payload)
        elif kind == "config":
            self._handle_config(network_id, node_id, msg.topic, payload)
        elif kind == "status":
            self._handle_status(network_id, node_id, msg.topic, payload)
        else:
            # Forward any other node uplink topic (e.g., iot, stats, ranging) untouched
            with self._lock:
                node = self._nodes.get(node_id, {})
                label = node.get("label") or f"ID{node_id.upper()}"
                nodetype = node.get("nodetype")
            self._send_json(
                {
                    "type": kind,
                    "seq": self._next_seq(),
                    "scope": "node",
                    "kind": kind,
                    "network_id": network_id,
                    "node_id": node_id,
                    "label": label,
                    "nodetype": nodetype,
                    "topic": msg.topic,
                    "sent_at": _now_str(),
                    "payload": payload,
                }
            )

    def _handle_gateway(
        self, network_id: str, kind: str, node_id: str, topic: str, payload: Dict[str, Any]
    ) -> None:
        with self._lock:
            gw = self._gateways.setdefault(node_id, {})
            gw[kind] = {
                "network_id": network_id,
                "node_id": node_id,
                "topic": topic,
                "payload": payload,
            }
        self._send_json(
            {
                "type": f"gateway_{kind}",
                "seq": self._next_seq(),
                "scope": "gateway",
                "kind": kind,
                "network_id": network_id,
                "node_id": node_id,
                "topic": topic,
                "sent_at": _now_str(),
                "payload": payload,
            }
        )

    def _handle_config(
        self, network_id: str, node_id: str, topic: str, payload: Dict[str, Any]
    ) -> None:
        nodetype = "ANCHOR" if "anchor" in payload else "TAG" if "tag" in payload else None
        label = payload.get("label") or f"ID{node_id.upper()}"
        with self._lock:
            node = self._nodes.setdefault(node_id, {"node_id": node_id})
            node["network_id"] = network_id
            node["label"] = label
            if nodetype:
                node["nodetype"] = nodetype
            node["config"] = payload
            node["config_topic"] = topic

        self._send_json(
            {
                "type": "config",
                "seq": self._next_seq(),
                "scope": "node",
                "kind": "config",
                "network_id": network_id,
                "node_id": node_id,
                "label": label,
                "nodetype": node.get("nodetype"),
                "topic": topic,
                "sent_at": _now_str(),
                "payload": payload,
            }
        )

    def _handle_status(
        self, network_id: str, node_id: str, topic: str, payload: Dict[str, Any]
    ) -> None:
        with self._lock:
            node = self._nodes.setdefault(node_id, {"node_id": node_id})
            node["network_id"] = network_id
            node.setdefault("label", f"ID{node_id.upper()}")
            node["status"] = payload
            node["status_topic"] = topic
            label = node["label"]
            nodetype = node.get("nodetype")

        self._send_json(
            {
                "type": "status",
                "seq": self._next_seq(),
                "scope": "node",
                "kind": "status",
                "network_id": network_id,
                "node_id": node_id,
                "label": label,
                "nodetype": nodetype,
                "topic": topic,
                "sent_at": _now_str(),
                "payload": payload,
            }
        )

    def _handle_location(
        self, network_id: str, node_id: str, topic: str, payload: Dict[str, Any]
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
        with self._lock:
            self._seq += 1
            seq = self._seq
            win = self._rate_windows.setdefault(node_id, deque(maxlen=40))
            win.append(now)
            hz = 0.0
            if len(win) >= 2 and (win[-1] - win[0]) > 0:
                hz = round((len(win) - 1) / (win[-1] - win[0]), 1)

            node = self._nodes.get(node_id, {})
            label = node.get("label") or f"ID{node_id.upper()}"
            nodetype = node.get("nodetype") or "TAG"
            cfg = node.get("config")
            status = node.get("status")

        sent_at = _now_str()
        packet: Dict[str, Any] = {
            "type": "tag",
            "seq": seq,
            "scope": "node",
            "kind": "location",
            "network_id": network_id,
            "node_id": node_id,
            "tag_id": node_id,
            "label": label,
            "nodetype": nodetype,
            "x": round(x, 4),
            "y": round(y, 4),
            "z": round(z, 4),
            "quality": _safe_int(loc.get("quality")),
            "hz": hz,
            "timestamp_us": _safe_int(payload.get("timestamp")),
            "sent_at": sent_at,
            "topic": topic,
            "payload": payload,
        }

        if self.embed_meta:
            if cfg is not None:
                packet["config"] = cfg
            if status is not None:
                packet["status"] = status
                if "temp" in status:
                    packet["temp"] = status["temp"]
                if "batt" in status:
                    packet["batt"] = status["batt"]

        self._send_json(packet)

        if not self.quiet and (now - self._last_stats) >= 2.0:
            with self._lock:
                total_pkts = self._sent_packets
                kb = self._sent_bytes / 1024
                n_nodes = len(self._nodes)
            print(
                f"[TX] {sent_at} #{seq:<6} {label} ({node_id}) "
                f"x={packet['x']:>7.3f} y={packet['y']:>7.3f} z={packet['z']:>7.3f} "
                f"q={packet['quality']} {hz:>4.1f}Hz | nodes={n_nodes} total={total_pkts} pkts ({kb:.1f} KB)",
                flush=True,
            )
            self._last_stats = now

    def run(self) -> None:
        targets_str = ", ".join(f"{h}:{p}" for h, p in self.targets)
        print("============================================================", flush=True)
        print("  LEAPS Wi-Fi UDP Full-Node Transmitter (Headless)", flush=True)
        print(f"  Source MQTT : mqtt://{self.mqtt_host}:{self.mqtt_port}", flush=True)
        print(f"  UDP Target  : {targets_str}", flush=True)
        print(f"  Embed Meta  : {self.embed_meta} | Snapshot every: {self.snapshot_interval}s", flush=True)
        if self.bind_ip:
            print(f"  Bind Local  : {self.bind_ip}", flush=True)
        print("  Press Ctrl+C to stop.", flush=True)
        print("============================================================", flush=True)

        self._client.connect_async(self.mqtt_host, self.mqtt_port, keepalive=30)
        self._client.loop_start()
        try:
            while self._running:
                time.sleep(0.5)
                if (
                    self.snapshot_interval > 0
                    and (time.time() - self._last_snapshot) >= self.snapshot_interval
                ):
                    self._last_snapshot = time.time()
                    self._broadcast_cached_snapshots()
        finally:
            self.stop()

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        try:
            self._client.disconnect()
            self._client.loop_stop()
        except Exception:
            pass
        try:
            self._sock.close()
        except Exception:
            pass
        print("[TX] Stopped.", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LEAPS MQTT -> Wi-Fi UDP Full-Node JSON Transmitter")
    parser.add_argument("--mqtt-host", default=os.getenv("LEAPS_MQTT_HOST", "localhost"))
    parser.add_argument("--mqtt-port", type=int, default=int(os.getenv("LEAPS_MQTT_PORT", "1883")))
    parser.add_argument("--mqtt-user", default=os.getenv("LEAPS_MQTT_USER", "leaps"))
    parser.add_argument("--mqtt-pass", default=os.getenv("LEAPS_MQTT_PASS", "leaps"))
    parser.add_argument("--network", default=os.getenv("LEAPS_NETWORK_ID", "+"))
    parser.add_argument(
        "--target",
        action="append",
        help="Destination IP (repeatable). Defaults to auto-detected Wi-Fi subnet broadcast.",
    )
    parser.add_argument("--port", type=int, default=9999, help="UDP destination port (default: 9999)")
    parser.add_argument("--prefix", type=int, default=24, help="Subnet prefix length for broadcast (default: 24)")
    parser.add_argument("--bind", default="", help="Optional local Wi-Fi IP to bind outgoing socket")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH), help="Optional LEAPS Center DB for initial full node seed")
    parser.add_argument("--no-db-seed", action="store_true", help="Do not seed initial node configs from LEAPS Center DB")
    parser.add_argument("--no-embed-meta", action="store_true", help="Do not embed full config/status inside each location packet")
    parser.add_argument(
        "--snapshot-interval",
        type=float,
        default=10.0,
        help="Seconds between full cached config/status/gateway rebroadcasts (0 disables)",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress periodic terminal TX logs")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    local_ip = args.bind or _detect_local_ip()

    if args.target:
        targets = [(ip.strip(), args.port) for ip in args.target if ip.strip()]
    else:
        bcast = _compute_broadcast(local_ip, args.prefix)
        targets = [(bcast, args.port)]

    db_path = None if args.no_db_seed else Path(args.db_path)

    tx = UdpFullTransmitter(
        mqtt_host=args.mqtt_host,
        mqtt_port=args.mqtt_port,
        mqtt_user=args.mqtt_user,
        mqtt_pass=args.mqtt_pass,
        network_id=args.network,
        targets=targets,
        bind_ip=args.bind,
        db_path=db_path,
        embed_meta=not args.no_embed_meta,
        snapshot_interval=args.snapshot_interval,
        quiet=args.quiet,
    )

    def _sig_handler(_signum, _frame):
        tx.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)
    tx.run()


if __name__ == "__main__":
    main()
