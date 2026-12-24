# AIKENSA buku panduan — untuk engineer

## Pendahuluan {#intro}

Buku panduan ini untuk engineer yang memasang, menyiapkan, dan merawat AIKENSA: PC, kamera, kalibrasi, PLC, part (resep), model AI, pengumpulan data, dan perawatan. Untuk layar operator (pemeriksaan harian, pilih part, inspeksi, hasil), lihat "Untuk operator".

### Cara kerja

1. Satu sampai delapan kamera (DFK 33UX178, 3072×2048) memotret part.
2. Setiap gambar dikoreksi dari distorsi lensa, lalu digabungkan dengan homografi ke satu **kanvas** (dalam koordinat papan templat: 6751×3638 px untuk dua kamera, 24012×2362 px untuk delapan kamera sebaris). Setiap **set kamera** punya kanvas sendiri.
3. Gambar part dipotong dari kanvas menurut **area crop** part tersebut.
4. **Resep** part (langkah seperti deteksi, klasifikasi, dan pengukuran pitch) dijalankan pada gambar part dan menghasilkan OK / NG / RECHECK.
5. Hasilnya disimpan di database dan folder gambar PC ini, lalu dikirim ke MySQL (server pusat).

### Tempat pengaturan disimpan

Pengaturan disimpan di dua tempat: file part dan PC ini. Selalu perhatikan mana yang sedang Anda ubah.

