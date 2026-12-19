# LEAPS UWB → LocusConnect Network Packet Transmission

This document explains how a tag position packet travels from the physical UWB hardware all the way to both:

1. **The LocusConnect Web Dashboard** (`http://127.0.0.1:8000/#leaps`) via **Server-Sent Events (SSE)**.
2. **Other devices on the same Wi-Fi network** (no Docker, no LEAPS, no MQTT required) via **UDP JSON broadcast / unicast**.

---

## 1. End-to-End Architecture

```mermaid
flowchart LR
    TAG["UWB Tag<br/>(e.g. dc17, 0132)"] -->|"UWB Radio<br/>TWR / Location"| ANC["Anchors + Initiator<br/>(PAN 0x0fff)"]
    ANC -->|"UWB Backhaul"| GW_HW["Gateway Anchor<br/>(USB port #2)"]
    GW_HW -->|"USB / usbipd-win<br/>into WSL 2"| GW_DK["leaps_gateway<br/>(Docker)"]
    GW_DK -->|"TCP :7777"| SRV["leaps_server<br/>(Docker)"]
    SRV -->|"MQTT TCP :1883<br/>user: leaps"| MQ["leaps_mosquitto<br/>(Docker)"]

    MQ -->|"MQTT Sub<br/>leaps/+/node/uplink/#"| TX["scripts/udp_transmitter.py<br/>(Headless Python)"]
    TX -->|"UDP Broadcast :9999<br/>(e.g. 192.168.51.255)"| RX["Other Wi-Fi Devices<br/>(udp_receiver_example.py)"]

    MQ -->|"MQTT Sub<br/>leaps/+/node/uplink/#"| BE["backend/leaps_stream.py<br/>(FastAPI Lifespan)"]
    BE -->|"SSE /api/leaps/stream<br/>Compact JSON bytes"| UI["LocusConnect UI<br/>(dist/leaps.js)"]
```

---

## 2. Hop-by-Hop Breakdown

| Hop | From → To | Protocol / Port | Payload / Notes |
| --- | --- | --- | --- |
| **1. RF Ranging** | UWB Tag → Anchors | UWB (PAN `0x0fff`, Ch 9) | Tag computes `(x, y, z, quality)` via its onboard Location Engine and sends it over UWB. |
| **2. USB Bridge** | Gateway Board → `leaps_gateway` | USB via `usbipd-win` (WSL 2) | Passed into the privileged Docker container (`VID:PID 1915:e8e3`). |
| **3. Gateway → Server** | `leaps_gateway` → `leaps_server` | TCP `:7777` | Binary protobuf/TLV backhaul frames containing node status, config, and locations. |
| **4. Server → Broker** | `leaps_server` → `leaps_mosquitto` | MQTT 3.1.1 TCP `:1883` | Publishes JSON to `leaps/<network_id>/node/uplink/<kind>/<node_id>` (credentials: `leaps` / `leaps`). |
| **5a. Wi-Fi Distribution** | `scripts/udp_transmitter.py` → Wi-Fi Clients | UDP `:9999` (Broadcast or Unicast) | Subscribes to both `node/uplink/#` and `gateway/uplink/#`, forwards **full unmodified MQTT JSON** (`topic` + `payload`) for every node & gateway message, embeds cached full `config` + `status` in every `tag` packet, and periodically rebroadcasts cached configs/statuses every 10 s (all packets fit under 1500 B MTU). |
| **5b. Local Dashboard** | `backend/leaps_stream.py` → Browser (`#leaps`) | HTTP SSE `/api/leaps/stream` | Serializes each event once to compact UTF-8 bytes and pushes to connected browsers; skipped entirely if no SSE clients are connected. |

---

## 3. MQTT Topics Consumed on the Host Laptop

Both `scripts/udp_transmitter.py` and `backend/leaps_stream.py` subscribe to:

```text
leaps/+/node/uplink/#
leaps/+/gateway/uplink/#
```

Three uplink message types are processed:

