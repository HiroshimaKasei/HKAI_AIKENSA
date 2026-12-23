# AIKENSA buku panduan — untuk engineer

## Pendahuluan {#intro}

<!-- line -->
Buku panduan ini untuk engineer yang memasang, menyiapkan, dan merawat AIKENSA: PC, kamera, kalibrasi, PLC, part (resep), model AI, pengumpulan data, dan perawatan. Untuk layar operator (pemeriksaan harian, pilih part, inspeksi, hasil), lihat "Untuk operator".

### Cara kerja

1. Dua kamera (DFK 33UX178, 3072×2048) memotret part.
2. Setiap gambar dikoreksi dari distorsi lensa, lalu digabungkan dengan homografi ke satu **kanvas** (6751×3638 px, dalam koordinat papan templat).
3. Gambar part dipotong dari kanvas menurut **area crop** part tersebut.
4. **Resep** part (langkah seperti deteksi, klasifikasi, dan pengukuran pitch) dijalankan pada gambar part dan menghasilkan OK / NG / RECHECK.
5. Hasilnya disimpan di database dan folder gambar PC ini, lalu dikirim ke MySQL (server pusat).

### Tempat pengaturan disimpan

Pengaturan disimpan di dua tempat: file part dan PC ini. Selalu perhatikan mana yang sedang Anda ubah.

| Disimpan di | Isi | Ke PC lain |
|---|---|---|
| File part (`data/parts/<customer>/<vehicle>/<part>.yaml`) | Resep, varian, area crop, jendela, mm/px, nilai nominal, toleransi, interval pengikatan / pengemasan, waktu tampil hasil, timer inspeksi, pengaturan AI | Dipindahkan dengan paket part (.zip) |
| PC ini (`data/settings/<station id>/`) | Peran kamera, pengaturan gambar, alamat dan timing PLC, tampilan, waktu operasi, retensi gambar, MySQL | Diatur di setiap PC |
| Kalibrasi (`data/calibration/<station id>/`) | Kalibrasi lensa, homografi, penyesuaian manual | Diatur di setiap PC (hanya offset per part yang ikut dalam paket part) |

> [!IMPORTANT] Menyimpan ke file part mengubah semua stasiun
> Nilai yang disimpan di layar part masuk ke file part dan sampai ke setiap stasiun yang memakai file part itu (bila dipindahkan dengan paket). Setiap penyimpanan menyimpan versi sebelumnya di riwayat, dan **Urungkan (n)** mengembalikannya.

> [!NOTE] Tentang Urungkan (n)
> **Urungkan (n)** di kartu mana pun pada layar part membatalkan **perubahan terakhir pada file part**, apa pun perubahannya, bukan hanya perubahan di kartu tersebut.

### Menu

| Menu | Kegunaan |
|---|---|
| Penyiapan | Daftar periksa untuk menyiapkan PC baru |
| Part & resep | Semua pengaturan part; ekspor dan impor paket part |
| Model | Status, impor, penautan, dan riwayat model AI |
| Penampil deteksi | Menjalankan resep pada satu gambar tanpa inspeksi |
| Pengumpulan data | Menyimpan gambar untuk pelatihan model |
| Kalibrasi | Kalibrasi lensa, homografi, kanvas gabungan |
| I/O (PLC) | Status input / output dan event |
| Pengaturan | Pengaturan PC ini (kamera, gambar, PLC, MySQL, dan lainnya) |
| Sistem | Versi, folder, file stasiun |

<!-- end -->
<!-- agc -->
Buku panduan ini untuk engineer yang memasang, menyiapkan, dan merawat AIKENSA di mesin inspeksi AGC: PC, kamera, PLC (Modbus TCP), part, model AI, pengumpulan data, dan perawatan. Untuk layar operator (inspeksi, pilih part, hasil), lihat "Untuk operator".

### Cara kerja

