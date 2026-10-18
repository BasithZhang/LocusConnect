# LocusConnect Crowd Monitor — Phase 2

MVP lokal Group 9: **simulator Python → pemrosesan fog Python → dashboard**. Lima tag anonim, tiga zona, dan tiga skenario deterministik. Tata letak tiga halaman, warna Scientific Light + Navy, dan geometri SVG berasal dari handoff Phase 1.

Ini prototipe simulasi, bukan validasi akurasi radio UWB atau standar keselamatan kerumunan. Tidak memerlukan hardware, akun, cloud database, maupun kredensial. Hasil penelitian HW3 tetap **Not run yet**; uji engineering tidak dihitung sebagai 20 eksperimen penelitian.

## Instalasi dan menjalankan

Prasyarat: Python 3.12+ dengan `venv`, akses registry PyPI untuk instalasi pertama. Dependensi langsung dan transitif dikunci dalam `requirements.txt` dan `requirements-dev.txt`.

```sh
cd /workspace/LocusConnect
./scripts/install.sh
./scripts/start.sh
```

Buka server lokal port **8000** di browser pada mesin pengembangan. `scripts/start.sh` menggunakan loopback dan **satu worker**. Semua browser berbagi satu sesi simulator; state hanya di memori. Jangan jalankan banyak worker karena masing-masing akan mempunyai sesi berbeda. Untuk port berbeda: `LOCUSCONNECT_PORT=8001 ./scripts/start.sh`.

Untuk instalasi runtime saja di mesin lain: `python3 -m venv .venv`, lalu `.venv/bin/python -m pip install -r requirements.txt`. Tidak ada npm build, CDN, font eksternal, database, atau proses frontend terpisah. `dist/` berisi source HTML/CSS/JavaScript yang langsung disajikan FastAPI. Membuka HTML sebagai berkas atau memakai static server saja tidak menjalankan Phase 2.

Cek kesiapan lokal: `curl --fail http://127.0.0.1:8000/api/health` dan `curl --fail http://127.0.0.1:8000/api/state`. UI harus menerima frame WebSocket dan menampilkan `Connected` sebelum kontrol digunakan. Restart proses memulai sesi baru pada Dispersed, 0 detik, threshold 0.10, belum berjalan. Filesystem/dependensi dapat dipertahankan oleh snapshot cloud; proses server harus dijalankan lagi pada tugas baru. Gunakan checkout yang tersedia; setiap tugas cloud sudah terisolasi dan tidak memerlukan Git worktree.

## Demonstrasi yang dapat diulang

1. **Dispersed**: klik Start, lalu Pause sekitar 24 s. A/B/C = **2/2/1**.
2. Pilih **Convergence** (mereset waktu, status playback, dan riwayat). Start lalu Pause sekitar 24 s. A/B/C = **3/2/0**; A = 0.125, ditampilkan **0.13 participants/m²**, threshold terlampaui.
3. **Narrow Passage** pada 24 s: **1/1/3**; C = **0.25 participants/m²**. Start/Pause/Resume/Reset mengontrol sumber Python, bukan timer simulasi JavaScript.
4. Klik marker atau gunakan Tab lalu Enter/Space untuk melihat ID, koordinat, dan zona. Peta kecil dapat digeser horizontal; analitik lengkap tetap ada di bawah.
5. Di Configuration, Apply threshold 0.01–0.50 dengan langkah 0.01. Pengubahan mereset sesi dan riwayat; kondisi frame pertama menjadi baseline tanpa menambah event gerakan. Threshold bertahan ketika Reset/ubah skenario; katalog tetap pada baseline 0.10.
6. Experiments & Results menampilkan tepat 20 rencana dari **satu CSV**, tanpa mengubahnya menjadi hasil. Playback demonstrasi bukan eksperimen HW3.

Gerakan kontinu dan deterministik, seed 9, 2 Hz, siklus 48 s, keyframe 24 s. Pause membekukan waktu dan frame sumber. WebSocket tetap mengirim heartbeat dengan frame yang sama; `Paused` berbeda dari `Disconnected`. Lebih dari 2 s tanpa frame baru ketika running, atau tanpa heartbeat, ditandai `Stale`. Koneksi terputus mempertahankan nilai terakhir sebagai historis dan menonaktifkan kontrol; reconnect menerima state terkini dari backend.

