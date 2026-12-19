"""Headless LEAPS MQTT -> Wi-Fi UDP JSON Transmitter.

Reads live tag data from the laptop's local LEAPS Mosquitto broker
(mqtt://localhost:1883) and transmits compact JSON packets over Wi-Fi via UDP
broadcast (or unicast to a specific IP). Receiving devices need NO Docker,
NO LEAPS framework, and NO MQTT client—only a UDP socket on the same Wi-Fi.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import signal
import socket
import sys
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional, Tuple

import paho.mqtt.client as mqtt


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


class UdpTagTransmitter:
    """Subscribes to local LEAPS MQTT and forwards compact JSON via UDP."""

    def __init__(
        self,
        mqtt_host: str,
        mqtt_port: int,
        mqtt_user: str,
        mqtt_pass: str,
        network_id: str,
        targets: List[Tuple[str, int]],
        bind_ip: str = "",
        include_anchors: bool = False,
        anchor_interval: float = 10.0,
        quiet: bool = False,
    ) -> None:
        self.mqtt_host = mqtt_host
        self.mqtt_port = mqtt_port
        self.mqtt_user = mqtt_user
        self.mqtt_pass = mqtt_pass
        self.network_id = network_id.strip() or "+"
        self.targets = targets
        self.bind_ip = bind_ip
        self.include_anchors = include_anchors
        self.anchor_interval = anchor_interval
        self.quiet = quiet

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if self.bind_ip:
            self._sock.bind((self.bind_ip, 0))

        self._seq = 0
        self._sent_packets = 0
        self._sent_bytes = 0
        self._last_anchor_tx = 0.0
        self._last_stats = time.time()
        self._node_meta: Dict[str, Dict[str, Any]] = {}
        self._anchors: Dict[str, Dict[str, Any]] = {}
        self._rate_windows: Dict[str, Deque[float]] = {}
        self._running = True

        client_id = f"leaps-wifi-tx-{os.getpid()}-{int(time.time()) % 100000}"
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        if self.mqtt_user:
            self._client.username_pw_set(self.mqtt_user, self.mqtt_pass)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=10)

    def _send_json(self, obj: Dict[str, Any]) -> None:
        data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        for addr in self.targets:
            try:
                self._sock.sendto(data, addr)
                self._sent_packets += 1
                self._sent_bytes += len(data)
            except OSError as exc:
                if not self.quiet:
                    print(f"[UDP ERROR] sendto {addr}: {exc}", flush=True)

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        failed = getattr(reason_code, "is_failure", reason_code != 0)
        if failed:
            print(f"[MQTT] Connection failed: {reason_code}", flush=True)
            return
        topic = f"leaps/{self.network_id}/node/uplink/#"
        client.subscribe(topic, qos=0)
        print(f"[MQTT] Connected to {self.mqtt_host}:{self.mqtt_port} (sub: {topic})", flush=True)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None) -> None:
        print(f"[MQTT] Disconnected ({reason_code}) - auto-reconnecting...", flush=True)

    def _on_message(self, client, userdata, msg) -> None:
        parts = msg.topic.split("/")
        if len(parts) < 6 or parts[0] != "leaps" or parts[2] != "node" or parts[3] != "uplink":
            return

        network_id = parts[1]
        kind = parts[4]
        node_id = parts[5].lower()

        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        if kind == "config":
            meta = self._node_meta.setdefault(node_id, {})
            if payload.get("label"):
                meta["label"] = payload["label"]
            if "anchor" in payload and isinstance(payload["anchor"], dict):
                ac = payload["anchor"]
                loc = ac.get("location") or {}
                ax, ay, az = _safe_float(loc.get("x")), _safe_float(loc.get("y")), _safe_float(loc.get("z"))
                if ax is not None and ay is not None:
                    self._anchors[node_id] = {
                        "id": node_id,
                        "label": meta.get("label") or f"ID{node_id.upper()}",
                        "initiator": bool(ac.get("initiator", False)),
                        "x": round(ax, 4),
                        "y": round(ay, 4),
                        "z": round(az if az is not None else 0.0, 4),
                    }
            return

        if kind == "status":
            meta = self._node_meta.setdefault(node_id, {})
            if payload.get("temp") is not None:
                meta["temp"] = payload["temp"]
            if payload.get("batt") is not None:
                meta["batt"] = payload["batt"]
            return

        if kind != "location":
            return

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
        self._seq += 1
        win = self._rate_windows.setdefault(node_id, deque(maxlen=40))
        win.append(now)
        hz = 0.0
        if len(win) >= 2 and (win[-1] - win[0]) > 0:
            hz = round((len(win) - 1) / (win[-1] - win[0]), 1)

        meta = self._node_meta.get(node_id, {})
        packet: Dict[str, Any] = {
            "type": "tag",
            "seq": self._seq,
            "network_id": network_id,
            "tag_id": node_id,
            "label": meta.get("label") or f"ID{node_id.upper()}",
            "x": round(x, 4),
            "y": round(y, 4),
            "z": round(z, 4),
            "quality": _safe_int(loc.get("quality")),
            "hz": hz,
            "timestamp_us": _safe_int(payload.get("timestamp")),
            "sent_at": datetime.now().strftime("%H:%M:%S.%f")[:-3],
        }
        if "temp" in meta:
            packet["temp"] = meta["temp"]
        if "batt" in meta:
            packet["batt"] = meta["batt"]

        self._send_json(packet)

        if self.include_anchors and self._anchors and (now - self._last_anchor_tx) >= self.anchor_interval:
            self._last_anchor_tx = now
            self._send_json(
                {
                    "type": "anchors",
                    "network_id": network_id,
                    "anchors": list(self._anchors.values()),
                    "sent_at": packet["sent_at"],
                }
            )

        if not self.quiet and (now - self._last_stats) >= 2.0:
            kb = self._sent_bytes / 1024
            print(
                f"[TX] {packet['sent_at']} #{self._seq:<6} "
                f"{packet['label']} ({node_id}) "
                f"x={packet['x']:>7.3f} y={packet['y']:>7.3f} z={packet['z']:>7.3f} "
                f"q={packet['quality']} {hz:>4.1f}Hz | total={self._sent_packets} pkts ({kb:.1f} KB)",
                flush=True,
            )
            self._last_stats = now

    def run(self) -> None:
        targets_str = ", ".join(f"{h}:{p}" for h, p in self.targets)
        print("============================================================", flush=True)
        print("  LEAPS Wi-Fi UDP Transmitter (Headless - no web UI)", flush=True)
        print(f"  Source MQTT : mqtt://{self.mqtt_host}:{self.mqtt_port}", flush=True)
        print(f"  UDP Target  : {targets_str}", flush=True)
        if self.bind_ip:
            print(f"  Bind Local  : {self.bind_ip}", flush=True)
        print("  Press Ctrl+C to stop.", flush=True)
        print("============================================================", flush=True)

        self._client.connect_async(self.mqtt_host, self.mqtt_port, keepalive=30)
        self._client.loop_start()
        try:
            while self._running:
                time.sleep(0.5)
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
    parser = argparse.ArgumentParser(description="LEAPS MQTT -> Wi-Fi UDP JSON Transmitter")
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
    parser.add_argument("--include-anchors", action="store_true", help="Periodically send anchor coordinates too")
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

    tx = UdpTagTransmitter(
        mqtt_host=args.mqtt_host,
        mqtt_port=args.mqtt_port,
        mqtt_user=args.mqtt_user,
        mqtt_pass=args.mqtt_pass,
        network_id=args.network,
        targets=targets,
        bind_ip=args.bind,
        include_anchors=args.include_anchors,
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
