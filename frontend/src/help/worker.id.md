# AIKENSA buku panduan — untuk operator

## Pendahuluan {#intro}

AIKENSA (inspeksi AI) memeriksa klip pada weatherstrip dengan kamera dan AI. Anda meletakkan part di jig lalu menekan tombol inspeksi: kamera memotret part, dan perangkat lunak menilai sendiri jumlah klip, jenisnya, dan pitch (jarak antarklip).

Buku panduan ini untuk operator yang menginspeksi part di lini produksi. Satu hari kerja biasa berjalan seperti ini:

1. Jalankan AIKENSA ([Memulai dan keluar](#start))
2. Pastikan semua indikator di bagian atas layar berwarna hijau ([Layar](#screen))
3. Lakukan pemeriksaan harian ([Pemeriksaan harian](#daily-check))
4. Pilih part yang akan diinspeksi ([Pilih part](#select-part))
5. Lakukan inspeksi ([Inspeksi](#inspection))
6. Lihat hasil bila perlu ([Hasil](#results), [Dasbor](#dashboard))
7. Keluar dari AIKENSA di akhir pekerjaan

> [!IMPORTANT] Jangan gunakan menu Engineering
> Bagian "Engineering" pada menu kiri (Penyiapan, Part & resep, Kalibrasi, Pengaturan, dan lainnya) adalah untuk engineer. Operator hanya menggunakan lima layar "Produksi". Jika ada yang tidak jelas, panggil engineer. Di stasiun yang terkunci, menu hanya menampilkan "Mode engineering", yang memerlukan kata sandi.

## Memulai dan keluar {#start}

### Memulai

1. Nyalakan PC.
2. Klik dua kali ikon **AIKENSA** di Desktop (tidak perlu pada PC yang menjalankan AIKENSA secara otomatis).
3. Sebuah jendela hitam kecil yang diminimalkan (server) dan jendela AIKENSA layar penuh akan terbuka.

> [!WARNING] Jangan tutup jendela hitam
> Jendela hitam yang diminimalkan adalah AIKENSA itu sendiri. Menutupnya akan menghentikan AIKENSA.

- Part, nomor karyawan, dan PPMS yang dipilih terakhir kali masih tersimpan.
- Sesaat setelah dimulai, inspeksi pertama mungkin perlu menunggu sebentar selagi model AI disiapkan. Setelah itu, satu inspeksi memakan waktu sekitar satu detik.

### Keluar

![Dialog keluar](img/w-quit.jpg "small")

1. Tekan tombol merah **Keluar** di kanan atas.
2. Saat muncul "Keluar dari AIKENSA?", tekan **Keluar**.
3. Muncul "AIKENSA telah berhenti" dan jendela tertutup.

- Penghitung dan hasil tersimpan: tidak hilang saat Anda keluar.
- Anda tidak dapat keluar selama inspeksi berlangsung. Jika muncul "Inspeksi sedang berjalan. Tekan lagi setelah selesai.", tunggu sebentar lalu tekan lagi.
- Untuk memulai lagi, klik dua kali ikon AIKENSA di Desktop.

## Layar {#screen}

![Layar AIKENSA](img/w-screen.jpg)

Layar terdiri dari tiga bagian:

1. **Header** (atas): tanggal dan waktu, status koneksi, buku panduan, pengalih bahasa, dan tombol Keluar
2. **Menu** (kiri): berpindah antarlayar
3. **Area kerja** (kanan): layar yang Anda pilih

### Header

![Header](img/w-header.jpg)

1. **Software Inspeksi**: arahkan mouse ke tulisan ini untuk melihat nama stasiun PC ini.
2. **Tanggal dan waktu**: tanggal hari ini (hari) dan waktu sekarang, dari jam PC ini. Tampil di setiap layar.
3. **Server**: koneksi ke AIKENSA itu sendiri. "Terhubung" (hijau) berarti normal.
4. **I/O**: koneksi ke PLC (tombol inspeksi). "Terhubung" (hijau) berarti normal.
5. **cam1 / cam2**: kamera. "Berjalan" (hijau) berarti normal. Tiga kamera atau lebih ditampilkan sebagai satu, misalnya "Kamera 8".
6. **Manual**: membuka buku panduan ini, pada bagian tentang layar yang sedang Anda buka.
7. **日本語 / EN / ID**: mengganti bahasa layar (Jepang, Inggris, Indonesia).
8. **Keluar**: keluar dari AIKENSA.

Tombol oranye **Kunci** hanya ada selama engineer membuka kunci layar engineering. Jika tidak ada engineer, tekan untuk menguncinya.

> [!TIP] Sebelum mulai bekerja
> Pastikan Server, I/O, dan kamera di header semuanya **hijau**. Jika ada yang merah atau abu-abu, lihat [Pemecahan masalah](#trouble).

Status kamera:

| Tampilan | Warna | Arti |
|---|---|---|
| Berjalan | hijau | Kamera memotret dengan normal |
| Membuka | kuning | Kamera sedang dibuka. Tunggu sebentar |
| Error | merah | Kamera bermasalah |
| Berhenti | abu-abu | Kamera berhenti |
| Kamera tidak didukung | merah | Model kamera ini tidak dapat digunakan (panggil engineer) |

### Menu

![Menu "Produksi"](img/w-menu.jpg "small")

Operator menggunakan lima layar "Produksi". Urutannya sesuai urutan pekerjaan:

1. **Dasbor**: angka produksi hari ini dalam satu layar
2. **Pemeriksaan harian**: setiap hari sebelum produksi, periksa pengukuran dengan gauge 100 mm
3. **Pilih part**: pilih part yang akan diinspeksi
4. **Inspeksi**: menginspeksi part (layar yang paling sering Anda gunakan)
5. **Hasil**: melihat inspeksi sebelumnya

## Pemeriksaan harian {#daily-check}

Setiap hari sebelum produksi, ukur **gauge 100 mm** di tiga tempat untuk memastikan kamera mengukur dengan benar. Jika kamera sedikit bergeser, atau sambungan antarkamera bergeser, gauge tidak lagi terukur 100 mm.

Tiga tempat tersebut:

| No. | Tempat |
|---|---|
| 1 | Tengah kamera kiri |
| 2 | Batas antara kamera (tempat dua gambar bertemu) |
| 3 | Tengah kamera kanan |

Gauge lulus jika terukur **100 mm ± toleransi** (biasanya ±1.0 mm).

![Layar pemeriksaan harian](img/w-daily.jpg)

1. **No. karyawan**: wajib diisi. Pemeriksaan harian tidak memiliki kolom PPMS (hasil pemeriksaan harian tidak pernah mencatat PPMS).
2. **Progres**: hasil setiap posisi 1, 2, 3 (nilai OK, NG, atau Belum). Klik salah satu untuk memilih posisi yang akan diukur.
3. **Gambar crop**: gambar kamera saat ini. Bingkai 1, 2, 3 adalah tempat gauge diletakkan. Setiap bingkai memiliki tombol **Ukur** di bawahnya.
4. **Zoom (live)**: tampilan dekat posisi saat ini. Penggaris kuning menunjukkan 100 mm; kotak hijau di ujung kanannya adalah tempat ujung kanan gauge harus berada.
5. **Hasil**: panjang terukur, OK / NG, dan gambar hasil.

### Langkah

1. Masukkan nomor karyawan Anda jika kolomnya kosong.
2. Layar menandai posisi pertama yang belum OK hari ini (biasanya 1) dengan **bingkai biru**.
3. Letakkan gauge di dalam bingkai biru, dengan ujung kanannya di dalam kotak hijau.
4. Tekan tombol **Ukur** di bawah bingkai (atau tombol inspeksi PLC).
5. Baca hasilnya.
   - **OK**: panjang ditampilkan dalam warna hijau (mis. 100.05 mm). Layar otomatis berpindah ke posisi berikutnya.
   - **NG**: ditampilkan dalam warna merah. Lihat "Jika NG" di bawah.
6. Ukur posisi 2 dan 3 dengan cara yang sama.
7. Jika ketiganya OK, kartu hijau menampilkan "**Pemeriksaan harian hari ini selesai**". Tekan **Ke inspeksi** untuk membuka layar inspeksi.

Warna bingkai:

| Warna | Arti |
|---|---|
| Biru | Posisi yang diukur sekarang |
| Hijau | OK hari ini |
| Merah | NG hari ini |
| Kuning (putus-putus) | Belum diukur |

> [!NOTE] Cara kerja pemeriksaan harian
> - Pengukuran pemeriksaan harian dicatat seperti inspeksi biasa (memerlukan nomor karyawan), tetapi tidak pernah dihitung sebagai produksi.
> - Anda boleh mengukur ulang suatu posisi sesering yang Anda mau. Hasil terakhir pada hari itu yang berlaku.
> - Di stasiun yang menyalakan "Pemeriksaan harian sebelum inspeksi", layar inspeksi dan pemilihan part menampilkan "Lakukan pemeriksaan harian dulu" berwarna merah jika belum dilakukan, hasilnya NG, atau sudah lewat 24 jam (waktu yang diatur), dan inspeksi berhenti. Tekan **Ke pemeriksaan harian**, ukur, lalu kembali ke inspeksi jika semua OK. Saat waktunya habis, **nomor karyawan juga dihapus**: orang berikutnya yang bekerja memasukkan lagi nomornya sendiri.
> - Selama layar pemeriksaan harian terbuka, tombol inspeksi juga mengukur gauge. Saat Anda meninggalkan layar ini, part sebelumnya dipilih kembali.

### Jika NG {#daily-ng}

Pada gambar di atas, tidak ada gauge yang diletakkan di posisi 1, sehingga hasilnya NG dengan "**Gauge tidak terdeteksi**". Lakukan hal berikut sesuai alasannya:

| Alasan NG | Penyebab | Yang harus dilakukan |
|---|---|---|
| Gauge tidak terdeteksi | Tidak ada gauge yang ditemukan | Pastikan seluruh gauge berada di dalam bingkai, lalu ukur lagi |
| Gauge terdeteksi lebih dari satu | Dua gauge atau lebih ditemukan | Pastikan tidak ada benda lain (tangan, alat, part) di dalam bingkai |
| Panjang gauge di luar toleransi | Panjangnya di luar toleransi | Letakkan gauge kembali lalu ukur lagi |
| Kontur gauge tidak ditemukan | Tepi gauge tidak ditemukan | Letakkan gauge kembali lalu ukur lagi |

> [!WARNING] Jika tetap NG
> Jika tetap NG padahal gauge sudah diletakkan dengan benar, kamera mungkin bergeser atau kalibrasinya mungkin salah. Jangan mulai produksi: panggil engineer. Jika posisi crop atau bingkai salah, hanya orang yang tahu kata sandi engineering yang bisa memperbaikinya.

> [!NOTE]
> Jika "Pemeriksaan harian sebelum inspeksi" tidak dinyalakan, inspeksi tetap bisa dilakukan tanpa pemeriksaan harian, tetapi dasbor menampilkan "Pemeriksaan harian belum dilakukan" dalam warna merah. Lakukan setiap hari.

## Pilih part {#select-part}

Pilih part yang akan diinspeksi. Menekan sebuah kartu akan memilih part tersebut dan membuka layar inspeksi.

![Layar pilih part](img/w-parts.jpg)

1. **Part terpilih**: bar hijau di bagian atas menunjukkan part yang dipilih saat ini. **Tampilkan** berpindah ke kartunya, **Ke inspeksi** kembali ke layar inspeksi.
2. **Kartu terpilih**: kartu part yang dipilih saat ini berwarna hijau, dengan bingkai hijau tebal dan pita "Terpilih (sedang diinspeksi)". Layar berpindah ke kartu ini saat dibuka.
3. **Sisi (LH / RH)**: part kiri adalah **LH kiri** (cyan), part kanan adalah **RH kanan** (oranye). Part yang memiliki kedua sisi menampilkan LH dan RH berdampingan dalam satu kotak.

### Langkah

1. Cari part di bawah judul "pelanggan / kendaraan"-nya (mis. MMC / 5A45).
2. Pastikan **nomor part** dan **sisi (LH / RH)** sesuai dengan part yang akan Anda inspeksi.
3. Tekan kartunya. Layar inspeksi terbuka.

Isi sebuah kartu:

- **Nomor part** (besar) dan **nama part**
- **LH kiri / RH kanan**: sisi. Garis di kiri kartu berwarna sama.
- **Lencana abu-abu** (mis. 090P): varian part.
- **Model AI belum siap** (oranye): model AI untuk part ini belum siap. Anda dapat memilihnya, tetapi part tidak akan diinspeksi dengan benar. Panggil engineer.
- **Kamera belum siap** (merah): kamera yang dibutuhkan part ini tidak bisa dipakai. Part tidak diinspeksi. Panggil engineer.
- **Error resep** (teks merah, kartu tampak pudar): part memiliki kesalahan pengaturan dan tidak dapat dipilih. Panggil engineer.

> [!IMPORTANT] LH dan RH adalah part yang berbeda
> LH dan RH dihitung secara terpisah. Selalu periksa warna dan teks lencana sisi agar sisi kiri dan kanan tidak tertukar.

> [!NOTE] Tata letak inspeksi
> Kartu di "Tata letak inspeksi" menginspeksi beberapa part dengan satu kali tekan. Kartu yang pudar ("Tidak bisa dipakai begini. …") tidak bisa dipilih: panggil engineer.

> [!NOTE]
> Kartu tidak dapat dipilih selama inspeksi berlangsung. Tunggu sampai selesai.

## Inspeksi {#inspection}

Layar untuk menginspeksi part. Sebagian besar waktu kerja Anda dihabiskan di layar ini.

![Layar inspeksi](img/w-inspection.jpg)

1. **Part**: nomor part, kendaraan, nama, dan sisi (LH / RH) yang sedang diinspeksi. Selalu pastikan sesuai dengan part.
2. **Ganti part**: membuka layar pilih part. Part tidak bisa diganti saat inspeksi berjalan. Di beberapa stasiun, mesin (PLC) yang mengganti part.
3. **Gambar**: "Hasil" menampilkan gambar hasil, "Live (area part)" menampilkan kamera saat ini.
4. **Tabel pitch**: spesifikasi, toleransi, dan nilai terukur setiap pitch (jarak antarklip).
5. **Keputusan**: OK / NG / RECHECK dengan huruf besar, beserta alasannya. Tombol **Inspeksi** di bawahnya juga memulai inspeksi.
6. **Jumlah saat ini**: jumlah OK dan NG pada lot saat ini.
7. **No. karyawan / PPMS**: nomor karyawan inspektor (wajib) dan PPMS (opsional). PPMS adalah nomor manajemen produksi (lot), bukan nomor orang.

> [!NOTE] Tombol "Setel kamera", "Edit resep", dan "Ubah tata letak"
> "Setel kamera" (memperbaiki pergeseran pada sambungan antarkamera), "Edit resep", dan "Ubah tata letak" pada tata letak inspeksi adalah untuk engineer. Jangan menekannya. Di stasiun yang terkunci, tombol ini tidak ditampilkan.

> [!NOTE] Tombol "Ekspor gambar"
> Menyimpan gambar dari inspeksi sebagai satu .zip. Awalnya hanya gambar asli OK dan NG hari ini yang dipilih. Gunakan hanya jika diminta. Inspeksi dan catatan tidak berubah. Pada layar yang sempit, tombol ini hanya berupa ikon.

![Ekspor gambar](img/w-export.jpg "small")

### Cara menginspeksi

1. Pastikan **nomor part dan sisi** di bagian atas sesuai dengan part.
2. Pastikan **nomor karyawan** sudah diisi.
3. Letakkan part di jig.
4. Tekan **tombol inspeksi PLC** (atau tombol **Inspeksi** di layar).
5. Tunggu sampai "Menginspeksi…" hilang. Jangan memindahkan part.
6. Baca keputusannya.
   - **OK** (hijau): part bagus. Lanjutkan ke part berikutnya.
   - **NG** (merah): part cacat. Sisihkan. Alasannya ditampilkan di bawah keputusan. Sel merah di tabel pitch adalah pitch yang di luar toleransi.
   - **RECHECK** (oranye): AI tidak yakin. Letakkan part kembali dan inspeksi lagi.
7. Jika muncul perintah ikat atau kemas, lakukan pekerjaannya, lalu tekan **OK** (lihat "Perintah ikat dan kemas" di bawah).

> [!TIP] Berapa lama hasil ditampilkan
> Setelah inspeksi, gambar menampilkan "Hasil" selama beberapa detik, lalu otomatis kembali ke "Live". Keputusan dan nilai pitch tetap ditampilkan sampai inspeksi berikutnya. Anda dapat mengganti "Hasil / Live" secara manual kapan saja.

> [!NOTE] Timer inspeksi (hanya pada part yang diaktifkan)
> Bar dan angka di atas gambar adalah sisa waktu untuk satu part. Keduanya dimulai lagi pada setiap hasil. Setelah 0, warnanya menjadi **merah** dan menampilkan waktu yang terlewat, mis. "−3.2 s". Timer berhenti sementara saat inspeksi berjalan dan sampai Anda menekan **OK** pada perintah ikat atau kemas. Inspeksi tetap bisa dilakukan setelah waktu habis, dan keputusan tidak berubah.

> [!NOTE] Jika muncul pertanyaan di kiri bawah layar (hanya di PC yang fiturnya dihidupkan engineer)
> Agen AI dapat bertanya, misalnya "Ganti part ke …. Apakah benar?". Tekan **Ya** hanya jika benar. Jika ragu, tekan **Tidak** atau tunggu saja (hilang setelah 20 detik dan tidak ada yang berubah).

### Beberapa part dengan satu kali tekan {#inspection-layout}

Jika Anda memilih **tata letak inspeksi** di layar Pilih part, beberapa part diinspeksi dengan satu kali tekan.

![Menginspeksi beberapa part](img/w-inspection-layout.jpg)

- **P1, P2 …** adalah tempat part diletakkan. Setiap tempat punya keputusan sendiri: bingkai hijau = OK, bingkai merah = NG, bingkai oranye = RECHECK. Ambil hanya part di tempat yang NG. Letakkan ulang part RECHECK lalu inspeksi lagi.
- Keputusan besar berlaku untuk semuanya. Satu part NG membuatnya NG.
- **Kosong** berarti tidak ada part di tempat yang boleh kosong. Tidak dihitung. Jika part tidak ada di tempat lain, hasilnya NG.
- Setiap part dihitung satu per satu. Jika nomor part berbeda, masing-masing punya jumlah, PPMS, dan tombol **Koreksi** (memperbaiki atau mereset jumlah).
- Tekan gambar suatu tempat (pada "Hasil") untuk memperbesarnya.

### Keputusan

| Keputusan | Warna | Arti | Yang harus dilakukan |
|---|---|---|---|
| OK | hijau | Part bagus | Part berikutnya |
| NG | merah | Part cacat | Sisihkan part; baca alasannya |
| RECHECK | oranye | AI tidak dapat memutuskan | Letakkan part kembali dan inspeksi lagi |

- **RECHECK** bukan NG: tidak dihitung sebagai NG maupun OK, tetapi dihitung tersendiri (beberapa layar menyebutnya "Periksa ulang").
- Pada gambar hasil, hal-hal yang tidak diyakini AI diberi bingkai putus-putus oranye.

### Alasan NG utama {#ng-reasons}

| Tampilan | Arti |
|---|---|
| Part tidak terdeteksi | Part atau ujungnya tidak ditemukan (periksa cara peletakannya) |
| Klip tidak terdeteksi | Tidak satu pun klip ditemukan |
| Jumlah klip salah | Jumlah klip tidak sesuai |
| Warna / urutan klip salah | Ada klip dengan warna, jenis, atau urutan yang salah |
| Warna marking salah | Marking memiliki warna yang salah |
| Arah lubang udara salah | Lubang udara menghadap ke arah yang salah |
| Pitch klip di luar toleransi | Ada jarak antarklip yang di luar toleransi |
| Klip setengah masuk | Ada klip yang tidak masuk sepenuhnya |
| Marking katabu tidak terdeteksi | Marking katabu tidak ditemukan |
| Klip katabu terbalik | Klip katabu menghadap ke arah yang salah |
| Langkah inspeksi gagal | Perangkat lunak mengalami masalah (panggil engineer jika terulang) |

### Tabel pitch

- **Spesifikasi (mm)**: nilai pada gambar teknik.
- **Toleransi (±mm)**: selisih yang diizinkan.
- **Terukur (mm)**: nilai yang diukur sekarang. Hijau jika di dalam toleransi, **sel merah** jika di luar. "—" sebelum inspeksi pertama.

### Penghitung, nomor karyawan, dan PPMS

![Penghitung dan nomor karyawan](img/w-inspection-bottom.jpg)

1. Tombol **Inspeksi**: sama dengan tombol inspeksi PLC.
2. **+1 / +10 / −1 / −10**: mengoreksi jumlah saat ini secara manual. Gunakan hanya untuk memperbaiki kesalahan hitung.
3. **Reset jumlah**: mengatur jumlah saat ini menjadi 0 (saat Anda memulai lot atau kotak baru).
4. **No. karyawan / PPMS**: disimpan saat Anda menekan Enter atau mengklik di tempat lain.

- **Jumlah saat ini** adalah jumlah pada lot saat ini. Jumlah ini tetap tersimpan, bahkan saat berganti hari atau saat AIKENSA dimulai ulang, sampai Anda meresetnya.
- **Hari ini** di kanan atas adalah total hari ini.
- Jumlah yang diubah secara manual dicatat sebagai perubahan manual, tidak pernah sebagai inspeksi.
- Nomor karyawan digunakan bersama oleh layar inspeksi dan layar pemeriksaan harian; PPMS hanya digunakan di layar inspeksi. Keduanya tetap tersimpan setelah dimulai ulang.

### Reset jumlah saat ini

![Dialog reset](img/w-reset.jpg "small")

1. Tekan **Reset jumlah**.
2. Saat muncul "Reset jumlah saat ini ke 0? (Jumlah hari ini tetap.)", tekan **Reset jumlah**.

### Jika nomor karyawan kosong

![Nomor karyawan belum diisi](img/w-no-inspector.jpg)

Jika Anda menekan tombol inspeksi saat nomor karyawan kosong, tidak ada yang diinspeksi dan muncul pemberitahuan kuning (1). Kolom nomor karyawan (2) diberi bingkai merah. Masukkan nomor karyawan Anda lalu tekan tombol inspeksi lagi.

### Jika tombol inspeksi ditolak

Jika penekanan tombol ditolak, alasannya ditampilkan di bagian atas layar. Penekanan tersebut tidak diingat: perbaiki penyebabnya lalu tekan lagi.

| Tampilan | Yang harus dilakukan |
|---|---|
| Inspeksi sedang berjalan. Tekan lagi setelah selesai. | Tunggu inspeksi sebelumnya selesai |
| Pilih part terlebih dahulu | Pilih part di layar Pilih part |
| No. karyawan belum diisi. … | Masukkan nomor karyawan |
| Lakukan pemeriksaan harian dulu. … | Lakukan pemeriksaan harian |
| PLC tidak mengizinkan inspeksi sekarang, … | Mesin (PLC) menahan inspeksi. Periksa mesin dan I/O di header. Panggil engineer jika berlanjut |
| Part yang diminta PLC tidak bisa dipilih. … | Pilih part lagi di layar Pilih part |
| Tata letak inspeksi ini tidak bisa dipakai. … / Part ini masih draf. … | Pilih part lain, atau panggil engineer |
| Tidak dapat menginspeksi: … (merah) | Masalah kamera atau sejenisnya. Tidak ada yang dicatat dan jumlah tidak berubah. Panggil engineer jika terulang |

### Perintah ikat dan kemas

Setelah sejumlah part OK tertentu, sebuah perintah muncul di tengah layar disertai suara.

- **Ikat** (biru): "n part: ikat part-part ini." → ikat part-part tersebut.
- **Kemas** (merah): "n part: masukkan ke dalam kotak." → masukkan part ke dalam kotak.

Tekan **OK** setelah pekerjaan selesai. Perintah hanya menghitung part OK. Untuk beberapa part, jumlah saat ini otomatis kembali ke 0 setelah pengemasan.

## Hasil {#results}

Inspeksi yang tersimpan di PC ini, dari yang terbaru. Daftar dimuat ulang setiap 10 detik.

![Layar hasil](img/w-results.jpg)

1. **Filter**: periode (Dari, Sampai, Hari ini, Kemarin, 7 hari, Semua), part, keputusan (Semua / OK / NG / Periksa ulang), dan pencarian (nomor part, inspektor, PPMS).
2. **Unduh CSV**: menyimpan file CSV sesuai filter saat ini, yang dapat dibuka di Excel.
3. **Daftar**: waktu, part, keputusan, alasan, inspektor, PPMS, pitch, dan waktu AI. Pitch NG ditampilkan merah dan tebal. Tata letak inspeksi memberi satu baris per part, dengan tempatnya (P1, P2 …) di samping part.

- **Tampilkan lagi** di bagian bawah menampilkan 100 hasil yang lebih lama setiap kali ditekan.
- Angka "NG" di atas daftar termasuk hasil RECHECK.

### Detail hasil

Tekan sebuah baris untuk membuka detailnya.

![Detail hasil](img/w-results-detail.jpg)

- Keputusan, alasan, waktu, inspektor, dan PPMS
- **Gambar hasil**
- **Buka gambar mentah (nama)**: gambar kamera sebelum dinilai
- **Tabel pitch**: posisi, spesifikasi, dan nilai terukur (OK hijau, NG merah)

> [!NOTE] Jika gambar tidak ada
> Gambar dihapus otomatis setelah sejumlah hari tertentu (biasanya 30). Setelah itu ditampilkan "Gambar dihapus". Hasilnya sendiri (keputusan dan pengukuran) tidak pernah dihapus.

## Dasbor {#dashboard}

Angka produksi hari ini dalam satu layar. Layar ini hanya menampilkan informasi: tidak ada yang berubah saat Anda menggunakannya.

![Dasbor](img/w-dashboard.jpg)

1. **Part yang diinspeksi**: part saat ini, statusnya (Berjalan / Berhenti), waktu sejak inspeksi terakhir, inspektor / PPMS, serta jumlah OK, NG, dan RECHECK pada lot tersebut.
2. **Inspeksi**: total hari ini, dibagi menjadi OK / NG / RECHECK.
3. **Tingkat NG**: NG ÷ inspeksi (%). RECHECK tidak dihitung sebagai NG. Angka hari sebelumnya juga ditampilkan.
4. **Output**: inspeksi per jam (pcs/jam) dan jumlah dalam satu jam terakhir. Di sebelah kirinya ada **Waktu operasi**, di sebelah kanannya **Waktu siklus** (waktu per part).
5. **Inspeksi per jam**: batang OK (hijau), NG (merah), dan RECHECK (oranye) per jam. Jam tanpa batang berarti mesin berhenti.
6. **Alasan NG**: alasan NG yang paling sering muncul hari ini, beserta jumlahnya.

- **<** dan **>** di kanan atas menampilkan hari-hari sebelumnya. **Hari ini** kembali ke hari ini.
- **Waktu operasi** tidak memasukkan setiap jeda 10 menit atau lebih (dapat diatur) di antara dua inspeksi: jeda seperti itu dihitung sebagai berhenti.

![Bagian bawah dasbor](img/w-dashboard-health.jpg)

1. **Per part**: OK, NG, RECHECK, yield, waktu operasi, output, waktu siklus, dan rentang waktu per part.
2. **Kejadian terbaru**: aktivitas perangkat lunak (mulai, kamera, hasil, pembaruan model AI …).

Baris paling bawah menunjukkan kondisi PC:

| Tampilan | Arti |
|---|---|
| Pemeriksaan harian selesai / Pemeriksaan harian belum dilakukan | Apakah pemeriksaan harian hari ini sudah dilakukan ("belum dilakukan" berwarna merah) |
| Kamera 2/2 berjalan | Berapa kamera yang berjalan |
| PLC terhubung / PLC tidak terhubung | Koneksi ke tombol inspeksi (PLC) |
| MySQL belum terkirim n | Hasil yang belum dikirim ke server pusat |
| n pcs lagi sampai pengemasan berikutnya | Jumlah part sampai perintah kemas berikutnya |

## Asisten Ai-chan {#assistant}

**Ai-chan** (あい-ちゃん) adalah gadis dengan satu mata besar. Ia melayang di layar PC yang asistennya sudah diaktifkan engineer. AI menjawab pertanyaan yang Anda ketik.

![Jendela percakapan: ① tempat menulis pertanyaan ② kirim ③ pikir lebih lama](img/w-assistant.jpg "small")

1. Tekan Ai-chan, atau **Tanya Ai-chan** di bawah menu kiri. Percakapan terbuka di sebuah jendela. Tarik bagian atasnya untuk memindahkan, dan sudut kanan bawahnya untuk mengubah ukuran.
2. Ketik pertanyaan lalu tekan **Enter** (atau **Kirim**). Asisten menjawab dalam bahasa layar: Jepang, Inggris, atau Indonesia.
3. "Data yang dilihat" di bawah jawaban berarti asisten mencari di catatan PC ini. Kadang muncul tombol untuk membuka layar.

Yang bisa ditanyakan: cara pemeriksaan harian dan inspeksi, arti kata, jumlah part yang diinspeksi hari ini, alasan NG, dan apa yang harus dilakukan jika ada masalah. Pertanyaan boleh melanjutkan yang sebelumnya ("Kalau kemarin?"), dan obrolan ringan juga boleh.

- Ai-chan mencari tempat kosong dan bergerak. Jika mengganggu, tarik Ai-chan ke tempat lain, atau hentikan dengan tombol pin di jendela percakapan. Saat inspeksi, ia menutup mata dan tidak bergerak.
- Saat AIKENSA mulai, Ai-chan tidur di kiri, lalu bangun dan terbang ke sana kemari. Sesekali ia ganti baju, menari, atau melambai. Pada hari seperti Tahun Baru atau Natal ia memakai baju hari itu. Jika tidak ada yang menyentuh PC untuk beberapa waktu, ia kembali ke kiri dan tidur; menggerakkan mouse membangunkannya.
- **Memberi perintah** (hanya di PC yang diizinkan engineer): "Mulai inspeksi", "Ganti part ke …", "Mulai pemeriksaan harian", "Ubah nomor karyawan menjadi …". Muncul pertanyaan **Ya / Tidak**. Periksa isinya; hanya dijalankan jika Anda menekan **Ya**, dan batal setelah 20 detik. Di PC lain, Ai-chan hanya menjelaskan tombol mana yang ditekan.
- **Bicara** (hanya di PC yang suaranya sudah dipasang engineer): tekan mikrofon di samping Ai-chan, atau di samping **Tanya Ai-chan**; warnanya menjadi hijau. **Panggil dulu "Ai-chan"**, lalu bicara ("Ai-chan, berapa part yang diinspeksi hari ini?"). Jika hanya dipanggil namanya, ia menjawab "Ya, ada yang bisa saya bantu?" dan menunggu pertanyaan Anda. Pertanyaan Ya / Tidak juga bisa dijawab dengan suara. Tekan mikrofon lagi untuk berhenti. Ucapan tanpa namanya tidak dijawab dan tidak disimpan. (Suara bahasa Jepang: VOICEVOX:春日部つむぎ / VOICEVOX:ずんだもん)
- **Jawaban dibacakan** (hanya di PC yang ada suaranya): jawaban pertanyaan tertulis juga terdengar dari speaker. Mikrofon tidak diperlukan. Tombol speaker di atas jendela mematikannya. Bahasanya sama dengan bahasa layar.
- **Pikir lebih lama** membuat jawaban beberapa detik lebih lambat, tetapi lebih baik untuk pertanyaan sulit.
- Saat inspeksi dimulai, asisten berhenti, juga di tengah jawaban, lalu melanjutkan setelah inspeksi selesai.
- Untuk pertanyaan tentang menambah part, toleransi, kamera, atau kalibrasi, asisten menyarankan menghubungi engineer.

![Saat memberi perintah: periksa isinya, lalu tekan ① Ya](img/w-assistant-order.jpg "small")

![Bicara: ① mikrofon (hijau = sedang mendengarkan). Pertanyaan dan jawaban muncul di sampingnya](img/w-assistant-talk.jpg "small")

> [!IMPORTANT] AI bisa salah
> OK / NG / RECHECK di layar inspeksi selalu keputusan yang benar. Jika jawaban terasa salah, tanyakan kepada engineer.

## Pemecahan masalah {#trouble}

### Muncul pesan merah "Masalah kamera — inspeksi tidak dapat dilakukan"

Saat kamera bermasalah, pemberitahuan merah muncul di bagian atas setiap layar. Pemberitahuan itu menjelaskan jenis masalahnya dan langkah-langkah yang harus dilakukan.

- **Terputus**: biasanya tersambung kembali dengan sendirinya. Tunggu beberapa detik. Jika tidak, cabut kabel USB kamera, colokkan lagi, dan tunggu sekitar 10 detik.
- **Tidak ditemukan / tidak ada kamera terdeteksi**: periksa kabel USB (port USB3 biru) dan lampu pada kamera, lalu colokkan lagi.
- Pemberitahuan hilang dengan sendirinya saat masalah teratasi. Inspeksi tidak dapat dilakukan sampai kamera kembali normal.
- Jika tidak hilang, beri tahu engineer isi pemberitahuan tersebut (termasuk baris kecil di bagian bawah).

### "I/O: Terputus" di header / tombol inspeksi tidak berfungsi

- Coba tombol **Inspeksi** di layar.
- Periksa daya dan kabel LAN PLC. AIKENSA menyambung kembali dengan sendirinya (setidaknya setiap 30 detik).
- Jika tidak kembali normal, panggil engineer.

### "Server: Terputus" di header

- AIKENSA itu sendiri mungkin telah berhenti. Pastikan jendela hitam tidak ditutup.
- Klik dua kali lagi ikon AIKENSA di Desktop.
- Jika tidak kembali normal, panggil engineer.

### "Layar ini mengalami error"

Tekan **Muat ulang**. Jika terus terjadi, foto teks tersebut dan kirimkan ke engineer.

### Pesan oranye "PC ini tidak memiliki part" atau "Beri nama stasiun untuk PC ini"

Ini harus ditangani oleh engineer. Panggil engineer.

### NG terus muncul {#ng-repeats}

- Periksa cara peletakan part (benar dan sepenuhnya di jig).
- Pastikan nomor part dan sisi (LH / RH) sesuai dengan part.
- Pastikan tidak ada benda (tangan, alat) di jig atau di depan kamera.
- Jika NG yang sama terus muncul, panggil engineer.
