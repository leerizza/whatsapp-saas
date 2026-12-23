# WhatsApp SaaS UI/UX roadmap: brief

| Field | Value |
|---|---|
| Status | AUDIT DONE, 18 December 2026. The roadmap section 12 asks for is below. No application code has changed. |
| Received | 18 December 2026, from the owner |
| Audited at | `main` = `e7f3e65`, after Sprint 2 closed |
| Related | `docs/ROADMAP.md` Sprint 2b (UI foundation) |
| Additions | 22 December 2026, from a second audit on `e7f3e65` with screenshots: section 2.1, the import page, approval rules, the test-message note, the lifecycle alternative, D22 status. Marked "(22 Dec)" where they appear |
| Next step | The owner approves the phases in section 8, and the decisions it names, before any application code changes. |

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

---

# Audit and roadmap

This is the answer to section 12 of the brief. It is documentation only: no application code
changed. Every status below is one of **Ada** (exists and works), **Perlu diperbaiki** (exists
but falls short of the brief) or **Belum ada** (not built), with a priority of P0, P1 or P2.

Facts were read from the repository on 18 December 2026 at `main` = `e7f3e65`, not from memory.

## 1. Current State Assessment

| Layer | What is there |
|---|---|
| Frontend | React 19 + Vite 8 + TypeScript 5.9, Tailwind 4, TanStack Query 5, react-router 8, openapi-fetch against generated types. 7 routed pages, 3 component files, tokens in `src/index.css` |
| Backend | FastAPI 0.168 + SQLAlchemy Core + psycopg 3 on PostgreSQL 17, Alembic migrations 0001–0005, outbox worker as its own Compose service |
| Auth and tenancy | Supabase Auth with ES256, membership checked per request, forced RLS on every application table, composite tenant foreign keys |
| Provider | Adapter contract with MOCK (default, offline) and META_TEST behind a server gate; signed webhook intake with dedup and quarantine |
| Contract | OpenAPI 3.1 v1.3.3, 79 operations, 63 schemas; **47 implemented**, 32 not yet |
| Tests on `main` | 134 unit, 169 integration, 24 component, 5 Playwright, all green; `make scan` clean |

### Operations still unimplemented, by area

| Area | Count | Sprint that owns them |
|---|---|---|
| `campaigns` | 13 | 3 |
| `conversations` (inbox) | 5 | 4 |
| `analytics` | 3 | 4 |
| `reports` | 2 | 4 |
| `automation` | 3 | 5 |
| `contacts` (reconcile, deletion request) | 4 | 5 |
| `usage` | 1 | 3 or 4 |
| `audit-logs` | 1 | 5 |

### Pages that exist today

| Route | Purpose | Roles that see data |
|---|---|---|
| `/login`, `/register`, `/forgot-password`, `/reset-password` | Sign in and recovery | public |
| `/workspaces` | Workspace chooser, create, pending invitations | any member |
| `/contacts` | Filtered contact table, create and edit, consent, opt-out, groups and membership | owner, admin, operator |
| `/templates` | Template list, draft editor, submit, archive, sync | owner, admin, operator |
| `/integrations` | WhatsApp account list, connect, validate, disconnect | owner, admin, operator |
| `/settings` | Workspace, members, invitations | owner, admin |
| `/contacts/import` | **Missing (22 Dec).** The five import operations of PR #24 are implemented and tested, but no page calls them; `UI_UX_GUIDELINES` lists this route with file, mapping, preview, confirm and result steps | — |

## 2. UI/UX Audit

Measured against the brief, not against taste.

