"""Zero-dependency receiver for LEAPS Wi-Fi UDP JSON packets.

Copy this single file to any other device on the same Wi-Fi (Windows, Linux,
macOS, Raspberry Pi). NO Docker, NO LEAPS framework, NO MQTT, and NO pip
packages required—only Python 3 standard library.
"""

import json
import socket

PORT = 9999


def main() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", PORT))
    print(f"Listening for LEAPS UDP tag packets on 0.0.0.0:{PORT} ... (Ctrl+C to stop)")

    try:
        while True:
            raw, addr = sock.recvfrom(4096)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue

            if data.get("type") == "tag":
                print(
                    f"[{data.get('sent_at', '--')}] from {addr[0]} | "
                    f"tag={data['tag_id']} ({data.get('label')}) "
                    f"x={data['x']:>7.3f}  y={data['y']:>7.3f}  z={data['z']:>7.3f}  "
                    f"q={data.get('quality')}  {data.get('hz', 0):.1f}Hz",
                    flush=True,
                )
            elif data.get("type") == "anchors":
                print(f"[ANCHORS] {len(data.get('anchors', []))} anchors received", flush=True)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