1. PLC terhubung ke AIKENSA lewat Modbus TCP (AIKENSA adalah server, PLC adalah client), lalu menulis nomor part, lot, serial, dan **instruksi**.
2. Saat instruksi inspeksi datang, AIKENSA memakai satu gambar baru dari kamera inspeksi (cam1, DFK 33UX178, 3072×2048). Tidak ada koreksi lensa dan tidak ada penggabungan gambar.
3. Lima **posisi** dari **file part** yang sesuai dengan nomor part PLC dipotong dari gambar kamera.
4. Di setiap posisi, AI melihat apakah ada part. Posisi tanpa part adalah "kosong": bukan OK dan bukan NG.
5. Jika ada part, ujung kiri dan ujung kanannya diperiksa. AI mencari titik ujung dan titik tanda. Jika selisih mendatar kedua titik itu, **Δx** (px), berada di dalam rentang yang diatur untuk part, hasilnya OK. Jika di luar rentang, atau titiknya tidak ditemukan, hasilnya NG. Ujung yang dimatikan tidak diperiksa.
6. Hasil kosong / OK / NG setiap posisi ditulis ke register PLC, dan paling akhir ditulis "status" ([I/O (PLC)](#io)).
7. Hasilnya disimpan di database dan folder gambar PC ini. OK / NG dari cek tape masuk hitungan dan juga dikirim ke MySQL (server pusat).

| Instruksi PLC | Yang dilakukan AIKENSA |
|---|---|
| 0 (siaga) | Mengembalikan hasil yang ditulis untuk PLC ke 0 |
| 1 (cek set) | Memeriksa posisi ujung part. Tidak masuk hitungan |
| 2 (cek tape) | Memeriksa posisi ujung tape. Masuk hitungan dan dikirim ke MySQL |
| 3 (inspeksi ulang) | Pemeriksaannya sama persis dengan cek tape. Biasanya tidak masuk hitungan (dapat dipilih per part) |
| 5 (matikan PC) | Mematikan PC, hanya jika dinyalakan di [Pengaturan → AGC](#agc) (default mati = hanya dicatat) |

> [!IMPORTANT] Jika tidak dapat memeriksa, AIKENSA menjawab NG untuk semua posisi
> PLC tidak perlu menunggu, juga saat gambar kamera tidak datang, model AI tidak dapat dipakai, atau tidak ada file part dengan nomor part dari PLC. Jawabannya adalah NG untuk semua posisi. Tray ini tidak masuk hitungan dan tidak dikirim ke MySQL.

> [!NOTE] Yang tidak ada di mesin ini
> Tidak ada pemeriksaan harian, pemilihan part dari layar, kalibrasi, dan penampil deteksi. Part selalu dipilih oleh PLC.

### Tempat pengaturan disimpan

Pengaturan disimpan di `data` di dalam folder AIKENSA pada PC ini. Pengaturan tidak pindah ke PC lain dengan sendirinya.

| Disimpan di | Isi | Layar untuk mengubahnya |
|---|---|---|
| File part (`data/agc/parts/<ID>.yaml`, satu file per part) | Lima posisi, penanda tray, nilai pemeriksaan (rentang Δx, ambang, dan lainnya), nomor part PLC, slot model dan nama kelas yang dipakai | [Part & resep](#parts) |
| File part sebelumnya (`data/agc/part_history/<ID>/`) | File sebelum setiap penyimpanan | Part & resep → Riwayat |
| PC ini (`data/settings/<station id>/`) | `agc.yaml` = Pengaturan → AGC, `io.yaml` = DIO, `cameras.yaml` = penetapan kamera, `camera_controls.yaml` = gambar. Juga waktu operasi dan masa simpan gambar | [Pengaturan](#settings) |
| Koneksi MySQL (`data/settings/mysql.yaml`) | Server, user ID, password (terenkripsi) | [Pengaturan → MySQL](#mysql) |
| Model AI (`data/models/`) | File model, dan slot mana memakai file mana | [Perintah](#models) |
| Hasil inspeksi | Database (`data/db/aikensa.sqlite3`) dan gambar (`data/images/<tanggal>/agc/`) | — |

### Menu

Empat layar "Produksi" (Dasbor, Pilih part, Inspeksi, Hasil) adalah untuk operator. Engineer memakai layar "Engineering".

| Menu | Kegunaan |
|---|---|
| Penyiapan | Daftar periksa untuk menyiapkan PC baru |
| Part & resep | Posisi dan nilai pemeriksaan setiap part, tes, riwayat |
| Model | Daftar model AI yang terdaftar (hanya dilihat) |
| Pengumpulan data | Hanya menyimpan gambar kamera |
| I/O (PLC) | Register Modbus PLC, DIO, kejadian |
| Pengaturan | Pengaturan PC ini (kamera, gambar, AGC, DIO, MySQL, dan lainnya) |
| Sistem | Versi, folder, file stasiun |

<!-- end -->
> [!NOTE] Layar engineering dapat dikunci
> Dengan kata sandi, hanya orang yang mengetahuinya yang dapat membuka layar engineering. Lihat [Kunci](#lock).

## Instalasi dan memulai {#install}

### Prasyarat

- Windows 11, GPU NVIDIA (RTX 50xx memerlukan driver 570.65 atau lebih baru)
- Git, Node.js LTS, Python 3.11 (64-bit, hanya untuk memasang uv)
- The Imaging Source "IC4 GenTL Driver for USB3Vision Devices"
- WebView2 (bagian dari Windows 11)
- Runtime Microsoft Visual C++ (x64) 14.40 atau lebih baru (https://aka.ms/vs/17/release/vc_redist.x64.exe)

### Instalasi

<!-- line -->
1. Clone repositori **di luar Documents dan Desktop** (mis. `C:\AIKENSA`). Gunakan clone, bukan salinan folder: pembaruan otomatis memerlukannya.
<!-- end -->
<!-- agc -->
1. Clone branch `agc` dari repositori **di luar Documents dan Desktop**: `git clone -b agc https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA`. Gunakan clone, bukan salinan folder: pembaruan otomatis memerlukannya (pembaruan juga mengikuti branch ini).
<!-- end -->
2. Klik dua kali `bat\setup.bat`. Pada PC tanpa GPU NVIDIA, gunakan `setup.bat -Torch cpu`.
3. Instalasi selesai bila jendela diakhiri dengan "SETUP OK".
4. Klik dua kali `bat\create-desktop-shortcut.bat` untuk menaruh ikon AIKENSA di Desktop.

> [!WARNING]
> - Jangan memasang di dalam Documents atau Desktop: "Controlled folder access" Windows mencegah pembuatan folder di sana sehingga instalasi gagal (uv melaporkan os error 2).
> - Jangan pernah menjalankan `uv sync` sendirian: perintah itu menghapus build PyTorch untuk GPU. Untuk memperbaiki dependensi, jalankan `bat\setup.bat` lagi.
> - Jangan gunakan perintah `python` di PC; gunakan `backend\.venv\Scripts\python.exe -m aikensa …`.

### Memulai

- Klik dua kali **AIKENSA** di Desktop. Konsol yang diminimalkan (server) dan jendela layar penuh (http://127.0.0.1:8000) akan terbuka. Menutup konsol akan menghentikan AIKENSA.
- `bat\AIKENSA-browser.bat` membukanya di browser sebagai gantinya.
- Hanya satu AIKENSA yang berjalan per PC: server kedua menolak dijalankan, dan jendela kedua membawa jendela yang sudah terbuka ke depan.

<!-- agc -->
### Yang dilakukan sekali saja di mesin AGC

1. **Tutup program AGC lama** dan matikan autostart-nya. Program itu memakai kamera dan port Modbus 502 yang sama, jadi tidak dapat berjalan bersamaan dengan AIKENSA.
2. Jalankan AIKENSA satu kali. Saat pertama kali dijalankan, PC ini dibuat dari templat "AGC machine (IC4 camera + tape camera + PLC Modbus)" (`data\station\station.yaml`). Nilai kameranya sama dengan AGC lama ([Gambar](#image)).
3. **Firewall**: Windows memblokir koneksi dari luar, jadi PLC belum dapat terhubung. Buka PowerShell dengan **Run as administrator**, lalu jalankan `.\scripts\agc-firewall.ps1` di folder AIKENSA. Koneksi masuk di TCP 502 menjadi diizinkan.
4. **Impor part dan model AI dari AGC lama.** Di PowerShell di folder AIKENSA, jalankan dulu baris 1 (hanya memeriksa). Periksa part dan model yang ditampilkan, lalu jalankan baris 2.

```
backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <folder AGC lama>
backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <folder AGC lama> --apply --results
```

| Opsi | Fungsi |
|---|---|
| `--apply` | Mengimpor file part dan 22 model AI. Tanpa opsi ini, perintah hanya memeriksa dan tidak menulis apa pun |
| `--results` | Juga menyalin hitungan AGC lama (database hasilnya) |
| `--overwrite` | Juga mengganti file part yang sudah ada di PC ini, dan menautkan lagi slot model ke model AGC lama. Tanpa opsi ini, keduanya tetap seperti sekarang |

- Folder AGC lama hanya dibaca. Login MySQL tidak diimpor: ketik di [Pengaturan → MySQL](#mysql).
- Model yang bertanda "MISSING" tidak ditemukan di folder AGC lama. Pastikan foldernya benar.
- Opsi skrip firewall: `-RemoteAddress <IP PLC>` = hanya mengizinkan PLC, `-Port <nomor>` = jika port diubah di Pengaturan → AGC, `-WhatIf` = hanya memeriksa, `-Remove` = menghapus izinnya.

> [!WARNING] Jika impor dijalankan lagi
> Menjalankan `--apply` lagi tidak mengubah file part dan slot model yang sudah ada di PC ini. Dengan `--overwrite`, keduanya kembali seperti di AGC lama. Nilai yang diubah di layar dan model yang didaftarkan sesudahnya tidak dipakai lagi, dan file part sebelumnya tidak disimpan di riwayat.

<!-- end -->
### Mulai saat logon (opsional)

1. Di PowerShell, jalankan `.\scripts\install-autostart.ps1` (`-WhatIf` untuk pratinjau, `-Uninstall` untuk menghapus). Tidak perlu hak administrator.
2. Atur sendiri login otomatis Windows (netplwiz).
3. Saat logon, AIKENSA diperbarui, server dijalankan (dijalankan ulang otomatis bila berhenti), dan jendela layar penuh dibuka.

### Pembaruan otomatis

Setiap kali dimulai, `scripts\update.ps1` melakukan pembaruan git fast-forward, lalu menyinkronkan ulang backend atau membangun ulang UI bila perlu. Bila ada perubahan lokal atau sedang offline, pembaruan tidak dilakukan dan versi saat ini yang dijalankan. Bila GitHub tidak menjawab, koneksi dicoba selama sekitar 1 menit, lalu AIKENSA dimulai secara offline (detik: `AIKENSA_UPDATE_WAIT_S` di `.env`). Log-nya ada di `data\logs\update.log`. Untuk mematikannya, tulis `AIKENSA_AUTO_UPDATE=0` di `.env`.

### Keluar dan memulai ulang

- **Keluar** di header → **Keluar** menghentikan AIKENSA (supervisor logon juga berhenti). Klik dua kali ikon untuk memulainya lagi.
<!-- line -->
- Tombol Keluar hanya ditampilkan di PC stasiun itu sendiri (tidak dari PC lain di LAN). Tombol ini ditolak saat inspeksi sedang berjalan.
<!-- end -->
<!-- agc -->
- Tombol Keluar hanya ditampilkan di PC stasiun itu sendiri (tidak dari PC lain di LAN).
- Tombol ini ditolak saat tray sedang diperiksa. Selama AIKENSA tidak berjalan, PLC tidak mendapat jawaban: hentikan mesin dulu, baru keluar.
<!-- end -->
- Bila server crash, supervisor logon menjalankannya ulang dalam beberapa detik.

## Penyiapan {#setup}

Daftar periksa untuk mulai mengoperasikan PC baru. Kerjakan dari atas ke bawah. Status setiap langkah dibaca dari PC; tekan **Periksa lagi** setelah ada perubahan.

![Penyiapan](img/e-setup.jpg)

<!-- line -->
| # | Langkah | Selesai bila | Di mana |
|---|---|---|---|
| 1 | PC ini (nama stasiun) | Stasiun sudah memiliki nama | [Pengaturan → PC ini](#settings) |
| 2 | Instalasi | AIKENSA berjalan (tanpa GPU, berjalan lambat di CPU) | [Sistem](#system) |
| 3 | Kamera | Kedua kamera berjalan | [Pengaturan → Kamera](#cameras) |
| 4 | Kalibrasi lensa | Setiap kamera sudah dikalibrasi | [Kalibrasi](#calibration) |
| 5 | Menggabungkan dua kamera (homografi) | Homografi valid | [Kalibrasi](#calibration) |
| 6 | Part, model AI, dan crop | Part sudah ada dan modelnya siap | [Part & resep](#parts), [Model](#models) |
| 7 | Kunci engineering (kata sandi) | Kata sandi ada (inspeksi tetap bisa tanpa itu) | [Pengaturan → Kunci](#lock) |

<!-- end -->
<!-- agc -->
| # | Langkah | Selesai bila | Di mana |
|---|---|---|---|
| 1 | PC ini (nama stasiun) | Stasiun sudah memiliki nama | [Pengaturan → PC ini](#pc) |
| 2 | Instalasi | AIKENSA berjalan dan GPU dapat dipakai (tanpa GPU: "Periksa"; inspeksi berjalan lambat di CPU) | [Sistem](#system) |
| 3 | Kamera (kamera inspeksi, kamera tape) | Kedua kamera berjalan. Jika hanya kamera tape yang berhenti, statusnya "Periksa" dan tray tetap diperiksa | [Pengaturan → Kamera](#cameras) |
| 4 | PLC (Modbus TCP) | AIKENSA mendengarkan dan PLC terhubung (selama menunggu PLC: "Periksa") | [Pengaturan → AGC](#agc), [I/O (PLC)](#io) |
| 5 | Part AGC dan model AI | File part ada, model yang dipakai sudah terdaftar, dan nama kelasnya cocok | [Part & resep](#parts), [Model](#models) |
| 6 | MySQL (hasil AGC) | Login sudah diisi dan tidak ada error pengiriman. Pastikan benar-benar terhubung dengan uji koneksi (PC dengan MySQL OFF boleh tetap "Periksa") | [Pengaturan → MySQL](#mysql), [Pengaturan → AGC](#agc) |
| 7 | Kunci engineering (kata sandi) | Kata sandi ada (inspeksi tetap bisa tanpa itu) | [Pengaturan → Kunci](#lock) |

<!-- end -->
- Setiap langkah memiliki badge: Selesai (hijau), Periksa (kuning), Belum dikerjakan (merah). Tombol di sebelah kanan membuka layar tempat langkah itu dikerjakan.
- Bila semuanya selesai: "Semua langkah selesai. Inspeksi dapat dimulai."

<!-- line -->
### Mulai mengoperasikan PC baru

1. Pasang dan jalankan AIKENSA. Saat pertama kali dijalankan, file stasiun PC ini (`data\station\station.yaml`) dibuat dari templat "Lini produksi (2 kamera IC4 + SiO)".
2. Bila muncul "Beri nama stasiun untuk PC ini", masukkan nama di Penyiapan → 1. PC ini.
3. Tetapkan kamera ([Kamera](#cameras)).
4. Lakukan kalibrasi lensa dan homografi ([Kalibrasi](#calibration)).
5. Ekspor paket part di PC sumber dan impor di PC ini ([Ekspor / impor](#transfer)). Jika model sudah diterbitkan, paket kecil tanpa model AI sudah cukup: masukkan kunci akses PC ini di [Pengaturan → Pembaruan model](#updates), lalu model diunduh otomatis.
6. Di [Model](#models), pastikan setiap part berstatus "Siap".
7. Di [Part & resep → Area & jendela](#parts-area), periksa crop dengan gambar dari PC ini.
8. Coba beberapa part di [Penampil deteksi](#detection) lalu tekan **Periksa lagi** di Penyiapan.
9. Siapkan PLC dan MySQL ([Input PLC](#plc), [MySQL](#mysql)).

<!-- end -->
<!-- agc -->
### Mulai mengoperasikan PC baru

1. Pasang branch `agc` dan selesaikan [langkah yang dilakukan sekali saja](#install) (menutup AGC lama, firewall, impor part dan model AI).
2. Bila muncul "Beri nama stasiun untuk PC ini", masukkan nama di Penyiapan → 1. PC ini.
3. Di [Pengaturan → Kamera](#cameras), pilih nomor seri kamera inspeksi (cam1). Periksa juga gambar kamera tape (cam2). Kalibrasi lensa dan homografi tidak diperlukan.
4. Di [Pengaturan → AGC](#agc), periksa alamat dengar untuk PLC (AGC lama: 192.168.3.11) dan port. Setelah PLC terhubung, langkah 4 di Penyiapan menjadi "Selesai".
5. Di [Pengaturan → MySQL](#mysql), ketik login lalu uji koneksinya. Jika tabelnya belum ada, tekan **Siapkan tabel** di Pengaturan → AGC.
6. Di [Part & resep](#parts), buka part satu per satu, pastikan kelima posisi pas dengan tray, lalu lakukan **Tes**.
7. **Periksa warna kamera**: bandingkan gambar tray yang sama di AGC lama dan di layar **Inspeksi** AIKENSA. Jika merah dan biru tertukar pada gambar AGC lama, model AI dilatih dengan warna itu. Pengaturan model (`swap_rb`) harus diubah: hubungi developer.
8. Jalankan tray dari PLC, lalu bandingkan nilai di [I/O (PLC)](#io) dan OK / NG setiap posisi dengan hasil AGC lama. AGC lama dan AIKENSA tidak dapat berjalan bersamaan, jadi jalankan tray yang sama secara bergantian.
9. Tetapkan kata sandi di [Pengaturan → Kunci](#lock) dan, jika perlu, siapkan [mulai saat logon](#install). Terakhir, tekan **Periksa lagi** di Penyiapan.

<!-- end -->
## Pengaturan {#settings}

<!-- line -->
Pengaturan khusus PC ini, dalam beberapa tab: PC ini, Kamera, Gambar, Input PLC, Layar inspeksi, Waktu operasi, Penyimpanan gambar, MySQL, Pembaruan model, SAM 2, Asisten, Agen (MCP), Kunci.

Perilaku umum sebagian besar kartu:

- **Simpan** mencatat nilai di PC ini (`data/settings/<station id>/`).
- **Kembali ke file stasiun** menghapus perubahan di PC ini dan memakai lagi nilai dari file stasiun.
- Nilai yang diubah di PC ini memiliki badge oranye "Diubah di PC ini".

<!-- end -->
<!-- agc -->
Pengaturan khusus PC ini, dalam beberapa tab: PC ini, Kamera, Gambar, AGC, DIO, Waktu operasi, Penyimpanan gambar, MySQL, Kunci.

Perilaku umum sebagian besar kartu:

- **Simpan** mencatat nilai di PC ini (`data/settings/<station id>/`).
- **Kembali ke nilai stasiun** (di Waktu operasi dan Penyimpanan gambar: **Kembali ke file stasiun**) menghapus perubahan di PC ini dan memakai lagi nilai dari file stasiun.
- Nilai yang diubah di PC ini memiliki badge oranye "Diubah di PC ini".

<!-- end -->
### PC ini {#pc}

![Pengaturan → PC ini](img/e-settings-pc.jpg)

1. **Nama stasiun** (wajib, hingga 40 karakter): ditampilkan di header dan pada hasil ekspor. Dapat diubah kapan saja (mis. Line 2, Line 3 JC2D).

<!-- line -->
- **Nomor mesin**: nilai kolom machineNo di MySQL (kosong = tidak ada).
- **ID**: dibuat dari nama komputer Windows; tidak pernah berubah. ID dipakai sebagai nama folder data (`data\settings\<ID>`, `data\calibration\<ID>`).
- **Jenis mesin**: templat stasiun (mis. Lini produksi (2 kamera IC4 + SiO)). Ubah dengan **Ubah jenis mesin…** → **Ubah dan mulai ulang** (tidak saat inspeksi).

> [!NOTE]
> Gambar dalam buku panduan ini diambil di stasiun pengembangan simulasi. Karena itu tertulis "berjalan di stasiun pengembangan", dan jenis mesin serta pengaturan SiO tidak ditampilkan. Stasiun sungguhan menampilkannya.

<!-- end -->
<!-- agc -->
- **ID**: dibuat dari nama komputer Windows; tidak pernah berubah. ID dipakai sebagai nama folder pengaturan (`data\settings\<ID>`).
- **Jenis mesin**: templat stasiun. Di mesin AGC, "AGC machine (IC4 camera + tape camera + PLC Modbus)" memiliki badge "berjalan". Jika diganti dengan jenis lain, AIKENSA dimulai ulang dan inspeksi AGC tidak berjalan lagi. Jangan mengubahnya.

> [!NOTE]
> Gambar dalam buku panduan ini diambil di stasiun simulasi dengan tray yang digambar. Karena itu, beberapa tampilan berbeda di stasiun sungguhan, misalnya badge jenis mesin, pilihan kamera, dan alamat PLC.

<!-- end -->
### Kamera {#cameras}

![Pengaturan → Kamera](img/e-settings-cameras.jpg)

<!-- line -->
**Peran kamera (cam1 = kiri / cam2 = kanan)**: pilih berdasarkan nomor seri, kamera fisik mana yang menjadi cam1 dan mana yang menjadi cam2.

1. Pastikan "Kamera terhubung" menampilkan dua DFK 33UX178 yang ditandai didukung.
2. Untuk cam1 (kiri) dan cam2 (kanan), pilih **Kamera (nomor seri)**. Periksa kiri dan kanan pada gambar langsung; bila terbalik, tekan **Tukar cam1 dan cam2**.
3. **Putar gambar 180°**: sesuaikan dengan cara pemasangan kamera (default templat ON).
4. **fps yang diminta (batas pengambilan)**: default stasiun 15 fps. Nilai yang lebih tinggi menambah beban CPU dan USB.
5. **Pindahkan kalibrasi bersama kamera** (default ON): bila kamera ditukar, kalibrasi lensa, homografi, dan penyesuaian manual mengikuti kamera fisiknya (nomor seri).
6. Tekan **Simpan peran**. Kamera yang diubah akan dimulai ulang dan header menampilkan "Berjalan".

> [!TIP]
> - Mengubah rotasi 180° akan mengonversi kalibrasi secara tepat: tidak perlu kalibrasi ulang.
> - Setelah **mengganti** kamera, tetapkan nomor seri yang baru dan ulangi kalibrasi lensa serta homografi.
> - Hanya DFK 33UX178 (3072×2048) yang dapat digunakan. Model lain ditampilkan sebagai tidak didukung.

<!-- end -->
<!-- agc -->
**Penetapan kamera (cam1 = kamera inspeksi / cam2 = kamera tape)**: pilih kamera mana di PC ini yang menjadi cam1 dan mana yang menjadi cam2.

| | cam1 = kamera inspeksi | cam2 = kamera tape |
|---|---|---|
| Kamera | DFK 33UX178 (USB3, 3072×2048) | Kamera USB biasa (1280×720) |
| Kegunaan | Memeriksa tray | Hanya menampilkan tape |
| Cara memilih | **Kamera (nomor seri)** | **Indeks kamera (DirectShow)** (nomor, dihitung dari 0) |

1. Pastikan "Kamera terhubung" di kanan menampilkan DFK 33UX178 yang ditandai didukung. Kamera tape tidak ada di daftar ini.
2. Untuk cam1, pilih kamera itu di **Kamera (nomor seri)**.
3. Periksa gambar cam2. Jika tidak ada gambar atau yang tampil kamera lain, ubah **Indeks kamera (DirectShow)** menjadi 0, 1, 2 … lalu simpan (default 0).
4. **fps yang diminta (batas pengambilan)**: nilai di file stasiun adalah 25 fps untuk cam1 dan 30 fps untuk cam2. Nilai yang lebih tinggi menambah beban CPU dan USB.
5. Biarkan **Putar gambar 180°** mati. Jika dinyalakan, gambar terputar dan posisi part tidak pas lagi dengan tray.
6. Tekan **Simpan peran**. Kamera yang diubah akan dimulai ulang dan header menampilkan "Berjalan".

- Gambar di atas memakai kamera simulasi. Karena itu tertulis "Simulator (tidak ada yang perlu ditetapkan)" di tempat untuk memilih kamera.

> [!TIP] Setelah kamera inspeksi diganti atau digeser
> Pilih nomor seri yang baru dan simpan, lalu periksa posisi **semua part** di [Part & resep](#parts). Nilai gambar juga dipakai untuk kamera yang baru. Kalibrasi lensa tidak diperlukan.

<!-- end -->
### Gambar {#image}

![Pengaturan → Gambar](img/e-settings-image.jpg)

<!-- line -->
Tampilan langsung cam1 dan cam2 berdampingan, sehingga warna dan kecerahannya dapat dibandingkan. Atur exposure, gain, white balance, hue, saturasi, gamma, black level, ketajaman, kontras, dan pengurangan noise. Perubahan langsung diterapkan ke kamera (periksa di tampilan langsung). **Simpan cam1** / **Simpan cam2** mencatatnya untuk kamera itu; nilai tersebut diterapkan setiap kali AIKENSA dimulai. Nilai mengikuti kameranya (nomor seri): bila cam1 dan cam2 ditukar, setiap kamera tetap memakai nilainya sendiri.

> [!TIP] Rekomendasi
> Setelah pencahayaan final, matikan auto exposure dan auto white balance, lalu simpan nilai tetap. Gambar menjadi stabil, begitu juga hasil AI.

**Menyamakan warna dan kecerahan kamera**

1. Letakkan benda putih yang sama (kertas putih, kartu abu-abu) di depan setiap kamera.
2. Tekan **Pilih area** dan seret kotak di atas bagian putih pada tampilan langsung. **Kecerahan** (0–255) serta R, G, B bagian itu ditampilkan.
3. **① Samakan white balance dan simpan**: mengatur merah dan biru (hijau tetap) agar area itu mencapai **target warna putih**. White balance otomatis dimatikan. R/G dan B/G 1.00 berarti tanpa warna dominan.
4. **② Samakan kecerahan ke 200 dan simpan**: mengubah **gain** atau **waktu eksposur**, sesuai pilihan **Samakan kecerahan dengan**, sampai area itu mencapai kecerahan target. Auto exposure dan auto gain dimatikan; yang tidak dipilih tetap pada nilai saat ini.
5. Lakukan hal yang sama pada kamera lainnya.

Target di kanan atas sama untuk semua kamera PC ini dan dicatat saat kamera disamakan. Pakai nilai yang sama di PC lain agar antar mesin juga sama.

| Target | Isi |
|---|---|
| **① Target warna putih** (R/G, B/G, 0.50–1.50) | Biasanya 1.00 / 1.00 (tanpa warna dominan). Di atas 1: lebih merah (biru). Untuk meniru warna kamera lain, masukkan R/G dan B/G yang tampil pada areanya |
| **② Target kecerahan** (50–240) | Kecerahan bagian putih |
| **Samakan kecerahan dengan** | **Gain**: waktu eksposur tetap, tetapi gain tinggi menambah noise. **Waktu eksposur**: noise tidak bertambah, tetapi benda bergerak menjadi kabur bila terlalu lama (maksimal 100 ms) |

Bila target tidak tercapai, kamera kembali ke nilai lamanya dan tidak ada yang disimpan: pakai cara yang lain atau ubah pencahayaan, lalu samakan lagi. Untuk white balance, bagian yang terlalu terang atau terlalu gelap tidak dapat dipakai.

<!-- end -->
<!-- agc -->
Tampilan langsung cam1 (kamera inspeksi) ada di kiri, cam2 (kamera tape) di kanan. Perubahan langsung diterapkan ke kamera (periksa di tampilan langsung). **Simpan cam1** mencatatnya; nilai tersebut diterapkan setiap kali AIKENSA dimulai. **Kembali ke tersimpan** membatalkan perubahan yang belum disimpan. Kamera tape tidak punya pengaturan yang dapat diubah di layar ini.

cam1 dimulai dengan nilai yang sama seperti AGC lama:

| Pengaturan | Nilai |
|---|---|
| Eksposur otomatis, Gain otomatis, White balance otomatis | Semuanya mati |
| Waktu eksposur | 25000 µs |
| Gain | 20 dB |
| Saturasi | 150 |

> [!WARNING] Ubah nilai ini hanya jika disertai tes
> Model AI dilatih dengan gambar yang diambil memakai nilai ini. Jika kecerahan atau warnanya berubah, keputusannya juga dapat berubah. Setelah mengubahnya, periksa semua part dengan **Tes** di [Part & resep](#parts), dengan part OK dan part NG. Jika hasilnya tidak baik, kembalikan ke nilai pada tabel di atas lalu simpan.

**Menyamakan kecerahan dan warna dengan target**

Gunakan ini jika kecerahan atau warna berubah setelah lampu atau kamera diganti. Hanya kamera inspeksi (cam1) yang dapat disamakan. Catat kecerahan serta R/G dan B/G yang biasa: masukkan sebagai target di kanan atas agar gambarnya kembali seperti semula.

1. Letakkan benda putih (kertas putih, kartu abu-abu) di depan kamera inspeksi.
2. Tekan **Pilih area** dan seret kotak di atas bagian putih pada tampilan langsung. **Kecerahan** (0–255), R, G, B, serta R/G dan B/G bagian itu ditampilkan.
3. **① Samakan white balance dan simpan**: mengatur merah dan biru agar area itu mencapai **target warna putih** (R/G, B/G; 1.00 = tanpa warna dominan). White balance otomatis dimatikan.
4. **② Samakan kecerahan ke 200 dan simpan**: mengubah **gain** atau **waktu eksposur**, sesuai pilihan **Samakan kecerahan dengan**, sampai area itu mencapai **target kecerahan** (50–240). Eksposur otomatis dan gain otomatis dimatikan.
5. Periksa keputusan semua part dengan **Tes**.

- Gain yang tinggi menambah noise. Waktu eksposur yang lama membuat benda bergerak menjadi kabur (maksimal 100 ms).
- Bila kecerahan tidak mencapai target, kamera kembali ke nilai lamanya dan tidak ada yang disimpan. Pakai cara yang lain atau ubah pencahayaan, lalu samakan lagi.
- Bagian yang terlalu terang atau terlalu gelap tidak dapat dipakai untuk white balance.

<!-- end -->
<!-- line -->
### Input PLC {#plc}

![Pengaturan → Input PLC](img/e-settings-plc.jpg)

**Alamat unit SiO (I/O PLC)** (hanya ditampilkan di stasiun sungguhan):

1. Masukkan adapter jaringan PC ini ke jaringan unit SiO (mis. 192.168.0.x / 255.255.255.0).
2. Masukkan **alamat IP** (default 192.168.0.100) dan **port** (default 40001).
3. Tekan **Uji koneksi**. "Unit menjawab. Input 0–15: …" berarti OK. Uji ini hanya membaca input sekali; tidak pernah menulis output.
4. Tekan **Simpan dan hubungkan**. Koneksi langsung disambung ulang dan menampilkan "Terhubung" (tidak saat inspeksi).

**Waktu tombol inspeksi PLC**: tombol inspeksi adalah input 0. Penekanan dikenali bila berlangsung setidaknya "interval polling + debounce".

| Kolom | Default | Penyesuaian |
|---|---|---|
| Interval polling (ms) | 50 | Turunkan bila penekanan singkat terlewat |
| Debounce (ms) | 40 | Naikkan bila noise memicu inspeksi |

Dengan nilai default, penekanan terpendek yang dikenali adalah 90 ms.

### Layar inspeksi {#display}

![Pengaturan → Layar inspeksi](img/e-settings-display.jpg)

- **Waktu tampil**: lama (detik) gambar hasil tetap di layar setelah inspeksi (default 3 s, 0 = sampai diganti secara manual). Nilai milik part sendiri lebih diutamakan.
- **Lebar garis gambar hasil**: ketebalan garis ukur dan bingkai (default ×0.6). Berlaku mulai inspeksi berikutnya.
- **Pemeriksaan harian** (default mati): jika **Pemeriksaan harian sebelum inspeksi** menyala, part hanya dapat diinspeksi selama **Pemeriksaan harian berlaku selama** (default 24 jam) setelah pemeriksaan harian OK di setiap posisi. Jika waktu itu lewat, belum ada pemeriksaan harian, atau yang terakhir NG, layar inspeksi dan pemilihan part menampilkan "**Lakukan pemeriksaan harian dulu**" berwarna merah beserta langkahnya, dan tombol inspeksi ditolak (pemeriksaan harian sendiri selalu bisa). Saat waktunya habis, nomor karyawan juga dihapus sekali, dan orang berikutnya memasukkan nomornya (PPMS tetap). Posisi gauge yang modelnya diperbarui harus diukur ulang. Stasiun tanpa part pemeriksaan harian hanya mendapat pemberitahuan; tidak ada yang dihentikan.

<!-- end -->
<!-- agc -->
### AGC {#agc}

![Pengaturan → AGC](img/e-settings-agc.jpg)

Pengaturan PLC, kegunaan kamera, siklus inspeksi, dan tabel MySQL. Nilai disimpan di PC ini (`data/settings/<station id>/agc.yaml`) dan langsung berlaku. Setiap kartu punya tombol **Simpan** sendiri.

**PLC (server Modbus TCP)**: AIKENSA adalah server; PLC yang menghubunginya.

1. **Alamat dengar**: 0.0.0.0 = semua alamat PC ini (AGC lama: 192.168.3.11). Di sisi PLC, atur alamat IP PC ini.
2. **Port**: standar Modbus adalah 502. Jika diubah, jalankan juga `.\scripts\agc-firewall.ps1 -Port <nomor>` ([Instalasi](#install)).
3. **Simpan** langsung berlaku (tidak saat tray sedang diperiksa).
4. Koneksi sudah benar bila badge di kanan atas menampilkan "mendengarkan" dan "Koneksi PLC 1" (hijau). Jika tertulis "tidak bisa mendengarkan" (merah), alasannya juga ditampilkan dengan warna merah.

**Kamera**: **Kamera inspeksi** yang melihat tray (cam1) dan **Kamera tape (hanya tampilan)** (cam2). Di PC tanpa kamera tape, pilih **tidak ada**.

**Siklus inspeksi**:

| Kolom | Default | Isi |
|---|---|---|
| **Instruksi PLC 5 mematikan PC** | mati | Menyala = instruksi PLC 5 mematikan PC, seperti di AGC lama. Mati = hanya dicatat |
| **Jeda sebelum menulis hasil (ms)** | 150 | Setelah inspeksi, AIKENSA menunggu selama ini sebelum menulis hasil untuk PLC |
| **Tunggu part (ms)** | 2000 | Jika instruksi datang tetapi tidak ada file part dengan nomor part PLC, NG untuk semua posisi dijawab setelah waktu ini |

**MySQL (hasil AGC)**: **Database** (default aikensa_agc) dan **Tabel** (default inspection_results) yang menerima hasil. Login dan ON / OFF ada di [Pengaturan → MySQL](#mysql).

- **Siapkan tabel**: membuat database, tabel, kolom, dan indeks yang sama seperti AGC lama, hanya yang belum ada. Data yang ada tidak diubah. Login MySQL perlu hak CREATE / ALTER.

### DIO {#dio}

![Pengaturan → DIO](img/e-settings-dio.jpg)

Pengaturan unit I/O digital (SiO). Pakai hanya jika hasil ingin ditampilkan pada lampu atau sejenisnya. PLC berkomunikasi lewat Modbus, jadi tray tetap diperiksa tanpa DIO. Nilai disimpan di PC ini dan langsung berlaku (tidak dapat disimpan saat tray sedang diperiksa).

**DIO (unit SiO)**:

1. Pilih **Dipakai** (default: **Tidak dipakai**).
2. Masukkan **alamat IP** dan **port** (default 40001).
3. Tekan **Uji koneksi**. "Unit menjawab. Input 0–15: …" berarti OK. Uji ini hanya membaca input sekali; tidak pernah menulis output.
4. Tekan **Simpan dan sambungkan**. Badge di kanan atas menjadi "Terhubung", dan status input dan output tampil di bawahnya.

Di mesin AGC, input hanya ditampilkan. Input DIO tidak memulai inspeksi.

**Bit output**: tentukan bit output mana yang dipakai untuk apa. Kosong = tidak dipakai (default: semua kosong).

| Output | Menyala bila |
|---|---|
| **OK** | Tray terakhir berisi part dan tidak ada NG |
| **NG** | Tray terakhir memiliki NG. Juga menyala bila tray tidak dapat diperiksa |
| **Sibuk** | Selama tray diperiksa |
| **Error** | Tray terakhir tidak dapat diperiksa |

- OK, NG, dan Error mati saat inspeksi tray berikutnya dimulai. Untuk tray tanpa part, OK dan NG sama-sama mati.
- Jika bit diubah, bit yang dipakai sebelumnya dimatikan.

<!-- end -->
### Waktu operasi {#metrics}

**Jeda yang dihitung berhenti** (default 10 menit): jeda antara dua inspeksi yang lebih lama dari nilai ini tidak dihitung dalam waktu operasi. Output (pcs/jam) = jumlah inspeksi ÷ waktu operasi.

<!-- agc -->
Di mesin AGC, waktu operasi dihitung dari waktu tray yang masuk hitungan (cek tape), dan satu posisi dihitung sebagai satu pcs. Pengaturan ini dipakai untuk angka di **Dasbor**. "Per jam" di layar **Inspeksi** dihitung dengan cara lain (jeda lebih dari 30 menit dianggap istirahat dan tidak dihitung), jadi tidak berubah oleh pengaturan ini.

<!-- end -->
### Penyimpanan gambar {#storage}

![Pengaturan → Penyimpanan gambar](img/e-settings-storage.jpg)

<!-- line -->
Setiap inspeksi menyimpan dua gambar: gambar mentah (nama) dan gambar hasil (kekka). Gambar dari hari yang lebih lama dari **Simpan selama** (default 30 hari, 0 = tidak pernah dihapus) dihapus otomatis (sekitar 30 s setelah dimulai, setiap 6 jam, dan tepat setelah penyimpanan). Data hasil (database, MySQL) tidak pernah dihapus.

<!-- end -->
<!-- agc -->
Setiap inspeksi menyimpan dua gambar untuk setiap posisi yang berisi part: gambar mentah (nama) dan gambar hasil (kekka). Tidak ada gambar untuk posisi "kosong", tray dengan error inspeksi, dan tray yang memakai hasil sensor IV4. Gambar dari hari yang lebih lama dari **Simpan selama** (default 30 hari, 0 = tidak pernah dihapus) dihapus otomatis (sekitar 30 s setelah dimulai, setiap 6 jam, dan tepat setelah penyimpanan). Data hasil (database, MySQL) tidak pernah dihapus.

Gambar ada di `nama` dan `kekka` di dalam `data\images\<tanggal>\agc\<ID part>\<cek>\<OK / NG>\`. `<cek>` adalah set = cek set, tape = cek tape, reinspection = inspeksi ulang. Nama file berisi tanggal dan waktu, posisi (pos1 sampai pos5), lot, dan serial.

<!-- end -->
> [!WARNING]
> Menyimpan periode yang lebih pendek langsung menghapus gambar yang lebih lama. Ini tidak dapat dibatalkan.

<!-- line -->
### Berbagi gambar {#share}

Setiap stasiun mengirim sebagian gambar inspeksinya ke satu tempat, dan PC pengumpul (PC penerbit) mengunduhnya. Fitur ini **menyala** sejak awal.

- **Kirim ke**: kosong = di samping tempat [pembaruan model](#updates) (di Hugging Face bucket privat `<owner>/aikensa-images`, untuk folder: subfolder `aikensa-images` di dalamnya).
- **Kunci akses**: kosong = kunci pembaruan model. Jika kunci itu hanya boleh membaca, masukkan di sini kunci yang boleh **menulis** ke bucket (disimpan terenkripsi). Periksa dengan **Uji koneksi**.
- **Bagian yang dikirim** (default 30 %) dan **Selalu kirim semua NG / periksa ulang** (default menyala): inspeksi mana yang dikirim ditentukan per inspeksi dan tetap sama setelah restart. Pilih **Gambar asli (nama)** dan **Gambar hasil (kekka)**.
- Pengiriman berjalan di latar belakang server: tidak ada yang dikirim saat inspeksi, beberapa file dikirim di antara inspeksi, jadi operator tidak pernah menunggu. Jika tidak bisa mengirim (tidak ada jaringan, …), dilanjutkan nanti dari tempat berhenti. Inspeksi sebelum pengiriman dinyalakan tidak dikirim.
- **Hari disimpan di tempat bersama** (default 14): gambar yang lebih lama tidak dikirim, dan PC pengumpul **menghapusnya di sana secara otomatis** (sekitar setiap 30 menit).
- **PC pengumpul** (default: PC penerbit): mengunduh gambar baru sekitar setiap 30 menit ke `data\collected_images\<stasiun>\<tanggal>\<part>\` (berhenti jika ruang kosong kurang dari 5 GB). Tabel menampilkan jumlah gambar tiap stasiun di sana dan di PC ini. **Kumpulkan dan hapus sekarang** menjalankannya segera. **Buka gambar yang diunduh** membuka foldernya di Windows Explorer (hanya di layar PC ini).

> [!WARNING]
> Gambar yang dihapus dari tempat bersama tidak dapat dikembalikan. Hanya PC pengumpul yang menghapus. Gambar yang sudah diunduh ke PC ini tidak dihapus.

> [!NOTE]
> Satu inspeksi sekitar 2 MB (nama + kekka). 1.000 inspeksi sehari dengan 30 % sekitar 600 MB sehari per stasiun, sekitar 9 GB dalam 14 hari. Penyimpanan privat gratis Hugging Face adalah 100 GB untuk seluruh organisasi (termasuk model).

<!-- end -->
### MySQL {#mysql}

![Pengaturan → MySQL](img/e-settings-mysql.jpg)

<!-- line -->
Mengirim hasil ke server MySQL pusat (`AIKENSAresults.inspection_results`).

1. Masukkan **Server**, **Port** (3306), **User ID**, dan **Password**. Kata sandi disimpan terenkripsi untuk pengguna Windows di PC ini.
2. Masukkan **Nomor mesin (PC ini)** (kolom machineNo di MySQL).
3. Atur **Kirim ke MySQL** ke ON (atau ikuti file stasiun).
4. Tekan **Simpan**.
5. Tekan **Uji koneksi (hanya baca)** dan pastikan muncul "Terhubung · … : N baris".
6. Setelah inspeksi berikutnya, pastikan tampil "terhubung · 0 belum terkirim".

<!-- end -->
<!-- agc -->
Mengirim jumlah OK dan NG dari inspeksi yang masuk hitungan ke server MySQL pusat (`aikensa_agc.inspection_results`). Satu tray (part, lot, serial) adalah satu baris. Jika tray yang sama diperiksa lagi dengan cek tape, baris itu diganti dengan hasil yang baru.

| Kolom | Isi |
|---|---|
| partName | "partName hasil" milik part (5–8, sama seperti AGC lama) |
| lotNumber, serialNumber | Lot dan serial dari PLC |
| ok_add, ng_add | Jumlah OK dan jumlah NG pada tray itu |
| timestamp | Tanggal dan waktu inspeksi |
| kensainName | Nomor karyawan di layar **Inspeksi** (kosong jika tidak diisi) |

1. Masukkan **Server (nama host / IP)**, **Port** (3306), **User ID**, dan **Password**. Kata sandi disimpan terenkripsi untuk pengguna Windows di PC ini.
2. Atur **Kirim ke MySQL** ke **ON**. **Ikuti file stasiun** juga ON pada templat mesin AGC. Di PC yang tidak memakai MySQL, atur ke **OFF**.
3. Tekan **Simpan**.
4. Tekan **Uji koneksi (hanya baca)** dan pastikan muncul "Terhubung · … : N baris". Jika error menyebutkan database atau tabel tidak ada, tekan **Siapkan tabel** di [Pengaturan → AGC](#agc), lalu uji lagi.
5. Setelah cek tape berikutnya, pastikan di kanan atas tampil "Pengiriman: terhubung" dan tidak ada yang tetap "belum terkirim".

<!-- end -->
- Bila server tidak dapat dihubungi, statusnya "**offline (disimpan di PC ini)**". Inspeksi tetap berjalan. Hasil menunggu di PC ini; koneksi dicoba sekitar setiap 30 s, dan setelah tersambung semua baris yang menunggu dikirim, mulai dari yang paling lama. Memulai ulang PC tidak menghapusnya.
- "**error**" berarti server menolak (login, tabel, dan lainnya). Dicoba lagi dengan jeda hingga 5 menit.
- Satu baris belum terkirim tepat setelah hasil keluar adalah normal. Bila "belum terkirim tertua" tetap menunjukkan waktu lama, koneksi masih belum ada: baca error dan uji koneksi.
<!-- line -->
- Di stasiun uji, setiap baris dikirim dengan nama part (partName) "AIKENSA_TEST".
<!-- end -->

> [!IMPORTANT]
> Jangan menyalin login dari `mysql/id.yaml` sistem lama. Penanggung jawab mengetik login di layar ini.

<!-- line -->
### Pembaruan model {#updates}

![Pengaturan → Pembaruan model](img/e-settings-updates.jpg)

Membuat PC ini mengambil model AI terbitan secara otomatis. Perbarui model di satu PC (PC penerbit) lalu [terbitkan](#publish): PC lain mengambilnya dalam sekitar 30 menit (PC yang mati: saat dinyalakan berikutnya).

**Hanya model yang berubah.** Pengaturan part seperti crop, mm/px, resolusi, ambang batas, dan toleransi tetap. Pengaturan itu dipindahkan dengan paket part (.zip).

**Menghubungkan PC baru**:

1. Di PC penerbit salin "Kode koneksi untuk PC lain", tempel di **Kode koneksi** di sini, lalu tekan **Hubungkan**. Tidak perlu jika paket part diimpor dengan "Ambil model dari …".
2. Untuk Hugging Face: buka **Buat kunci hanya-baca untuk PC ini**, buat kuncinya di sana, masukkan di **Kunci akses**, lalu tekan **Simpan**. Folder bersama tidak memerlukan kunci.
3. Tekan **Uji koneksi** (hanya menguji koneksi, tidak mengambil model).
4. Tekan **Periksa sekarang** untuk mengunduh model yang belum ada.

**Agar rilis baru langsung dipakai di PC yang sedang menyala**: tekan **Periksa sekarang** di PC itu. Selesai jika part tersebut menampilkan "rilis N" dan "terbaru" di tabel "Model di PC ini". Selama sehari, dasbor juga menampilkan "Model AI telah diperbarui".

**Perbarui otomatis** (aktif secara bawaan): sekitar 20 detik setelah mulai, lalu setiap 30 menit, AIKENSA mencari model baru, mengunduhnya, dan menggantinya di antara dua inspeksi. Jika mati, dasbor hanya memberi tahu dan **Perbarui** mengambilnya. Tanpa internet, inspeksi berlanjut dengan model di PC ini (diperiksa lagi setiap 10 menit).

| Status | Arti |
|---|---|
| terbaru | Sama dengan model terbitan |
| pembaruan menunggu | Ada model yang lebih baru |
| dikembalikan | Seseorang kembali ke model sebelumnya. Dipakai sampai rilis berikutnya |
| hanya di PC ini | Model yang ditautkan di PC ini. Tidak pernah diganti otomatis; **Pakai model terbitan** untuk mengganti |
| belum diterbitkan | Belum diterbitkan |

- **Kembalikan** mengembalikan model sebelum pembaruan.
- Model baru tanpa kelas yang dipakai part ini tidak dipakai. Inspeksi berlanjut dengan model sebelumnya dan alasannya ditampilkan.
- Semua model dari satu part berganti bersama.
- Jika model pemeriksaan harian berubah, pemeriksaan harian hari itu harus diulang.
- SAM 2 dan model asisten tidak diperbarui di sini.

> [!IMPORTANT]
> Buat satu kunci akses per PC dan jangan kirim kunci lewat chat atau e-mail. Kunci disimpan terenkripsi di PC ini; tidak ada di paket atau kode koneksi. Jika sebuah PC hilang, hapus kuncinya di Hugging Face.

**Menyiapkan PC penerbit (sekali)**:

1. Di Hugging Face aktifkan autentikasi dua faktor, lalu buat organisasi dan repositori model **privat** (mis. `perusahaan/aikensa-models`). Biarkan kosong.
2. Di PC penerbit isi `perusahaan/aikensa-models` di **Repositori Hugging Face atau folder** lalu tekan **Simpan**.
3. Di **Terbitkan dari PC ini** masukkan nama lalu tekan **Jadikan PC penerbit**.
4. Buka **Buat kunci penerbitan (tulis) untuk PC ini**, buat kuncinya, masukkan, dan simpan. **Uji koneksi** harus menampilkan "PC ini dapat menerbitkan".
5. Terbitkan semua model di [Model → Terbitkan](#publish).

Jika jaringan perusahaan dibatasi, izinkan `huggingface.co` dan `*.hf.co`.

### SAM 2 (pemeriksaan harian) {#sam}

![Pengaturan → SAM 2](img/e-settings-sam.jpg)

Model SAM 2 yang membuat garis tepi gauge pemeriksaan harian ([deteksi dua tahap](#gauge-sam)), serta perluasan kotak sebelum diserahkan ke SAM. Hanya part dengan langkah sam_refine yang memakai SAM: saat ini hanya gauge pemeriksaan harian. Part produksi tidak terpengaruh.

**Model SAM 2** (satu pengaturan untuk seluruh PC ini):

1. Pilih **Model**. Coba tiny lebih dulu (sekitar 156 MB, cepat); gunakan base+ (sekitar 324 MB) bila garis tepinya tidak stabil. SAM 2.1 adalah versi perbaikan dari SAM 2.
2. Tekan **Unduh dan tautkan ke part yang memakai SAM**. Model yang belum ada di PC ini diunduh oleh program: program mencoba Hugging Face (repositori resmi Meta), lalu server resmi Meta, lalu ultralytics, dan hanya memakai file yang diterima utuh dan dapat dimuat sebagai model SAM 2 tersebut.
3. Progres ditampilkan. Setelah selesai, muncul "… ditautkan ke …", dan **Model tertaut** pada **Part yang memakai SAM** (gauge pemeriksaan harian) menjadi hijau. Tidak ada part lain yang ditautkan.

- Bila semua sumber gagal, error merah menampilkan alasan untuk setiap sumber. Tidak ada yang ditautkan, sehingga part tetap NG (tidak ada model). Periksa koneksi internet / proxy, lalu tekan tombol itu lagi.
- Bila **Unduh otomatis saat mulai** aktif (default), 20 s setelah mulai, slot SAM yang belum memiliki model mendapat model yang dipilih (diunduh dan ditautkan). Model yang ditautkan secara manual tidak pernah diubah. Kegagalan ditampilkan di layar ini dan di log.
- Model sebelumnya tetap ada di riwayat model (kembalikan di halaman Model).
- Pada PC tanpa internet, bawa model dari PC lain dalam paket part (.zip), atau impor file bobot (weights) di **Model → Impor & tautkan**.

**Perluasan kotak untuk SAM (per part)**: kotak YOLO diperbesar di setiap sisi sebesar "% dari ukuran kotak + px" sebelum diserahkan ke SAM. Masukkan nilainya per part dan tekan **Simpan ke file part** (disimpan di file part: berlaku untuk setiap stasiun yang memakai part itu). Nilai yang sama ada di **Pengaturan model AI** pada halaman part, dan Anda dapat mencobanya tanpa menyimpan di **Penampil deteksi**.

**Pratinjau**: dengan gauge terpasang, pratinjau menjalankan pemeriksaan harian pada kamera langsung dengan nilai seperti yang diketik (belum disimpan) dan menampilkan gambar hasil pada posisi gauge (tidak ada yang dicatat). Pilih posisi (1 2 3) di bawah tabel. Cara membaca gambar: "Membaca gambar hasil" di [deteksi dua tahap](#gauge-sam). Simpan setelah garis batas berada sedikit di luar kedua ujung gauge.

### Asisten {#assistant}

![Pengaturan → Asisten](img/e-settings-assistant.jpg)

AI yang hanya berjalan di PC ini menjawab pertanyaan pekerja, tertulis atau lisan (cara memakai AIKENSA, hasil hari ini, alasan NG, obrolan ringan). Jika diizinkan, asisten juga menerima perintah. **Awalnya mati**; selama mati tidak ada yang berjalan dan memori GPU tidak dipakai. Pertanyaan dan hasil tidak pernah dikirim ke internet.

**Yang diperlukan**: kartu grafis NVIDIA (8 GB atau lebih) dengan driver 551.61 atau lebih baru (580 atau lebih baru untuk seri RTX 50). Model yang disarankan memakai sekitar 3,3 GB memori GPU. Jangan menjalankan program besar lain bersamaan.

1. Di **Ambil model → Disarankan**, tekan **Unduh** untuk **Qwen3.5 4B** (sekitar 3,1 GB; pertama kali juga program AI, sekitar 0,7 GB).
2. Model bisa dipakai setelah lulus checksum dan **uji mandiri** (memuat, bahasa Jepang, mencari data). Kemajuannya ditampilkan dan bisa dibatalkan. Unduhan yang terputus dilanjutkan dari tempat berhentinya.
3. Nyalakan **Pakai asisten**. Karakter **Ai-chan** muncul di layar, dan tombol **Tanya Ai-chan** di bawah menu kiri. Mulai penyalaan berikutnya, asisten mulai sendiri.

- **Berpikir dulu untuk pertanyaan "kenapa"**: biarkan menyala (bawaan). Jawaban tentang alasan NG menjadi lebih tepat.
- **Memori baca**: otomatis (bawaan) memakai 16k atau 32k, tergantung kartu grafis.
- **Hugging Face**: cari model berformat GGUF dengan kata, tautan, atau penerbit/model. Yang dikirim hanya teks yang Anda masukkan. Model ini belum diuji dengan pertanyaan tentang AIKENSA: periksa dulu penerbit dan lisensinya.
- **File sendiri**: file `.gguf` di PC ini atau USB, juga untuk PC tanpa internet (program AI harus sudah ada). Format yang bisa berisi kode program, seperti `.pt`, ditolak.
- **Kembalikan**: kembali ke model yang dipakai sebelumnya. **Hapus** mengosongkan ruang disk model yang tidak dipakai.

**Izinkan perintah** (awalnya mati): tombol inspeksi, part, nomor karyawan, PPMS, jumlah saat ini, konfirmasi pengikatan / pengepakan, dan pemeriksaan harian. Setiap perintah menampilkan **Ya / Tidak**, dan hanya dijalankan setelah **Ya**, hanya di layar PC ini. Pengaturan engineer (toleransi, model, kamera …), penghapusan, dan keluar tidak bisa. Program menolak nomor dan part yang tidak disebutkan orang.

**Bicara** (awalnya mati):

1. Tekan **Unduh program suara** (sekitar 2,2 GB). Suara dikenali oleh Whisper; suara bahasa Jepang memakai VOICEVOX, bahasa Inggris dan Indonesia memakai Supertonic. Semuanya berjalan di PC ini.
2. Sambungkan speaker, dan mikrofon untuk pertanyaan lisan (tanpa mikrofon pun jawaban pertanyaan tertulis tetap dibacakan). Nyalakan **Gunakan suara** dan tekan **Coba suara** untuk mendengarnya (speaker diatur di Windows). Jika suaranya terlalu pelan atau keras, ubah **Volume suara** (100 % ≈ sekeras bunyi OK / NG; bunyi itu tidak berubah). Saat pekerja pertama kali menekan mikrofon di samping Ai-chan, izinkan penggunaan mikrofon.
3. Ai-chan menjawab dengan suara, hanya jika dipanggil "Ai-chan". Pertanyaan tertulis dijawab dengan teks saja. Ucapan tanpa namanya langsung dibuang setelah menjadi teks, tidak ditampilkan dan tidak disimpan.

- Perlu sekitar 1,1 GB memori GPU lagi. Jika kurang, prosesor yang mendengarkan (1 sampai 2 detik lebih lambat). Memori untuk inspeksi tidak pernah dipakai.
- **Pengenalan suara (Whisper)**: dapat dipilih setelah program suara terpasang. **large-v3-turbo** (sudah termasuk) mendengar paling tepat. **small** (unduhan sekitar 0,5 GB) untuk PC dengan memori GPU sedikit, **base** (sekitar 0,15 GB) untuk PC yang harus memakai prosesor. Yang kecil lebih sering salah mendengar kata seperti 公差, 梱包 dan NG.
- **Suara bahasa Jepang**: Kasukabe Tsumugi (bawaan) atau Zundamon. Hanya suaranya yang dipakai, gambar karakternya tidak. **Zundamon hanya untuk di dalam perusahaan kami**: jangan dipilih pada mesin untuk perusahaan lain.
- **Kredit suara**: VOICEVOX:春日部つむぎ / VOICEVOX:ずんだもん. Ketentuan suara mewajibkannya, jadi tertulis di halaman ini dan di buku panduan. Jangan dihapus.

**Inspeksi selalu didahulukan**: begitu tombol inspeksi ditekan, asisten berhenti, lalu melanjutkan setelah hasil keluar. Jika memori GPU kurang, asisten tidak dimulai atau berhenti. Inspeksi tetap berjalan seperti biasa.

- **Yang tidak dijawab**: untuk menambah part, toleransi, kamera, kalibrasi dan sejenisnya, asisten menyarankan menghubungi engineer.
- Program mencocokkan angka dan alasan NG dalam jawaban dengan data, dan tidak menampilkan kalimat yang tidak cocok. **AI tetap bisa salah**: keputusan yang benar ada di layar inspeksi.
- Catatan data yang dicari dan log program AI ada di `data\logs\assistant`. Model ada di `data\models\assistant`.

**Baju dan animasi Ai-chan** (di bagian bawah halaman ini): lihat 60 baju dan putar salah satu dari 60 animasi. **Pakaikan ke Ai-chan** memakaikan baju itu ke Ai-chan di layar (sampai ia tidur lagi; tidak disimpan). Hari-hari khusus (Tahun Baru 1/1–1/7, Natal 12/15–12/25, dan lainnya) juga ada di sini: pada hari itu ia memakai baju hari itu dan sebagian besar animasinya dari hari itu. Ia tidak bergerak saat pemeriksaan.

### Agen (MCP) {#agents}

![Pengaturan → Agen](img/e-settings-agents.jpg)

Pintu masuk (server MCP) bagi agen AI di PC ini, misalnya Claude Code. **Awalnya semua mati**, dan selama mati AIKENSA bekerja persis seperti biasa. Ini terpisah dari AI di dalam AIKENSA ([Asisten](#assistant)).

1. Hidupkan **Server MCP**. Agen dapat **membaca** keadaan, hasil, gambar, pengaturan, dan manual ini (R).
2. **Uji (T)**: menguji part atau menjalankan deteksi. Tidak disimpan dan tidak dihitung. Ditolak selama inspeksi.
3. **Operasi (O)**: pilih part, tombol inspeksi, nomor karyawan, PPMS, jumlah selesai, konfirmasi pengikatan / pengepakan, pemeriksaan harian, gambar latihan. Hidupkan hanya jika perlu.
4. **Sakelar per bidang**: matikan bidang yang tidak boleh dipakai agen. Perintah yang mati tidak ditampilkan, dan ditolak jika dipanggil.
5. Salin satu baris di **Cara menghubungkan** ke agen. URL dengan `?access=read` memberi koneksi yang hanya bisa membaca.

![Pertanyaan di kiri bawah](img/e-agent-question.jpg)

**Konfirmasi**: untuk setiap operasi muncul pertanyaan di kiri bawah layar, misalnya "Ganti part ke …. Apakah benar?", beserta nama agen yang meminta. Hanya dijalankan jika seseorang menekan **Ya**. Setelah **Tidak**, atau 20 detik tanpa jawaban, tidak terjadi apa-apa. Hanya satu pertanyaan pada satu waktu. Jika part atau jumlah berubah selama pertanyaan terbuka, operasi juga tidak dijalankan. Hanya mengganti bahasa layar yang tanpa pertanyaan.

- Agen ditolak dalam keadaan yang sama seperti tombol di layar (inspeksi berjalan, tanpa nomor karyawan, part draf …). Inspeksi yang dimulai agen memiliki pemicu `assistant` di hasil.
- **Tidak pernah bisa, apa pun sakelarnya**: output PLC; menghapus hasil, gambar, part, atau model; mengubah kalibrasi; login dan alamat MySQL; alamat unit SiO; peran kamera; impor paket part; keluar. Login dan alamat server tidak pernah ada dalam jawaban.
- **Angka dalam jawaban**: pengukuran gauge pada pemeriksaan harian tidak dihitung sebagai produksi (sama seperti dasbor). Halaman hasil menampilkan keduanya, jadi agen juga menyebutkan berapa yang tidak dihitung. Pitch yang tidak dapat diukur dijawab sebagai "tidak terukur", bukan di luar toleransi.
- Hanya program di PC ini yang dapat terhubung. Sakelar dan Ya / Tidak juga hanya berfungsi di layar PC ini.
- **Catatan**: semua permintaan agen, juga yang tidak dijalankan, disimpan di `data\logs\assistant` dengan waktu, agen, dan nilai lama → baru (satu file per bulan). Jika tidak dapat dicatat, operasi tidak dijalankan.

> [!WARNING]
> Ketika agen membuka sebuah halaman, nilai yang sudah diketik di halaman sebelumnya tetapi belum disimpan akan hilang.

Perintah juga dapat dicoba sendiri selama AIKENSA berjalan. Di PowerShell, kirim masukannya sebagai JSON lewat pipa:

```
backend\.venv\Scripts\python.exe -m aikensa mcp tools
'{"part": "TP1"}' | backend\.venv\Scripts\python.exe -m aikensa mcp call select_part -
```

<!-- end -->
### Kunci {#lock}

Melindungi halaman engineering dengan kata sandi. Selama kata sandi belum ditetapkan, semua orang bisa membukanya seperti biasa.

![Pengaturan → Kunci](img/e-settings-lock.jpg)

1. **Tetapkan kata sandi**: masukkan minimal 4 karakter, dua kali. Kata sandi pertama hanya bisa ditetapkan di layar PC stasiun itu sendiri. Setiap PC punya kata sandi sendiri.
2. Untuk mengunci, tekan tombol oranye **Kunci** di bagian atas layar.
3. Saat terkunci, menu kiri hanya menampilkan **Mode engineering**. Tekan lalu masukkan kata sandi: semua halaman muncul. Jika halaman yang terkunci dibuka langsung, halaman itu terbuka setelah kunci dibuka.

<!-- line -->
| Saat terkunci | Isi |
|---|---|
| Bisa dipakai | Dasbor, pengukuran pemeriksaan harian, pilih part, inspeksi, hasil, ekspor gambar, buku panduan, keluar |
| Terkunci | Penyiapan, part & resep, model, penampil deteksi, pengumpulan data, kalibrasi, I/O, pengaturan, sistem. Juga **Penyesuaian kamera** dan **Edit resep** di halaman inspeksi, crop dan bingkai pemeriksaan harian, serta tombol pembaruan model di dasbor |

<!-- end -->
<!-- agc -->
| Saat terkunci | Isi |
|---|---|
| Bisa dipakai | Dasbor, pilih part, inspeksi (juga koreksi hitungan, nomor karyawan, dan pemeriksaan dari layar), hasil, buku panduan, keluar |
| Terkunci | Penyiapan, part & resep, model, pengumpulan data, I/O (PLC), pengaturan, sistem |

> [!NOTE] Kunci tidak menghentikan inspeksi dari PLC
> Komunikasi dengan PLC, inspeksi, penyimpanan hasil, dan pengiriman ke MySQL tetap berjalan, terkunci atau tidak.

<!-- end -->
- Hanya browser yang dibuka kuncinya yang bisa memakai engineering. PC dan browser lain tetap terkunci.
- **Terkunci sendiri** setelah 15 menit (bisa diubah) tanpa mouse atau keyboard. Isian yang belum disimpan akan hilang. Setelah AIKENSA dimulai ulang, semuanya terkunci.
- Setelah 5 kali kata sandi salah, tunggu 30 detik.
- Mengubah atau menghapus kata sandi memerlukan kata sandi sekarang. Perubahan mengunci semua browser lain.
<!-- line -->
- Agen (MCP) juga tidak bisa menguji, menyimpan gambar, atau membaca pengaturan sampai seseorang membuka kunci di layar PC ini.
<!-- end -->

> [!WARNING] Lupa kata sandi
> Klik dua kali `bat\reset-password.bat` di folder AIKENSA pada PC ini lalu jawab **y**. Hanya kata sandi yang dihapus (pengaturan lain tetap, tanpa mulai ulang). Segera tetapkan yang baru di Pengaturan → Kunci. Siapa pun yang bisa membuka folder AIKENSA di Windows bisa melakukannya.

<!-- line -->
## Kalibrasi {#calibration}

Kalibrasi mengubah dua gambar kamera menjadi satu kanvas tanpa distorsi. Lakukan dengan urutan ini: **lensa → homografi → pemeriksaan**.

| Papan | Ukuran | Digunakan untuk |
|---|---|---|
| Papan ChArUco kecil | 24×16 kotak, DICT_4X4_250, A3 | Kalibrasi lensa (per kamera) |
| Papan templat besar | 30×20 kotak, DICT_APRILTAG_36H10, sekitar A1 | Homografi (di atas jig) |

Buat gambar siap cetak dengan `backend\.venv\Scripts\python.exe -m aikensa calib board out.png --board template`.

### 1. Lensa (per kamera)

![Kalibrasi lensa](img/e-calib-lens.jpg)

1. Pilih kamera (cam1 / cam2).
2. Pegang papan kecil di depan kamera dan tekan **Uji deteksi papan** untuk memastikan sudut-sudutnya ditemukan.
3. Tekan **Tambah view**. Geser dan miringkan papan di antara tampilan (tampilan di tempat yang sama akan ditolak).
4. Tutupi bagian tengah, tepi, dan terutama **keempat sudut**. Lanjutkan sampai grid cakupan tidak memiliki sel merah (kosong).
5. Dengan 8 tampilan atau lebih (makin banyak makin baik), tekan **Kalibrasi**.
6. Pastikan **error reproyeksi di bawah 1.0 px** (tidak ada badge "akurasi rendah") dan tekan **Simpan**.
7. Lakukan hal yang sama untuk kamera lainnya.

![Cakupan kalibrasi lensa](img/e-calib-lens-quality.jpg)

Setelah disimpan, sebuah peta menunjukkan bagian gambar yang sudah terkalibrasi dengan baik. Targetkan "area yang cukup" 85 % atau lebih dan pesan "Seluruh gambar terkalibrasi dengan tampilan yang cukup." Bila tertulis ada data yang kurang, tambahkan tampilan di bagian itu lalu kalibrasi lagi.

Alasan utama tampilan ditolak:

| Pesan (bahasa Inggris) | Arti |
|---|---|
| only N corners (need 12) | Sudut terlalu sedikit (tampilkan seluruh papan) |
| corners lie on one line | Sudut-sudut berada pada satu garis (papan terlalu miring) |
| board has not moved since the last view | Posisi sama dengan tampilan sebelumnya |

### 2. Homografi (templat)

![Homografi](img/e-calib-homography.jpg)

1. Letakkan papan templat besar rata di atas jig, tanpa lipatan dan tanpa sudut yang terangkat.
2. Letakkan **kotak merah (titik asal, kolom 1 / baris 1)** di kiri atas, sesuai panduan penempatan. Papan yang terputar 180° menukar kiri dan kanan pada gambar gabungan.
3. Di tampilan langsung setiap kamera, sejajarkan tepi luar papan dengan garis putus-putus kuning. Kolom bagian tengah harus terlihat oleh kedua kamera.
4. Tekan **Uji deteksi papan** untuk setiap kamera dan pastikan muncul "Orientasi papan OK."
5. Tanpa menggeser papan, tekan **Hitung & simpan** untuk cam1 dan untuk cam2.
6. Pastikan statusnya OK dan error reproyeksi (RMS) 1.5 px atau kurang.

### 3. Kanvas gabungan & crop

![Kanvas gabungan](img/e-calib-merge.jpg)

1. Gambar gabungan langsung dari kedua kamera ditampilkan. Bingkai putus-putus adalah area masing-masing kamera; bingkai kuning adalah area pemeriksaan crop.
2. Letakkan bingkai kuning pada sambungan antarkamera dan gunakan **Tampilkan crop (resolusi penuh)** untuk memastikan garis-garis bertemu di sambungan.
3. Bila tidak bertemu, gunakan **Penyesuaian manual** untuk menggeser, menskalakan, dan memutar setiap kamera sedikit demi sedikit, lalu tekan **Simpan penyesuaian**. Penyesuaian per part (untuk part dengan jarak berbeda ke kamera) juga dapat dilakukan. Penyesuaian manual yang sama juga dapat dibuka dari tombol **Setel kamera** di layar **Inspeksi** (dengan pratinjau crop part tersebut dan "Per part" terpilih).
4. **Simpan kanvas resolusi penuh** menyimpan gambar gabungan yang dapat dipakai untuk mengatur crop part (tanpa kamera atau part).

### Kapan harus diulang

| Perubahan | Yang dilakukan |
|---|---|
| Lensa atau fokus diubah | Kalibrasi lensa (homografi dihitung ulang otomatis) |
| Kamera dipindah / diganti | Templat (homografi); untuk kamera baru juga lensa |
| Rotasi 180° diubah | Tidak ada (dikonversi otomatis) |

> [!NOTE]
> - Menyimpan homografi baru akan mereset penyesuaian manual tingkat profil untuk kamera tersebut.
> - Setiap file kalibrasi yang digantikan disimpan di `data\calibration\<station id>\history\`.
> - Homografi yang tidak cocok lagi ditampilkan sebagai "Kedaluwarsa" dan tidak dipakai dalam penggabungan.

## I/O (PLC) {#io}

![I/O (PLC)](img/e-io.jpg)

- **Input** (IN0–IN15): hijau = aktif; garis tepi biru = pemicu inspeksi (IN0).
- **Output** (OUT0–): hanya ditulis bila bit output diatur di file stasiun (default tidak ada).
- **Kejadian I/O**: log langsung event I/O dan pemicu inspeksi. Tekan tombol PLC dan pastikan IN0 menjadi hijau dan sebuah event muncul.
- Dengan I/O simulasi, mengklik sebuah input akan mengubah statusnya, dan **Tekan tombol inspeksi** mengirim pulsa 200 ms.

> [!WARNING] Pemicu software adalah inspeksi sungguhan
> **Pemicu software** bekerja seperti tombol PLC: menjalankan inspeksi sungguhan (penghitung bertambah, hasil disimpan, dikirim ke MySQL). Berhati-hatilah saat mencobanya.

## Part & resep {#parts}

Semua pengaturan sebuah part, sesuai urutan penyiapannya. Tab di bagian atas beralih antara "Pengaturan part", "Ekspor / impor", dan "Manajer aset".

![Part & resep — Dasar](img/e-parts-basic.jpg)

- **Part**: pilih file part.
- **Varian**: pilih nomor part di dalam file part (mis. LH / RH, 090P / 080P). Pengaturan di bawah berlaku untuk varian yang sedang dipilih; nilai yang sama untuk kedua sisi berlaku untuk keduanya.
- **Bagian**: 1. Dasar, 2. Area & jendela, 3. Klip & pitch, 4. Pengaturan deteksi.

- **Baru**: membuat file part baru sebagai draf ("Part baru" di bawah).
- **Hapus**: menghapus part yang dipilih dari PC ini (mis. part yang dibuat karena salah). File part dan gambarnya dipindah ke "Part yang dihapus". Hasil, model, koreksi kamera, dan versi di server tetap ada. Part yang dipilih untuk pemeriksaan dan gauge 日常点検 bawaan program tidak bisa dihapus.
- **Part yang dihapus (n)**: daftar part yang dihapus di PC ini. **Kembalikan** menaruh part kembali ke tempat asalnya (jika ada part dengan nama file yang sama, hapus yang itu dulu).

### Part baru {#parts-new}

Ada empat cara untuk menambah part.

| Cara | Kapan |
|---|---|
| Varian → **Tambah** | Part yang diinspeksi dengan cara yang sama (LH / RH, panjang lain). Cara paling sederhana. |
| Ekspor / impor | Part yang sudah ada di PC lain. |
| Manajer aset | Part yang diterbitkan PC penerbit di server. |
| **Baru** (bagian ini) | File part baru dengan langkah atau pemeriksaan yang berbeda. |
| Menulis file secara manual | Jenis inspeksi baru. Periksa dengan `aikensa parts check`. |

![Baru — part baru](img/e-new-part.jpg)

1. Tekan **Baru** di sebelah kanan part.
2. Pilih cara **memulai**.
   - **Salinan part** (disarankan): menyalin langkah, aturan keputusan, spesifikasi, crop, mm/px, dan pengaturan deteksi. Yang tidak disalin: informasi sistem lama dan gambar part.
   - **Templat**: hanya cara part diinspeksi (langkah dan aturan keputusan); semua nilai masih berupa nilai sementara.
3. **Model AI** (untuk salinan): **Model sendiri** dimulai dengan model part sumber, dan model yang nanti ditautkan ke part ini tidak mengubah part sumber. **Bersama** berarti pembaruan model mengubah kedua part.
4. Masukkan nomor part, nama, pelanggan, dan kendaraan, lalu tekan **Buat draf**. Nama file part biasanya sama dengan nomor part.

**Draf** tidak muncul di Pilih part dan tidak dapat diinspeksi (tombol PLC tidak memberi keputusan dan tidak ada hasil yang disimpan). Pengumpulan data, penampil deteksi, dan uji di bawah tetap dapat digunakan. Daftar part menandainya dengan "[Draf]".

![Daftar periksa draf](img/e-part-draft.jpg)

**Daftar periksa** ada di bagian atas tab Dasar. "Atur" membuka layar untuk pengaturan tersebut.

| Item | Yang diperiksa |
|---|---|
| Nomor part & nama | File part tidak memiliki error |
| Gambar (Pengumpulan data) | Jumlah gambar area part dari part ini yang disimpan di Pengumpulan data dengan nama file berawalan `OK_` / `NG_` |
| Crop part / Skala / Rantai klip & spesifikasi | "Harap periksa" selama masih sama seperti saat dibuat (nilai dari part sumber) |
| Model AI | Semua model sudah ditautkan dan dapat dimuat (diperlukan untuk menerbitkan) |
| Uji | Menjalankan gambar OK_ / NG_ yang disimpan (terbaru lebih dulu, maksimal 40) dan membandingkan keputusannya. RECHECK dihitung sebagai NG. Jika file part berubah setelah diuji, Anda akan diminta untuk menguji lagi. |

5. Setelah selesai, tekan **Terbitkan**. Item yang belum diperiksa akan ditampilkan. Setelah diterbitkan, part muncul di Pilih part dan dapat diinspeksi.
6. Untuk membatalkan penerbitan, tekan **Urungkan** pada kartu Varian (part kembali menjadi draf).
7. **Hapus draf** memindahkan file part beserta gambarnya ke `data/part_history/<part file>/deleted/` (dapat dikembalikan secara manual).

> [!NOTE] Jika Terbitkan ditolak
> Model AI belum siap, atau file part memiliki error. Tautkan model di Model → Impor & tautkan.

### 1. Dasar (varian, gambar, pemberitahuan) {#parts-basic}

**Varian** adalah nomor-nomor part yang diinspeksi dengan cara yang sama, disimpan dalam satu file part. Varian tidak dikenali secara otomatis: operator memilihnya di Pilih part. Setiap varian hanya menyimpan hal yang berbeda dari dasar (nilai sendiri).

| Kolom | Isi |
|---|---|
| Urutan | ↑ ↓ untuk mengubah urutan (urutan di Pilih part) |
| ID / Nomor part / Nama / Sisi | Data varian |
| Nilai sendiri | Jumlah nilai yang berbeda dari dasar (arahkan kursor ke lencana untuk melihat daftarnya) |
| Tindakan | Edit (pensil), Pisahkan (gunting), Hapus (tempat sampah) |

![Tambah varian](img/e-variant-add.jpg)

**Tambah varian**:

1. Tekan **Tambah**.
2. Pada penambahan pertama, nomor part saat ini juga diberi ID (mis. RH).
3. Masukkan **ID** (huruf, angka, _ dan -, mis. LH), **Nomor part**, **Nama (Jepang / Inggris)**, dan **Sisi**.
4. **Mulai dari**: dasar (tanpa nilai sendiri) atau varian yang akan disalin.
5. Tekan **Tambah**.

- **Isi dari part lain**: memilih part dari file part lain akan **memindahkan** part tersebut ke file ini. Jika file lama tidak berisi part lain, file itu dipindahkan ke `data/part_history/<file>/moved`. Hasil sebelumnya tetap ada, tetapi hitungan dimulai lagi dari 0 dengan ID baru.
- **Pisahkan**: menjadikan varian sebagai file part tersendiri (untuk part yang memerlukan langkah yang berbeda).
- **Hapus**: menghapus varian. Hasil inspeksi tetap ada. Gambarnya dipindahkan ke riwayat, sehingga varian yang nanti ditambahkan dengan ID yang sama tidak menampilkan gambar lama. **Urungkan** mengembalikan keduanya.
- Jika **Urungkan** mengubah ID part yang sedang diinspeksi (penggantian nama atau penambahan varian pertama dibatalkan), inspeksi berlanjut dengan ID yang memiliki nomor part yang sama. Jika nomor part itu sudah tidak ada, tidak ada part yang terpilih: pilih lagi di Pilih part.
- Part yang sedang diinspeksi (lencana "Sedang diinspeksi") tidak dapat dipisahkan atau dihapus: pilih part lain terlebih dahulu.
- Satu nomor part hanya dapat dimiliki oleh satu part di PC.

**Gambar di Pilih part**: unggah gambar yang ditampilkan pada kartu Pilih part (png / jpeg / webp / bmp, disimpan sebagai JPEG maksimal 640 px), untuk satu varian atau untuk semua varian.

**Pemberitahuan ikat / pengemasan**: ketika jumlah OK dalam lot mencapai kelipatan N, layar inspeksi menampilkan pemberitahuan disertai suara (0 = tidak ada). Berlaku sama untuk semua varian.

- **Ikat setiap**, **Kemas setiap**, **Reset hitungan lot setelah pengemasan**
- **Waktu tampil hasil**: waktu tampil khusus part ini (0 = tetap tampil sampai diganti). **Pakai default tiap PC** mengikuti pengaturan PC.
- **Timer inspeksi**: aktifkan **Tampilkan timer**, isi detik per part (1 sampai 3600), lalu simpan: layar inspeksi menampilkan sisa waktu sebagai bar di atas gambar (default nonaktif). Timer dimulai saat part dipilih dan lagi pada setiap hasil (OK / NG / RECHECK); setelah 0 berlanjut ke minus dengan warna merah. Timer berhenti sementara saat inspeksi berjalan dan saat pemberitahuan ikat / pengemasan terbuka. Jika pengambilan gambar gagal (tanpa hasil), hitungan dilanjutkan. Setelah program dimulai, timer menunggu hasil pertama. Keputusan, catatan, dan PLC tidak terpengaruh.

### 2. Area & jendela {#parts-area}

Atur dengan urutan berikut: ① area part pada kanvas → ② periksa dan uji jendela di dalam gambar part → ③ tambahkan pemeriksaan jendela jika perlu.

**Gambar untuk crop**: langsung (live, gambar kamera saat ini) atau gambar gabungan yang disimpan. Dengan gambar gabungan yang disimpan, Anda dapat bekerja tanpa part atau kamera.

![Area part pada kanvas](img/e-parts-area.jpg)

**Area part pada kanvas**:

- **Persegi panjang**: klik kanvas untuk memindahkan titik tengah area ke sana. x, y (sudut kiri atas), w, h (lebar, tinggi), dan rotasi (−45 sampai +45°, + = searah jarum jam) juga dapat diketik. Biru = area saat ini, kuning = belum disimpan, abu-abu putus-putus = nilai di file part.
- **4 sudut** (part yang filenya memakai 4 sudut): **Geser bersama** (satu klik memindahkan keempat sudut) atau **Per sudut** (seret sebuah sudut, atau ketik x, y untuk TL / TR / BR / BL).
- **Simpan** menuliskannya ke file part. "Hasil crop" menampilkan gambar part dari area yang disimpan.
- **Salin ke part lain**: menyalin area crop dan mm/px ke part lain.

> [!WARNING]
> Area tidak dapat disimpan jika ada jendela yang akan berada di luar area baru. Pindahkan jendela atau perkecil terlebih dahulu.

![Jendela](img/e-parts-windows.jpg)

**Jendela (langkah yang melihat sebagian gambar part)**: area gambar part yang dilihat oleh sebuah langkah (mis. detektor katabu hanya melihat jendela 480×240 px).

1. Klik sebuah langkah di daftar atau bingkainya pada gambar.
2. Klik gambar, atau ketik x, y, w, h, untuk memindahkan jendela.
3. **Uji jendela ini (belum disimpan)** menjalankan deteksi di jendela tersebut (tidak ada yang disimpan, diputuskan, atau dikirim ke PLC).
4. Jika sudah benar, tekan **Simpan di file part**.

Bentuk jendela dan sekitarnya juga diubah di sini (file part tidak perlu diedit dengan tangan):

- **Bentuk jendela**: **Seluruh gambar** / **Strip kiri** / **Strip kanan** (lebar strip dalam px) / **Persegi panjang** (x, y, w, h). Pilihan ditampilkan kuning pada gambar dan dapat dicoba dengan **Uji jendela ini (belum disimpan)** sebelum disimpan. Padding tetap saat bentuk diubah.
- **Padding**: bingkai (putih / hitam) di sekitar jendela sebelum dilihat model; juga untuk langkah yang melihat seluruh gambar. Samakan dengan saat pelatihan.
- **Potongan di sekitar setiap deteksi**: langkah yang melihat sekitar setiap deteksi dari langkah lain (mis. klasifikasi klip setengah masuk) mengubah ukuran potongan atau margin di sekitar kotak.

**Pemeriksaan jendela (deteksi / klasifikasi tambahan)**: tambahkan deteksi (pemeriksaan jumlah) atau klasifikasi (kelas OK / NG) di dalam sebuah jendela.

1. Tekan **Tambah pemeriksaan** dan pilih "Deteksi dan hitung" atau "Potong dan klasifikasi".
2. Gambar jendela pada gambar part, lalu atur nama (a-z, 0-9, _), alasan NG, dan slot model.
3. Untuk deteksi, atur aturan jumlah (minimal / tepat / maksimal) dan kelasnya; untuk klasifikasi, atur kelas OK dan NG.
4. Tekan **Tambahkan ke file part**. Tanpa model, pemeriksaan disimpan dalam keadaan nonaktif: tautkan model, lalu nyalakan **Aktif**.

### 3. Klip & pitch {#parts-clips}

![Klip & pitch](img/e-parts-clips.jpg)

**Skala (mm/px)**: disimpan per part, karena setiap part berada pada jarak yang berbeda dari kamera. Jika hasil pengukuran meleset dengan proporsi yang tetap, masukkan "pengukuran AI" dan "pengukuran nyata" di **Hitung dari pengukuran nyata** untuk mendapatkan nilai baru.

**Rantai klip**: edit jumlah klip, jenisnya, nilai nominal pitch (jarak antarklip), dan pemeriksaan per klip.

- **+** menambah klip, **×** menghapus klip. Menghapus klip menggabungkan dua segmen di sebelahnya (nominal = jumlah keduanya, toleransi = yang lebih besar). Nilai berwarna kuning harus diperiksa.
- **Yang dideteksi (semua klip)** memilih kelas model deteksi yang menjadi klip part ini. Semua klip berubah sekaligus.
- Untuk mengubah satu klip saja, pakai dropdown jenis pada klip itu.
- Salinan dari part lain bisa masih mencari kelas part asalnya (mis. CLIPWHITE): muncul peringatan merah **Ada kelas yang tidak dimiliki model**. Pilih **Yang dideteksi**, atau tekan **Hapus … dari part ini**, lalu simpan.
- **Keluarkan jenis dari part**: untuk jenis yang tidak dimiliki model (mis. model baru tanpa HOLE) atau yang tidak dilihat lagi. Klip jenis itu hilang dari draf dan jarak di kiri-kanannya menjadi satu (jumlahnya). Aturan yang hanya mencari jenis itu dimatikan (ditampilkan dengan warna oranye beserta alasannya). **Ini mengubah apa yang diinspeksi**: periksa jarak berwarna kuning dan coba perubahan pada gambar sebelum menyimpan. Lakukan untuk tiap variasi.
- Ketik nilai nominal (mm) di setiap sel segmen. **Jangan ukur** mengeluarkan segmen tersebut dari tabel pitch.
- Baris **Marking**: marking di antara klip dan marking di dalam jendela (katabu). Klik marking untuk membuka pengaturannya; **Tambah marking** menambah yang baru.
  - **Cara ditemukan**: **Di antara klip** = kelas yang ditemukan detektor klip (mis. MARKINGPINK), dicari di antara klip yang Anda pilih (ujung – C1, C2 – C3 …). **Detektor sendiri (jendela)** = seperti katabu, model sendiri hanya melihat jendela pada gambar part (pindahkan jendela di **2. Area & jendela**; tautkan model ke slotnya di halaman Model).
  - **Pemeriksaan**: **Ada atau tidak (tanpa toleransi)** atau **Jarak (nominal ± toleransi)**. Jarak diukur dari klip (ujung) di kiri atau di kanan dan tampil sebagai kolom tabel pitch (tidak masuk TOTAL).
  - **Warna salah (NG)**: kelas itu di tempat marking = NG (mis. MARKINGYELLOW di tempat pink → Warna marking salah). Tidak ditemukan = **Alasan NG bila tidak ditemukan** (bawaan: Marking tidak terdeteksi).
  - Pada part dengan RH / LH, marking baru masuk ke varian lain dalam bentuk cermin (tempat, jendela, sisi). Perubahan juga bisa disimpan untuk satu varian.
  - Pada part yang memeriksa klip dan marking dalam satu urutan (mis. 828387YA1A), marking ungu adalah bagian urutan itu: klik untuk memindahkan, mengubah warna atau menghapusnya (NG → Warna / urutan klip salah, Warna marking salah).
  - Setelah **Coba**, marking yang ditemukan dan jarak yang diukur tampil (hijau = OK, merah = tidak ada / warna salah).
- Baris di bawahnya adalah pemeriksaan per klip (mis. klip setengah masuk). Klik nama pemeriksaan untuk membuka pengaturannya: model, klip yang dilihat, alasan NG, dan lainnya.
- Setiap perubahan masih berupa draf. **Coba** menjalankannya pada sebuah gambar; periksa dengan **Perbedaan**, lalu **Simpan di file part**.
- **Ajarkan dari gambar**: memasukkan jumlah, jenis, dan nilai terukur yang ditemukan pada gambar yang dicoba ke dalam draf sebagai nilai nominal.

![Spesifikasi dan toleransi pitch](img/e-parts-pitch.jpg)

**Spesifikasi dan toleransi pitch**:

- **Nominal (mm)**: nilai pada gambar teknik. Simpan dengan **Simpan nominal ke file part**.
- **Penilaian ±**: toleransi yang menentukan OK / NG.
- **Tampilan ±**: hanya ditampilkan di layar inspeksi dan gambar hasil.
- **Atur − dan + terpisah (toleransi asimetris)**: rentang OK = nominal − (sisi −) sampai nominal + (sisi +).
- Simpan dengan **Simpan toleransi di file part**.
- Gauge pemeriksaan harian (GAUGE_100MM) ikut dengan program, jadi file-nya tidak diubah. Nominalnya tidak bisa diubah; toleransinya disimpan di pengaturan PC ini dengan **Simpan toleransi di PC ini** (**kembali ke nilai program** membatalkannya). Kirim ke PC lain lewat baris pemeriksaan harian di [manajer aset](#assets).

> [!WARNING]
> Jika toleransi penilaian lebih besar daripada toleransi tampilan, part lolos dalam rentang yang lebih lebar daripada yang ditampilkan. Periksa peringatan kuning bila muncul. Menyimpan nominal atau toleransi akan mengubah keputusan di setiap stasiun yang memakai file part ini.

### 4. Pengaturan deteksi {#parts-detect}

![Pengaturan deteksi](img/e-parts-detect.jpg)

Atur **ukuran gambar** dan **confidence** setiap langkah yang menggunakan AI.

| Kolom | Isi |
|---|---|
| Ukuran gambar (px) | Ukuran gambar yang diberikan ke model (kelipatan 32; kosong = ukuran saat pelatihan) |
| Confidence | Detektor: lebih rendah = lebih sedikit yang terlewat, tetapi lebih banyak deteksi palsu. Klasifikasi: di bawah nilai ini hasilnya "tidak yakin" (NG / periksa ulang / klasifikasi berikutnya) |
| Berlaku untuk | Semua varian, atau hanya varian ini |
| Catatan | Memo (mis. dilatih ulang 2026-12) |

**Coba di penampil deteksi** menguji nilai sebelum disimpan. Jika sudah benar, tekan **Simpan ke file part**.

### Ekspor / impor {#transfer}

![Ekspor / impor](img/e-transfer.jpg)

Buat paket part (.zip) untuk memindahkan part ke PC lain, dan impor paket tersebut. Part tidak ikut terpasang bersama AIKENSA: PC baru mendapatkannya dari paket.

**Ekspor**:

1. Centang file part (**Pilih semua** / **Hapus pilihan**).
2. Pilih **Sertakan model AI** (biasanya aktif; boleh mati jika model sudah diterbitkan dan PC lain punya internet) dan **Sertakan nilai PC ini** (biasanya aktif).
3. Tekan **Ekspor (.zip)** (dapat memakan waktu beberapa puluh detik).

Sumber model ([Pembaruan model](#updates)) ikut disertakan, tanpa kunci akses. Kalibrasi lensa dan homografi tidak disertakan (setiap PC memerlukan kalibrasinya sendiri).

**Nilai PC ini** adalah offset kamera per part (offset per part pada [penyesuaian manual](#calibration), juga untuk tiga posisi pemeriksaan harian) dan posisi crop pemeriksaan harian. Nilai ini menjadi awal untuk PC baru. Penyesuaian manual yang berlaku untuk semua part tidak disertakan, karena itu mengoreksi posisi kamera PC tersebut. "Peringatan" menampilkan model, suara, dan sejenisnya yang tidak ditemukan.

**Impor**:

1. Tekan **Pilih .zip** dan pilih paketnya. Paket diperiksa terlebih dahulu dan perubahannya ditampilkan; belum ada yang berubah.
2. Periksa statusnya: baru / sama / berubah / berbeda. Baris dengan model yang hilang hanya dapat dicentang saat **Ambil model dari …** aktif (model diunduh setelah impor).
3. Jika perlu, aktifkan **Ganti part bertanda "berubah"**. Jika potongan sebuah part berbeda, muncul **Impor juga potongan** (mati = potongan PC ini tetap). **Impor juga offset kamera** dan **Impor juga pengaturan per PC** aktif dengan sendirinya selama PC ini belum memiliki nilai tersebut. Jika sudah ada, keduanya mati; mengaktifkannya akan mengganti nilai itu (nilai sebelumnya tetap ada di riwayat).
4. Tekan **Impor n**. Folder cadangan dari file yang diganti akan ditampilkan.

### Manajer aset {#assets}

PC penerbit mengirim pengaturan part (file part dan gambar) ke tempat yang sama dengan model AI ([Pembaruan model](#updates)). PC lain melihat bahwa ada versi baru dan mengambilnya **secara manual**. Tidak ada yang masuk dengan sendirinya, jadi pengaturan yang salah di server tidak mengubah PC mana pun sampai seseorang mengambilnya.

Halaman membaca daftar terbaru dari server saat dibuka (**Periksa sekarang** membacanya lagi). Status tiap part:

| Status | Arti |
|---|---|
| Terbaru | Sama dengan versi terbaru di server. |
| Versi baru | PC ini punya versi sebelumnya. Dasbor juga menampilkan pemberitahuan. |
| Tidak ada di PC ini | Part hanya ada di server. |
| Diubah di PC ini | Berbeda dari semua versi (diubah di sini). Mengambil versi akan menggantinya. |
| Belum diterbitkan | Part hanya ada di PC ini. |

**Ambil**:

1. Tekan **Ambil versi …**. File diunduh dan diperiksa, lalu file yang akan berubah ditampilkan (belum ada yang berubah).
2. Jika muncul tulisan oranye "Model belum diterbitkan", minta PC penerbit menerbitkannya di [Model → Terbitkan](#publish). Sampai saat itu part tersebut tidak bisa diperiksa. Model yang sudah diterbitkan datang lewat [pembaruan model](#updates) setelah diambil.
3. Jika PC ini sudah punya part tersebut, pilih **Ambil juga potongan dari server** (mati = potongan PC ini tetap, hanya pengaturan lain yang berubah) dan **Ambil juga koreksi kamera (per part)** (menyala jika PC ini belum punya koreksi). Potongan atau koreksi yang berbeda saja tidak membuat part menjadi "Diubah di PC ini" (kolom "PC ini" menampilkan "Potongan: milik PC ini").
4. Tekan **Ambil**. File yang diganti disimpan di data\backups.

**Kembali**: pilih versi dari **Sebelumnya** lalu ambil. Semua versi sebelumnya tetap ada di server.

**Terbitkan** (hanya PC penerbit): potongan dan koreksi kamera PC ini (per part) ikut diterbitkan bersama pengaturan part ("Dengan koreksi kamera"). Centang part, tulis **Apa yang berubah**, lalu tekan **Terbitkan**. Draf tidak bisa diterbitkan. Saat menambah pemeriksaan baru (mis. setengah masuk), terbitkan juga modelnya di [Model → Terbitkan](#publish) (baris menampilkan "Model belum diterbitkan"). Menerbitkan tidak mengubah PC lain sampai PC itu mengambil versinya.

**Gauge pemeriksaan harian**: gauge ikut dengan program, jadi file-nya tidak pernah diterbitkan atau diganti. Barisnya menampilkan "Pemeriksaan harian: ikut dengan program", dan yang diterbitkan dan diambil hanya **posisi dan toleransi** tiap PC (potongan, rotasi, jendela, mm/px: nilai dari Pemeriksaan harian → setel posisi; toleransi: **Simpan toleransi di PC ini** di halaman part) dan **koreksi kamera** (per part). Nilai AI (batas SAM, [SAM 2](#sam)) tetap milik tiap PC.

- PC penerbit: setelah posisi dan toleransi diatur, centang gauge seperti part lain lalu tekan **Terbitkan**. Setiap perubahan posisi, toleransi atau koreksi menjadi versi baru.
- Tiap PC: **Ambil versi …**, lalu pilih **Pakai juga posisi dan toleransi pemeriksaan harian dari server** (mati = nilai PC ini tetap) dan **Ambil juga koreksi kamera (per part)**. Posisi sekarang tetap ada di riwayat pengaturan. Setelah versi terbaru diambil, gauge berstatus "Terbaru" walaupun PC ini mempertahankan posisinya sendiri (kolom "PC ini" menampilkan versi yang diambil).
- Kembali ke versi sebelumnya dan arsipkan / pulihkan / hapus sama seperti part lain.

**Arsipkan / pulihkan / hapus** (hanya PC penerbit): pilih dari **⋯** di kanan baris.

- **Arsipkan**: PC lain tidak lagi melihat part tersebut (PC yang sudah punya part itu melihat "Diarsipkan"; file part-nya tetap ada). Semua versi tetap ada, dan **Pulihkan** menampilkannya lagi.
- **Hapus dari server**: semua versi dihapus dari server; tidak bisa dibatalkan. File part di setiap PC tetap ada, jadi PC ini bisa menerbitkannya lagi.

## Model {#models}

Periksa model AI (.pt) dan tautkan ke slot model sebuah part. Resep merujuk model melalui alias (mis. `828XXW0X0P/clip@current`), sehingga pembaruan model tidak pernah mengubah resep.

### Status per part

![Model — Status per part](img/e-models-status.jpg)

- Untuk setiap part: model AI, kelas, crop, dan status (Siap / Belum siap / Error resep).
- Part yang belum Siap menghasilkan NG saat diinspeksi.
- **Detail** membuka pemeriksaan model dan kelas untuk part tersebut.
- **Kotak pencarian** menyaring daftar dengan sebagian nomor part, nama model, atau nama file (juga di Model terdaftar).
- **Periksa sekarang** di bagian atas mencari model terbitan baru (dan mengambilnya jika pembaruan otomatis aktif). Daftar di **Model terdaftar** menunjukkan untuk setiap model "rilis N" (sama dengan yang diterbitkan), "pembaruan menunggu", dan seterusnya.

### Impor & tautkan

![Model — Impor & tautkan](img/e-models-import.jpg)

1. **1. Impor model**: tekan **Pilih file model (.pt)**, atau pilih model yang sudah diimpor.
2. **2. Tautkan ke**: pilih part (resep) dan slot model.
3. Jika nama kelas berbeda dari part, atau ada kelas yang tidak diperlukan, perbaiki di **Cara memakai kelas model baru**: untuk tiap kelas pilih nama yang dipakai part, atau **Tidak dipakai**. **Tidak perlu melatih ulang.** Salinan model dengan nama itu yang ditautkan; model asli tetap ada. Kelas yang **Tidak dipakai** tidak dideteksi.
4. Lihat tabel **Perbandingan model lama dan baru**: tiap kelas dengan ID dan nama di kedua model. **cocok** dan **ID lain (nama sama)** tidak masalah. Jangan tautkan model bila kelas bertanda **dipakai** **tidak ada di model baru** atau **penulisan berbeda**. Part lain dengan model yang sama (LH / RH …) juga diperiksa. Bila hanya part lain yang memakai kelas yang tidak ada di model baru (mis. HOLE), **Tetap pakai model sekarang untuk …** tercentang: part itu tetap memakai modelnya di slot sendiri, sedangkan part yang dipilih dan part lain di slot ini berganti ke model baru.
5. Baca hasil pemeriksaan. Tugas yang salah (detect / classify …) tidak dapat ditautkan. Peringatan kelas dapat diterima dengan mencentang kotak konfirmasi.
6. Masukkan **Catatan** lalu tekan **Tautkan**. Model dipakai mulai inspeksi berikutnya.
7. **3. Riwayat**: **Kembalikan versi ini** mengembalikan model sebelumnya.

> [!NOTE]
> **Saat melatih ulang model, pertahankan nama kelas yang sama** (termasuk huruf besar/kecil, mis. `CLIPWHITE`). ID kelas (urutannya) boleh berubah. File part lama yang memakai ID diubah otomatis menjadi nama saat program dimulai (file sebelumnya tetap ada di folder riwayat). Namanya diambil dari model yang ditautkan saat ID itu ditulis.

> [!TIP]
> Model untuk pemeriksaan klip dan pemeriksaan jendela juga dapat ditautkan dari pengaturan pemeriksaan tersebut ("Tautkan model"), bersama dengan kelas OK / NG.

### Terbitkan {#publish}

![Manajemen model → Terbitkan](img/e-models-publish.jpg)

Mengirim model yang dilatih ulang ke semua PC. Hanya di PC penerbit ([persiapan](#updates)).

1. Di **Impor & tautkan**, tautkan model baru ke part di PC ini.
2. Coba di [penampil deteksi](#detection) dengan part OK dan NG.
3. Buka tab **Terbitkan**. Hanya model yang berbeda dari terbitan yang ditampilkan.
4. Centang modelnya, tulis **Apa yang berubah**, lalu tekan **Terbitkan**.

- PC dengan pembaruan otomatis memakai model itu dalam sekitar 30 menit. Model gauge baru membuat pemeriksaan harian hari itu perlu diulang.
- Jika model tidak dapat diterbitkan karena sebuah part memakai kelas yang tidak ada di model, tekan **Tetap pakai model sebelumnya untuk …** bila tampil. Part itu mendapat slot model sendiri dan kedua model dapat diterbitkan. Terbitkan juga pengaturan part di [Manajer aset](#assets). PC lain memisahkan slot dengan cara yang sama secara otomatis saat memperbarui. Isi inspeksi setiap part tidak berubah.
- PC dengan program lama tidak memakai terbitan jenis ini dan tetap memakai modelnya ("perbarui AIKENSA"). Mulai ulang AIKENSA di PC itu untuk memperbaruinya; model baru lalu diterima.
- Jika hasilnya tidak baik: kembalikan model sebelumnya di **3. Riwayat** lalu terbitkan lagi. Semua PC kembali ke model itu.

> [!WARNING]
> File .pt yang diunggah langsung di situs Hugging Face tidak dipakai oleh PC lain. Selalu terbitkan dari halaman ini. Demi keamanan, model tanpa tanda tangan PC penerbit ditolak.

### Gauge pemeriksaan harian: YOLO + SAM 2 (deteksi dua tahap) {#gauge-sam}

Ujung kotak YOLO bisa meleset beberapa piksel, sehingga panjang gauge (100 mm ≈ 627 px, 1 px ≈ 0.16 mm) bisa tidak stabil. Dengan deteksi dua tahap, **YOLO menemukan gauge**, **SAM 2 memotong konturnya secara tepat**, dan panjang diukur pada kontur tersebut.

- Kotak YOLO dibuat sedikit lebih besar (default: 10 % + 8 px di setiap sisi) sebelum diberikan ke SAM 2, sehingga kontur mencakup seluruh gauge meskipun YOLO memotong ujungnya.
- SAM 2 hanya melihat crop di sekitar kotak: gauge memenuhi input 1024 px milik SAM, sehingga kontur tetap memakai resolusi asli gambar.
- Panjangnya adalah sisi panjang persegi panjang terputar terkecil yang mengelilingi kontur (gauge yang sedikit miring tetap terukur dengan panjang sebenarnya). Mask tidak diubah dulu menjadi kotak pembatas tegak (hanya `measure: box` yang mengukur kotak tegak).
- Jika tidak ada kontur, atau panjang kontur berbeda lebih dari 30 % dari kotak YOLO (SAM menandai objek lain), hasilnya NG **Kontur gauge tidak ditemukan** (GAUGE_OUTLINE_NG). Kotak YOLO tidak pernah diukur sebagai gantinya.

Cara menggunakannya:

1. Tambahkan slot model `sam` dan langkah `refine` ke file part gauge (`data/parts/DAILY_CHECK/GAUGE/GAUGE_100MM.yaml`), seperti pada contoh di bawah.
2. Di **Pengaturan → [SAM 2](#sam)**, pilih model (mis. SAM 2 tiny) lalu tekan **Unduh dan tautkan ke part yang memakai SAM**. Program mengunduhnya dan menautkannya ke slot **sam**.
3. Ubah perluasan kotak di **Pengaturan → SAM 2** ("Perluasan kotak untuk SAM", atau pengaturan model AI di halaman part). Coba nilai tanpa menyimpan di **Penampil deteksi**.
4. Jalankan pemeriksaan harian, lalu lihat di gambar hasil (atau **Pengaturan → SAM 2 → Pratinjau**, **Penampil deteksi**) apakah persegi panjang putih tepat berada di kedua ujung gauge.

**Membaca gambar hasil** (pemeriksaan harian, penampil deteksi, pratinjau):

| Tampilan | Arti |
|---|---|
| Kotak kuning putus-putus "SAM border" | Kotak yang diberikan ke SAM (kotak YOLO yang diperbesar). Benar jika sedikit di luar kedua ujung gauge. |
| Garis kuning | Kontur yang dikembalikan SAM (bagian terbesar dari mask) |
| Persegi panjang putih | Bentuk tempat panjang diukur (persegi panjang terputar terkecil yang mengelilingi kontur); sisi panjangnya adalah nilai ukur |
| Oranye putus-putus "SAM border (not used)" | Tidak ada kontur, atau panjangnya terlalu berbeda dari kotak YOLO, sehingga tidak dipakai (NG: kontur gauge NG) |

```yaml
models:
  gauge: { alias: DAILY_CHECK/gauge@current, task: detect }
  sam:   { alias: DAILY_CHECK/sam@current, task: sam }        # SAM 2 tiny / base
pipeline:
  # … detect and gauge stay as they are …
  - { id: count, step: count_check, source: gauge, expect: 1 }
  - id: refine                  # YOLO box → SAM 2 outline
    step: sam_refine
    source: gauge
    model: sam
    margin: 0.1
    margin_px: 8
    context: 0.25
    measure: rotated
  - { id: length, step: span, source: refine, mode: box_width, column: "100mm" }
  - { id: length_ok, step: tolerance_check, source: length, spec: length, tol: tolerance }
verdict:
  - { when: empty(gauge), reason: GAUGE_NOT_FOUND }
  - { when: fail(count), reason: GAUGE_COUNT_MISMATCH }
  - { when: empty(refine), reason: GAUGE_OUTLINE_NG }
  - { when: fail(length_ok), reason: GAUGE_LENGTH_NG }
```

| Pengaturan | Default | Arti |
|---|---|---|
| margin / margin_px | 0.1 / 8 | Seberapa besar kotak YOLO diperbesar di setiap sisi saat diberikan ke SAM (% dan px di layar). Perbesar jika YOLO memotong ujung gauge; perkecil jika ada benda lain di dekat gauge. |
| context | 0.25 | Ruang tambahan pada crop yang dilihat SAM (bagian dari ukuran kotak). |
| measure | rotated | rotated = sisi panjang persegi panjang terputar (disarankan); box = lebar kotak tegak di sekitar kontur. |
| max_change | 0.3 | Kontur yang panjangnya berbeda dari kotak YOLO lebih dari nilai ini tidak dipakai. |

> [!TIP] Tiny atau base
> Di GPU (RTX 5060), SAM 2 tiny memerlukan sekitar 6 s untuk dimuat pertama kali, lalu kurang dari 0.1 s per posisi: hanya pemeriksaan harian pertama yang sedikit lebih lambat. Coba tiny terlebih dahulu; gunakan base+ jika kontur tidak stabil (ganti di Pengaturan → SAM 2).

> [!IMPORTANT]
> Skala gauge (mm/px) diatur dengan lebar kotak YOLO. Kontur SAM 2 lebih tepat daripada kotak YOLO, jadi periksa skalanya (apakah terbaca 100 mm?) setelah beralih.

## Penampil deteksi {#detection}

Menjalankan resep sebuah part pada satu gambar. Ini bukan inspeksi: tidak ada yang dikirim ke hasil, penghitung, PLC, atau MySQL.

![Penampil deteksi](img/e-detection.jpg)

1. Pilih **Part** (gauge pemeriksaan harian juga ada di daftar).
2. Pilih **Gambar**: Langsung (kamera), Kanvas tersimpan, atau File (gambar part / seluruh kanvas).
3. Tekan **Deteksi**.
4. Baca keputusan, alasan, gambar hasil, hasil setiap langkah, serta tabel deteksi / klasifikasi (kelas, confidence, posisi, ukuran).

Ubah nilai di kartu pengaturan model AI dan tekan **Deteksi** untuk mencobanya tanpa menyimpan (baris oranye = belum disimpan). Jika hasilnya baik, tekan **Simpan ke file part**; jika tidak, tekan **Buang perubahan**.

<!-- end -->
<!-- agc -->
## I/O (PLC) {#io}

Layar ini menampilkan register Modbus PLC: nilai yang ditulis PLC dan jawaban yang ditulis AIKENSA, selalu dengan nilai terbaru.

![I/O (PLC)](img/e-io.jpg)

- **Badge di kanan atas**: alamat dan port AIKENSA, serta status PLC (terhubung / menunggu / server berhenti).
- **Dari PLC (ditulis PLC)**: nomor part dan nama part, lot, serial, instruksi PLC. **Register (nilai mentah)** di bawahnya berisi semua nilai yang ditulis PLC.
- **Ke PLC (ditulis AIKENSA)**: gema serial, hasil cek set dan cek tape, status. Tanda posisi 1 sampai 5: tidak ada part = oranye, OK = hijau, NG = merah.
- **DIO**: status input dan output unit SiO ([Pengaturan → DIO](#dio)).
- **Kejadian I/O**: catatan koneksi PLC, pergantian part, hasil inspeksi, dan lainnya.
- **PLC virtual**: hanya tampil di stasiun pengembangan. Menulis nilai dan instruksi sebagai pengganti PLC. Tidak ada di stasiun sungguhan.

### Register yang ditulis PLC

Yang dipakai adalah holding register. Alamatnya sama dengan AGC lama.

| Alamat | Nama | Isi |
|---|---|---|
| 50 | Nomor part | 1 = J59J RH, 2 = J59J LH, 3 = 910930 RH, 4 = 910931 LH. 0 = tetap memakai part sebelumnya |
| 52–59 | Huruf lot | 2 huruf per word (byte rendah dulu). 0 mengakhiri teks |
| 60 / 61 | Angka lot (depan / belakang) | Lot = huruf + 5 angka belakang + 5 angka depan (mis. ISSKG,0000033937) |
| 62 / 63 | Serial (depan / belakang) | Serial = 5 angka belakang + 5 angka depan |
| 85 / 86 | OK / NG sensor IV4 | Dipakai sebagai hasil cek tape jika lotnya "IV4" dan **Lot IV4 memakai hasil sensor IV4** menyala pada part itu |
| 100 | Instruksi PLC | 0 = siaga, 1 = cek set, 2 = cek tape, 3 = inspeksi ulang, 5 = matikan PC |

Register lain (0–24, 70–72, 80–84) hanya ditampilkan di layar dan tidak dipakai.

### Register yang ditulis AIKENSA

| Alamat | Nama | Isi |
|---|---|---|
| 126 / 127 | Gema serial (depan / belakang) | Menunjukkan hasil ini milik tray yang mana |
| 134 / 135 / 136 | Set: tidak ada part / OK / NG | Bit posisi |
| 137 | Error palet | 0 = tidak ada. 1 jika traynya salah, pada part yang memeriksa penanda tray (nilainya ada di file part) |
| 154 / 155 / 156 | Tape: tidak ada part / OK / NG | Bit posisi. Hasil inspeksi ulang juga ditulis di sini |
| 164 | Status | 0 = siaga, 1 = hasil set ditulis, 2 = hasil tape ditulis (juga untuk inspeksi ulang) |

**Bit posisi**: bit 0 = posisi 1 (paling atas pada gambar) … bit 4 = posisi 5. Pada gambar di atas, posisi 1, 2, dan 4 OK, jadi Tape: OK adalah 11 (1 + 2 + 8). Posisi 3 NG, jadi Tape: NG adalah 4. Posisi 5 tidak ada part, jadi Tape: tidak ada part adalah 16.

### Urutan komunikasi

1. PLC menulis nomor part, lot, dan serial, lalu setelah itu instruksi (1, 2, atau 3).
2. AIKENSA memeriksa, menulis gema serial dan hasilnya, dan **paling akhir menulis status**. PLC membaca hasil setelah status menjadi 1 atau 2.
3. Saat PLC mengembalikan instruksi ke 0, AIKENSA mengembalikan semua hasil dan status ke 0.

- Instruksi yang sama hanya dijalankan sekali. Untuk meminta pemeriksaan yang sama lagi, kembalikan instruksi ke 0 dulu, lalu tulis lagi.
- Instruksi yang tidak ada di tabel di atas (misalnya 4) tidak melakukan apa pun. Jawaban juga tidak ditulis.
- Jika lot atau serial kosong (semua 0), nilai sebelumnya tetap dipakai.
- Setelah AIKENSA dimulai ulang, semua register mulai dari 0. Sampai PLC menulis nilainya lagi, part-nya adalah "Menunggu part dari PLC".

> [!IMPORTANT]
> Alamatnya tertulis di `config/agc/registers.yaml`. Komunikasi hanya berjalan jika program PLC memakai nomor yang sama. Jangan mengubah satu sisi saja.

## Part & resep {#parts}

Di layar ini Anda membuka file part AGC satu per satu, mencocokkan posisi di atas gambar kamera, mengubah nilai pemeriksaan, melakukan tes, lalu menyimpan.

![Part & resep](img/e-parts.jpg)

1. **Part**: pilih part yang akan diubah. Di dalam kurung adalah nomor part PLC. Pada awalnya, part yang sedang dipilih PLC yang terbuka.
2. **Gambar kamera**: lima **posisi** (hijau, 1 paling atas) dan **penanda tray** di kiri dan kanan (ungu, L dan R). Geser titik sudut untuk mengubah bentuk, geser bagian dalam untuk memindahkan semuanya. **Gambar baru** mengambil gambar kamera saat ini.
3. **Ujung kiri / Ujung kanan** (tab **Pemeriksaan**): **Periksa** menyala / mati, dan rentang yang OK (**Δx min**, **Δx maks**). Cek set dan cek tape punya nilai sendiri-sendiri: ganti dengan **cek set** / **Tape / inspeksi ulang** di atasnya.
4. **Tes**: memeriksa gambar kamera saat ini dengan nilai yang Anda ubah. Tidak ada yang disimpan, dihitung, atau dikirim ke PLC.
5. **Simpan**: menyimpan ke file part. Dipakai mulai tray berikutnya. Sebelum disimpan, tertulis "belum disimpan" di samping part. **Batalkan perubahan** mengembalikan nilai yang tersimpan.

### Arti Δx

Model AI untuk ujung mencari dua titik. **WS** adalah ujung part (pada cek tape: ujung tape), **MARKER** adalah titik tanda. **Δx** adalah selisih mendatar kedua titik ini.

- Δx = x dari MARKER − x dari WS (dalam px gambar yang dipotong, bukan mm). 0 tidak berarti posisi yang benar.
- Jika Δx berada di antara **Δx min** dan **Δx maks**, hasilnya OK; di luar itu NG. Jika salah satu titik tidak ditemukan, hasilnya "hilang" dan NG.
- Urutan pengurangannya adalah urutan `classes` di file part (kedua − pertama). Hanya pada ujung kanan cek tape J59J (RH / LH) yang diimpor dari AGC lama urutannya terbalik, jadi tanda plus dan minusnya juga terbalik.

**Cara menentukan rentang**: lakukan **Tes** dengan beberapa part OK dan part NG, lalu catat angka L (ujung kiri) dan R (ujung kanan). Pilih rentang yang memuat semua angka part OK, sedangkan angka part NG berada di luar. Angka selama produksi dapat dilihat dengan menekan baris di **Hasil**.

### Nilai lain di tab Pemeriksaan

| Kolom | Isi |
|---|---|
| **Ambang deteksi** | Semakin rendah, semakin banyak yang ditemukan. "hilang" berkurang, tetapi AI lebih mudah menemukan titik yang salah |
| **Pemeriksaan tengah** (cek tape, inspeksi ulang) | Memeriksa bagian di antara kedua ujung. Tidak dapat dipakai dengan model AGC lama (lihat catatan di bawah) |
| **Lot IV4 memakai hasil sensor IV4** (cek tape) | Jika lotnya "IV4", AIKENSA tidak memeriksa dan mengembalikan hasil sensor IV4 yang ada di PLC. Tidak masuk hitungan. Inspeksi ulang tidak memakainya dan memeriksa dengan kamera |
| **Inspeksi ulang juga dihitung untuk lot** | Default mati. Jika dinyalakan, hasil inspeksi ulang menggantikan hasil sebelumnya dari tray itu dan juga dikirim ke MySQL |

Inspeksi ulang (instruksi PLC 3) memakai nilai cek tape yang sama persis. Tidak ada rentang atau ambang khusus untuk inspeksi ulang.

> [!NOTE] Mengapa pemeriksaan tengah tidak dapat dipakai
> Model tengah yang diimpor dari AGC lama adalah jenis yang tidak dapat dipakai untuk pemeriksaan ini (model deteksi). Karena itu, sakelarnya abu-abu dan tidak dapat dinyalakan.

> [!NOTE] Mengapa pemeriksaan ujung kanan mati
> Di AGC lama, pemeriksaan ujung kanan dan tengah tidak bekerja dan selalu dianggap OK. Pada part yang diimpor, keduanya mati, dan hasilnya tertulis "—" (tidak diperiksa). Sebelum memakai ujung kanan, lakukan **Tes** dengan part OK dan part NG.

### Tab Dasar dan tab Penanda tray

| Kolom | Isi |
|---|---|
| **Nama part** (ja / en / id) | Nama yang tampil di layar, untuk setiap bahasa |
| **Nomor part PLC** | Nomor yang dipakai PLC untuk memilih part ini. Nomor yang sudah dipakai part lain tidak dapat disimpan |
| **partName hasil** | Nomor yang masuk ke hasil dan MySQL (AGC lama: 5–8). Jika diubah, hitungannya juga menjadi hitungan part lain |
| **Periksa penanda tray** | Default mati = hanya ditampilkan. Jika dinyalakan, AI membaca tanda di kiri dan kanan tray, dan tray dengan ID yang berbeda memberi error palet ke PLC. OK / NG posisi tidak berubah |
| **ID penanda kiri** / **ID penanda kanan** | Nomor tanda pada tray yang benar |

### Hasil tes

![Hasil tes cek set](img/e-parts-test.jpg)

1. Pilih **cek set** atau **Tape / inspeksi ulang**, lalu tekan **Tes (…)**. Letakkan dulu tray dengan keadaan yang sesuai pemeriksaan itu di bawah kamera.
2. **Hasil tes** tampil di bawah. Di kanan atasnya tertulis jumlah OK dan NG serta lama pemeriksaannya.
3. Lihat bingkai dan angka setiap posisi. Bingkai hijau = OK, bingkai merah = NG, "OFF" abu-abu = ujung yang tidak diperiksa. Titik kecil adalah WS dan MARKER yang ditemukan AI.
4. Jika part terpotong di gambarnya, atau terlalu ke atas atau ke bawah, perbaiki posisinya di gambar kamera di atas, lalu tes lagi.

Pada gambar di atas, Δx posisi 2 adalah −43.7. Nilai ini di luar rentang (−40 sampai −20), jadi NG. Posisi 5 tidak ada part, jadi "kosong".

- Tes tidak dapat dilakukan saat tray sedang diperiksa. Tunggu sebentar, lalu tekan lagi.

### Riwayat

Setiap kali disimpan, file sebelumnya tetap ada di `data/agc/part_history/<ID>/`. Untuk kembali, pilih tanggal dan waktu di tab **Riwayat**, lalu tekan **Kembali ke versi ini**. File sebelum dikembalikan juga tetap ada di riwayat.

### Menambah part, memindahkan part ke PC lain

Layar ini tidak dapat membuat part baru, dan tidak ada paket part. Salin file part di `data\agc\parts\` sebagai gantinya.

1. Salin file part yang mirip, dan pakai ID baru sebagai nama filenya (mis. `AGC_NEW.yaml`). Jika hanya memindahkan part ke PC lain, taruh file itu di folder yang sama di PC tersebut, lalu lanjutkan ke langkah 3.
2. Di dalam file, ubah `id`, `plc_code` (nomor part PLC), `result_part`, `name`, dan slot model (`alias`) di bawah `models` sesuai part yang baru. `id` dan `plc_code` harus berbeda dari part lain.
3. Daftarkan modelnya dengan perintah di [Model](#models).
4. Pastikan part baru berwarna hijau di **5. Part AGC dan model AI** pada Penyiapan. Lalu cocokkan posisinya di layar ini dan lakukan **Tes**.

> [!WARNING] Hentikan mesin sebelum mengubah file
> File part yang salah tulis tidak dipakai. Jika dua file memiliki `plc_code` yang sama, keduanya tidak dipakai. Jika dua file memiliki `id` yang sama, hanya file yang namanya sama dengan `id` itu yang dipakai. Untuk part yang tidak dipakai, PLC menerima NG untuk semua posisi. Part lain tetap diperiksa seperti biasa. Setelah mengubahnya, selalu periksa langkah 5 di Penyiapan: nama file yang tidak dipakai dan alasannya tampil dengan tanda merah.

## Model {#models}

Daftar model AI (.pt) yang dipakai part AGC. Layar ini hanya untuk melihat. Untuk mengganti model, pakai perintah di PowerShell.

![Model](img/e-models.jpg)

Tekan slot model (alias) di daftar kiri: file, jenis, kelas (id → nama), dan lainnya tampil di kanan. Untuk mempersingkat daftar, ketik sebagian nama part atau nama file di kolom pencarian.

| Slot model | Dipakai untuk | Kelas yang dipakai |
|---|---|---|
| `AGC/exist@current` | Ada atau tidaknya part (semua part) | `nashi` = tidak ada part |
| `AGC/tray@current` | Penanda tray (semua part, hanya jika pemeriksaannya menyala) | Nomor tanda = angka di akhir nama kelas (mis. `m_2` = 2) |
| `AGC<part>/set_left@current`, `set_right` | Ujung kiri dan ujung kanan pada cek set | `WS`, `MARKER` |
| `AGC<part>/tape_left@current`, `tape_right` | Ujung kiri dan ujung kanan pada cek tape dan inspeksi ulang | `WS`, `MARKER` |
| `AGC<part>/tape_center@current` | Pemeriksaan tengah (biarkan mati) | — |

`<part>` adalah J59JRH, J59JLH, J30RH, atau J30LH.

### Mengganti model

Pakai perintah ini di PowerShell di folder AIKENSA (`<file.pt>` = file model baru, `--alias` = slot model yang diganti):

```
backend\.venv\Scripts\python.exe -m aikensa models add <file.pt> --alias AGCJ59JRH/tape_left@current
```

1. Hentikan mesin, lalu jalankan perintahnya.
2. Buka lagi layar Model, lalu periksa nama file dan kelas slot itu.
3. Tekan **Tes** untuk part itu di [Part & resep](#parts). Jika nama kelasnya tidak cocok, error muncul di sini. Model baru juga sudah dimuat pada saat ini, jadi tray berikutnya tidak perlu menunggu.
4. Pastikan **5. Part AGC dan model AI** di Penyiapan tetap "Selesai".

- AIKENSA tidak perlu dimulai ulang. Model baru dipakai mulai inspeksi berikutnya.
- **Kembali ke model sebelumnya**: jalankan perintah yang sama dengan file sebelumnya. File model yang pernah didaftarkan tetap ada di `data\models\store\`.
- Pendaftaran hanya berlaku di PC ini. Untuk PC lain, jalankan perintah yang sama di PC tersebut.

> [!IMPORTANT] Samakan nama kelas saat melatih ulang
> File part menyebut kelas model dengan namanya (model ujung: `WS` dan `MARKER`; ada atau tidaknya part: `nashi`; huruf besar dan kecil juga harus sama). ID kelas (urutannya) boleh berubah. Jika model tidak memiliki nama yang diperlukan, terjadi error inspeksi (`model … has no class …`), dan setiap cek set dan cek tape part itu menjadi NG di semua posisi. Langkah 5 di Penyiapan menampilkan "kelas tidak cocok".

<!-- end -->
<!-- line -->
## Pengumpulan data {#acquisition}

Hanya menyimpan gambar, tanpa inspeksi (tidak ada keputusan, penghitung, atau MySQL). Gunakan untuk mengumpulkan gambar pelatihan bagi part atau model baru.

![Pengumpulan data](img/e-acquisition.jpg)

1. Pilih **Gambar yang disimpan**: Area part (untuk melatih ulang model part yang sudah ada), Gabungan, atau Kamera mentah.
2. Untuk area part, pilih **Part**. Gunakan **PNG (lossless, disarankan)**.
3. **Tujuan**: folder dasar (kosong = lokasi default; folder USB atau jaringan juga bisa), folder (mis. `<part>/OK`), dan awalan nama file (OK_ / NG_).
4. Ambil gambar:
   - **Ambil**: satu gambar
   - **Beruntun**: pengambilan otomatis dengan interval (s) dan jumlah tertentu
   - **Tombol inspeksi mengambil gambar**: selama aktif, tombol inspeksi PLC mengambil gambar alih-alih melakukan inspeksi. Sekitar 20 s setelah halaman ditutup, tombol kembali melakukan inspeksi dengan sendirinya.
5. Periksa gambar yang disimpan dan jumlahnya di "Gambar terbaru".

Lakukan pelatihan di luar AIKENSA (Ultralytics), lalu tautkan .pt yang baru di [Model](#models).

### Ekspor gambar dari inspeksi {#acquisition-export}

![Ekspor gambar inspeksi](img/w-export.jpg "small")

**Ekspor gambar inspeksi** di kanan atas (**Ekspor gambar** di layar inspeksi) mengumpulkan gambar yang disimpan otomatis saat inspeksi ke dalam satu .zip. Gambar yang diambil di halaman ini tidak termasuk.

1. Pilih **part** dan **periode** (hari ini, 7 hari terakhir, semua, dari – sampai). "Semua varian" mengekspor RH / LH dan lainnya sekaligus.
2. Pilih **keputusan** dan **gambar**. Awalnya hanya gambar asli (nama) OK dan NG yang dipilih; centang RECHECK dan gambar hasil (kekka) jika diperlukan.
3. Periksa jumlah dan ukurannya, lalu tekan **Ekspor**.

Isi .zip adalah folder seperti `<part>/OK/nama/` dan `<part>/NG/nama/`, serta `results.csv`, yaitu tabel inspeksi tersebut dengan nama file setiap gambar. Gambar yang sudah dihapus setelah melewati [masa simpan](#storage) tidak dapat diekspor. Ekspor menunggu selama inspeksi berjalan, jadi dapat dipakai saat produksi.

<!-- end -->
<!-- agc -->
## Pengumpulan data {#acquisition}

Hanya menyimpan gambar kamera, tanpa inspeksi (tidak ada keputusan, penghitung, atau MySQL). Gunakan untuk mengumpulkan gambar pelatihan bagi part atau model baru.

![Pengumpulan data](img/e-acquisition.jpg)

1. **Gambar yang disimpan**: di mesin ini hanya ada **Kamera mentah**. Centang **cam1** (kamera inspeksi) dan hapus centang **cam2** (kamera tape).
2. Gunakan **PNG (lossless, disarankan)**.
3. **Tujuan**: folder dasar (kosong = lokasi default `data\datasets`; folder USB atau jaringan juga bisa), folder (mis. `J59JRH/OK`), dan awalan nama file (OK_ / NG_).
4. Ambil gambar:
   - **Ambil**: satu gambar
   - **Beruntun**: pengambilan otomatis dengan interval (s) dan jumlah tertentu
5. Periksa gambar yang disimpan dan jumlahnya di "Gambar terbaru".

- Inspeksi dari PLC tetap berjalan seperti biasa selama pengambilan gambar.
- Gambar tidak dapat diambil jika kamera yang dicentang tidak memberi gambar.

**Memakai gambar yang disimpan saat inspeksi untuk pelatihan**: AI tidak melihat seluruh gambar kamera, melainkan gambar yang dipotong per posisi. Gambar mentah (nama) yang disimpan pada setiap inspeksi adalah gambar potongan ini. Salin yang diperlukan dari `data\images\<tanggal>\agc\<ID part>\` ke folder lain (gambar dihapus otomatis setelah melewati [masa simpan](#storage)).

Lakukan pelatihan di luar AIKENSA (Ultralytics), lalu daftarkan .pt yang baru dengan perintah di [Model](#models).

<!-- end -->
## Sistem {#system}

![Sistem](img/e-system.jpg)

Menampilkan versi, stasiun (nama dan ID), Python, OS, folder, dan konfigurasi stasiun yang sedang dipakai (JSON, hanya-baca).

Log ada di `data\logs\`:

| File | Isi |
|---|---|
| aikensa.log | Log server (10 MB × 10) |
| fault.log | Crash |
| supervisor.log | Supervisor saat logon |
| update.log | Pembaruan otomatis |

## Perawatan dan pemecahan masalah {#trouble}

### Pemeriksaan harian

<!-- line -->
- Semua lencana di header berwarna hijau (Server Terhubung, I/O Terhubung, cam1 / cam2 Berjalan).
- Baris bawah dasbor menampilkan "Kamera 2/2 berjalan", "PLC terhubung", "MySQL belum terkirim 0".
- Operator melakukan pemeriksaan harian.
- Periksa jumlah gambar yang tersimpan di Pengaturan → Penyimpanan gambar.

<!-- end -->
<!-- agc -->
- Semua lencana di header berwarna hijau (Server Terhubung, PLC Terhubung, cam1 / cam2 Berjalan).
- Baris bawah dasbor menampilkan "PLC terhubung", "Kamera 2/2 berjalan", "MySQL belum terkirim 0" (MySQL tidak tampil di PC dengan MySQL OFF).
- Nomor karyawan sudah diisi di layar **Inspeksi**.
- Tidak ada tray bertanda "error" di **Hasil**.
- Periksa jumlah gambar yang tersimpan di Pengaturan → Penyimpanan gambar.

<!-- end -->
### Setup berhenti dengan "WinError 1114 … c10.dll"

Bukan masalah GPU atau driver: PyTorch tidak dapat mulai karena runtime Microsoft Visual C++ terlalu lama.

1. Unduh https://aka.ms/vs/17/release/vc_redist.x64.exe dan jalankan (memerlukan hak administrator).
2. Mulai ulang Windows.
3. Jalankan `bat\setup.bat` lagi. Jika ditanya "Install the CPU-only build instead?", jawab **N**.

### Kamera terputus

- Pemberitahuan merah menjelaskan apa yang harus dilakukan. Biasanya kamera terhubung kembali dengan sendirinya. Cabut dan pasang lagi kabel USB3, lalu tunggu sekitar 10 s.
- Tutup perangkat lunak lain yang memakai kamera (mis. IC Capture). Periksa penghematan daya USB di Windows.
- Jika terus terputus, ganti kabel atau hub.
<!-- line -->
- Setelah mengganti kamera, tetapkan nomor seri baru di Pengaturan → Kamera, lalu ulangi kalibrasi lensa dan homografi.
<!-- end -->
<!-- agc -->
- Pastikan program AGC lama tidak berjalan. Program itu memakai kamera yang sama, jadi keduanya tidak dapat dipakai bersamaan.
- Jika instruksi datang saat cam1 (kamera inspeksi) berhenti, PLC menerima NG untuk semua posisi. Jika hanya cam2 (kamera tape) yang berhenti, pemberitahuannya berwarna oranye dan inspeksi tetap berjalan.
- Setelah mengganti kamera inspeksi, tetapkan nomor seri baru di Pengaturan → Kamera, lalu periksa posisi semua part di [Part & resep](#parts).
<!-- end -->

<!-- line -->
### I/O (PLC) terputus

- Header menampilkan "I/O: Terputus", dasbor menampilkan "PLC tidak terhubung". Koneksi tersambung kembali dengan sendirinya (paling lambat setiap 30 s).
- Periksa kabel LAN, daya SiO, serta alamat dan subnet adaptor PC, lalu tekan **Uji koneksi** dan **Simpan dan hubungkan** di Pengaturan → Input PLC.

<!-- end -->
<!-- agc -->
### PLC tidak terhubung

Header menampilkan "PLC: Terputus", dasbor menampilkan "PLC tidak terhubung". Lihat badge di kartu PLC pada [Pengaturan → AGC](#agc).

- "**tidak bisa mendengarkan**" (merah): alamat dengar bukan alamat PC ini, atau program lain (misalnya AGC lama) memakai port yang sama. Tutup AGC lama, lalu atur alamatnya ke 0.0.0.0 atau ke alamat PC ini. AIKENSA mencoba lagi sendiri setiap 5 detik.
- "**mendengarkan**" dan "**Koneksi PLC 0**": AIKENSA sedang menunggu PLC. Periksa daya PLC, kabel LAN, alamat IP PC ini, dan alamat tujuan di sisi PLC (alamat IP dan port PC ini). Di PC yang baru pertama kali dihubungkan, pastikan `.\scripts\agc-firewall.ps1` sudah dijalankan di PowerShell administrator ([Instalasi](#install)).

Jika sudah terhubung tetapi inspeksi tidak dimulai, lihat instruksi PLC di [I/O (PLC)](#io). Jika nilainya tidak berubah menjadi 1, 2, atau 3, masalahnya ada di sisi PLC. Jika instruksi yang sama ditulis dua kali berturut-turut, yang kedua tidak dijalankan (kembalikan ke 0 dulu). Instruksi 1, 2, dan 3 selalu dijawab: jika AIKENSA tidak dapat memeriksa, jawabannya NG untuk semua posisi. Lihat "Semua posisi menjadi NG" di bawah.

<!-- end -->
### Server tidak merespons

- Header menampilkan "Server: Terputus / Menghubungkan".
- Dengan autostart, supervisor menjalankan ulang server dalam beberapa detik.
- Baca `data\logs\aikensa.log`, `fault.log`, dan `supervisor.log`. Periksa http://127.0.0.1:8000/api/health.
- Jika dijalankan dari ikon, pastikan jendela konsol tidak ditutup, lalu klik dua kali ikon tersebut lagi.

### Hasil tidak sampai ke MySQL

- Di Pengaturan → MySQL, lihat "n belum terkirim" dan "belum terkirim terlama". Baca error berwarna merah dan tekan **Uji koneksi**.
- Hasil menunggu di PC ini dan dikirim secara berurutan setelah server kembali tersedia.
<!-- agc -->
- Jika tertulis "table … not found", tekan **Siapkan tabel** di [Pengaturan → AGC](#agc).
- Cek set, inspeksi ulang yang tidak masuk hitungan, error inspeksi, dan hasil sensor IV4 tidak dikirim ke MySQL.
<!-- end -->

<!-- agc -->
### Semua posisi menjadi NG

Jika tulisan merah "Error inspeksi → semua NG ke PLC" tampil di layar **Inspeksi**, inspeksi tidak dapat dilakukan. Teks bahasa Inggris di bawahnya menunjukkan penyebabnya.

| Teks bahasa Inggris | Penyebab | Yang harus dilakukan |
|---|---|---|
| no frame from cam1 | Gambar dari kamera inspeksi tidak datang | Lihat "Kamera terputus" di atas |
| no AGC part file has PLC part number 9 | Tidak ada file part dengan nomor part dari PLC (contoh: 9). Jika diikuti (not used: …), file part yang disebut di situ tidak dapat dipakai | Periksa pengaturan part di mesin dan **Nomor part PLC** di [Part & resep](#parts). Jika ada (not used: …), baca alasannya lalu perbaiki file part itu |
| model alias '…' is not defined | Belum ada model yang terdaftar di slot itu | Daftarkan dengan perintah di [Model](#models) |
| model … has no class … | Model baru tidak memiliki nama kelas yang diperlukan | Ganti dengan model yang nama kelasnya benar, atau kembali ke model sebelumnya ([Model](#models)) |
| model … is a … model, not … | Jenis model yang terdaftar di slot itu salah (mis. model deteksi untuk ujung) | Daftarkan model yang benar dengan perintah ([Model](#models)) |
| the part file does not name the classes of … | File part tidak memuat nama kelas (`classes`) untuk model ini, karena model saat file dibuat tidak ada di PC ini | Tulis nama kelas di `classes` pada file part (contoh: `[WS, MARKER]`). Jika ragu, hubungi pengembang |
| centre check needs a classifier … | **Pemeriksaan tengah** menjadi menyala karena file part diubah langsung | Matikan di Part & resep, lalu simpan |

Jika tidak ada error inspeksi, AI menilai "di luar rentang" atau "tidak ditemukan". Lihat "Keputusan salah" berikut ini.

<!-- end -->
### Keputusan salah

<!-- line -->
1. Di [Penampil deteksi](#detection), jalankan part pada gambar langsung dan lihat langkah mana yang menghasilkan NG.
2. Periksa area crop dan jendela ([Area & jendela](#parts-area)).
3. Jika panjang gauge pemeriksaan harian meleset, periksa kalibrasi.
4. Coba nilai confidence dan ukuran gambar lain di penampil deteksi ([Pengaturan deteksi](#parts-detect)).
5. Jika perlu, kumpulkan gambar dengan [Pengumpulan data](#acquisition) dan latih ulang modelnya.

<!-- end -->
<!-- agc -->
1. Buka tray itu di **Hasil**, lalu lihat gambar hasil dan angka L (ujung kiri) / R (ujung kanan).
2. Pastikan part dan sisinya (LH / RH) di layar **Inspeksi** sesuai dengan part di tray.
3. Di [Part & resep](#parts), pastikan kelima posisi pas dengan tray. Jika kamera atau tray bergeser, semua posisi ikut meleset.
4. Jika angkanya sedikit di luar rentang, periksa dulu posisi part dan tape, baru pertimbangkan rentang Δx. Jika banyak "hilang", periksa kecerahan gambar dan **Ambang deteksi**, lalu coba dengan **Tes**.
5. Pastikan nilai di [Pengaturan → Gambar](#image) dan pencahayaannya tidak berubah.
6. Jika perlu, kumpulkan gambar ([Pengumpulan data](#acquisition)) dan latih ulang modelnya.

<!-- end -->
### Perintah (PowerShell, di folder repositori)

<!-- line -->
| Perintah | Fungsi |
|---|---|
| `backend\.venv\Scripts\python.exe -m aikensa ml check` | Memeriksa PyTorch dan GPU |
| `backend\.venv\Scripts\python.exe -m aikensa parts check` | Memeriksa semua file part |
| `backend\.venv\Scripts\python.exe -m aikensa models sam-download sam2_t` | Mengunduh model SAM 2 dan menautkannya ke part yang memakai SAM (sama seperti Pengaturan → SAM 2) |
| `backend\.venv\Scripts\python.exe -m aikensa mysql check` | Memeriksa MySQL (hanya-baca) |
| `.\scripts\update.ps1 -DryRun` | Memeriksa pembaruan (tidak mengubah apa pun) |
<!-- end -->
<!-- agc -->
| Perintah | Fungsi |
|---|---|
| `backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <folder AGC lama>` | Memeriksa impor part dan model AI dari AGC lama (`--apply` mengimpornya; hanya sekali, di awal) |
| `backend\.venv\Scripts\python.exe -m aikensa models add <file.pt> --alias AGCJ59JRH/tape_left@current` | Mendaftarkan model AI dan menautkannya ke slot model |
| `backend\.venv\Scripts\python.exe -m aikensa models list` | Daftar slot model dan filenya |
| `backend\.venv\Scripts\python.exe -m aikensa ml check` | Memeriksa PyTorch dan GPU |
| `.\scripts\agc-firewall.ps1` | Mengizinkan koneksi dari PLC (di PowerShell administrator) |
| `.\scripts\update.ps1 -DryRun` | Memeriksa pembaruan (tidak mengubah apa pun) |
<!-- end -->