| Finding | Status | Priority | Detail |
|---|---|---|---|
| No design tokens for spacing, radius, shadow or type scale | Perlu diperbaiki | **P0** | `index.css` defines colour tokens only. Spacing, radius and type come from Tailwind utilities chosen per page, so two pages can disagree |
| No app shell | Perlu diperbaiki | **P0** | `AppLayout` is a sidebar of five text links plus two buttons. There is no header, no workspace switcher and no page-title region; the workspace is chosen on a separate page and remembered in `localStorage` |
| Navigation covers 5 of the brief's 11 entries | Perlu diperbaiki | **P0** | Missing: Ringkasan, Kotak Masuk, Kampanye, Otomatisasi, Analitik, Pengguna dan Hak Akses, Penagihan. Most have no backend yet, so they must not appear as dead links |
| No shared data-table component with filters | Perlu diperbaiki | **P0** | `components/table.tsx` is markup only. Contacts implements its own filter bar; templates has none. A third page would copy one of them |
| No shared empty, loading or error states | Perlu diperbaiki | **P0** | Each page writes its own `<p role="status">Memuat…</p>`. The wording already drifts between pages |
| No status badge | Perlu diperbaiki | P1 | Status is coloured text through per-feature maps (`ACCOUNT_STATUS`, `CONSENT_STATUS`, `TEMPLATE_STATUS`). The three maps have the same shape and should be one component with one token set |
| Buttons have three variants and no size or icon support | Perlu diperbaiki | P1 | Lucide is installed but used for one close icon only |
| Form field is input-only | Perlu diperbaiki | P1 | Textarea markup is written inline in the template form; select is separate; there is no field-level error slot, so errors are shown by one `Status` line per form |
| Typography is the system sans at 14 px | Perlu diperbaiki | P1 | The brief asks for Inter or Geist. No webfont is loaded today |
| Light and dark both work and are checked by Playwright at 360, 768 and 1440 px | Ada | — | Keep this. The contrast evidence in `PROGRESS.md` belongs to the current tokens and must be re-recorded if they change |
| Accessibility is checked with axe in component and browser tests | Ada | — | Keep. Every new component inherits this gate |
| Indonesian copy is already concise and non-promotional | Ada | — | Spot-checked against brief section 4; "Belum ada grup", "Kontak diputus", no "perjalanan kampanye" phrasing |
| Anti-slop rules already hold | Ada | — | No gradient, no glassmorphism, no emoji in navigation, radius is 6–8 px (`rounded-md`, `rounded-lg`), no decorative illustration |
| Card is used for every group of information | Perlu diperbaiki | P2 | The brief names this. `Card` wraps each section on contacts, templates and integrations; some of those should be plain regions with a heading |

### 2.1 Findings from screenshots (22 Dec)
Ten screens were captured at 1440×900 and 390×844 in MOCK with synthetic data (sign-in, empty and filled workspace list, settings, integrations, empty and filled contacts, consent dialog, template form, template list), with a temporary Playwright script that was deleted afterwards. The images are not committed because they contain local test addresses; they are re-taken as the "before" set in 2b.4.

| Finding | Status | Priority | Detail |
|---|---|---|---|
| No product identity | Perlu diperbaiki | **P0** | No name or mark in the sidebar or on the sign-in page; the sign-in page is a bare form on an empty page |
| Theme switch and sign-out sit in the navigation | Perlu diperbaiki | **P0** | Full-width buttons at the bottom of the sidebar; at 390 px they wrap into the row of menu links. They belong in an account menu in the header |
| Content is capped at 896 px | Perlu diperbaiki | **P0** | `max-w-4xl` leaves half a desktop screen empty while tables wrap names, dates and statuses onto two to five lines. On the template list the last action button is cut off at the table edge |
| Every row carries three or four full buttons | Perlu diperbaiki | **P0** | Contacts: Persetujuan, Ubah, Arsipkan. Templates: Lihat, Ubah, Kirim ke penyedia, Arsipkan. They dominate the table; at 390 px the action column is off-screen with no cue that the table scrolls. Proposal: one visible primary action and a "…" menu |
| Status text is a sentence | Perlu diperbaiki | P1 | "Draf, belum dikirim ke penyedia" wraps to five lines in a column. The badge should show a short label, with the detail in a tooltip or a detail line |
| Borders are heavy everywhere | Perlu diperbaiki | **P0** | The single `--line` token must reach 3:1 for inputs, so every card and table divider is drawn at that strength too. Split it: a light decorative `--line` for dividers and cards, and `--line-strong` (the 3:1 value of section 3) for inputs and focusable boundaries |
| Filters are misaligned | Perlu diperbaiki | P1 | The search hint sits under its input and pushes the other filters down |
| Forms span the full width | Perlu diperbaiki | P1 | An 830 px input for a workspace name; forms should cap at about 480 px |
| Explanatory paragraphs repeat the banner | Perlu diperbaiki | P1 | "Mode simulasi. Pengiriman template memakai penyedia tiruan…" under the heading repeats the MOCK banner |
| "Peran Anda: …" sentences in page bodies | Perlu diperbaiki | P2 | Show the role once, in the account menu; keep the sentence only where it explains why data is hidden |
| Native selects | Perlu diperbaiki | P2 | Look different per browser; acceptable for simple filters, not where an option needs a description |
| Template form has no live preview | Belum ada | P1 | Preview exists only after saving ("Lihat"). A live preview must come from the server renderer of section 5, not a second one in the browser |
| Contact details open in a dialog | Perlu diperbaiki | P2 | Consent history and actions fit a side panel that keeps the table visible |

