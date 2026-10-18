# LocusConnect Crowd Monitor - Phase 1

Prototipe visual tiga halaman untuk Group 9. **Siap direview; belum menjadi MVP fog/backend.**

## Mulai di sini

1. Buka tautan preview privat yang diberikan di percakapan, atau buka `dist/index.html` setelah ZIP diekstrak. Tidak perlu instalasi atau internet untuk versi lokal.
2. Di **Live Monitor**, pilih **Convergence**, klik **Start**, lalu **Pause** sekitar 24 detik. Acuan keyframe: A/B/C = **3/2/0**; Zone A = 3/24 = **0.125**, ditampilkan **0.13 participants/m²**.
3. Pilih **Narrow Passage**. Pergantian skenario mereset waktu dan log. Jalankan hingga sekitar 24 detik: A/B/C = **1/1/3**; Zone C = **0.25 participants/m²**.
4. Coba **Pause / Resume / Reset**, klik marker 1-5, buka dua halaman lain, dan ubah threshold di **Configuration**. Tombol Apply mereset sesi demo.
5. **Experiments & Results** berisi 20 kasus rencana, bukan hasil. Seluruh nilai pengukuran tetap **Not run yet**.

Halaman, notasi, geometri, serta perilaku mengikuti `requirements/PHASE0_DESIGN_SPEC_v1.md`; `requirements/Group 9_HW3.pdf` tetap menjadi sumber ketentuan penelitian.

## Yang sudah berfungsi

- Navigasi tiga halaman; tata letak responsif Scientific Light + Navy.
- Tepat lima tag simulasi yang bergerak pada lintasan berulang dan deterministik; tiga skenario; frame demo 2 Hz.
- Peta SVG, okupansi, density, shading, status threshold, serta event log dari satu snapshot demo yang sama.
- Start/Pause/Resume/Reset, pemilihan tag, threshold eksperimental yang dapat disesuaikan.
- Status fog **Not connected** dan umur frame **browser**, tanpa angka performa backend rekaan.

## Batas Phase 1

Seluruh interaksi data adalah **MOCK / DEMO di browser**. Tidak ada Python fog node, WebSocket, database, physical UWB, DBSCAN, eksperimen noise/delay yang dijalankan, ataupun hasil evaluasi penelitian. Label normal/congested di katalog hanyalah kelas referensi untuk aturan eksperimen, bukan tingkat keselamatan nyata.

Pemeriksaan logika dan wiring DOM telah dijalankan. Browser QA, screenshot, paint timing, serta uji proyektor/perangkat nyata belum dilakukan. Lihat `verification/PHASE1_QA.md` untuk bukti dan batas verifikasi.

## Isi handoff

| Lokasi | Fungsi |
|---|---|
| `dist/` | Source preview yang dapat langsung dibuka; tanpa dependency eksternal |
| `design/PHASE1_DESIGN_REFERENCE.md` | Susunan halaman, komponen, token, perilaku mock, dan panduan screenshot |
| `design/design-tokens.json` | Token warna, ukuran, spacing, dan breakpoint |
| `evaluation/PLANNED_TEST_CATALOG.csv` | 10 normal + 10 congested; seluruh observed result kosong |
| `checks/` | Pemeriksaan engineering preview; bukan eksperimen HW3 |
| `verification/PHASE1_QA.md` | Hasil pemeriksaan serta keterbatasannya |
| `requirements/` | Ketentuan HW3 dan spesifikasi Phase 0 yang dipakai |
| `PHASE2_WORK_PROMPT.txt` | Instruksi handoff untuk implementasi lokal tahap berikutnya |

## Pemeriksaan source (opsional)

Memerlukan Node.js; tidak diperlukan untuk menjalankan preview.

```sh
node checks/verify-model.cjs
node checks/verify-ui.cjs
```

Kalau browser membatasi pembukaan file langsung, jalankan server statis dari folder ini:

```sh
python -m http.server 8765 --directory dist
```

Lalu buka `http://localhost:8765`. Ini hanya menyajikan preview statis, bukan backend fog.

Tahap berikutnya: review tampilan ini, lalu gunakan source dan dokumen yang sama untuk Phase 2. Jangan memulai website produksi kedua yang tidak terhubung dengan desain ini. Tidak ada persetujuan desain dari dosen atau anggota tim yang diasumsikan.
