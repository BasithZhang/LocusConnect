# LocusConnect Crowd Monitor — Phase 3

> **Update (cell grid rule):** zones A / B / C and the 0.01–0.50 density threshold described below were replaced by square grid cells (default 1 m, alert at >= 5 people per cell). See [CELL_GRID_RULE.md](docs/CELL_GRID_RULE.md). The rest of this document is kept as the original specification.

> **Update (crowd analytics):** Crowd Insights, Live Operations, the Crowd Companion attendee app and the Exhibitor Portal run on the simulated venue runs. See [CROWD_ANALYTICS.md](docs/CROWD_ANALYTICS.md).

Prototipe lokal Group 9: **simulator Python → fog processor Python → dashboard**. Phase 2 menyediakan lima tag, tiga zona, tiga preset demonstrasi, dan kontrol realtime. Phase 3 menambahkan **20 fixture eksperimen yang dapat diulang**, runner melalui fog yang sama, hasil terukur, serta acknowledgement browser untuk respons alert. Tiga halaman, geometri SVG, dan Scientific Light + Navy tetap dipertahankan.

Ini studi simulasi lima tag dengan threshold eksperimental, bukan validasi radio UWB atau sertifikasi keselamatan kerumunan. Tidak membutuhkan hardware, akun, database, maupun kredensial. Hasil hanya tampil sesudah run sungguhan selesai; target boleh tidak tercapai dan tidak di-hardcode sebagai keberhasilan.

## Instalasi dan server

Diuji pada Linux dengan Python 3.12. Prasyarat Python 3.12+ dan `venv`; registry PyPI diperlukan saat instalasi pertama. Dependensi langsung/transitif dikunci dalam `requirements.txt` dan `requirements-dev.txt`.

```sh
cd /workspace/LocusConnect
./scripts/install.sh
./scripts/start.sh
```

Gunakan browser lokal pada port **8000**. Server bind ke **127.0.0.1**, satu worker; semua browser berbagi satu sesi. `LOCUSCONNECT_PORT=8001 ./scripts/start.sh` memilih port lain. Jangan gunakan banyak worker karena masing-masing memiliki state/runner berbeda. Tidak ada npm build, CDN, font eksternal, database, atau proses frontend terpisah. Membuka HTML sebagai berkas atau memakai static server saja tidak menjalankan backend.

Cek kesiapan: `curl --fail http://127.0.0.1:8000/api/health`, lalu `/api/state`. UI harus menerima WebSocket dan menampilkan Connected sebelum kontrol digunakan. Restart memulai demo Dispersed, waktu0, threshold0.10, belum berjalan; hasil eksperimen yang sudah selesai tetap dimuat dari disk.

Untuk runtime saja di mesin lain: `python3 -m venv .venv`, lalu `.venv/bin/python -m pip install -r requirements.txt`. Chromium dan Playwright hanya diperlukan untuk menjalankan evaluasi browser/QA otomatis. Lingkungan cloud ini menyediakan Chromium; di Linux lain pasang Chromium melalui package manager OS. `scripts/install.sh` memasang dependensi pengembangan termasuk Playwright.

## Demonstrasi Phase 2

1. Dispersed → Start → Pause sekitar24s: A/B/C **2/2/1**.
2. Convergence sekitar24s: **3/2/0**; A=0.125, ditampilkan **0.13 participants/m²**, threshold terlampaui.
3. Narrow Passage sekitar24s: **1/1/3**; C=**0.25 participants/m²**.
4. Start/Pause/Resume/Reset mengontrol sumber Python. Pergantian skenario/threshold mereset waktu dan riwayat; threshold bertahan ketika Reset/ubah skenario. Klik marker atau Tab+Enter/Space untuk inspeksi posisi.

Preset bersih, seed9, 2Hz, siklus48s. Pause membekukan frame sumber; heartbeat tetap berjalan. Stale berarti >2s tanpa frame saat running atau tanpa heartbeat. Disconnected berbeda dari Paused; nilai lama diberi label historis. Demo tidak pernah mengisi hasil penelitian.