## 3. Design System Specification

The brief's palette was checked rather than assumed. Ratios are WCAG 2.2 contrast, computed from
the hex values; a border needs 3:1 against its own surface, text needs 4.5:1.

### Light, from the brief

| Token | Value | Checked against | Ratio |
|---|---|---|---|
| `--page` | `#F7F8F7` | — | — |
| `--surface` | `#FFFFFF` | — | — |
| `--ink` | `#252B29` | surface / page | 14.42 / 13.55 |
| `--primary` | `#172A24` | white text on it | 15.07 |
| `--accent` | `#287D60` | white text on it | 5.01 |
| `--accent` as text | `#287D60` | surface / page | 5.01 / 4.70 |
| `--muted` | `#51605A` (derived) | surface / page | 6.62 / 6.22 |
| `--line` | `#7C8B84` (derived) | surface / page | 3.57 / 3.35 |
| `--line-soft` (22 Dec) | `#D9DEDB` | decorative only | 1.36; no requirement for dividers and card borders that do not identify a control |
| `--danger` | `#B91C1C` (kept) | surface | 6.47 |
| `--notice` / `--on-notice` | `#FEF3C7` / `#78350F` (kept) | on-notice on notice | 8.15 |

The brief gives no value for muted text, borders or the semantic colours. Muted and line are
derived from its hues and checked; danger and notice are kept from the current theme, which
already passes.

### Dark, derived

The brief is silent on dark, and the application ships both themes with a browser test that
checks each. The primary becomes the dark surface, which keeps the brief's hue family.

| Token | Value | Checked against | Ratio |
|---|---|---|---|
| `--page` | `#0F1714` | — | — |
| `--surface` | `#172A24` | — | — |
| `--ink` | `#E9EFEC` | surface / page | 12.94 / 15.63 |
| `--muted` | `#B2C2BB` | surface | 8.13 |
| `--line` | `#7B9389` | surface / page | 4.58 / 5.53 |
| `--accent` | `#5FD2A6` | as text on surface | 8.08 |
| `--on-accent` | `#06251A` | on accent | 8.74 |
| `--danger` | `#FCA5A5` | surface | 7.94 |
| `--notice` / `--on-notice` | `#4A2A05` / `#FDE3A7` | on-notice on notice | 10.29 |

### The rest of the system

| Area | Specification |
|---|---|
| Spacing | 4 px base: `space-1` 4, `space-2` 8, `space-3` 12, `space-4` 16, `space-6` 24, `space-8` 32. Tailwind's scale already matches; the rule is that pages use these steps only |
| Radius | `radius-sm` 6 px, `radius-md` 8 px. Nothing larger, as the brief asks |
| Type scale | 14 px body, 13 px secondary, 16 px section heading, 20 px page title, 24 px only on an empty state. Line height 1.5 for body, 1.3 for headings |
| Shadow | One elevation, for overlays only: dialogs and popovers. No shadow on cards or tables |
| Icons | Lucide, already a dependency. Icons never carry meaning alone; each has a text label or `sr-only` text |
| Font | Inter, self-hosted through `@fontsource-variable/inter`, with a system fallback stack. **Not** from a font CDN: the stack must keep working offline, and a third-party request on every page is a privacy change that is not approved |

### Decision needed from the owner

**D22 (corrected 22 Dec):** it was marked PROPOSED, but its own rule was that merging its pull request approves it, and PR #20 was merged on 17 December 2026; `DECISIONS.md` now records it as APPROVED. This sprint lands on exactly that layer: shadcn/ui is used as a
component pattern over Radix with this project's tokens, rather than through its initialiser,
which would write a second palette. D22 keeps the token table above as the single
source. Choosing the canonical initialiser instead means re-deriving and re-checking every pair.

