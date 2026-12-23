# Plan: one test send through the Kapso sandbox (D25)

Status: **Done, 23 December 2026.** One owner-approved text message was accepted by the Kapso sandbox and arrived on the owner's phone (see PROGRESS). Earlier status: The owner approved the plan and D25 ("ya, setuju, bangun dan tes di mode simulasi"). Steps 1 and 2 of section 5 are done; steps 3 to 5 have not happened. No request has been made to Kapso and no message has been sent.

## 1. Why

The Meta test account is still blocked by BUSINESS errors 141010 and 131000 (UAT-021), so the real send path has never left MOCK. Kapso offers a shared sandbox number that sends to a phone after that phone sends an activation code, without our own business verification. Kapso also exposes a Meta-compatible endpoint:

- Path: `https://api.kapso.ai/meta/whatsapp/{version}/{phone_number_id}/messages`
- Authentication: `X-API-Key`

Sources: [Kapso sandbox](https://docs.kapso.ai/docs/how-to/whatsapp/use-sandbox-for-testing), [Kapso send text](https://docs.kapso.ai/docs/whatsapp/send-messages/text.md).

Goal: prove our own outbox and adapter path end to end, from intent persisted, to attempt committed, to the provider call, to acceptance recorded, against a real provider with one message to the owner's own phone.

Non-goal: proving the Meta account, templates, campaigns or delivery webhooks. Kapso through our own number would not lift Meta's blocks: Kapso's docs say verification, review, payment and restrictions still apply.

## 2. What the code does today (checked 23 December 2026, main at 917f180)

| Area | Finding | Consequence for Kapso |
|---|---|---|
| `integrations/whatsapp/meta_test.py` | Host is hard-coded `GRAPH_HOST = "https://graph.facebook.com"`. Auth is `Authorization: Bearer`. No redirects, timeouts, and the allowlist is checked in the adapter. | Host and auth header must become settings. Fixed choices only, never free text: the host is checked against a closed list. |
| `MessagingAdapter` (`base.py`) | `validate_account`, `send_template`, `submit_template`, `list_templates`. **There is no free-text send.** | The Kapso sandbox **cannot send templates** ("Send templates ❌"), so a text send must be added. |
| `workers/outbox.py` | `SEND_MESSAGE` always builds a `TemplateMessage` from `messages.payload`. | Payload is `jsonb`, so a text message needs **no migration**: a `type: "text"` payload and one branch in the worker. |
| `workers/send_test.py` (D12) | The only real send. It checks: META_TEST, allowlist, connected test account, a fresh health check, no opt-out, and the typed phrase `KIRIM <to>`. Template only (`hello_world`). | Kept as the only entry point. It gets a `--text` option that is accepted only for the sandbox. |
| `validate_account` | `GET {phone_number_id}?fields=health_status` | **Not documented for the sandbox number.** If Kapso does not answer it, the D17 fresh check cannot pass, and the send must not go ahead without it. To be checked with one read-only call, which needs owner approval. |
| Webhooks (`main.py`) | Signature checked with `META_APP_SECRET` (Meta's `X-Hub-Signature-256`). | Kapso's webhook format and signature are not documented in what was read. **Delivery status will not be received.** The test reports acceptance only, which the rules already require: acceptance is never delivery. |
| Contract | `messaging_mode` enum is `MOCK`, `META_TEST`. | No new mode, so no contract change. The sandbox is a META_TEST provider setting. |

## 3. Proposed change (needs approval)

### a) Settings (server only, `.env`, never in the browser)

- `META_TEST_PROVIDER`: `META` (default) or `KAPSO`. It chooses the host and the auth header from a fixed table:
  - `META`: `https://graph.facebook.com`, `Authorization: Bearer`.
  - `KAPSO`: `https://api.kapso.ai/meta/whatsapp`, `X-API-Key`.
- `META_TEST_ACCESS_TOKEN` holds the Kapso API key when the provider is `KAPSO`. It is secret, never logged, and redacted like today.
- `META_TEST_PHONE_NUMBER_ID` and `META_TEST_WABA_ID` hold the sandbox values that the owner reads in the Kapso dashboard. They are not documented, so the owner checks them.
- `META_TEST_RECIPIENT_ALLOWLIST` holds only the owner's own number.
- Startup refuses `KAPSO` unless the mode is `META_TEST`.

### b) Adapter

- `send_text(account, TextMessage)` follows the same rules as `send_template`:
  - It checks the sendable state, the configured test account and the allowlist.
  - It sends with no redirects and a timeout.
  - A connect failure is retryable. Anything after the request may have left is `Unknown` and is never resent.
  - Body: `{"messaging_product":"whatsapp","to":…,"type":"text","text":{"body":…}}`
- `MockAdapter.send_text` behaves the same way, so the path is tested in MOCK first.
- `send_text` is refused when the provider is `META`. Free text to a real Meta number is outside what D12 allows.

### c) Outbox and CLI

- The outbox branches on `payload.type`.
- `make send-test WORKSPACE=… TO=… TEXT="…"` accepts `TEXT` only when the provider is `KAPSO`. All existing checks stay. The confirmation shows the provider, `Kapso sandbox`, and the exact text.
- The text is synthetic and fixed by default: `Pesan uji sistem, abaikan.`

### d) What is not built

- No UI, no API endpoint, no campaign path and no template path through Kapso.
- No Kapso webhooks.
- No production use.

## 4. Draft decision record (would become D25 after approval)

> **D25 (PROPOSED).** For META_TEST only, the provider endpoint can be Kapso's Meta-compatible proxy (`api.kapso.ai/meta/whatsapp`, `X-API-Key`), chosen from a closed list by `META_TEST_PROVIDER`. The Kapso shared sandbox is used for one owner-approved free-text test send to the owner's own allowlisted phone, through `make send-test`. Free text is refused for the Meta provider. Reason: UAT-021 blocks every Meta send, and the outbox and adapter path has never met a real provider. Consequences:
> - A third party (Kapso) sees the recipient number and the message text, so only synthetic text and the owner's number are used.
> - Kapso charges sandbox messages from project credits at the service rate. The amount is not documented.
> - Delivery status is not received. Acceptance is reported as acceptance.
> - This does not verify the Meta account, templates or webhooks. UAT-021 stays BLOCKED.

## 5. Steps and approvals

| # | Step | Who | External effect | Approval |
|---|---|---|---|---|
| 1 | Approve this plan and D25 | Owner | none | **needed** |
| 2 | Build a–c and test in MOCK (unit and integration, no network) | Claude | none | covered by 1 |
| 3 | Sign up for Kapso, activate the sandbox with the owner's phone, create an API key, and put the values in `.env` personally | Owner | Kapso account; possible credit use | owner's own action |
| 4 | One read-only call: `GET {phone_number_id}?fields=health_status` through Kapso, to learn whether the D17 check works on the sandbox | Claude, run by the owner | read-only request to Kapso | **needed, separately** |
| 5 | One send: `make send-test … TEXT=…`, approved by typing `KIRIM <number>` | Owner at the terminal | **one real WhatsApp message** to the owner's phone | **needed, typed (D12)** |
| 6 | Record the result in PROGRESS: accepted, rejected or unknown, with no delivery claim. Set the mode back to MOCK. | Claude | none | — |

## 6. Acceptance tests (MOCK, no network)

1. With the provider `META`, a text send is refused before any call.
2. With the provider `KAPSO`, the host and the header come from the fixed table, and a host outside the table cannot be configured.
3. A recipient outside the allowlist is refused, and an opted-out recipient is refused.
4. The attempt is committed before the call. A timeout after sending is `Unknown` and is not retried.
5. The API key never appears in logs, errors or `make` output.
6. The confirmation phrase is still required. A wrong phrase records nothing.
7. Every existing test stays green.

## 7. Risks and open questions

- **The sandbox health check may not be supported.** If step 4 fails, the plan stops. Skipping the D17 check would need its own decision.
- **24-hour window:** free text needs an open service window. The owner's activation message should open it, but the docs do not say so for the sandbox. Send within the hour after activating.
- **Cost:** not documented. The owner sees it in Kapso before step 5.
- **Kapso as a Meta Tech Provider:** strongly suggested by its docs (embedded signup, Tech Provider pages), but the partner page was not read. The owner confirms before step 3.
- **The sandbox `phone_number_id` and `waba_id`** are not documented. The owner reads them in the dashboard.
