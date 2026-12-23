# AIKENSA buku panduan — untuk operator

## Pendahuluan {#intro}

AIKENSA (inspeksi AI) memeriksa 5 seal jendela AGC di atas tray dengan kamera dan AI. Part, lot, serial, dan instruksi inspeksi datang otomatis dari PLC (mesin). Hasil inspeksi juga dikirim kembali ke PLC secara otomatis.

Buku panduan ini untuk operator yang bekerja di mesin inspeksi AGC. Mesin ini tidak memiliki pemeriksaan harian. Satu hari kerja biasa berjalan seperti ini:

1. Jalankan AIKENSA ([Memulai dan keluar](#start))
2. Pastikan semua indikator di bagian atas layar berwarna hijau ([Layar](#screen))
3. Masukkan **No. karyawan** Anda ([Inspeksi](#inspection))
4. Jalankan mesin. Tray diperiksa otomatis sesuai instruksi PLC
5. Jika ada posisi yang **NG**, baca alasannya dan periksa part-nya ([Alasan NG](#ng-reasons))
6. Keluar dari AIKENSA di akhir pekerjaan

> [!IMPORTANT] Jangan gunakan menu Engineering
> Bagian "Engineering" pada menu kiri (Penyiapan, Part & resep, Pengaturan, dan lainnya) adalah untuk engineer. Operator hanya menggunakan empat layar "Produksi". Di mesin yang terkunci, menu hanya menampilkan "Mode engineering", yang memerlukan kata sandi. Inspeksi tetap berjalan seperti biasa walaupun terkunci.

## Memulai dan keluar {#start}

### Memulai

1. Nyalakan PC.
2. Klik dua kali ikon **AIKENSA** di Desktop (tidak perlu pada PC yang menjalankan AIKENSA secara otomatis).
3. Sebuah jendela hitam kecil yang diminimalkan (server) dan jendela AIKENSA layar penuh akan terbuka.

> [!WARNING] Jangan tutup jendela hitam
> Jendela hitam yang diminimalkan adalah AIKENSA itu sendiri. Jika ditutup, AIKENSA berhenti dan PLC tidak lagi menerima hasil.

- Nomor karyawan yang terakhir dimasukkan masih tersimpan. Jika orang yang bekerja berganti, masukkan nomor yang baru.
- Sesaat setelah dimulai, atau sesaat setelah part berganti, hanya inspeksi pertama yang bisa memakan waktu sekitar 20 detik, karena model AI sedang disiapkan. Setelah itu, satu inspeksi biasanya kurang dari satu detik.

### Keluar

![Dialog keluar](img/w-quit.jpg "small")

1. Pastikan inspeksi tray sudah selesai (selama inspeksi, AIKENSA tidak bisa ditutup).
2. Tekan tombol merah **Keluar** di kanan atas.
3. Saat muncul "Keluar dari AIKENSA?", tekan **Keluar**. Muncul "AIKENSA telah berhenti" dan jendela tertutup.

- Hitungan dan hasil inspeksi tersimpan: tidak hilang saat Anda keluar.
- Selama AIKENSA tidak berjalan, PLC tidak menerima hasil. Hentikan mesin dulu, baru keluar.
- Di mesin yang pengaturannya dinyalakan, PC mati otomatis atas instruksi PLC (biasanya pengaturan ini mati).

## Layar {#screen}

![Layar AIKENSA](img/w-screen.jpg)

Layar terdiri dari tiga bagian:

1. **Header** (atas): tanggal dan waktu, status koneksi, buku panduan, pengalih bahasa, dan tombol Keluar
2. **Menu** (kiri): berpindah antarlayar
3. **Area kerja** (kanan): layar yang Anda pilih

### Header

![Header](img/w-header.jpg)

1. **Software Inspeksi**: arahkan mouse ke tulisan ini untuk melihat nama stasiun PC ini.
2. **Tanggal dan waktu**: dari jam PC ini.
3. **Server**: koneksi ke AIKENSA itu sendiri. "Terhubung" (hijau) berarti normal.
4. **PLC**: koneksi ke PLC (mesin). "Terhubung" (hijau) berarti normal.
5. **cam1 / cam2**: status kamera. cam1 memeriksa tray, cam2 hanya untuk melihat tape. "Berjalan" (hijau) berarti normal.
6. **Manual**: membuka buku panduan ini, pada bagian tentang layar yang sedang Anda buka.
7. **日本語 / EN / ID**: mengganti bahasa layar (Jepang, Inggris, Indonesia).
8. **Keluar**: keluar dari AIKENSA.

> [!TIP] Sebelum mulai bekerja
> Pastikan Server, PLC, cam1, dan cam2 semuanya **hijau**. "Membuka" (kamera) atau "Menghubungkan" (Server) berwarna kuning berarti sedang disambungkan: tunggu sebentar. Jika ada yang merah atau abu-abu, lihat [Pemecahan masalah](#trouble).

### Menu

![Menu "Produksi"](img/w-menu.jpg "small")

Operator menggunakan empat layar "Produksi". Dari atas ke bawah:

1. **Dasbor**: angka produksi hari ini dalam satu layar
2. **Pilih part**: melihat part yang dipilih PLC
3. **Inspeksi**: melihat inspeksi tray (layar yang paling sering Anda gunakan)
4. **Hasil**: melihat inspeksi sebelumnya

## Inspeksi {#inspection}

Biarkan layar ini terbuka selama bekerja. Inspeksi dimulai otomatis atas instruksi PLC.

![Layar inspeksi](img/w-inspection.jpg)

1. **Part / Lot / Serial**: data tray saat ini yang dikirim PLC. **Instruksi PLC** di kanan adalah instruksi yang sedang diberikan PLC.
2. **Koneksi PLC**: **terhubung** (hijau) berarti normal. Untuk **menunggu** dan **server berhenti** (merah), lihat [Pemecahan masalah](#trouble).
3. **Tray**: gambar dan hasil dari 5 posisi. Sebelum inspeksi tampil **Live (gambar sekarang)**, setelah inspeksi tampil gambar hasilnya.
4. **Hitungan**: jumlah OK / NG untuk **Lot** dan **Hari ini**, jumlah **Per jam**, dan **Total hari ini**.
5. **Koreksi hitungan**: tombol untuk memperbaiki angka secara manual.
6. **No. karyawan**: nomor orang yang bekerja.
7. **Periksa / Cek tape**: tombol untuk memeriksa dari layar. Biasanya tidak digunakan.
8. **Kamera tape**: gambar untuk melihat tape saja. Tidak dipakai untuk inspeksi.

### Alur satu tray

1. Part, lot, dan serial datang dari PLC dan tampil di baris atas. Pastikan part-nya sesuai dengan part di tray.
2. **Cek set**: memeriksa posisi ujung part yang diletakkan di tray.
3. **Cek tape**: memeriksa posisi ujung tape yang ditempel pada part. Hasil ini masuk hitungan.
4. Jika perlu, PLC memberi instruksi **inspeksi ulang**. Pemeriksaannya sama persis dengan cek tape. Biasanya tidak masuk hitungan.
5. Hasil dikirim ke PLC setiap kali inspeksi selesai. Saat instruksi PLC kembali ke **siaga (0)**, layar kembali ke live. Hasil sebelumnya dapat dilihat di [Hasil](#results).

- Selama inspeksi, tulisan biru **Memeriksa** tampil di baris atas. Jangan memindahkan part atau tray.
- Untuk tray dengan lot "IV4" (di layar diikuti 10 angka), jika pengaturan part-nya menyala, PLC menerima hasil tape dari sensor IV4 apa adanya. Dalam hal ini AIKENSA tidak melakukan cek tape dan tidak menghitungnya. Di layar muncul keterangan berwarna biru dan hasil sensor untuk tiap posisi (tanpa gambar).

### Cara membaca hasil setiap posisi

![Hasil cek tape (posisi 3 NG, posisi 5 tidak ada part)](img/w-tray.jpg)

| Tampilan | Warna | Arti | Yang harus dilakukan |
|---|---|---|---|
| kosong | oranye | Tidak ada part di posisi ini. Tidak dihitung sebagai OK maupun NG | Jika ada part tetapi tertulis "kosong", periksa cara peletakannya |
| Set OK / Tape OK | hijau | Posisi ujung berada di dalam rentang yang ditentukan | Tidak perlu apa-apa |
| Set NG / Tape NG | merah | Posisi ujung meleset, atau ujung tidak ditemukan | Lihat [Alasan NG](#ng-reasons) dan periksa part di posisi itu |
| — | abu-abu | Belum diperiksa | Tunggu |

Tulisan kecil di bawah hasil adalah hasil ujung kiri (**L**) dan ujung kanan (**R**). Contoh: "L OK -33.1 · R —"

- **OK** / **NG** dan angka: angka itu adalah selisih posisi pada gambar (px), bukan mm. Tidak harus 0: selama di dalam rentang yang ditentukan, hasilnya OK.
- **hilang**: ujung tidak ditemukan (hasilnya NG).
- **—**: ujung ini tidak diperiksa (ditentukan oleh pengaturan part).

Pada gambar hasil, bingkai hijau adalah ujung yang OK dan bingkai merah adalah ujung yang NG. Bingkai tipis abu-abu dengan tulisan "OFF" adalah ujung yang tidak diperiksa. **Penanda tray** di bawah posisi adalah gambar tanda di kiri dan kanan tray. Biasanya hanya ditampilkan dan tidak dipakai untuk keputusan.

### Alasan NG {#ng-reasons}

"Alasan NG" di [Dasbor](#dashboard) memakai kata-kata berikut. Di layar inspeksi, alasannya terlihat dari tulisan kecil.

| Alasan NG | Tulisan kecil di layar inspeksi | Penyebab | Yang harus dilakukan |
|---|---|---|---|
| Posisi ujung kiri meleset | L NG dan angka | Posisi part atau tape di ujung kiri di luar rentang yang ditentukan | Periksa posisi part dan tape di ujung kiri |
| Ujung kiri tidak terdeteksi | L hilang | AI tidak dapat menemukan ujung kiri | Pastikan ujung kiri tidak tertutup dan tape sudah ditempel |
| Posisi ujung kanan meleset | R NG dan angka | Posisi part atau tape di ujung kanan di luar rentang yang ditentukan | Periksa posisi part dan tape di ujung kanan |
| Ujung kanan tidak terdeteksi | R hilang | AI tidak dapat menemukan ujung kanan | Pastikan ujung kanan tidak tertutup dan tape sudah ditempel |
| Bagian tengah NG | L dan R bukan NG atau hilang | Ada cacat di antara kedua ujung (hanya part yang bagian tengahnya juga diperiksa) | Periksa tempat yang berbingkai merah pada gambar |

- Dasbor hanya menampilkan NG dari inspeksi yang masuk hitungan. Set NG tidak tampil di sana. Jika satu posisi memiliki lebih dari satu alasan, hanya yang pertama dihitung, dengan urutan ujung kiri, ujung kanan, tengah.
- Jika NG yang sama terus muncul, lihat [NG terus muncul](#ng-repeats).

### Hitungan dan nomor karyawan

- **Lot**: jumlah OK / NG pada lot saat ini. **Hari ini**: jumlah hari ini untuk part saat ini. Satu part dihitung 1.
- **Total hari ini**: jumlah OK dan NG semua part hari ini. **Per jam**: jumlah per jam untuk semua part hari ini (istirahat panjang tidak dimasukkan).
- Yang dihitung hanya OK dan NG dari cek tape. Cek set dan "kosong" tidak dihitung. Jika tray dengan lot dan serial yang sama menjalani cek tape lagi, hitungan lama diganti dengan hasil baru. Tidak ada yang dihitung dua kali.
- **Koreksi hitungan** (-10 / -1 / +1 / +10): memperbaiki angka **Lot** dan **Hari ini**. Gunakan hanya untuk memperbaiki kesalahan hitung. **Total hari ini**, **Per jam**, dan hasil inspeksi tidak berubah.
- **Reset hitungan lot**: mengatur hitungan lot menjadi 0. Hitungan hari ini tetap. Muncul pertanyaan dulu: tekan **Reset hitungan lot** sekali lagi agar menjadi 0.
- **No. karyawan**: disimpan saat Anda menekan **Enter** atau mengklik di tempat lain. Nomor ini disimpan bersama hasil inspeksi dan juga dikirim ke server pusat (MySQL).
- Selama nomor karyawan kosong, kolomnya berbingkai merah dan muncul "No. karyawan kosong" berwarna kuning. Inspeksi dari PLC tetap berjalan, tetapi hasilnya tidak memiliki nomor. Selalu isi sebelum mulai bekerja.

### Memeriksa dari layar

Gunakan hanya jika diminta engineer atau jika ingin memastikan sesuatu. Pastikan mesin sudah berhenti, lalu tekan **Periksa** (cek set) atau **Cek tape**.

- Hasilnya tampil di layar dan disimpan. Tidak dikirim ke PLC.
- **Cek tape** masuk hitungan dan dikirim ke server pusat, untuk lot dan serial yang tampil di atas layar (tidak, jika PLC belum mengirim lot dan serial). Hasil sebelumnya untuk serial itu diganti, jadi jangan mencobanya dengan tray lain.
- Jika inspeksi tidak dapat dilakukan, muncul "Error inspeksi (dari layar, tidak dikirim ke PLC)" berwarna merah.
- Tombol tidak bisa ditekan jika part belum datang dari PLC, dan selama inspeksi berlangsung.

### Jika muncul "Error inspeksi" berwarna merah {#inspection-error}

![Error inspeksi: contoh tidak ada part dengan nomor part PLC 9](img/w-error.jpg)

Jika inspeksi tidak dapat dilakukan, muncul "**Error inspeksi → semua NG ke PLC**" berwarna merah. AIKENSA menjawab NG untuk semua posisi agar PLC tidak menunggu.

Part di tray ini belum diperiksa. Ini tidak berarti part-nya cacat. Tray ini tidak dihitung dan tidak dikirim ke server pusat, tetapi tetap ada di layar Hasil dengan tanda "error". Penyebabnya terlihat dari teks bahasa Inggris di dalam kotak merah.

| Teks bahasa Inggris | Penyebab | Yang harus dilakukan |
|---|---|---|
| no frame from cam1 | Tidak ada gambar dari kamera | Lihat masalah kamera di [Pemecahan masalah](#trouble) |
| no AGC part file has PLC part number 9 | Tidak ada part dengan nomor part PLC itu (contoh: 9). Jika nomornya 0, PLC belum mengirim part | Periksa pengaturan part di mesin. Jika sudah benar, hubungi engineer |
| Lainnya (has no class … dan sebagainya) | Masalah pada model AI atau pengaturan | Foto teks bahasa Inggris itu dan hubungi engineer |

Perbaiki penyebabnya, lalu periksa tray itu sekali lagi.

## Pilih part {#select-part}

![Layar pilih part](img/w-parts.jpg)

PLC memilih part secara otomatis. Layar ini hanya menampilkannya: menekan kartu tidak mengubah part.

- **Kotak di atas**: nomor part yang dikirim PLC, dan part yang terpilih.
- **Kartu berbingkai hijau**: part saat ini. Kartu ini memiliki tanda "diperiksa".
- **Nomor PLC**: nomor yang dipakai PLC untuk memilih part itu.

"**Menunggu part dari PLC**" berarti PLC belum mengirim part, atau tidak ada part dengan nomor dari PLC. Jika part tidak sesuai dengan part di tray, hentikan mesin dan periksa pengaturan part di mesin. Periksa juga sisi kiri / kanan (LH / RH).

## Hasil {#results}

Inspeksi tray yang tersimpan di PC ini, dari yang terbaru. Daftar dimuat ulang setiap 10 detik.

![Layar hasil](img/w-results.jpg)

- **Periode**: Dari dan Sampai, atau **Hari ini** / **Kemarin** / **7 hari** / **Semua**
- **Part** dan **Inspeksi** (cek set / cek tape / inspeksi ulang)
- **Semua / PLC / dari layar**: dari mana instruksi inspeksi datang
- **Semua / OK / NG / kosong**: NG = ada minimal satu NG; OK = ada OK dan tidak ada NG; kosong = tidak ada OK maupun NG (tray tanpa part, dan lot IV4 yang tidak diperiksa AIKENSA)
- **Cari**: lot, serial, atau nomor karyawan
- **Unduh CSV**: menyimpan file CSV sesuai filter saat ini, yang dapat dibuka di Excel.

Satu baris adalah satu inspeksi. OK / NG / kosong adalah jumlah posisi di tray itu. **ms** adalah lama inspeksi (1000 ms = 1 detik). **Tampilkan lagi** di bagian bawah menampilkan 100 hasil yang lebih lama setiap kali ditekan. OK / NG di atas daftar adalah total dari baris yang ditampilkan. Cek set dan lainnya juga termasuk, jadi angkanya berbeda dari hitungan di layar inspeksi.

### Detail hasil

Tekan sebuah baris untuk membuka hasil dan gambar setiap posisi.

![Detail hasil](img/w-results-detail.jpg)

- **Gambar hasil** / **Gambar mentah** di kanan atas mengganti antara gambar dengan keputusan dan gambar sebelum dinilai.
- Gambar posisi yang "kosong" tidak disimpan.
- Gambar dihapus otomatis setelah sejumlah hari tertentu (biasanya 30). Data hasilnya tidak dihapus.

## Dasbor {#dashboard}

Angka produksi hari ini dalam satu layar. Layar ini hanya menampilkan informasi. Yang dihitung adalah setiap part dari cek tape yang masuk hitungan, satu per satu.

![Dasbor](img/w-dashboard.jpg)

1. **Part yang diinspeksi**: part saat ini, statusnya (Berjalan / Berhenti) dan waktu sejak inspeksi terakhir, nomor karyawan, lot / serial, serta jumlah OK dan NG pada lot.
2. **Inspeksi**: total hari ini, dibagi menjadi OK / NG. Hitungan yang dikoreksi secara manual tidak termasuk. Di mesin ini RECHECK selalu 0.
3. **Tingkat NG**: NG ÷ inspeksi (%). Yield dan angka hari sebelumnya juga ditampilkan.
4. **Output**: inspeksi per jam (pcs/jam) dan jumlah dalam satu jam terakhir. Di sebelah kirinya ada **Waktu operasi**, di sebelah kanannya **Waktu siklus** (waktu per part). Di awal pekerjaan tampil "—".
5. **Inspeksi per jam**: batang OK (hijau) dan NG (merah) untuk setiap jam.
6. **Alasan NG**: alasan NG hari ini beserta jumlahnya ([Alasan NG](#ng-reasons)).
7. **Per part**: OK, NG, yield, waktu operasi, dan lainnya untuk setiap part.
8. **Kejadian terbaru**: catatan aktivitas perangkat lunak (hasil inspeksi, koneksi PLC, dan lainnya).

- **<** dan **>** di kanan atas menampilkan hari-hari sebelumnya. **Hari ini** kembali ke hari ini. Pada hari sebelumnya, **Part yang diinspeksi** dan baris paling bawah tidak ditampilkan.
- Baris paling bawah menunjukkan koneksi PLC, jumlah kamera yang berjalan, dan **MySQL belum terkirim** (hasil yang belum dikirim ke server pusat; hanya di PC yang memakai MySQL). Jeda 10 menit atau lebih (dapat diatur) tanpa inspeksi dihitung sebagai berhenti dan tidak masuk waktu operasi.

## Pemecahan masalah {#trouble}

### Muncul pesan "Masalah kamera — inspeksi tidak dapat dilakukan" / "Masalah kamera tape"

Pemberitahuan muncul di bagian atas setiap layar. Pemberitahuan itu menjelaskan jenis masalahnya dan langkah-langkah yang harus dilakukan.

- Merah, "Masalah kamera — inspeksi tidak dapat dilakukan": masalah pada **cam1**. Tray tidak dapat diperiksa. Jika PLC memberi instruksi inspeksi saat ini, PLC menerima NG untuk semua posisi. Hentikan mesin.
- Oranye, "Masalah kamera tape — tray tetap diperiksa": masalah hanya pada **cam2**. Yang tidak terlihat hanya gambar kamera tape; inspeksi berjalan seperti biasa.
- Biasanya kamera tersambung kembali dengan sendirinya. Jika setelah beberapa detik belum kembali, cabut kabel USB kamera, colokkan lagi, dan tunggu sekitar 10 detik.
- Pemberitahuan hilang dengan sendirinya saat masalah teratasi. Jika tidak hilang, beri tahu engineer isi pemberitahuan tersebut (termasuk teks kecil bahasa Inggris di bawah langkah-langkahnya).

### PLC "menunggu" / "server berhenti" (di header "PLC: Terputus")

Tidak ada koneksi ke PLC, jadi inspeksi tidak dimulai.

- **menunggu**: AIKENSA sedang menunggu PLC. Periksa daya dan kabel LAN PLC. Jika sudah tersambung, tampilan otomatis menjadi **terhubung**.
- **server berhenti**: AIKENSA tidak dapat menerima koneksi dari PLC. AIKENSA mencoba lagi sendiri setiap 5 detik. Jika tidak kembali normal, hubungi engineer.

### "Server: Terputus" di header

AIKENSA itu sendiri mungkin telah berhenti. Pastikan jendela hitam tidak ditutup, lalu klik dua kali lagi ikon AIKENSA di Desktop. Jika tidak kembali normal, hubungi engineer.

### "Layar ini mengalami error"

Tekan **Muat ulang**. Jika terus terjadi, foto teks tersebut dan kirimkan ke engineer.

Hubungi engineer juga jika muncul pesan oranye "Beri nama stasiun untuk PC ini" atau "Tidak ada file part AGC".

### NG terus muncul {#ng-repeats}

- Pastikan tidak ada "Error inspeksi" berwarna merah. Jika ada, lihat [Error inspeksi](#inspection-error).
- Pastikan part dan sisi (LH / RH) di layar sesuai dengan part di tray.
- Jika selalu posisi yang sama yang NG, pastikan posisi itu di tray tidak kotor atau rusak, dan part sudah masuk sepenuhnya di tempat yang benar.
- Pastikan tidak ada benda (tangan, alat) di atas tray atau di depan kamera.
- Jika NG yang sama tetap muncul, hubungi engineer. Beri tahu juga lot, serial, dan nomor posisi yang NG.