1. **Location** (`leaps/0fff/node/uplink/location/<tag_id>`)
   ```json
   {
     "location": {
       "x": 3.356,
       "y": 4.881,
       "z": -1.215,
       "quality": 11
     },
     "timestamp": "1797673895118000"
   }
   ```
2. **Config** (`leaps/0fff/node/uplink/config/<node_id>`) — Used to resolve human-readable labels (e.g. `IDDC17`, `ID0132`) and anchor reference positions/initiator flags.
3. **Status** (`leaps/0fff/node/uplink/status/<node_id>`) — Used to attach `temp` (°C), `batt` (%), and `present` metadata.

---

## 4. Transmitted UDP Packet Format (Wi-Fi)

`scripts/udp_transmitter.py` normalizes the MQTT topics and transmits one compact UTF-8 JSON object per UDP datagram (no trailing newline, `separators=(',', ':')`):

### Tag Location Packet (`"type": "tag"`)
Includes extracted coordinates plus the full MQTT `payload` and cached full node `config` + `status` (disable embedding with `--no-embed-meta` if you want ~200-byte packets):
```json
{
  "type": "tag",
  "seq": 42,
  "scope": "node",
  "kind": "location",
  "network_id": "0fff",
  "node_id": "dc17",
  "tag_id": "dc17",
  "label": "IDDC17",
  "nodetype": "TAG",
  "x": 3.356,
  "y": 4.881,
  "z": -1.215,
  "quality": 11,
  "hz": 10.5,
  "timestamp_us": 1797673895118000,
  "sent_at": "18:14:55.118",
  "topic": "leaps/0fff/node/uplink/location/dc17",
  "payload": {"location":{"x":3.356,"y":4.881,"z":-1.215,"quality":11},"timestamp":"1797673895118000"},
  "config": {"label":"IDDC17","uwb_mode":"UWB_MODE_ACTIVE","ble":true,"leds":true,"fw_update":true,"tag":{"location_engine":true,"low_power":false,"stationary_detection":true,"update_rate_nominal":1,"update_rate_stationary":1,"reference_location":{"x":"NaN","y":"NaN","z":"NaN","quality":100}}},
  "status": {"present":true,"downlink":true,"batt":0,"batt_state":0,"temp":26},
  "temp": 26,
  "batt": 0
}
```

### Full Node Config / Status / Gateway Packets
Forwarded immediately when received on MQTT (and cached configs/statuses/gateway messages are rebroadcast one-per-packet every `--snapshot-interval` seconds, default `10`, seeded read-only from `leaps-center-web.db` if present unless `--no-db-seed` is set):
```json
{"type":"config","seq":43,"scope":"node","kind":"config","network_id":"0fff","node_id":"47a5","label":"ID47A5","nodetype":"ANCHOR_GATEWAY","topic":"leaps/0fff/node/uplink/config/deca863a450047a5","sent_at":"18:15:00.000","payload":{"label":"ID47A5","uwb_mode":"UWB_MODE_ACTIVE","anchor":{"initiator":true,"location":{"x":3.106,"y":5.813,"z":0,"quality":100},"routing":"ROUTING_ON","bridge":false},"uwb_rf":{"chnl":9,"rf_cpl":0,"pcode":11},"uwb_net":{"net_id":4095},"mac":[...],"inet":{...}}}
```
```json
{"type":"status","seq":44,"scope":"node","kind":"status","network_id":"0fff","node_id":"dc17","label":"IDDC17","nodetype":"TAG","topic":"leaps/0fff/node/uplink/status/dc17","sent_at":"18:15:00.010","payload":{"present":true,"downlink":true,"batt":0,"batt_state":0,"temp":26}}
```
```json
{"type":"gateway_status","seq":45,"scope":"gateway","kind":"status","network_id":"0fff","node_id":"deca863a450047a5","topic":"leaps/0fff/gateway/uplink/status/deca863a450047a5","sent_at":"18:15:00.020","payload":{"present":true,"uwb":"CONNECTED","srv":"CONNECTED","temp":30,"origins":[...],"profile":{...}}}
```
Any other uplink topic (e.g. `iot`, `stats`) is forwarded verbatim with its original `topic` and `payload` (or `raw` string for non-JSON messages).