## Menjalankan studi 20 kasus

Pada **Experiments & Results**, klik **Run controlled evaluation**. Browser terdaftar ini menjadi pengamat yang diukur. UI beralih ke Live dan memosisikan panel Threshold events di viewport. Pertahankan tab dan panel tersebut terlihat selama sekitar **135detik**; berpindah halaman, scroll menjauh, background tab, atau putus koneksi dapat menyebabkan alert tidak diakui dan dihitung gagal. Kontrol demo dikunci selama studi. Cancel menyimpan bukti parsial sebagai cancelled, bukan studi selesai.

Runner browser otomatis memakai UI/protokol yang sama pada server yang sedang berjalan:

```sh
.venv/bin/python scripts/run-evaluation.py --base-url http://127.0.0.1:8000
```

Tambahkan `--headed` di mesin dengan display untuk melihat browser. Script tidak menyusun ACK palsu atau mempercepat jam sumber; source berjalan 2Hz. Ia menyimpan laporan/screenshot browser ke `verification/phase3/`. Script memeriksa struktur dan konsistensi hasil, **tidak memaksakan target tercapai**.

Fixture ada di `evaluation/fixtures.json`: N01–N10 dan C01–C10, 9frame perkasus selama4detik, total180frame. Setiap frame memuat lima koordinat ground truth, okupansi referensi/outside, dan waktu nominal. Titik observasi klasifikasi adalah frame8. Sepuluh crossing bersih memiliki frame/window eksplisit. CSV awal tetap rencana referensi; hasil eksekusi disimpan terpisah, sehingga playback tidak mengubah CSV.

- Noise hanya N09/C09: Gaussian independen x/y pertag/frame, sigma0.05m, seed109/909. Tidak di-clip agar outside tetap terlaporkan.
- Delay hanya N10/C10: uniform0.10–0.35s, seed110/910, lebih kecil dari interval0.5s sehingga tidak terjadi reorder. Waktu UTC sumber dan penerimaan dicatat nyata.
- Parameter dibekukan sebelum run, tidak dicari/diubah agar target lulus. Semua kasus lain noise/delay none. Ground truth dan observed terpisah; fog hanya menerima observed.

Hasil immutable perrun ada di `evaluation/runs/<UUID>/`: fixture salinan, manifest provenance/hash, `frames.jsonl` (sumber, observed, fog, publikasi, ACK), cases, crossings, metrics, dan ringkasan run. `evaluation/latest.json` hanya menunjuk run lengkap20kasus. Run terputus dibuktikan sebagai failed/incomplete saat startup berikutnya. `LOCUSCONNECT_EVALUATION_DIR` memilih direktori hasil lain untuk pengujian kosong/terisolasi; fixture sumber tetap dari repositori.

Halaman Experiments memuat hasil terakhir yang **benar-benar selesai**, termasuk runID, hash, denominator dan tautan artefak. Jika belum ada run lengkap, tampil Not run yet. Run baru yang sedang berjalan/dibatalkan tidak menggantikan hasil lengkap sebelumnya. Seluruh trace hanya data sintetis anonim; tidak ada penyimpanan trajektori peserta fisik.

## Metrik dan waktu alert

Klasifikasi kasus: positive jika salah satu zona melampaui threshold pada frame observasi. Accuracy=(TP+TN)/20, recall=TP/(TP+FN), false-alert rate=FP/(FP+TN). Density MAE adalah rata-rata error absolut pada semua540 pasangan zona-frame; laporan menyebut denominator. Mismatch noise-free dibandingkan referensi eksplisit; noise/delay tidak digabung menjadi klaim akurasi radio.

Denominator respons alert adalah **semua10 crossing ground truth**, terpisah dari20kasus. Untuk tiap crossing, cocokkan satu event EXCEEDED observed di window yang dinyatakan, lalu ACK dari viewer terpilih untuk onset yang masih aktif. Alert terlalu awal/preexisting tidak diberi kredit sebagai onset baru. Onset hilang/ACK hilang tetap gagal; ACK >2s adalah late dan tetap gagal. Ringkasan latensi mencantumkan jumlah sampel yang diakui, sementara pass-rate tetap memakai seluruh crossing.

