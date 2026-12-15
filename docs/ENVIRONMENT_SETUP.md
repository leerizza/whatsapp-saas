# Environment Setup (macOS)
The development environment is macOS with Docker (decision D1). These steps were written without access to a Mac: the first run also verifies them. Record any correction here.

## 1. Prerequisites
| Tool | Version | Suggested installation |
|---|---|---|
| Docker Desktop (or a compatible runtime) | current | docker.com |
| Git, make, openssl | included | `xcode-select --install` |
| Node.js | 22.22 or later in the 22 series | `brew install node@22`, then follow its PATH note |
| uv | 0.13.15 or later | `brew install uv`; it downloads Python 3.14 itself |
| Supabase CLI | 3.x; configuration written for 3.6.0 | `brew install supabase/tap/supabase` |

Docker must be running. Ports used: 5173 (web), 8000 (API), 54320–54324 (Supabase).

## 2. First start
```
make setup    # dependencies, .env with random passwords, local signing key
make up       # Supabase, database roles, migrations, API and web
```
| Address | Purpose |
|---|---|
| http://localhost:5173 | Application |
| http://localhost:8000/docs | API documentation, local only |
| http://127.0.0.1:54324 | Mailbox: open confirmation and reset links here |
| http://127.0.0.1:54323 | Supabase Studio |

Always use `localhost:5173`, not `127.0.0.1:5173`: the API accepts only that origin.

## 3. Daily commands
| Command | Purpose | Needs `make up` |
|---|---|---|
| `make check` | Formatting, lint, types, contract, generated types | no |
| `make test` | Backend and frontend unit tests, production build | no |
| `make test-integration` | Migrations, RLS, real login (UAT-001, 002, 029, 030) | yes |
| `make e2e` | Browser tests (UAT-001, 029, 032, layout) | yes |
| `make scan` | Secret scan and dependency audit | Docker only |
| `make types` | Regenerate frontend types after a contract change | no |
| `make down` | Stop and keep data | |
| `make reset` | **Delete the local database** and start again | |

Integration tests use a separate database, `whatsapp_saas_test`, recreated on every run.

## 4. Configuration
- `.env` is created from `.env.example` and is never committed. Names starting with `VITE_` are public in the browser.
- The API container receives only its own low-privilege database URL, never the administrator or migration URL.
- `SUPABASE_JWT_ISSUER` is the address inside the token; `SUPABASE_JWKS_URL` is where keys are fetched. They differ inside the container.
- `supabase/signing_keys.json` is a private development key, ignored by Git.

## 5. New migration
```
cd backend && uv run alembic revision -m "short description" --rev-id 0002
```
Every new table needs forced RLS, a policy, explicit grants and an isolation test. Never edit an applied migration.

## 6. Troubleshooting
| Symptom | Check |
|---|---|
| Every API call returns 401 | The token's `alg` must be ES256. Look at the `signing_keys_path` setting and Supabase CLI issues 4098 and 4488. Do not enable shared-secret tokens; report it (D5) |
| API returns 503 `AUTH_UNAVAILABLE` | The container cannot reach `host.docker.internal:54321` |
| `make up` stops at PUBLISHABLE_KEY | Compare with the names printed by `supabase status -o env` |
| Password error after recreating `.env` | Run `make up` again; it resets the role passwords |