---

## 5. Why UDP Broadcast for Live Demo Wi-Fi Sharing?

- **Zero setup on receiving devices:** Receivers do not install Docker, LEAPS, MQTT brokers, or Python third-party packages (`scripts/udp_receiver_example.py` uses only `socket` and `json`).
- **Low latency & no head-of-line blocking:** Each tag position is ~200 bytes (well below standard Wi-Fi MTU of 1500 bytes), so a dropped packet never stalls newer coordinates.
- **Broadcast vs. Unicast:**
  - By default, `udp_transmitter.py` detects the laptop's outbound IPv4 address and broadcasts to the `/24` subnet broadcast (e.g. `192.168.51.255:9999`), allowing multiple receivers to listen simultaneously.
  - On Wi-Fi networks that block broadcast or enable AP client isolation, use unicast instead:
    ```powershell
    python scripts/udp_transmitter.py --target 192.168.51.42 --port 9999
    ```
  - You can repeat `--target` to send directly to multiple receivers.

---

## 6. Sequence of a Single Update

```mermaid
sequenceDiagram
    participant Tag as UWB Tag (dc17)
    participant Mosq as leaps_mosquitto (:1883)
    participant Tx as udp_transmitter.py
    participant Rx as Receiver Device (:9999)
    participant API as LocusConnect (FastAPI)
    participant Web as Browser (#leaps)

    Tag->>Mosq: Publish JSON via Gateway + Server
    par Wi-Fi Headless Transmission
        Mosq->>Tx: MQTT message (leaps/0fff/node/uplink/location/dc17)
        Tx->>Rx: UDP datagram (compact JSON, ~200 B)
    and Integrated Dashboard (optional)
        Mosq->>API: MQTT message (leaps/0fff/node/uplink/location/dc17)
        API->>Web: SSE frame (pre-encoded UTF-8 bytes)
        Web->>Web: Coalesced rAF render (cached BG canvas + incremental table)
    end
```

---

## 7. Quick Start

### Host Laptop — Headless Wi-Fi Transmitter (no web UI)
```powershell
scripts\start_wifi_tx.bat
# or:
python scripts\udp_transmitter.py
# unicast to a specific receiver IP:
python scripts\udp_transmitter.py --target 192.168.51.XX --port 9999
# ultra-compact location packets (without embedded config/status):
python scripts\udp_transmitter.py --no-embed-meta
# disable periodic full config/status rebroadcast:
python scripts\udp_transmitter.py --snapshot-interval 0
```

### Receiver Device — Zero Dependencies
Copy `scripts/udp_receiver_example.py` to the other device and run:
```bash
python3 udp_receiver_example.py
```

### Host Laptop — Full LocusConnect Dashboard (optional)
```powershell
scripts\start.bat
# Open http://127.0.0.1:8000/#leaps
```

---

## 8. Troubleshooting

- **Receiver sees no packets (broadcast):** Check that the receiving device allows **inbound UDP port `9999`** through its firewall, and verify both devices are on the same Wi-Fi subnet. If the router filters broadcast traffic, pass `--target <receiver-ip>` on the sender.
- **Wrong subnet prefix:** If your Wi-Fi isn't `/24`, pass `--prefix <N>` (e.g. `--prefix 16`) or `--target <broadcast-or-ip>`.
- **Multiple network adapters (VPN / Docker / Ethernet):** Pass `--bind <wifi-ip>` (e.g. `--bind 192.168.51.36`) to force outgoing UDP packets onto your Wi-Fi interface.
- **No data entering MQTT:** Confirm `leaps_mosquitto`, `leaps_server`, and `leaps_gateway` containers are running and the USB gateway board is attached to WSL 2 via `usbipd`.
- **Packet drops:** Compare consecutive `seq` values on the receiver; occasional drops are normal over Wi-Fi UDP.