One documentation fix: `ROADMAP.md` says "design tokens per D22", but D22 is about the component
pattern. The tokens are specified here and should be recorded as their own decision when this
plan is approved.

## 4. Target Information Architecture

The brief's navigation is adopted, with one rule from `CLAUDE.md`: a menu entry appears when the
feature behind it exists. Everything else is named here with the sprint that brings it.

| Group | Entry | Route | State | Appears when |
|---|---|---|---|---|
| Workspace | Ringkasan | `/overview` | Belum ada (P1) | Sprint 4 brings `analytics/overview` |
| Workspace | Kotak Masuk | `/inbox` | Belum ada (P1) | Sprint 4 brings `conversations` |
| Workspace | Kontak | `/contacts` | Ada | now |
| Workspace | Kampanye | `/campaigns` | Belum ada (**P0** for Sprint 3) | Sprint 3 brings `campaigns` |
| Workspace | Template Pesan | `/templates` | Ada | now |
| Workspace | Otomatisasi | `/automation` | Belum ada (P2) | Sprint 5 |
| Workspace | Analitik | `/analytics` | Belum ada (P1) | Sprint 4 |
| Administrasi | Integrasi | `/integrations` | Ada | now |
| Administrasi | Pengguna dan Hak Akses | `/settings/members` | Ada (2b.5) | now |
| Administrasi | Penagihan | — | **Not authorized** | Phase 2 only, after the policy, legal and billing review. It is not added as a disabled item either |
| Administrasi | Pengaturan | `/settings` | Ada | now |

Two structural changes belong to 2b because they are shell, not feature:

1. **Workspace switcher in the header.** Today the workspace is chosen on `/workspaces` and kept
   in `localStorage`; every page then renders "Belum ada workspace yang dipilih" if it is unset.
   The switcher makes the current workspace visible on every page and removes that dead end.
2. **Page title and action region.** Each page currently prints its own `<h1>` and scatters its
   primary action into a card. One region gives a predictable place for both.

The MOCK banner stays where it is, with the wording `UI_UX_GUIDELINES` fixes.

## 5. Campaign Preview Specification

Brief section 7 is a Sprint 3 deliverable. It is specified here so Sprint 3 builds it once.

| Part | Specification | Status |
|---|---|---|
| Campaign summary | Name, sending number, template with category and provider status, schedule, cost estimate only when a rate exists for the destination and category | Belum ada, **P0 Sprint 3** |
| Recipient validation | Totals for: recipients, valid, invalid number, duplicate, opted out, and no consent for the stated purpose, each with the reason a contact was excluded | Belum ada, **P0 Sprint 3**. The pieces exist: `suppressions`, the consent reducer in `app/core/consent.py`, and E.164 normalisation in `app/core/phone.py` |
| Interactive WhatsApp preview | A representative rendering with a chosen sample recipient, variables filled from that recipient's real data, unfilled variables marked, and an error when the mapping is invalid | Belum ada, **P0 Sprint 3** |
| One renderer | The brief requires the preview to match what is sent. The renderer must therefore be the server's, not a second one in the browser. Sprint 3 adds a preview operation to the contract that returns the rendered components for one recipient; the page shows what the server returned | Belum ada, **P0 Sprint 3**, and a contract addition |
| Test message | A send to an authorised internal number that never touches the campaign audience | Partly Ada: `make send-test` already does exactly this from a terminal, with a typed approval and an allowlist (D12). Exposing it in the UI needs an endpoint and an authorisation rule, **P1**. (22 Dec) In META_TEST this conflicts with D12, which requires the owner's typed approval at a terminal for every real send: an in-app test needs a new decision. Recommendation: MOCK-only in the UI until UAT-021 passes. A test send never changes campaign state, never reserves the campaign budget and is audited as its own message |
| Final confirmation | The send button is enabled only after template validation, recipient validation, required variables filled and an explicit confirmation; and the backend validates all of it again | Belum ada, **P0 Sprint 3**. `validate_campaign` and `confirm_campaign` are already in the contract and unimplemented |
| Wizard steps (22 Dec) | Informasi, Penerima, Template dan variabel, Pratinjau dan validasi, Persetujuan (only when the switch is on), Jadwal dan kirim; monitoring is the campaign page. Each step has its own URL, and input is saved to the server draft (`PATCH /campaigns/{id}`) on each step, so going back or reloading keeps it. A change to audience, template or mapping after validation marks the preview stale, as TDD section 6 requires | Belum ada, **P0 Sprint 3** |
| Confirmation conditions (22 Dec) | Besides the above: the preview is fresh (`preview_hash` matches the current revision), the template version is APPROVED, at least one recipient is eligible, approval is not required or granted for this revision, and the confirmation names the recipient count and the estimate. The cancel dialog keeps the approved sentence about accepted messages | Belum ada, **P0 Sprint 3** |