| Disimpan di | Isi | Ke PC lain |
|---|---|---|
| File part (`data/parts/<customer>/<vehicle>/<part>.yaml`) | Resep, varian, set kamera yang dipakai, area crop, jendela, mm/px, nilai nominal, toleransi, interval pengikatan / pengemasan, waktu tampil hasil, timer inspeksi, pengaturan AI | Dipindahkan dengan paket part (.zip) atau [manajer aset](#assets) |
| PC ini (`data/settings/<station id>/`) | Peran kamera, pengaturan gambar, protokol, alamat, input / output, dan timing PLC, tata letak inspeksi, posisi dan toleransi pemeriksaan harian, tampilan, waktu operasi, retensi dan berbagi gambar, MySQL, kata sandi engineering (jumlah kamera dan set kamera ada di `data/station/station.yaml`) | Diatur di setiap PC |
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
| Penyusun inspeksi | Membuat tata letak untuk menginspeksi beberapa part dengan satu kali tekan |
| Model | Status, impor, penautan, dan riwayat model AI |
| Penampil deteksi | Menjalankan resep pada satu gambar tanpa inspeksi |
| Pengumpulan data | Menyimpan gambar untuk pelatihan model |
| Kalibrasi | Kalibrasi lensa, homografi, kanvas gabungan |
| I/O (PLC) | Status input / output dan event |
| Pengaturan | Pengaturan PC ini (kamera, gambar, PLC, MySQL, dan lainnya) |
| Sistem | Versi, folder, file stasiun |

> [!TIP] Layar engineering bisa dikunci
> Tetapkan kata sandi di [Pengaturan → Kunci](#lock): operator tidak lagi melihat layar dan tombol engineering. Selama belum ada kata sandi, semua orang bisa membukanya.

## Instalasi dan memulai {#install}

### Prasyarat

- Windows 11, GPU NVIDIA (RTX 50xx memerlukan driver 570.65 atau lebih baru)
- Git, Node.js LTS, Python 3.11 (64-bit, hanya untuk memasang uv)
- The Imaging Source "IC4 GenTL Driver for USB3Vision Devices"
- WebView2 (bagian dari Windows 11)
- Runtime Microsoft Visual C++ (x64) 14.40 atau lebih baru (https://aka.ms/vs/17/release/vc_redist.x64.exe)

### Instalasi

1. Clone repositori **di luar Documents dan Desktop** (mis. `C:\AIKENSA`). Gunakan clone, bukan salinan folder: pembaruan otomatis memerlukannya.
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

### Mulai saat logon (opsional)

1. Di PowerShell, jalankan `.\scripts\install-autostart.ps1` (`-WhatIf` untuk pratinjau, `-Uninstall` untuk menghapus). Tidak perlu hak administrator.
2. Atur sendiri login otomatis Windows (netplwiz).
3. Saat logon, AIKENSA diperbarui, server dijalankan (dijalankan ulang otomatis bila berhenti), dan jendela layar penuh dibuka.

### Pembaruan otomatis

Setiap kali dimulai, `scripts\update.ps1` melakukan pembaruan git fast-forward, lalu menyinkronkan ulang backend atau membangun ulang UI bila perlu. Bila ada perubahan lokal atau sedang offline, pembaruan tidak dilakukan dan versi saat ini yang dijalankan. Bila GitHub tidak menjawab, koneksi dicoba selama sekitar 1 menit, lalu AIKENSA dimulai secara offline (detik: `AIKENSA_UPDATE_WAIT_S` di `.env`). Log-nya ada di `data\logs\update.log`. Untuk mematikannya, tulis `AIKENSA_AUTO_UPDATE=0` di `.env`.

### Keluar dan memulai ulang

- **Keluar** di header → **Keluar** menghentikan AIKENSA (supervisor logon juga berhenti). Klik dua kali ikon untuk memulainya lagi.
- Tombol Keluar hanya ditampilkan di PC stasiun itu sendiri (tidak dari PC lain di LAN). Tombol ini ditolak saat inspeksi sedang berjalan.
- Bila server crash, supervisor logon menjalankannya ulang dalam beberapa detik.

## Penyiapan {#setup}

Daftar periksa untuk mulai mengoperasikan PC baru. Kerjakan dari atas ke bawah. Status setiap langkah dibaca dari PC; tekan **Periksa lagi** setelah ada perubahan.

![Penyiapan](img/e-setup.jpg)

| # | Langkah | Selesai bila | Di mana |
|---|---|---|---|
| 1 | PC ini (nama stasiun) | Stasiun sudah memiliki nama | [Pengaturan → PC ini](#settings) |
| 2 | Instalasi | AIKENSA berjalan (tanpa GPU, berjalan lambat di CPU) | [Sistem](#system) |
| 3 | Kamera | Semua kamera berjalan | [Pengaturan → Kamera](#cameras) |
| 4 | Kalibrasi lensa | Setiap kamera sudah dikalibrasi | [Kalibrasi](#calibration) |
| 5 | Menggabungkan kamera (homografi) | Homografi setiap set kamera valid | [Kalibrasi](#calibration) |
| 6 | Part, model AI, dan crop | Part sudah ada dan modelnya siap | [Part & resep](#parts), [Model](#models) |
| 7 | Kunci engineering (kata sandi) | Kata sandi ada (inspeksi tetap bisa tanpa itu) | [Pengaturan → Kunci](#lock) |

- Setiap langkah memiliki badge: Selesai (hijau), Periksa (kuning), Belum (merah). Tombol di sebelah kanan membuka layar tempat langkah itu dikerjakan.
- Bila semuanya selesai: "Semua langkah selesai. Inspeksi dapat dimulai."

### Mulai mengoperasikan PC baru

1. Pasang dan jalankan AIKENSA. Saat pertama kali dijalankan, file stasiun PC ini (`data\station\station.yaml`) dibuat dari templat "Lini produksi (2 kamera IC4 + SiO)".
2. Bila muncul "Beri nama stasiun untuk PC ini", masukkan nama di Penyiapan → 1. PC ini.
3. Tentukan **Jumlah kamera** (setelah itu dikunci). AIKENSA dimulai ulang bila bukan dua. Lalu tetapkan kamera ([Kamera](#cameras)).
4. Lakukan kalibrasi lensa dan homografi ([Kalibrasi](#calibration)).
5. Ekspor paket part di PC sumber dan impor di PC ini ([Ekspor / impor](#transfer)). Jika model sudah diterbitkan, paket kecil tanpa model AI sudah cukup: masukkan kunci akses PC ini di [Pengaturan → Pembaruan model](#updates), lalu model diunduh otomatis.
6. Di [Model](#models), pastikan setiap part berstatus "Siap".
7. Di [Part & resep → Area & jendela](#parts-area), periksa crop dengan gambar dari PC ini.
8. Coba beberapa part di [Penampil deteksi](#detection) lalu tekan **Periksa lagi** di Penyiapan.
9. Siapkan PLC dan MySQL ([Input PLC](#plc), [MySQL](#mysql)).
10. Tetapkan kata sandi engineering agar operator tidak mengubah pengaturan ([Kunci](#lock)).

## Pengaturan {#settings}

Pengaturan khusus PC ini, dalam beberapa tab: PC ini, Kamera, Gambar, Input PLC, Layar inspeksi, Waktu operasi, Penyimpanan gambar, Berbagi gambar, MySQL, Pembaruan model, SAM 2, Asisten, Agen (MCP), Kunci.

Perilaku umum sebagian besar kartu:

- **Simpan** mencatat nilai di PC ini (`data/settings/<station id>/`).
- **Kembali ke file stasiun** menghapus perubahan di PC ini dan memakai lagi nilai dari file stasiun.
- Nilai yang diubah di PC ini memiliki badge oranye "Diubah di PC ini".

### PC ini {#pc}

![Pengaturan → PC ini](img/e-settings-pc.jpg)

1. **Nama stasiun** (wajib, hingga 40 karakter): ditampilkan di header dan pada hasil ekspor. Dapat diubah kapan saja (mis. Line 2, Line 3 JC2D).

- **Nomor mesin**: nilai kolom machineNo di MySQL (kosong = tidak ada).
- **ID**: dibuat dari nama komputer Windows; tidak pernah berubah. ID dipakai sebagai nama folder data (`data\settings\<ID>`, `data\calibration\<ID>`).
- **Jenis mesin**: templat stasiun (mis. Lini produksi (2 kamera IC4 + SiO)). Ubah dengan **Ubah jenis mesin…** → **Ubah dan mulai ulang** (tidak saat inspeksi).

> [!NOTE]
> Gambar dalam buku panduan ini diambil di stasiun pengembangan simulasi. Karena itu tertulis "Menjalankan stasiun pengembangan", jenis mesin tidak ditampilkan, dan jumlah kamera tidak bisa diubah di sana. Stasiun sungguhan menampilkan semuanya.

### Kamera {#cameras}

![Pengaturan → Kamera](img/e-settings-cameras.jpg)

**Jumlah kamera dan set kamera**: tentukan dulu berapa kamera yang dipakai PC ini.

![Jumlah kamera dan set kamera](img/e-camera-sets.jpg)

1. Atur **Jumlah kamera** (1 sampai 8), beri nama bila perlu (mis. depan 1).
2. **Set kamera** adalah kelompok kamera yang digabung bersama. Setiap set punya kanvas, papan templat dan homografi sendiri. Bila semuanya menjadi satu gambar, cukup pakai set "Utama". Untuk tampilan terpisah, misalnya depan dan belakang, gunakan **Tambah set kamera**. Satu kamera boleh ada di dua set (lensanya dikalibrasi satu kali untuk keduanya).
3. **Papan templat** yang cocok dengan jumlahnya dipilih otomatis ([daftar papan](#calibration)). Cetak **PDF untuk dicetak** dalam ukuran sebenarnya dan isi hasil ukur penggaris di **Ukuran kotak**.
4. Tekan **Simpan dan mulai ulang**; akan muncul penjelasan perubahannya. Bila jumlah sekarang sudah benar, tekan **Pakai jumlah ini**.
5. Setelah mulai ulang, pilih nomor seri kamera tambahan di Peran kamera di bawah. Lakukan kalibrasi lensa untuk setiap kamera baru dan homografi untuk setiap set baru ([Kalibrasi](#calibration)).
6. Setiap part menentukan set yang dipakai: Part & resep → Area & jendela → **Set kamera yang dipakai** (tampil bila ada dua set atau lebih). Periksa area potong setelah mengubahnya.

**Jumlah yang terkunci**: setelah dipilih, jumlah dan set kamera dikunci. Untuk mengubahnya:

![Pertanyaan sebelum membuka kunci](img/e-camera-unlock.jpg)

1. Tekan **Ubah (buka kunci)**, baca peringatannya, centang kotaknya, lalu tekan **Buka kunci**. Kunci menutup lagi setelah 15 menit, saat disimpan, atau dengan **Kunci**.
2. Ubah jumlah atau set, lalu tekan **Simpan dan mulai ulang**. Sebelum disimpan, ditampilkan berapa part yang tetap bekerja, serta setiap part, tata letak inspeksi dan pemeriksaan harian yang tidak bisa diinspeksi lagi beserta alasannya.

![Part yang tidak bisa diinspeksi lagi](img/e-camera-change.jpg)

> [!WARNING] Setelah perubahan, part yang sudah dibuat mungkin tidak bekerja dengan benar
> - **Kamera ditambah**: set yang dipakai part tetap seperti semula, dan set baru yang menggabungkan semua kamera ditambahkan otomatis. Part yang sudah dibuat tidak berubah. Set dengan papan panjang bertambah panjang tanpa menggeser apa pun.
> - **Kamera dikurangi**: part yang kehilangan kameranya tidak diinspeksi agar tidak pernah dinilai salah. Daftar part menampilkan "Kamera belum siap".
> - **Kembali seperti semula**: buka kunci lalu pilih **Kembalikan pengaturan sebelumnya**. Jumlah, set dan papan kembali seperti sebelumnya, dan part serta kalibrasi bekerja lagi (5 pengaturan terakhir disimpan).

> [!NOTE]
> - Gauge pemeriksaan harian hanya mengukur set "Utama". Pemeriksaan harian untuk set lain belum ada.
> - Bila jumlahnya dikurangi, pengaturan dan kalibrasi kamera yang tidak dipakai tetap disimpan.
> - Beberapa kamera 3072×2048 memerlukan pengontrol USB3 terpisah. Dengan satu pengontrol, gambar terlambat atau terputus.

**Peran kamera**: pilih berdasarkan nomor seri, kamera fisik mana yang menjadi cam1, cam2 dan seterusnya.

1. Pastikan "Kamera terhubung" menampilkan DFK 33UX178 sebanyak yang dipakai, ditandai didukung.
2. Pilih **Kamera (nomor seri)** untuk masing-masing dan periksa di gambar langsung apa yang dilihatnya (dengan dua kamera: cam1 = kiri, cam2 = kanan; bila terbalik, tekan **Tukar cam1 dan cam2**).
3. **Putar gambar 180°**: sesuaikan dengan cara pemasangan kamera (default templat ON).
4. **fps yang diminta (batas pengambilan)**: default stasiun 15 fps. Nilai yang lebih tinggi menambah beban CPU dan USB.
5. **Pindahkan kalibrasi bersama kamera** (default ON): bila kamera ditukar, kalibrasi lensa, homografi, dan penyesuaian manual mengikuti kamera fisiknya (nomor seri).
6. Tekan **Simpan peran**. Kamera yang diubah akan dimulai ulang dan header menampilkan "Berjalan".

> [!TIP]
> - Mengubah rotasi 180° akan mengonversi kalibrasi secara tepat: tidak perlu kalibrasi ulang.
> - Setelah **mengganti** kamera, tetapkan nomor seri yang baru dan ulangi kalibrasi lensa serta homografi.
> - Hanya DFK 33UX178 (3072×2048) yang dapat digunakan. Model lain ditampilkan sebagai tidak didukung.

### Gambar {#image}

![Pengaturan → Gambar](img/e-settings-image.jpg)

Tampilan langsung kamera berdampingan, sehingga warna dan kecerahannya dapat dibandingkan. Dengan tiga kamera atau lebih, pilih di **Kamera yang ditampilkan berdampingan** kamera mana yang tampil (maksimal 4 sekaligus; awalnya dua kamera pertama). Tombol set kamera menampilkan kamera dari set itu. Kamera yang tidak ditampilkan tetap menyimpan area dan perubahan yang belum disimpan; di samping namanya tertulis "Belum disimpan".

Atur exposure, gain, white balance, hue, saturasi, gamma, black level, ketajaman, kontras, dan pengurangan noise. Perubahan langsung diterapkan ke kamera (periksa di tampilan langsung). Tombol simpan tiap kamera (**Simpan cam1** dan seterusnya) mencatatnya untuk kamera itu; nilainya diterapkan setiap kali AIKENSA dimulai. Nilai mengikuti kameranya (nomor seri): bila peran kamera ditukar, setiap kamera tetap memakai nilainya sendiri.

> [!TIP] Rekomendasi
> Setelah pencahayaan final, matikan auto exposure dan auto white balance, lalu simpan nilai tetap. Gambar menjadi stabil, begitu juga hasil AI.

**Menyamakan warna dan kecerahan kamera**

1. Letakkan benda putih yang sama (kertas putih, kartu abu-abu) di depan setiap kamera.
2. Tekan **Pilih area** dan seret kotak di atas bagian putih pada tampilan langsung. **Kecerahan** (0–255) serta R, G, B bagian itu ditampilkan.
3. **① Samakan white balance dan simpan**: mengatur merah dan biru (hijau tetap) agar area itu mencapai **target warna putih**. White balance otomatis dimatikan. R/G dan B/G 1.00 berarti tanpa warna dominan.
4. **② Samakan kecerahan ke 200 dan simpan**: mengubah **gain** atau **waktu eksposur**, sesuai pilihan **Samakan kecerahan dengan**, sampai area itu mencapai kecerahan target. Auto exposure dan auto gain dimatikan; yang tidak dipilih tetap pada nilai saat ini.
5. Lakukan hal yang sama pada kamera lainnya. Bila lebih dari empat, ganti **Kamera yang ditampilkan berdampingan** lalu lanjutkan.

Tombol penyamaan tidak aktif selama kamera punya perubahan yang belum disimpan: simpan atau kembalikan dulu ke nilai tersimpan.

Target di kanan atas sama untuk semua kamera PC ini dan dicatat saat kamera disamakan. Pakai nilai yang sama di PC lain agar antar mesin juga sama.

| Target | Isi |
|---|---|
| **① Target warna putih** (R/G, B/G, 0.50–1.50) | Biasanya 1.00 / 1.00 (tanpa warna dominan). Di atas 1: lebih merah (biru). Untuk meniru warna kamera lain, masukkan R/G dan B/G yang tampil pada areanya |
| **② Target kecerahan** (50–240) | Kecerahan bagian putih |
| **Samakan kecerahan dengan** | **Gain**: waktu eksposur tetap, tetapi gain tinggi menambah noise. **Waktu eksposur**: noise tidak bertambah, tetapi benda bergerak menjadi kabur bila terlalu lama (maksimal 100 ms) |

Bila target tidak tercapai, kamera kembali ke nilai lamanya dan tidak ada yang disimpan: pakai cara yang lain atau ubah pencahayaan, lalu samakan lagi. Untuk white balance, bagian yang terlalu terang atau terlalu gelap tidak dapat dipakai.

### Input PLC {#plc}

![Pengaturan → Input PLC](img/e-settings-plc.jpg)

**Koneksi PLC, input dan output**: cara PC ini berkomunikasi dengan PLC, dan fungsi setiap input dan output.

1. Masukkan adapter jaringan PC ini ke jaringan PLC (mis. 192.168.0.x / 255.255.255.0).
2. Pilih **Protokol**, lalu masukkan alamat IP dan port.
3. Untuk Modbus dan SLMP, atur rentang yang dibaca (input) dan, bila perlu, **Tulis ke PLC** (output).
4. Tekan **Uji koneksi**. "Ada jawaban" berarti OK. Uji ini membaca input satu kali dan tidak menulis apa pun.
5. Tetapkan **input** dan **output**, lalu tekan **Simpan dan hubungkan** (tidak saat inspeksi). Bila ada output, muncul pertanyaan dulu.

| Protokol | Untuk | Catatan |
|---|---|---|
| Unit SiO | Unit I/O stasiun yang ada sekarang | Default 192.168.0.100, port 40001 |
| Modbus TCP | PLC dan remote I/O dari banyak merek | Alamat mulai dari 0. Coil, discrete input, dan register |
| SLMP (protokol MC 3E) | Mitsubishi iQ-R / iQ-F / Q / L | Buka koneksi TCP dengan kode biner di PLC. Hanya M, L, B, D, W (bukan X, Y) |

> [!WARNING] Rentang output adalah milik AIKENSA
> AIKENSA menulis seluruh rentang "Tulis ke PLC", termasuk titik tanpa fungsi. Pilih alamat yang tidak dipakai hal lain di program PLC. Bila sebuah output menggerakkan mesin, pastikan aman sebelum menyimpan. Jangan pernah memakai sinyal ini untuk tombol darurat atau rangkaian keselamatan.

**Fungsi input** (satu kali, saat menyala):

| Fungsi | Arti |
|---|---|
| Mulai inspeksi | Sama dengan tombol inspeksi |
| Izin inspeksi | Inspeksi hanya bisa selama menyala. Tanpa koneksi dianggap tidak diizinkan |
| Jumlah OK / NG ±1, NG → OK, OK → NG | Sama dengan mengoreksi jumlah di layar Inspeksi. Hanya **jumlah** yang berubah, bukan hasil tersimpan atau keputusannya |
| Reset jumlah lot | Ditahan minimal 500 ms, untuk mencegah salah tekan |
| Konfirmasi pengikatan / pengepakan | Sama dengan tombol OK di layar |
| Pilih part | Satu input untuk satu part (atau satu tata letak inspeksi) |
| Bit kode part + ambil | Untuk banyak part. PLC mengatur kode, lalu menyalakan "ambil". Kodenya ada di tabel **Kode part** |
| Part berikutnya / sebelumnya | Menurut urutan kode part |
| Ada part di posisi | Sensor part untuk satu posisi (P1 …) dari [tata letak inspeksi](#layouts). Posisi tanpa part tidak diinspeksi dan tidak dihitung |
| Simpan gambar untuk pelatihan | Dengan pengaturan [Pengumpulan data](#acquisition) |
| Hasil sudah dibaca | Mematikan output hasil (OK, NG …) |

- Input yang sudah menyala saat koneksi dibuat tidak bekerja. Kecuali: jika tepat satu input "Pilih part" menyala, part itu dipilih (untuk sakelar pemilih).
- Jika tata letak menginspeksi beberapa part, tentukan part untuk setiap input jumlah. Tanpa itu, input ditolak.
- Selama belum ada PLC, protokol **Tidak terhubung (simulasi)** memungkinkan mencoba input di halaman I/O (PLC).

**Yang bisa diberitahukan output**: siap inspeksi, sedang inspeksi, hasil sudah ada, OK, NG, RECHECK, inspeksi gagal, pengikatan / pengepakan menunggu konfirmasi, perintah input tidak bisa dijalankan, kode part yang dipilih, tanda aktif (berkedip), masalah kamera. Untuk setiap posisi [tata letak inspeksi](#layouts): OK, tidak OK, menunggu, lampu (berkedip = menunggu, menyala = tidak OK).

- Hasil tetap menyala sampai inspeksi berikutnya. Dengan waktu **Pulsa**, hanya menyala selama waktu itu.
- "NG" juga menyala untuk RECHECK. Bila inspeksi gagal dan tidak ada hasil, OK maupun NG tidak diberikan ("Inspeksi gagal" menyala).
- Di PLC, anggap tanda aktif yang berhenti berkedip sebagai "AIKENSA tidak berjalan".

> [!NOTE] Bila part yang diminta PLC tidak bisa dipilih
> Setelah kode yang tidak ada di tabel, atau part yang tidak bisa dipakai, inspeksi tidak bisa dilakukan sampai part dipilih lagi. Kalau tidak, part sebelumnya akan diinspeksi karena keliru.

**Waktu tombol inspeksi PLC**: berlaku untuk semua input. Penekanan dikenali bila berlangsung setidaknya "interval polling + debounce".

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

### Waktu operasi {#metrics}

![Pengaturan → Waktu operasi](img/e-settings-metrics.jpg)

**Jeda yang dihitung berhenti** (default 10 menit): jeda antara dua inspeksi yang lebih lama dari nilai ini tidak dihitung dalam waktu operasi. Output (pcs/jam) = jumlah inspeksi ÷ waktu operasi.

### Penyimpanan gambar {#storage}

![Pengaturan → Penyimpanan gambar](img/e-settings-storage.jpg)

Setiap inspeksi menyimpan dua gambar: gambar mentah (nama) dan gambar hasil (kekka). Gambar dari hari yang lebih lama dari **Simpan selama** (default 30 hari, 0 = tidak pernah dihapus) dihapus otomatis (sekitar 30 s setelah dimulai, setiap 6 jam, dan tepat setelah penyimpanan). Data hasil (database, MySQL) tidak pernah dihapus.

> [!WARNING]
> Menyimpan periode yang lebih pendek langsung menghapus gambar yang lebih lama. Ini tidak dapat dibatalkan.

### Berbagi gambar {#share}

![Pengaturan → Berbagi gambar](img/e-settings-share.jpg)

Setiap stasiun mengirim sebagian gambar inspeksinya ke satu tempat, dan PC pengumpul (PC penerbit) mengunduhnya. Fitur ini **menyala** sejak awal. Untuk menghentikannya, matikan **Kirim gambar inspeksi**.

- **Kirim ke**: kosong = di samping tempat [pembaruan model](#updates) (di Hugging Face bucket privat `<owner>/aikensa-images`, untuk folder: subfolder `aikensa-images` di dalamnya).
- **Kunci akses yang boleh menulis**: kosong = kunci pembaruan model. Jika kunci itu hanya boleh membaca, masukkan di sini kunci yang boleh **menulis** ke bucket (disimpan terenkripsi). Periksa dengan **Uji koneksi**.
- **Bagian yang dikirim** (default 30 %) dan **Selalu kirim semua NG / periksa ulang** (default menyala): inspeksi mana yang dikirim ditentukan per inspeksi dan tetap sama setelah restart. Pilih **Gambar asli (nama)** dan **Gambar hasil (kekka)**.
- Pengiriman berjalan di latar belakang server: tidak ada yang dikirim saat inspeksi, beberapa file dikirim di antara inspeksi, jadi operator tidak pernah menunggu. Jika tidak bisa mengirim (tidak ada jaringan, …), dilanjutkan nanti dari tempat berhenti. **Kirim sekarang** mengirim tanpa menunggu. Inspeksi sebelum pengiriman dinyalakan tidak dikirim.
- **Hari disimpan di tempat bersama** (default 14): gambar yang lebih lama tidak dikirim, dan PC pengumpul **menghapusnya di sana secara otomatis** (sekitar setiap 30 menit).
- **PC pengumpul** (default: PC penerbit): mengunduh gambar baru sekitar setiap 30 menit ke `data\collected_images\<stasiun>\<tanggal>\<part>\` (berhenti jika ruang kosong kurang dari 5 GB). Tabel menampilkan jumlah gambar tiap stasiun di sana dan di PC ini. **Kumpulkan dan hapus sekarang** menjalankannya segera. **Buka gambar yang diunduh** membuka foldernya di Windows Explorer (hanya di layar PC ini).
- **PC ini**: **Otomatis** menjadikan PC penerbit sebagai PC pengumpul. Ubah dengan **Mengumpulkan** / **Tidak mengumpulkan**. Di PC pengumpul, penghapusan otomatis dan pengunduhan otomatis bisa dimatikan masing-masing.

> [!WARNING]
> Gambar yang dihapus dari tempat bersama tidak dapat dikembalikan. Hanya PC pengumpul yang menghapus. Gambar yang sudah diunduh ke PC ini tidak dihapus.

> [!NOTE]
> Satu inspeksi sekitar 2 MB (nama + kekka). 1.000 inspeksi sehari dengan 30 % sekitar 600 MB sehari per stasiun, sekitar 9 GB dalam 14 hari. Penyimpanan privat gratis Hugging Face adalah 100 GB untuk seluruh organisasi (termasuk model).

### MySQL {#mysql}

![Pengaturan → MySQL](img/e-settings-mysql.jpg)

Mengirim hasil ke server MySQL pusat (`AIKENSAresults.inspection_results`).

1. Masukkan **Server**, **Port** (3306), **User ID**, dan **Password**. Kata sandi disimpan terenkripsi untuk pengguna Windows di PC ini.
2. Masukkan **Nomor mesin (PC ini)** (kolom machineNo di MySQL).
3. Atur **Kirim ke MySQL** ke ON (atau ikuti file stasiun).
4. Tekan **Simpan**.
5. Tekan **Uji koneksi (hanya baca)** dan pastikan muncul "Terhubung · … : N baris".
6. Setelah inspeksi berikutnya, pastikan tampil "terhubung · 0 belum terkirim".

- Bila server tidak dapat dihubungi, statusnya "**offline (disimpan di PC ini)**". Inspeksi tetap berjalan. Hasil menunggu di PC ini; koneksi dicoba sekitar setiap 30 s, dan setelah tersambung semua baris yang menunggu dikirim, mulai dari yang paling lama. Memulai ulang PC tidak menghapusnya.
- "**error**" berarti server menolak (login, tabel, dan lainnya). Dicoba lagi dengan jeda hingga 5 menit.
- Satu baris belum terkirim tepat setelah hasil keluar adalah normal. Bila "belum terkirim tertua" tetap menunjukkan waktu lama, koneksi masih belum ada: baca error dan uji koneksi.
- Di stasiun uji, setiap baris dikirim dengan nama part (partName) "AIKENSA_TEST".

> [!IMPORTANT]
> Jangan menyalin login dari `mysql/id.yaml` sistem lama. Penanggung jawab mengetik login di layar ini.

### Pembaruan model {#updates}

![Pengaturan → Pembaruan model](img/e-settings-updates.jpg)

Membuat PC ini mengambil model AI terbitan secara otomatis. Perbarui model di satu PC (PC penerbit) lalu [terbitkan](#publish): PC lain mengambilnya dalam sekitar 30 menit (PC yang mati: saat dinyalakan berikutnya).

**Hanya model yang berubah.** Pengaturan part seperti crop, mm/px, resolusi, ambang batas, dan toleransi tetap. Pengaturan itu dipindahkan dengan paket part (.zip) atau [manajer aset](#assets).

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
- Jika model baru tidak punya kelas yang dipakai sebuah part, part itu tetap memakai model sebelumnya. Jika model itu cocok untuk part lain di slot yang sama, hanya part itu yang otomatis mendapat slot sendiri dan part lain berganti ke model baru. Jika slot tidak bisa dipisah, model baru tidak dipakai dan alasannya ditampilkan.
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

**Perluasan kotak untuk SAM (per part)**: kotak YOLO diperbesar di setiap sisi sebesar "% dari ukuran kotak + px" sebelum diserahkan ke SAM. Gauge pemeriksaan harian ikut dengan program, jadi **Simpan di PC ini** menyimpan nilai yang diubah hanya untuk PC ini (**Kembali ke nilai program** membatalkannya). PC lain tidak berubah. Part lain yang memakai SAM disimpan di file part-nya. Nilai yang sama ada di **Pengaturan model AI** pada halaman part, dan Anda dapat mencobanya tanpa menyimpan di **Penampil deteksi**.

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
- **Tidak pernah bisa, apa pun sakelarnya**: output PLC; menghapus hasil, gambar, part, atau model; mengubah kalibrasi; login dan alamat MySQL; alamat PLC; peran kamera; impor paket part; keluar. Login dan alamat server tidak pernah ada dalam jawaban.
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

### Kunci {#lock}

Melindungi halaman engineering dengan kata sandi. Selama kata sandi belum ditetapkan, semua orang bisa membukanya seperti biasa.

![Pengaturan → Kunci](img/e-settings-lock.jpg)

1. **Tetapkan kata sandi**: masukkan minimal 4 karakter, dua kali. Kata sandi pertama hanya bisa ditetapkan di layar PC stasiun itu sendiri. Setiap PC punya kata sandi sendiri.
2. Untuk mengunci, tekan tombol oranye **Kunci** di bagian atas layar.
3. Saat terkunci, menu kiri hanya menampilkan **Mode engineering**. Tekan lalu masukkan kata sandi: semua halaman muncul. Jika halaman yang terkunci dibuka langsung, halaman itu terbuka setelah kunci dibuka.

![Membuka kunci dengan kata sandi](img/e-unlock.jpg)

| Saat terkunci | Isi |
|---|---|
| Bisa dipakai | Dasbor, pengukuran pemeriksaan harian, pilih part, inspeksi, hasil, ekspor gambar, buku panduan, keluar |
| Terkunci | Penyiapan, part & resep, penyusun inspeksi, model, penampil deteksi, pengumpulan data, kalibrasi, I/O, pengaturan, sistem. Juga **Setel kamera** dan **Edit resep** (**Ubah tata letak**) di halaman inspeksi, crop dan bingkai pemeriksaan harian, serta tombol pembaruan model di dasbor |

- Hanya browser yang dibuka kuncinya yang bisa memakai engineering. PC dan browser lain tetap terkunci.
- **Terkunci sendiri** setelah 15 menit (bisa diubah) tanpa mouse atau keyboard. Isian yang belum disimpan akan hilang. Setelah AIKENSA dimulai ulang, semuanya terkunci.
- Setelah 5 kali kata sandi salah, tunggu 30 detik.
- Mengubah atau menghapus kata sandi memerlukan kata sandi sekarang. Perubahan mengunci semua browser lain.
- Agen (MCP) juga tidak bisa menguji, menyimpan gambar, atau membaca pengaturan sampai seseorang membuka kunci di layar PC ini.

> [!WARNING] Lupa kata sandi
> Klik dua kali `bat\reset-password.bat` di folder AIKENSA pada PC ini lalu jawab **y**. Hanya kata sandi yang dihapus (pengaturan lain tetap, tanpa mulai ulang). Segera tetapkan yang baru di Pengaturan → Kunci. Siapa pun yang bisa membuka folder AIKENSA di Windows bisa melakukannya.

## Kalibrasi {#calibration}

Kalibrasi mengubah gambar kamera menjadi satu kanvas tanpa distorsi. Dengan dua set kamera atau lebih, pilih set di bagian atas tab homografi dan gabungan; lensa dikalibrasi satu kali per kamera. Lakukan dengan urutan ini: **lensa → homografi → pemeriksaan**.

| Papan | Ukuran | Digunakan untuk |
|---|---|---|
| Papan ChArUco kecil | 24×16 kotak, DICT_4X4_250, A3 | Kalibrasi lensa (per kamera) |
| Papan templat | Tergantung jumlah kamera (tabel berikut) | Homografi (di atas jig) |

| Kamera dalam satu set | Papan templat | Ukuran cetak (polanya) |
|---|---|---|
| 1 | Papan A3 untuk kalibrasi lensa | 310×206 mm (kotak 12.9 mm) |
| 2 | Papan A1, 30×20 kotak, DICT_APRILTAG_36H10 | 840×560 mm (kotak 28 mm) |
| 3 | Papan panjang, 44×16 kotak, DICT_APRILTAG_36H10 | 1320×480 mm (kotak 30 mm) |
| 4 | Papan panjang, 64×16 kotak | 1920×480 mm |
| 5 | Papan panjang, 83×16 kotak | 2490×480 mm |
| 6 / 7 / 8 | Papan panjang XL, 102 / 122 / 141×16 kotak | 3060 / 3660 / 4230×480 mm |

Simpan berkas cetaknya dengan **PDF untuk dicetak**, di tab homografi atau di Pengaturan → Kamera.

> [!NOTE] Mencetak papan
> - Cetak pada **100 % (ukuran sebenarnya)**, hitam di atas putih doff, pada pelat rata yang tidak melengkung. Papan panjang sebaiknya satu pelat; bila ada sambungan, polanya tidak boleh bergeser.
> - Ukur sebanyak mungkin kotak sekaligus, sepanjang sisi panjang (80 kotak = sekitar 2400 mm pada papan untuk 5 kamera). Tombol penggaris di samping **Ukuran kotak** di Pengaturan → Kamera menghitung ukuran kotak dari jumlah dan panjangnya. Selisih 0.01 mm per kotak menjadi sekitar 0.8 mm pada 2.5 m.
> - Papan untuk 5 kamera juga bisa dipakai untuk set 3 dan 4 kamera. Papan untuk 6 sampai 8 kamera punya penomoran lain dan harus dicetak sendiri.
> - Cetak pengganti dengan ukuran kotak yang sama. Dengan ukuran lain, area potong dan mm/px part yang sudah dibuat tidak cocok lagi.

### 1. Lensa (per kamera)

![Kalibrasi lensa](img/e-calib-lens.jpg)

1. Pilih kamera (cam1, cam2 …).
2. Pegang papan kecil di depan kamera dan tekan **Uji deteksi papan** untuk memastikan sudut-sudutnya ditemukan.
3. Tekan **Tambah view**. Geser dan miringkan papan di antara tampilan (tampilan di tempat yang sama akan ditolak).
4. Tutupi bagian tengah, tepi, dan terutama **keempat sudut**. Lanjutkan sampai grid cakupan tidak memiliki sel merah (kosong).
5. Dengan 8 tampilan atau lebih (makin banyak makin baik), tekan **Kalibrasi**.
6. Pastikan **error reproyeksi di bawah 1.0 px** (tidak ada badge "akurasi rendah") dan tekan **Simpan**.
7. Lakukan hal yang sama untuk semua kamera lainnya.

![Cakupan kalibrasi lensa](img/e-calib-lens-quality.jpg)

Setelah disimpan, sebuah peta menunjukkan bagian gambar yang sudah terkalibrasi dengan baik. Targetkan "85% tercakup baik" atau lebih dan pesan "Seluruh gambar terkalibrasi dengan view yang cukup." Bila tertulis ada data yang kurang, tambahkan tampilan di bagian itu lalu kalibrasi lagi.

Alasan utama tampilan ditolak:

| Pesan (bahasa Inggris) | Arti |
|---|---|
| only N corners (need 12) | Sudut terlalu sedikit (tampilkan seluruh papan) |
| corners lie on one line | Sudut-sudut berada pada satu garis (papan terlalu miring) |
| board has not moved since the last view | Posisi sama dengan tampilan sebelumnya |

### 2. Homografi (templat)

![Homografi](img/e-calib-homography.jpg)

1. Letakkan papan templat rata, **setinggi permukaan part yang diukur** (bila perlu beri pelat di bawahnya), tanpa lipatan dan tanpa sudut yang terangkat. Papan panjang diletakkan searah deretan kamera.
2. Letakkan **kotak merah (titik asal, kolom 1 / baris 1)** di kiri atas, sesuai panduan penempatan. Papan yang terputar 180° menukar kiri dan kanan pada gambar gabungan.
3. Di tampilan langsung setiap kamera, sejajarkan tepi luar papan dengan garis putus-putus kuning. Kamera yang bersebelahan harus melihat beberapa kolom yang sama.
4. Tekan **Uji deteksi papan** untuk setiap kamera dan pastikan muncul "Orientasi papan OK."
5. Tanpa menggeser papan, tekan **Hitung & simpan** untuk setiap kamera dalam set. Setiap kamera memerlukan minimal 20 sudut papan.
6. Pastikan statusnya OK dan error reproyeksi (RMS) 1.5 px atau kurang.
7. Setelah semua kamera selesai, halaman ini menampilkan **lebar yang dilihat kamera** dan tumpang tindih terkecil antara dua kamera. Lebarnya harus lebih dari panjang part (sekitar 3 m dengan 5 kamera). Bila ada celah, geser kamera lalu ulangi.

> [!WARNING] Tinggi papan dan part
> Part yang hanya 5 mm lebih tinggi dari papan membuat pitch yang melewati batas dua kamera meleset 1 sampai 3 mm. Mengubah mm/px tidak memperbaikinya. Untuk part dengan tinggi lain, kecilkan **skala** pada **penyesuaian manual** (di bawah, "per part") sama besar untuk semua kamera, sampai garisnya tersambung di batas kamera.

### 3. Kanvas gabungan & crop

![Kanvas gabungan](img/e-calib-merge.jpg)

1. Gambar gabungan langsung dari kamera dalam set ditampilkan. Bingkai putus-putus adalah area masing-masing kamera; bingkai kuning adalah area pemeriksaan crop.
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
> - Homografi yang tidak cocok lagi ditampilkan sebagai "Usang" dan tidak dipakai dalam penggabungan.

## I/O (PLC) {#io}

![I/O (PLC)](img/e-io.jpg)

- **Input** (IN0–): hijau = aktif; garis tepi biru = input yang memulai inspeksi. Fungsi yang ditetapkan tercantum di bawahnya.
- **Output** (OUT0–): hanya output yang ditetapkan di [Pengaturan → Input PLC](#plc) yang ditulis (default tidak ada).
- **Kejadian I/O**: log langsung event I/O dan pemicu inspeksi. Tekan tombol PLC dan pastikan input menjadi hijau dan sebuah event muncul. Perintah yang tidak bisa dijalankan menampilkan alasannya.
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

Ada lima cara untuk menambah part.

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
3. **Model AI** (untuk salinan): **Model sendiri** dimulai dengan model part sumber, dan model yang nanti ditautkan ke part ini tidak mengubah part sumber. **Dipakai bersama sumber** berarti pembaruan model mengubah kedua part.
4. Masukkan nomor part, nama, pelanggan, dan kendaraan, lalu tekan **Buat draf**. Nama file part biasanya sama dengan nomor part.

**Draf** tidak muncul di Pilih part dan tidak dapat diinspeksi (tombol PLC tidak memberi keputusan dan tidak ada hasil yang disimpan). Pengumpulan data, penampil deteksi, dan uji di bawah tetap dapat digunakan. Daftar part menandainya dengan "[Draf]".

![Daftar periksa draf](img/e-part-draft.jpg)

**Daftar periksa** ada di bagian atas tab Dasar. "Atur" membuka layar untuk pengaturan tersebut.

| Item | Yang diperiksa |
|---|---|
| Nomor part & nama | File part tidak memiliki error |
| Gambar (Pengumpulan data) | Jumlah gambar area part dari part ini yang disimpan di Pengumpulan data dengan nama file berawalan `OK_` / `NG_` |
| Crop part / Skala / Rantai klip & spesifikasi | "Seperti saat dibuat — periksa" selama masih sama seperti saat dibuat (nilai dari part sumber) |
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

**Set kamera yang dipakai** (tampil jika ada dua set kamera atau lebih): gambar gabungan tempat part ini dipotong. Pilihan langsung disimpan di file part. Periksa area potong setelah mengubahnya. Jika part dari PC lain menampilkan tulisan merah "PC ini tidak punya set kamera …", buat set itu di [Pengaturan → Kamera](#cameras) atau pilih set lain.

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

1. Tekan **Tambah pemeriksaan** dan pilih "Deteksi dan hitung" atau "Potong dan klasifikasikan".
2. Gambar jendela pada gambar part, lalu atur nama (a-z, 0-9, _), alasan NG, dan slot model.
3. Untuk deteksi, atur aturan jumlah (minimal / tepat / maksimal) dan kelasnya; untuk klasifikasi, atur kelas OK dan NG.
4. Tekan **Tambahkan ke file part**. Tanpa model, pemeriksaan disimpan dalam keadaan nonaktif: tautkan model, lalu nyalakan **Aktif**.

### 3. Klip & pitch {#parts-clips}

![Klip & pitch](img/e-parts-clips.jpg)

**Skala (mm/px)**: disimpan per part, karena setiap part berada pada jarak yang berbeda dari kamera. Jika hasil pengukuran meleset dengan proporsi yang tetap, masukkan "Ukuran AI" dan "Panjang nyata" di **Hitung dari pengukuran nyata** untuk mendapatkan nilai baru.

**Rantai klip**: edit jumlah klip, jenisnya, nilai nominal pitch (jarak antarklip), dan pemeriksaan per klip.

- **+** menambah klip, **×** menghapus klip. Menghapus klip menggabungkan dua segmen di sebelahnya (nominal = jumlah keduanya, toleransi = yang lebih besar). Nilai berwarna kuning harus diperiksa.
- **Yang dideteksi (semua klip)** memilih kelas model deteksi yang menjadi klip part ini. Semua klip berubah sekaligus.
- Untuk mengubah satu klip saja, pakai dropdown jenis pada klip itu.
- Salinan dari part lain bisa masih mencari kelas part asalnya (mis. CLIPWHITE): muncul peringatan merah **Ada kelas yang tidak dimiliki model**. Pilih **Yang dideteksi**, atau tekan **Keluarkan … dari part ini**, lalu simpan.
- **Keluarkan jenis dari part**: untuk jenis yang tidak dimiliki model (mis. model baru tanpa HOLE) atau yang tidak dilihat lagi. Klip jenis itu hilang dari draf dan jarak di kiri-kanannya menjadi satu (jumlahnya). Aturan yang hanya mencari jenis itu dimatikan (ditampilkan dengan warna oranye beserta alasannya). **Ini mengubah apa yang diinspeksi**: periksa jarak berwarna kuning dan coba perubahan pada gambar sebelum menyimpan. Lakukan untuk tiap varian.
- Ketik nilai nominal (mm) di setiap sel segmen. **Jangan ukur** mengeluarkan segmen tersebut dari tabel pitch.
- Baris **Marking**: marking di antara klip dan marking di dalam jendela (katabu). Klik marking untuk membuka pengaturannya; **Tambah marking** menambah yang baru.
  - **Cara ditemukan**: **Di antara klip** = kelas yang ditemukan detektor klip (mis. MARKINGPINK), dicari di antara klip yang Anda pilih (ujung – C1, C2 – C3 …). **Detektor sendiri (jendela)** = seperti katabu, model sendiri hanya melihat jendela pada gambar part (pindahkan jendela di **2. Area & jendela**; tautkan model ke slotnya di halaman Model).
  - **Pemeriksaan**: **Ada atau tidak (tanpa toleransi)** atau **Jarak (nominal ± toleransi)**. Jarak diukur dari klip (ujung) di kiri atau di kanan dan tampil sebagai kolom tabel pitch (tidak masuk TOTAL).
  - **Warna salah (NG)**: kelas itu di tempat marking = NG (mis. MARKINGYELLOW di tempat pink → Warna marking salah). Tidak ditemukan = **Alasan NG bila tidak ditemukan** (bawaan: Marking tidak terdeteksi).
  - Pada part dengan RH / LH, marking baru masuk ke varian lain dalam bentuk cermin (tempat, jendela, sisi). Perubahan juga bisa disimpan untuk satu varian.
  - Pada part yang memeriksa klip dan marking dalam satu urutan (mis. 828387YA1A), marking ungu adalah bagian urutan itu: klik untuk memindahkan, mengubah warna atau menghapusnya (NG → Warna / urutan klip salah, Warna marking salah).
  - Setelah **Coba**, marking yang ditemukan dan jarak yang diukur tampil (hijau = OK, merah = tidak ada / warna salah).
- Baris di bawahnya adalah pemeriksaan per klip (mis. klip setengah masuk). Klik nama pemeriksaan untuk membuka pengaturannya: model, klip yang dilihat, alasan NG, dan lainnya.
- **Tambah pemeriksaan**: menambah pemeriksaan baru per klip (potong dan klasifikasikan). Pilih klip dengan kotak centang di tabel. Dari pengaturan sebuah pemeriksaan dapat ditambahkan pemeriksaan lain yang hanya melihat klip yang OK, atau menilai ulang klip yang NG dengan model lain. Tanpa model, pemeriksaan disimpan dalam keadaan nonaktif.
- **Ukur tinggi klip**: memotong area di sekitar setiap klip dan mengukur tingginya (mm) dengan model keypoint. Setiap klip mendapat satu kolom lagi di tabel pitch (tidak termasuk panjang total).
- **Ujung part** (hanya part yang punya model untuk ujung): pilih apakah ujung ditemukan dengan **Keypoint** atau **Segmentasi**.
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

![Manajer aset](img/e-parts-assets.jpg)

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

## Penyusun inspeksi {#layouts}

Untuk menginspeksi **beberapa part dengan satu kali tekan** dalam satu gambar gabungan (misalnya tiga strip di satu jig besar). Part mana ada di mana disimpan sebagai **tata letak inspeksi**. Isinya boleh part yang sama beberapa kali atau part yang berbeda.

![Penyusun inspeksi](img/e-layouts.jpg)

1. Selesaikan dahulu [kalibrasi](#calibration) dan pengaturan part (area potong, model, toleransi). Tata letak memakai pengaturan part apa adanya.
2. Tekan **Baru** dan isi nama.
3. Pilih **susunan** (vertikal, horizontal, atau grid). Di **Tambah posisi**, pilih part dan jumlahnya lalu tekan **Tambah**. Paling banyak 16 posisi.
4. Seret bingkai ke part di gambar gabungan. Tombol panah menggeser 1 px, Shift + panah 10 px. Gunakan **Rotasi** untuk part yang miring.
5. **Jalankan uji** menginspeksi semua posisi satu kali, dengan gambar kamera sekarang atau gambar tersimpan yang dipilih di atas. Tidak ada yang disimpan atau dihitung.
6. Tekan **Simpan**, lalu **Pakai untuk inspeksi**. Operator juga bisa memilihnya di layar Pilih part.

**Salin** membuat tata letak baru dari yang sekarang. Menyimpan tata letak yang sedang dipakai mengubahnya mulai inspeksi berikutnya. Tata letak yang sedang dipakai tidak bisa dihapus.

**Ada dua susunan**

| Pengaturan | Arti |
|---|---|
| Susunan (di gambar gabungan) | Letak part yang sebenarnya. Dipakai saat menambah posisi. **Susun ulang posisi** juga memindahkan posisi yang sudah ada, berurutan dari P1. Jarak kosong berarti otomatis |
| Susunan di layar inspeksi | Cara operator melihat posisi. Tidak mengubah apa yang diinspeksi. Vertikal cocok untuk strip panjang; horizontal atau grid untuk part pendek |

**Untuk setiap posisi**

- **Set kamera**: jika ada dua set atau lebih, gambar gabungan yang dipakai.
- **Jika tidak ditemukan apa pun**: "NG" bila harus selalu ada part, "Kosong, tidak dihitung" bila part boleh tidak ada. Jika hanya sebagian yang ditemukan, hasilnya selalu NG.
- **Inspeksi posisi ini**: jika dimatikan, hanya posisi ini yang dilewati. Layar Inspeksi menampilkan "Tidak diinspeksi".
- **Nama di layar (opsional)**: tampil di layar Inspeksi sebagai ganti P1, P2 …

**Nama dan tampilan**

- **Nama**: dalam bahasa Jepang, Inggris, dan Indonesia.
- **Tampilkan hasil selama**: kosong = pengaturan PC ini ([Layar inspeksi](#display)).
- **Timer** dan **Waktu untuk satu kali tekan**: layar Inspeksi menampilkan sisa waktu untuk satu kali tekan.

**Hasil**

- Setiap part punya keputusan, hitungan, gambar, hasil, dan baris MySQL sendiri. Hasilnya diberi tanda P1, P2 …
- Keputusan keseluruhan adalah NG jika satu part NG, dan RECHECK jika tidak ada NG tetapi ada RECHECK.
- Pengikatan dan pengepakan menghitung setiap nomor part dari semua posisinya.
- Sensor part dan lampu untuk setiap posisi juga bisa dipakai ([Pengaturan → Input PLC](#plc)).

> [!NOTE] PC lain
> Tata letak disimpan di PC ini (`data\settings\<stasiun>\layouts`). Tata letak tidak ikut dalam paket part atau manajer aset. Posisinya bergantung pada pemasangan kamera, jadi buatlah di setiap PC.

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
3. Jika nama kelas berbeda dari part, atau ada kelas yang tidak diperlukan, perbaiki di **Cara memakai kelas model baru**: untuk tiap kelas pilih nama yang dipakai part, atau **Tidak dipakai** (hanya model deteksi). **Tidak perlu melatih ulang.** Salinan model dengan nama itu yang ditautkan; model asli tetap ada. Kelas yang **Tidak dipakai** tidak dideteksi.
4. Lihat tabel **Perbandingan model lama dan baru**: tiap kelas dengan ID dan nama di kedua model. **cocok** dan **ID lain (nama sama)** tidak masalah. Jangan tautkan model bila kelas bertanda **dipakai** **tidak ada di model baru** atau **penulisan berbeda**. Part lain dengan model yang sama (LH / RH …) juga diperiksa. Bila hanya part lain yang memakai kelas yang tidak ada di model baru (mis. HOLE), **Tetap pakai model sekarang untuk …** tercentang: part itu tetap memakai modelnya di slot sendiri, sedangkan part yang dipilih dan part lain di slot ini berganti ke model baru.
5. Baca hasil pemeriksaan. Tugas yang salah (detect / classify …) tidak dapat ditautkan. Peringatan kelas dapat diterima dengan mencentang kotak konfirmasi.
6. Masukkan **Catatan** lalu tekan **Tautkan**. Model dipakai mulai inspeksi berikutnya.
7. **3. Riwayat**: **Kembalikan versi ini** mengembalikan model sebelumnya.

> [!NOTE]
> **Saat melatih ulang model, pertahankan nama kelas yang sama** (termasuk huruf besar/kecil, mis. `CLIPWHITE`). ID kelas (urutannya) boleh berubah. File part lama yang memakai ID diubah otomatis menjadi nama saat program dimulai (file sebelumnya tetap ada di folder riwayat). Namanya diambil dari model yang ditautkan saat ID itu ditulis.

> [!TIP]
> Model untuk pemeriksaan klip dan pemeriksaan jendela juga dapat ditautkan dari pengaturan pemeriksaan tersebut ("Tautkan model"), bersama dengan kelas OK / NG.

### Terbitkan {#publish}

![Model → Terbitkan](img/e-models-publish.jpg)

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

1. Slot model `sam` dan langkah `refine` sudah ada di gauge bawaan program. File part tidak perlu diubah (file dengan nama yang sama di `data/parts` tidak dipakai).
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

Sebagai acuan, sebagian isi gauge bawaan program. Isi ini tidak bisa diubah.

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

## Pengumpulan data {#acquisition}

Hanya menyimpan gambar, tanpa inspeksi (tidak ada keputusan, penghitung, atau MySQL). Gunakan untuk mengumpulkan gambar pelatihan bagi part atau model baru.

![Pengumpulan data](img/e-acquisition.jpg)

1. Pilih **Gambar yang disimpan**: Area part (untuk melatih ulang model part yang sudah ada), [Tata letak inspeksi](#layouts) (satu gambar per posisi), Gabungan, atau Kamera mentah.
2. Untuk area part pilih **Part**, untuk gambar gabungan **Set kamera**, untuk gambar mentah kamera yang disimpan. Gunakan **PNG (lossless, disarankan)**.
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

- Semua lencana di header berwarna hijau (Server Terhubung, I/O Terhubung, kamera Berjalan; dengan tiga kamera atau lebih hanya ada satu lencana seperti "Kamera 4: Berjalan").
- Baris bawah dasbor menampilkan "Kamera 2/2 berjalan" (sama dengan jumlah kamera yang dipakai), "PLC terhubung", "MySQL belum terkirim 0".
- Operator melakukan pemeriksaan harian.
- Periksa jumlah gambar yang tersimpan di Pengaturan → Penyimpanan gambar.

### Setup berhenti dengan "WinError 1114 … c10.dll"

Bukan masalah GPU atau driver: PyTorch tidak dapat mulai karena runtime Microsoft Visual C++ terlalu lama.

1. Unduh https://aka.ms/vs/17/release/vc_redist.x64.exe dan jalankan (memerlukan hak administrator).
2. Mulai ulang Windows.
3. Jalankan `bat\setup.bat` lagi. Jika ditanya "Install the CPU-only build instead?", jawab **N**.

### Kamera terputus

- Pemberitahuan merah menjelaskan apa yang harus dilakukan. Biasanya kamera terhubung kembali dengan sendirinya. Cabut dan pasang lagi kabel USB3, lalu tunggu sekitar 10 s.
- Tutup perangkat lunak lain yang memakai kamera (mis. IC Capture). Periksa penghematan daya USB di Windows.
- Jika terus terputus, ganti kabel atau hub.
- Setelah mengganti kamera, tetapkan nomor seri baru di Pengaturan → Kamera, lalu ulangi kalibrasi lensa dan homografi.

### I/O (PLC) terputus

- Header menampilkan "I/O: Terputus", dasbor menampilkan "PLC tidak terhubung". Koneksi tersambung kembali dengan sendirinya (paling lambat setiap 30 s).
- Periksa kabel LAN, daya PLC (atau unit SiO), serta alamat dan subnet adaptor PC, lalu tekan **Uji koneksi** dan **Simpan dan hubungkan** di Pengaturan → Input PLC.

### Server tidak merespons

- Header menampilkan "Server: Terputus / Menghubungkan".
- Dengan autostart, supervisor menjalankan ulang server dalam beberapa detik.
- Baca `data\logs\aikensa.log`, `fault.log`, dan `supervisor.log`. Periksa http://127.0.0.1:8000/api/health.
- Jika dijalankan dari ikon, pastikan jendela konsol tidak ditutup, lalu klik dua kali ikon tersebut lagi.

### Hasil tidak sampai ke MySQL

- Di Pengaturan → MySQL, lihat "n belum terkirim" dan "belum terkirim tertua". Baca error berwarna merah dan tekan **Uji koneksi**.
- Hasil menunggu di PC ini dan dikirim secara berurutan setelah server kembali tersedia.

### Keputusan salah

1. Di [Penampil deteksi](#detection), jalankan part pada gambar langsung dan lihat langkah mana yang menghasilkan NG.
2. Periksa area crop dan jendela ([Area & jendela](#parts-area)).
3. Jika panjang gauge pemeriksaan harian meleset, periksa kalibrasi.
4. Coba nilai confidence dan ukuran gambar lain di penampil deteksi ([Pengaturan deteksi](#parts-detect)).
5. Jika perlu, kumpulkan gambar dengan [Pengumpulan data](#acquisition) dan latih ulang modelnya.

### Perintah (PowerShell, di folder repositori)

| Perintah | Fungsi |
|---|---|
| `backend\.venv\Scripts\python.exe -m aikensa ml check` | Memeriksa PyTorch dan GPU |
| `backend\.venv\Scripts\python.exe -m aikensa parts check` | Memeriksa semua file part |
| `backend\.venv\Scripts\python.exe -m aikensa models sam-download sam2_t` | Mengunduh model SAM 2 dan menautkannya ke part yang memakai SAM (sama seperti Pengaturan → SAM 2) |
| `backend\.venv\Scripts\python.exe -m aikensa mysql check` | Memeriksa MySQL (hanya-baca) |
| `.\scripts\update.ps1 -DryRun` | Memeriksa pembaruan (tidak mengubah apa pun) |
