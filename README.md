# SOBAT DINKES – Asisten Informasi Masyarakat Kabupaten Deli Serdang

Aplikasi web chatbot AI berbasis **RAG (Retrieval-Augmented Generation)** untuk pelayanan informasi masyarakat Pemerintah Kabupaten Deli Serdang, dilengkapi **Dashboard Administrator**, **Manajemen Database Regulasi (PDF & Word)**, serta **Rekapitulasi & Ekspor Otomatis ke Microsoft Excel (.xlsx)**.

## Fitur Utama
1. **Chatbot Masyarakat (`/`)**:
   - Desain biru-putih modern & responsif (desktop dan smartphone).
   - Menjawab berdasarkan dokumen resmi terverifikasi (mengutamakan dokumen di folder `Referensi/`).
   - Anti-halusinasi: menyertakan nama peraturan, nomor, tahun, pasal/halaman, status keberlakuan, serta OPD terkait. Jika tidak ditemukan, memberikan jawaban standar resmi dan menandai pertanyaan untuk tindak lanjut.
   - Perlindungan privasi: tidak meminta NIK/KK dan menyamarkan otomatis angka 16 digit.
2. **Dashboard Administrator (`/admin`)**:
   - Statistik KPI (total, hari ini, bulan ini, belum terjawab, perlu verifikasi, perlu diteruskan ke OPD).
   - Grafik tren & kategori pertanyaan, pencarian & filter lengkap, serta verifikasi petugas.
   - Manajemen Regulasi: unggah PDF/Word, ubah status (`Berlaku`, `Diubah`, `Dicabut`, `Tidak Berlaku`), verifikasi, dan nonaktifkan dokumen.
   - Ganti logo resmi header, audit log aktivitas admin, dan kebijakan retensi data.
3. **Ekspor Excel Otomatis (`.xlsx`)**:
   - 15 kolom standar sesuai ketentuan, auto-filter, lebar kolom rapi, dan sheet **Ringkasan & Grafik** otomatis.

## Cara Menjalankan
1. Salin `.env.example` menjadi `.env` dan sesuaikan `APP_SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` (serta opsional `GEMINI_API_KEY` atau `OPENAI_API_KEY` di backend).
2. Jalankan server:
   ```powershell
   .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
3. Buka `http://localhost:8000` untuk halaman masyarakat dan `http://localhost:8000/admin` untuk dashboard admin.