Header, footer, image, document and button components in the preview are supported only for the
template shapes the backend actually submits. Today that is a body component; anything else is
listed as a gap rather than drawn as if it worked.

## 6. Campaign Approval Specification

Brief section 8 asks for maker, checker and approver. The approved documents have four roles:
Owner, Admin, Operator and Viewer, and `SECURITY.md` states that an operator may run only
pre-approved campaigns while an owner or admin approves the budget.

This is a conflict, so it is a proposal rather than a silent choice.

**Proposal.** Keep the four roles. Add a per-workspace switch, `campaign_approval_required`, and
an approval record on the campaign rather than a new role system:

| Concept in the brief | Proposal |
|---|---|
| Maker | Any role allowed to create a campaign: owner, admin, operator |
| Checker | Optional second reader; recorded as a review entry, not a role |
| Approver | Owner or admin, which `SECURITY.md` already requires for budget |
| Unapproved campaign cannot be sent | `campaigns.approved_by` and `approved_at` already exist in the ERD. Dispatch refuses a campaign that needs approval and has none |
| A material change after approval requires approval again | The immutable preview version already does this for the audience and template; extend it to the approval record so a new revision clears it |
| Audit trail | `audit_logs` already records actor, action, resource and correlation id |

Rules added on 22 Dec:
- The approver cannot be the user who made the revision being approved.
- The approval references `(campaign_id, revision, preview_hash)`, so it cannot carry over to changed content. Renaming is not material; audience, template version, mapping, schedule, budget and account are.
- A rejection requires a reason, shown to the maker.
- The switch is off by default and changed by the owner only, with an audit entry.
- Start and schedule are refused by the backend, not only hidden in the page, while approval is required and missing.

What this needs before implementation: a PRD change for the switch, an ERD line for the review
entry, and a contract change for the approve and reject operations. **P1, Sprint 3**, after the
campaign engine itself works. A separate role system is **P2** and needs its own owner decision,
because it touches `SECURITY.md`'s permission matrix and every endpoint's `x-roles`.

## 7. Technical Gap Analysis

| Gap | Status | Priority | Notes |
|---|---|---|---|
| Campaign lifecycle names differ from the approved state machine | Perlu diperbaiki | **P0** | See the mapping below. The database, API and UI must use one set of values |
| No design tokens beyond colour | Perlu diperbaiki | **P0** | Section 3 specifies them |
| No shell, switcher or shared states | Perlu diperbaiki | **P0** | Section 2 |
| Campaign engine absent | Belum ada | **P0** | 13 operations, Sprint 3 |
| Inbox, analytics, reports absent | Belum ada | P1 | 10 operations, Sprint 4 |
| Automation, reconciliation, retention sweeper, audit log reader absent | Belum ada | P2 | 8 operations, Sprint 5 |
| Contact import has no page (22 Dec) | Belum ada | **P0** | The API of PR #24 is complete and tested; the page is missing. It uses the existing contract, so it fits 2b without an API change |
| Template preview supports a body component only | Perlu diperbaiki | P1 | Header, footer, buttons and media are not submitted yet either, so the preview and the submission must grow together |
| No request rate limiting | Belum ada | P1 | `DECISIONS.md` already records this as a production gate |
| Retention policy recorded, no sweeper | Belum ada | P1 | D23; Sprint 5 |
| Meta test WABA blocked | Blocked | **P0 for release** | UAT-021 stays BLOCKED; template submission and sync are proven in MOCK only |
| `make up` depends on an image registry that rate-limited CI once | Watch | P2 | It recovered on a re-run; worth a note, not a change |