## Aturan model

- Tepat `tag_01`…`tag_05`; posisi hilang/tidak valid dilaporkan `invalid`, tidak diganti koordinat rekaan. Posisi sah di luar ruang dilaporkan `outside` dan tidak ditampilkan sebagai marker di dalam ruang.
- Ruang `[0,12) × [0,6)` m; A `[0,4)` = 24 m², B `[4,10)` = 36 m², C `[10,12)` = 12 m². x=4→B, x=10→C, x=12 atau y=6→outside. Origin kiri atas, y bertambah ke bawah.
- Python menghitung okupansi, density = okupansi/luas, peak, dan status **strict `density > threshold` pada nilai tanpa pembulatan**. Browser merender state backend; dua desimal hanya untuk tampilan.
- Satu event `EXCEEDED`/`CLEARED` per transisi; tidak berulang setiap frame. Maksimum 100 event dalam sesi, delapan terbaru ditampilkan.
- `instance_id` membedakan proses backend agar reconnect setelah restart dapat menerima revision baru. `event_time` dari sumber, `received_at` dari penerimaan fog, `processed_at` dari pemrosesan, `emitted_at` dari pengiriman snapshot; timestamp UTC. `frame_id` dan `session_id` membedakan frame/reset, `revision` mengurutkan perubahan. Umur frame memakai jam monotonic browser sejak frame diterima, bukan pengurangan jam server/browser.
- Ground truth bersih dan observed positions disimpan sebagai objek terpisah; Phase 2 tidak menambahkan noise/delay. Timestamps ini belum merupakan pengukuran latensi alert yang terlihat.

## Pemeriksaan engineering

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
node --check dist/app.js
```

Browser QA memerlukan Chromium terpasang (di lingkungan cloud ini tersedia). Dari direktori proyek, saat server sedang berjalan dan tidak sedang dipakai untuk demo lain:

```sh
.venv/bin/python checks/verify-browser.py --base-url http://127.0.0.1:8000
.venv/bin/python checks/verify-restart.py
```

Uji browser menggunakan server nyata, mengubah sesi demo, menunggu keyframe pada 2 Hz, memeriksa kontrol/WS/freshness dan ketiga halaman di desktop 1440×1000 serta ponsel 390 px, lalu menyimpan screenshot dan laporan di `verification/`. Tidak mengisi hasil penelitian. Hasil aktual, batas verifikasi, dan daftar screenshot ada di [verification/PHASE2_QA.md](verification/PHASE2_QA.md).

## Source dan batas lingkup

| Lokasi | Isi |
|---|---|
| `backend/` | Simulator, model zona/fog, lifecycle sumber, REST dan WebSocket FastAPI |
| `dist/` | UI aktif dari Phase 1, kini merender state Python |
| `tests/`, `checks/verify-browser.py` | Uji engineering dan browser nyata |
| `docs/API_CONTRACT.md` | Kontrak data dan kontrol lokal |
| `evaluation/PLANNED_TEST_CATALOG.csv` | Satu sumber 10 normal + 10 congested; seluruh hasil belum dijalankan |
| `requirements/` | HW3, spesifikasi Phase 0, review/addendum |
| `design/` | Referensi visual historis Phase 1 dan token |
| `reference/phase1/` | Handoff asli utuh, termasuk browser mock dan checksum aslinya; tidak dimuat aplikasi aktif |
| `SOURCE_VERSION.json` | Provenance implementasi Phase 2 |

HW3 tetap acuan penelitian; dokumen Phase 0/1 menjelaskan baseline desain, bukan bukti persetujuan dosen/tim. Empat belas checksum handoff diperiksa sebelum import. Metadata, tautan review, dan QA di `reference/phase1/` bersifat historis.

Belum termasuk: 20 controlled research runs, fixtures eksplisit noise/delay dan crossing windows, confusion metrics, density error, browser render acknowledgement/latency measurement, DBSCAN, hardware UWB, atau validasi proyektor fisik. Itu pekerjaan lanjutan; tidak ada angka keberhasilan yang di-hardcode. Source dan bukti QA Phase 2 tersedia dalam repositori ini. Publikasi snapshot lingkungan cloud dikelola terpisah dari penyimpanan source GitHub; lihat `verification/ENVIRONMENT_SETUP.md`.