Waktu mulai = penerimaan update crossing di backend; waktu akhir = penerimaan ACK di backend, keduanya memakai jam monotonic server yang sama. Browser mengirim ACK sesudah DOM alert diperbarui dan dua `requestAnimationFrame`, hanya ketika Live, dokumen dan panel alert terlihat di viewport, state masih sama dan koneksi fresh. Token terikat snapshot yang benar-benar dikirim ke socket terpilih; duplicate/forged/stale/other-viewer ACK ditolak atau idempotent. **Ini proxy render terlihat, bukan pengukuran pasti physical paint atau persepsi manusia.** Target HW3: accuracy≥90%, ≥90% crossing terakui dalam≤2s; hasil aktual dilaporkan meskipun lebih rendah.

## Geometri dan kontrol

Ruang `[0,12)×[0,6)`m, origin kiri atas, y ke bawah. A `[0,4)`=24m²; B `[4,10)`=36m²; C `[10,12)`=12m². x4→B, x10→C, x12 atau y6→outside. Tepat tag_01…tag_05; koordinat invalid/missing dilaporkan invalid tanpa fallback rekaan. Python menghitung okupansi/density/status **strict `density > threshold` tanpa pembulatan**; browser menampilkan dua desimal. Threshold demo0.01–0.50 langkah0.01; fixture studi selalu0.10.

Satu event EXCEEDED/CLEARED pertransisi, maksimum100 dalam demo, delapan terbaru tampil. Reset/reconfiguration menjadikan frame awal baseline tanpa event gerakan. `instance_id` membedakan restart, `session_id` membedakan reset, revision mengurutkan state. `event_time`, `received_at`, `processed_at`, `emitted_at` adalah timestamp UTC; freshness browser memakai umur kedatangan monotonic sendiri.

## Validasi dan bukti

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
node --check dist/app.js
```

Regresi browser Phase2 memeriksa keadaan belum dievaluasi. Gunakan server dengan `LOCUSCONNECT_EVALUATION_DIR` menunjuk direktori kosong di luar hasil penelitian (jangan menghapus hasil yang sudah ada), kemudian:

```sh
.venv/bin/python checks/verify-browser.py --base-url http://127.0.0.1:8000
.venv/bin/python checks/verify-restart.py
```

Run tercatat `4f383311-bd33-48cf-a7cd-5b2ddcb3b358`: accuracy20/20, alert10/10 dalam2s, density MAE0.0023662551440329217 pada540 pasangan zona-frame. Ini hasil pada20fixture/seed yang dinyatakan, bukan generalisasi kinerja. Verifikasi ulang artefak: `.venv/bin/python checks/verify-study.py evaluation/runs/4f383311-bd33-48cf-a7cd-5b2ddcb3b358`.

Source/hasil Phase3: [verification/PHASE3_QA.md](verification/PHASE3_QA.md). Kontrak: [docs/PHASE3_CONTRACT.md](docs/PHASE3_CONTRACT.md). Audit Phase2: [requirements/PHASE2_INDEPENDENT_AUDIT.md](requirements/PHASE2_INDEPENDENT_AUDIT.md). Bukti lama tetap di `verification/PHASE2_QA.md`, `reference/phase1/`; metadata historis bukan hasil evaluasi baru. Tidak ada persetujuan dosen/tim atau keberhasilan final yang diasumsikan.

Source GitHub dan snapshot cloud terpisah. Setiap tugas cloud sudah terisolasi; gunakan checkout yang tersedia tanpa Git worktree kecuali diminta. Dependensi/filesystem dapat disnapshot, proses server harus dijalankan lagi. Publikasi/restorasi lingkungan cloud belum dibuktikan oleh push source; lihat `verification/ENVIRONMENT_SETUP.md`.

Belum termasuk DBSCAN, hardware UWB, radio accuracy, deployment publik, auth, cloud DB, surveilans peserta fisik, atau sertifikasi keselamatan. Tidak diperlukan untuk studi simulasi inti ini.
