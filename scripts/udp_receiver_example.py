"""Zero-dependency receiver for full LEAPS Wi-Fi UDP JSON packets.

Copy this single file to any other device on the same Wi-Fi (Windows, Linux,
macOS, Raspberry Pi). NO Docker, NO LEAPS framework, NO MQTT, and NO pip
packages required—only Python 3 standard library.

Receives:
  - "tag"            : extracted x/y/z + raw MQTT payload + embedded config/status
  - "config"         : full node config (label, uwb_mode, tag/anchor settings, RF, MAC, ...)
  - "status"         : full node status (present, downlink, batt, temp, ...)
  - "gateway_status" : full gateway status (uwb, srv, origins, profile, ...)
  - other uplink kinds forwarded verbatim with original MQTT topic & payload
"""

import json
import socket

PORT = 9999


def main() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", PORT))
    print(f"Listening for full LEAPS UDP packets on 0.0.0.0:{PORT} ... (Ctrl+C to stop)")

    nodes = {}

    try:
        while True:
            raw, addr = sock.recvfrom(8192)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue

            ptype = data.get("type")
            node_id = data.get("node_id") or data.get("tag_id")

            if node_id:
                entry = nodes.setdefault(node_id, {})
                if data.get("label"):
                    entry["label"] = data["label"]
                if data.get("nodetype"):
                    entry["nodetype"] = data["nodetype"]
                if data.get("config"):
                    entry["config"] = data["config"]
                if data.get("status"):
                    entry["status"] = data["status"]

            if ptype == "tag":
                cfg = data.get("config") or {}
                uwb_mode = cfg.get("uwb_mode", "-")
                tag_cfg = cfg.get("tag") or {}
                rate_nom = tag_cfg.get("update_rate_nominal", "-")
                print(
                    f"[{data.get('sent_at', '--')}] TAG #{data.get('seq')} from {addr[0]} | "
                    f"{data.get('label')} ({node_id}) "
                    f"x={data['x']:>7.3f} y={data['y']:>7.3f} z={data['z']:>7.3f} "
                    f"q={data.get('quality')} {data.get('hz', 0):.1f}Hz | "
                    f"mode={uwb_mode} rate_nom={rate_nom} temp={data.get('temp', '-')}",
                    flush=True,
                )
            elif ptype == "config":
                payload = data.get("payload") or {}
                role = data.get("nodetype") or ("ANCHOR" if "anchor" in payload else "TAG" if "tag" in payload else "NODE")
                if "anchor" in payload:
                    loc = (payload["anchor"] or {}).get("location") or {}
                    extra = f"initiator={payload['anchor'].get('initiator')} pos=({loc.get('x')},{loc.get('y')},{loc.get('z')})"
                else:
                    tc = payload.get("tag") or {}
                    extra = f"le={tc.get('location_engine')} low_pwr={tc.get('low_power')} stat_det={tc.get('stationary_detection')}"
                print(
                    f"[{data.get('sent_at', '--')}] CONFIG [{role}] {data.get('label')} ({node_id}) | "
                    f"uwb={payload.get('uwb_mode')} ble={payload.get('ble')} {extra}",
                    flush=True,
                )
            elif ptype == "status":
                payload = data.get("payload") or {}
                print(
                    f"[{data.get('sent_at', '--')}] STATUS {data.get('label')} ({node_id}) | "
                    f"present={payload.get('present')} temp={payload.get('temp')} batt={payload.get('batt')}",
                    flush=True,
                )
            else:
                print(
                    f"[{data.get('sent_at', '--')}] {str(ptype).upper()} {data.get('topic')} | "
                    f"{json.dumps(data.get('payload', data.get('raw')), separators=(',', ':'))[:160]}",
                    flush=True,
                )
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