### Campaign lifecycle: the brief against the approved state machine

| Brief | PRD and TDD | Proposal |
|---|---|---|
| Draft | DRAFT | same |
| Pending Approval | — | add, gated by `campaign_approval_required` |
| Approved | READY | keep READY as the stored value; label it "Disetujui" when approval is on, "Siap" when it is off |
| Scheduled | SCHEDULED | same |
| Processing | RUNNING | keep RUNNING; label "Sedang diproses" |
| Completed | COMPLETED | same |
| Partially Failed | COMPLETED_WITH_ERRORS | keep the stored value; label "Selesai sebagian" |
| Failed | FAILED | same |
| Cancelled | CANCELLED | same |
| — | VALIDATING, PAUSED | keep: both are real states the engine needs |

The stored values stay as the PRD defines them, because the ERD, the contract and the worker all
use them. The brief's names become Indonesian labels in one place in the UI. Only Pending
Approval is genuinely new, and it arrives with the approval switch.

**Alternative for the owner to weigh (22 Dec).** Instead of a new PENDING_APPROVAL state, approval could be a separate field (`approval_status`: NOT_REQUIRED, PENDING, APPROVED, REJECTED) next to an unchanged state machine, with start and schedule refused unless it is NOT_REQUIRED or APPROVED. It leaves the PRD and TDD state machine untouched and keeps "rejected" representable without a new transition; its cost is one more column to read when showing a status. Either is consistent with the rest of this document; the choice belongs with the PRD change of section 6.

## 8. Implementation Phases

Phase 2b is UI only: no API, schema or behaviour change, which is what `ROADMAP.md` already says.

