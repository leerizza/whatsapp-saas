# UI/UX Guidelines
Language: natural Indonesian; secondary technical labels allowed. Desktop-first operational dashboard, usable at 360px. Use shadcn/ui primitives with accessible dialogs, table filters, forms and keyboard focus. No gradients, excessive badges, illustrations or empty AI-sounding slogans. Palette, type and shape are the D24 tokens in `frontend/src/index.css`: dark green primary, one green accent, semantic colours always with a text label. Inter (self-hosted), 14px body, 16px section heading, 20px page title, 4px spacing grid, 6/8px radius. Light/dark contrast check. Dates display workspace timezone, IDR formatted id-ID; stored UTC and integer amounts.

| Route | Content | States and constraints |
|---|---|---|
| /login | email/password | error without account enumeration; loading |
| /register | email/password, confirmation notice | same answer for existing and new emails |
| /forgot-password, /reset-password | request link, set new password | same answer for unknown emails; expired link |
| /workspaces | workspace chooser, create, pending invitations | empty state; accept invitation |
| /overview | period/account filter, status counts, rates, cost, recent campaigns | skeleton, empty, no rate denominator, mock label |
| /contacts | search, groups, tags, consent, import | pagination, duplicate and row errors, hidden for Viewer |
| /contacts/import | file → mapping → preview → confirm → result | missing mappings; invalid rows; preview stale |
| /templates | list, language/category/status, create/preview/sync | rejection reason, version, disabled action |
| /campaigns | list, status, date, create | filter, empty, retryable errors |
| /campaigns/new | wizard per FR-08; exact steps defined in the Sprint 3 plan | block unapproved template/consent/budget; sample render |
| /campaigns/:id | counts, message status table, cost, audit, pause/cancel | confirmation, unknown vs failed, in-flight warning |
| /inbox | list + conversation + contact drawer | unread, window expiry, disabled text outside window |
| /automation | rules and history | P1; preview triggers and stop conditions |
| /reports | period, metric explanation, export | aggregate viewer; raw export restricted |
| /usage | estimate vs actual, limits | no actual billing shown as zero; P2 subscriptions later |
| /integrations | account status and test configuration | secrets write-only, mock default, restricted stop |
| /settings | workspace, members, preferences | role checks; owner only mutation |

## Key UI copy
MOCK banner: “Mode simulasi — tidak ada pesan WhatsApp yang dikirim.”
Unknown send: “Status belum dapat dipastikan. Jangan kirim ulang sebelum diperiksa.”
Cancel dialog: “Pesan yang sudah diterima penyedia tidak dapat ditarik kembali.”
Consent: “Mengimpor kontak tidak berarti pelanggan setuju menerima pesan.”
Budget: “Estimasi biaya; tagihan aktual dapat berbeda.”

## Interaction acceptance
Keyboard tab order, focus return, visible errors next to inputs, aria-live for asynchronous result, color not sole status cue, accessible table headers and mobile overflow. Use polling with backoff and cleanup. No optimistic success for launches or external sends. Persist draft locally only if no PII; server draft preferred. No production toggle in UI. Test 360/768/1440 widths and dark/light; P1/P2 routes hidden until implemented.
