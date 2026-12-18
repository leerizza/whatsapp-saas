# WhatsApp SaaS UI/UX roadmap: brief

| Field | Value |
|---|---|
| Status | BRIEF SAVED, NOT STARTED. Neither the audit nor the roadmap it asks for has been done. No code has changed. |
| Received | 18 December 2026, from the owner |
| Related | `docs/ROADMAP.md` Sprint 2b (UI foundation) |
| Next step | The owner says when to start the audit (section 12 of the brief). Application code waits for a further approval. |

## Points to resolve during the audit
The brief differs from approved documents in places. Per `CLAUDE.md`, each conflict gets a documented proposal, not a silent choice:
- **Campaign lifecycle (brief §9):** the PRD and TDD already define DRAFT, VALIDATING, READY, SCHEDULED, RUNNING, PAUSED, CANCELLED, FAILED, COMPLETED and COMPLETED_WITH_ERRORS. Pending Approval and Approved are new.
- **Maker, checker and approver (brief §8):** not in the PRD. The current roles are Owner, Admin, Operator and Viewer. This needs a PRD, ERD and contract change.
- **Navigation (brief §5):** the PRD sidebar differs, and billing (Penagihan) belongs to Phase 2, which is not authorized.
- **Palette and typography (brief §2):** to be applied as tokens under D22, and checked against the colors already in use.

## The brief (verbatim)

# WhatsApp SaaS — UI/UX Redesign & Campaign Management Roadmap

Bertindak sebagai Senior Product Designer, UX Architect, dan Senior Software Engineer.

Pelajari terlebih dahulu seluruh repository WhatsApp SaaS yang sedang dikembangkan, termasuk arsitektur frontend, backend, database, autentikasi, multi-tenancy, integrasi WhatsApp Cloud API, serta fitur yang sudah tersedia.

Tujuan produk ini adalah menjadi platform alternatif bagi MaxChat dan WatZap/Pingmoji, dengan identitas, pengalaman pengguna, dan keunggulan produk sendiri. Jangan menyalin antarmuka kompetitor.

## 1. Design Direction

Gunakan pendekatan Modern Enterprise SaaS dengan karakter:

- Profesional dan minimalis.
- Premium tanpa ornamen berlebihan.
- Mudah digunakan oleh UMKM maupun perusahaan besar.
- Efisien untuk aktivitas operasional sehari-hari.
- Konsisten, responsif, dan aksesibel.
- Desktop-first dengan adaptasi mobile yang baik.

Referensi prinsip desain:
- Linear: navigasi dan hierarki visual.
- Stripe: penyajian data dan informasi bisnis.
- Intercom: pengelolaan percakapan.
- Attio: pengelolaan kontak dan data pelanggan.

Ambil prinsip desainnya, bukan menyalin visualnya.

## 2. Design System

Gunakan palet awal berikut sebagai referensi, lalu sesuaikan dengan identitas merek yang sudah tersedia:

- Primary: #172A24
- Accent: #287D60
- Background: #F7F8F7
- Surface: #FFFFFF
- Text: #252B29
- Typography: Inter atau Geist
- Border radius: 6–8 px
- Icons: Lucide

Gunakan design tokens dan reusable components. Hindari hardcoded styling yang tersebar di berbagai halaman.

## 3. Strict Anti-AI Slop Guidelines

Hindari:

- Gradien dekoratif.
- Glassmorphism.
- Emoji sebagai ikon navigasi.
- Penggunaan badge tanpa fungsi.
- Card untuk setiap kelompok informasi.
- Rounded corners yang berlebihan.
- Heading berukuran terlalu besar.
- Ilustrasi dekoratif yang tidak relevan.
- Animasi yang menghambat aktivitas operasional.
- Dashboard generik dengan statistik yang tidak berguna.
- Teks promosi dan explanatory copy yang berlebihan.

Setiap komponen harus memiliki alasan fungsional dan membantu pengguna menyelesaikan pekerjaannya.

## 4. UX Writing & Localization

Gunakan bahasa Indonesia yang alami, profesional, ringkas, dan sesuai kaidah KBBI serta EYD.

Hindari calque, terjemahan harfiah dari bahasa Inggris, dan gaya copywriting generatif.

Contoh:

- “Belum ada data”, bukan “Tidak ada data untuk ditampilkan saat ini”.
- “Kontak dihapus”, bukan “Berhasil melakukan penghapusan kontak”.
- “Buat kampanye”, bukan “Mulai perjalanan kampanye Anda”.
- “Pratinjau pesan”, bukan “Lihat bagaimana pesan Anda akan terlihat”.

Terapkan konsistensi istilah di seluruh aplikasi. Pertahankan istilah teknis bahasa Inggris apabila lebih mudah dipahami pengguna.

## 5. Information Architecture

Evaluasi struktur navigasi berikut berdasarkan fitur aktual:

**Workspace**
- Ringkasan
- Kotak Masuk
- Kontak
- Kampanye
- Template Pesan
- Otomatisasi
- Analitik

**Administrasi**
- Integrasi
- Pengguna dan Hak Akses
- Penagihan
- Pengaturan

Jangan menambahkan menu yang belum memiliki fungsi tanpa menempatkannya secara jelas dalam roadmap.

## 6. Campaign Creation Workflow

Rancang pembuatan kampanye sebagai alur bertahap:

1. Informasi kampanye.
2. Pemilihan penerima.
3. Pemilihan template dan pemetaan variabel.
4. Pratinjau dan validasi.
5. Persetujuan, bila diperlukan.
6. Pengiriman langsung atau terjadwal.
7. Pemantauan hasil pengiriman.

Pengguna harus dapat kembali ke tahap sebelumnya tanpa kehilangan input.

## 7. Campaign Preview — Mandatory Feature

Sebelum kampanye dikirim, pengguna wajib mendapatkan halaman review yang menampilkan:

### Campaign Summary
- Nama kampanye.
- Nomor WhatsApp pengirim.
- Template pesan.
- Kategori template.
- Status persetujuan template.
- Jadwal pengiriman.
- Estimasi biaya jika data harga tersedia dan dapat dihitung secara valid.

### Recipient Validation
- Total penerima.
- Jumlah penerima yang valid.
- Nomor tidak valid.
- Nomor duplikat.
- Kontak yang memilih berhenti menerima pesan.
- Kontak tanpa persetujuan komunikasi yang diperlukan.
- Alasan setiap kontak dikecualikan.

### Interactive WhatsApp Preview
- Tampilan representatif pesan WhatsApp yang akan diterima pelanggan.
- Pemilihan contoh penerima.
- Rendering variabel berdasarkan data penerima sebenarnya.
- Dukungan header, body, footer, gambar, dokumen, dan tombol sesuai jenis template yang didukung.
- Penanda variabel yang belum terisi.
- Pesan kesalahan apabila pemetaan variabel tidak valid.

Preview harus menggunakan mekanisme pemrosesan template yang konsisten dengan mekanisme pengiriman backend agar hasil pratinjau tidak berbeda dengan pesan aktual.

### Test Message
Sediakan fitur pengiriman uji coba ke nomor internal yang diotorisasi.

Pengiriman uji coba tidak boleh memicu pengiriman ke seluruh penerima kampanye.

### Final Confirmation
Tombol pengiriman hanya boleh aktif setelah:

- Validasi template berhasil.
- Validasi penerima berhasil.
- Variabel wajib telah terisi.
- Pengguna mengonfirmasi kesiapan kampanye.
- Persetujuan internal terpenuhi jika mekanisme approval diaktifkan.

Validasi juga wajib dilakukan di backend, bukan hanya di frontend.

## 8. Enterprise Maker–Checker

Rencanakan fitur approval yang dapat diaktifkan per organisasi:

- Maker membuat kampanye.
- Checker memeriksa kampanye.
- Approver menyetujui atau menolak kampanye.
- Kampanye yang belum disetujui tidak dapat dikirim.
- Perubahan material pada kampanye setelah persetujuan wajib memicu persetujuan ulang.

Sediakan audit trail untuk seluruh aktivitas tersebut.

## 9. Campaign Lifecycle

Gunakan lifecycle yang jelas dan konsisten antara frontend, backend, dan database:

- Draft
- Pending Approval
- Approved
- Scheduled
- Processing
- Completed
- Partially Failed
- Failed
- Cancelled

Evaluasi lifecycle ini terhadap state machine yang sudah tersedia agar tidak terjadi konflik.

## 10. Reliability & Security

Rencanakan mekanisme:

- Idempotency untuk mencegah pengiriman ganda.
- Queue dan background worker.
- Retry dengan batas yang jelas.
- Webhook status pengiriman.
- Rate limiting.
- Tenant isolation.
- Role-based access control.
- Audit logging.
- Validasi persetujuan komunikasi pelanggan.
- Perlindungan terhadap perubahan data kampanye setelah approval.

Jangan membuat asumsi mengenai kemampuan atau izin WhatsApp Cloud API yang belum diverifikasi.

## 11. Implementation Constraints

- Jangan membangun ulang aplikasi dari awal.
- Jangan menghapus fitur yang sudah berfungsi.
- Jangan mengubah API contract tanpa analisis dampak.
- Jangan mengganti framework tanpa alasan teknis yang kuat.
- Jangan merusak multi-tenancy maupun autentikasi.
- Jangan melakukan perubahan production database.
- Pertahankan integrasi WhatsApp Cloud API resmi.
- Gunakan komponen yang sudah ada jika masih layak digunakan.

## 12. Roadmap Deliverables

Untuk tahap ini, **jangan langsung melakukan implementasi**.

Lakukan audit repository dan dokumentasikan hasilnya terlebih dahulu.

Temukan direktori roadmap yang sudah digunakan dalam repository. Jika belum tersedia, buat:

`docs/roadmaps/WHATSAPP_SAAS_UI_UX_ROADMAP.md`

Dokumen harus memuat:

1. Current State Assessment.
2. UI/UX Audit.
3. Design System Specification.
4. Target Information Architecture.
5. Campaign Preview Specification.
6. Campaign Approval Specification.
7. Technical Gap Analysis.
8. Implementation Phases.
9. Dependencies.
10. Security and Compliance Considerations.
11. Acceptance Criteria.
12. Testing Strategy.
13. Definition of Done.

Tandai setiap pekerjaan dengan status dan prioritas P0, P1, atau P2.

Pisahkan secara tegas fitur yang sudah tersedia, fitur yang perlu diperbaiki, dan fitur yang belum dikembangkan.

Setelah roadmap selesai, tampilkan ringkasan temuan, rekomendasi urutan pengerjaan, dan daftar file yang dibuat atau diperbarui.

Tunggu persetujuan sebelum memulai perubahan kode aplikasi.