| Phase | Content | Priority | Gate |
|---|---|---|---|
| **2b.1 Tokens** (done, PR #26, D24) | The token table from section 3 in `index.css`, Inter self-hosted, the type, spacing, radius and shadow scales. No component changes | **P0** | Contrast table recomputed and recorded in `PROGRESS.md`; every existing test still green |
| **2b.2 Primitives** (done, PR #27) | Button with variants, sizes and an icon slot; field with label, hint and its own error slot; select; textarea; status badge replacing the three per-feature maps; empty, loading and error states | **P0** | Component tests with axe for each; the three status maps gone |
| **2b.3 Shell** (done, PR #28) | Sidebar in the brief's two groups, header with the workspace switcher, page title and action region, MOCK banner kept | **P0** | Playwright at 360 px and desktop in both themes; keyboard path from skip link to first action |
| **2b.4 Restyle** (contacts and templates done in PR #29; the rest in review) | Auth, workspaces, contacts, templates, integrations, settings on the new primitives, including the data table with filters | **P0** | Before and after screenshots per page; no behavioural change, so no API test changes |
| **2b.5 Split** (built 23 Dec, in review) | "Pengguna dan Hak Akses" separated from `/settings`, with a table of what each role may do | P1 | Role tests unchanged |
| **2b.6 Import page** (22 Dec; done, PR #34, D26) | `/contacts/import`: file, worksheet, mapping, preview, confirm and result, with row errors | **P0** | Browser test of the whole flow in MOCK. The API gained the worksheets and their columns (D26, contract v1.4.0, migration 0006), because the page could not offer a mapping without them |
| 3 | Campaign engine, then the preview of section 5, then the approval of section 6 | P0 then P1 | Existing Sprint 3 UAT list |
| 4 | Inbox, analytics, reports, and the navigation entries they unlock | P1 | Sprint 4 UAT list |
| 5 | Automation, reconciliation, retention sweeper, audit reader | P2 | Sprint 5 UAT list |

Each 2b phase is one pull request, in that order. 2b.1 and 2b.2 are mechanical and safe; 2b.3 and
2b.4 are where regressions would appear, which is why they come after the primitives exist.

## 9. Dependencies

| Dependency | Why | Status |
|---|---|---|
| `@fontsource-variable/inter` | Self-hosted Inter, so no font CDN request and offline development keeps working | To add in 2b.1 |
| `lucide-react` | Icons | Already installed |
| `@radix-ui/react-dialog`, `clsx`, `tailwind-merge`, `class-variance-authority` | The component pattern of D22 | Already installed |
| A Radix dropdown-menu primitive for row actions and the account menu (22 Dec) | The "…" row menu and the header account menu | To add in 2b.2, version verified and pinned then |
| A Radix dropdown or popover primitive for the workspace switcher | A menu needs focus trapping and keyboard support | To evaluate in 2b.3; a native `<select>` is the fallback and needs nothing |
| Owner decisions | D22 approval; the token decision from section 3; approval for the IA that hides Penagihan until Phase 2 | Pending |

Nothing here changes the backend, the database or the contract.

## 10. Security and Compliance Considerations

| Concern | Position |
|---|---|
| Role gating | Unchanged. Pages keep asking the API and keep rendering the role notice instead of a page that cannot work. A viewer still triggers no contact request at all |
| Tenant isolation | Unchanged; the switcher only changes the `X-Workspace-ID` the page sends, and the API checks membership on every request |
| Secrets | Unchanged. No `VITE_` name gains a secret; the storage service key stays server-side and `UAT-020` keeps scanning the bundle |
| Consent copy | The reminder that importing is not consent stays on the contacts page, and the opt-out wording stays irreversible in tone |
| Unknown send wording | `UI_UX_GUIDELINES` fixes the sentence for an uncertain send; the restyle must not soften it |
| Accessibility | WCAG 2.2 AA is the target. Every token pair in section 3 is checked, colour is never the only status cue, and axe runs in both component and browser tests |
| New third-party requests | None. The font is self-hosted for this reason |

## 11. Acceptance Criteria

Phase 2b is done when all of these hold:

1. Every colour, spacing, radius, shadow and type value used by a page comes from a token; a grep
   for raw hex values in `src` outside `index.css` returns nothing.
2. The contrast table in section 3 is recomputed from the shipped tokens and recorded in
   `PROGRESS.md`, replacing the Sprint 0 evidence.
3. The three per-feature status maps are replaced by one badge component.
4. Every page renders the same empty, loading and error states from one place.
5. The shell shows the current workspace on every page and lets a member switch without going to
   `/workspaces` first.
6. No navigation entry exists for a feature that has no backend, and Penagihan is absent.
7. Playwright passes at 360, 768 and 1440 px in both themes, with no horizontal page scroll.
8. axe reports no violations on each restyled page, in component and browser tests.
9. No API request, response, schema, migration or `x-roles` value changed: `make check` shows the
   contract and generated types untouched, and the integration suite passes unchanged.
10. Copy follows brief section 4; no page gains promotional text.
11. (22 Dec) Every finding of section 2.1 marked P0 is resolved; the others are resolved or listed as deferred with a reason.
12. (22 Dec) At 360 px, row actions stay reachable without discovering a hidden horizontal scroll.
13. (22 Dec) The import flow completes file, mapping, preview and commit in MOCK and shows row errors.

## 12. Testing Strategy

| Level | What it covers | Where |
|---|---|---|
| Component | Each primitive in both themes, with axe; the badge for every status value; empty, loading and error states | `src/app/App.test.tsx` and new files per component |
| Page | The existing behavioural tests stay as they are. If a test needs editing, that is a signal the restyle changed behaviour, and it stops being a restyle | existing suites |
| Browser | One pass per restyled page at three widths in both themes, plus the keyboard path | `frontend/e2e` |
| Contrast | Computed from the shipped token values by script, not judged by eye | recorded in `PROGRESS.md` |
| Visual | Before and after screenshots per page, attached to each pull request | pull request description |
| Backend | Unchanged. A green backend suite is itself evidence that 2b changed no behaviour | `make test`, `make test-integration` |

## 13. Definition of Done

A phase of 2b is done when: the acceptance criteria above hold for it; `make check`, `make test`,
`make test-integration`, `make e2e` and `make scan` are green in CI; before and after screenshots
are attached; `PROGRESS.md` records the commands, the actual results and the contrast table; any
decision taken is in `DECISIONS.md` with its reason and its consequence; and the owner has
reviewed the result. Nothing is marked PASS without a reproducible run, and BLOCKED is never
written as PASS.
