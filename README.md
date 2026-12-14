# Wallet-Based Per-Minute Session Billing

A small Django REST API for a prepaid, 1:1 paid consultation. Users keep a wallet balance, start a
session with a provider, and are charged per minute. If the wallet cannot cover the next minute,
the session ends automatically.

- **Stack:** Django 5.2, Django REST Framework, SimpleJWT, SQLite (default) or PostgreSQL
- **Design notes:** [docs/decisions.md](docs/decisions.md)
- **State and ER diagrams:** [docs/diagrams.md](docs/diagrams.md)

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py runserver
```

The API is served at `http://127.0.0.1:8000/api/`. SQLite is used by default and needs no
configuration.

### PostgreSQL (optional)

```bash
export DB_ENGINE=postgres
export POSTGRES_DB=session_billing
export POSTGRES_USER=postgres
export POSTGRES_PASSWORD=...
export POSTGRES_HOST=localhost
export POSTGRES_PORT=5432
python manage.py migrate
```

### Environment variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DJANGO_SECRET_KEY` | dev-only placeholder | Set this outside local development. |
| `DJANGO_DEBUG` | `1` | Set to `0` in production. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated hosts. |
| `DB_ENGINE` | `sqlite` | `sqlite` or `postgres`. |
| `MOCK_WEBHOOK_SECRET` | `dev-webhook-secret` | Shared secret sent in the `X-Webhook-Secret` header. |

## Running the tests

```bash
python manage.py test tests -v 2
```

The suite has 48 tests and runs in about 3 seconds on SQLite. The six scenarios from the brief
are in `tests/test_required_scenarios.py`.

| Module | Covers |
| :--- | :--- |
| `test_required_scenarios.py` | The six required scenarios, one test each |
| `test_wallet.py` | Recharge flow, webhook idempotency and conflicts, ledger, non-negative balance |
| `test_sessions.py` | State machine, roles and visibility, one active session per user, rate freezing |
| `test_billing.py` | Per-minute billing, partial minutes, end settlement, system end, scheduled command |
| `test_auth.py` | Registration, JWT login, authentication requirements |

## Billing on a schedule

Billing is triggered on demand through `POST /api/sessions/{id}/bill/`. For unattended billing,
run this every minute from cron. It bills every in-progress session and ends any that can no
longer pay:

```bash
* * * * * cd /path/to/project && .venv/bin/python manage.py bill_active_sessions
```

## API walkthrough

Pass the JWT as `Authorization: Bearer <access>` on every request except registration, login,
and the webhook.

| Method | Path | Role | Purpose |
| :--- | :--- | :--- | :--- |
| POST | `/api/auth/register/` | public | Register a `USER` or `PROVIDER` |
| POST | `/api/auth/token/` | public | Obtain access and refresh tokens |
| POST | `/api/auth/token/refresh/` | public | Refresh the access token |
| GET, PATCH | `/api/auth/me/` | any | View the account; providers can update `per_minute_rate` |
| GET | `/api/providers/` | any | List providers that have a rate |
| GET | `/api/wallet/` | USER | Current balance |
| GET | `/api/wallet/transactions/` | USER | Ledger of all balance changes |
| POST | `/api/wallet/recharges/` | USER | Start a mock recharge (`pending`) |
| GET | `/api/wallet/recharges/` | USER | List own recharges |
| POST | `/api/wallet/recharges/webhook/` | shared secret | Complete a recharge (`success` or `failed`) |
| POST | `/api/sessions/` | USER | Create a session (`unassigned`) |
| GET | `/api/sessions/` | participant | List own sessions |
| GET | `/api/sessions/{id}/` | participant | Session detail |
| POST | `/api/sessions/{id}/assign/` | USER | `unassigned` → `assigned` (body: `provider_id`) |
| POST | `/api/sessions/{id}/accept/` | assigned PROVIDER | `assigned` → `accepted_by_provider` |
| POST | `/api/sessions/{id}/start/` | USER | `accepted_by_provider` → `in_progress` |
| POST | `/api/sessions/{id}/bill/` | participant | Charge any due minutes (idempotent) |
| POST | `/api/sessions/{id}/end/` | participant | `in_progress` → `completed` |
| POST | `/api/sessions/{id}/cancel/` | participant | Cancel before the session starts |

Errors return JSON with `detail` and a machine-readable `code`:

- `400 invalid_state_transition`: the action is not allowed from the current state
- `400 insufficient_balance`: the balance is below 5 minutes at the session's rate
- `400 active_session_exists`: the user already has an `in_progress` session
- `400 conflicting_callback`: a webhook contradicts a recharge that is already final
- `403 forbidden`, `404 not_found`, `401` for missing or invalid tokens

### Example flow

```bash
B=http://127.0.0.1:8000/api

# 1. Register a customer and a provider
curl -s -X POST $B/auth/register/ -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"Str0ng-Passw0rd!","role":"USER"}'
curl -s -X POST $B/auth/register/ -H 'Content-Type: application/json' \
  -d '{"username":"dr_bob","password":"Str0ng-Passw0rd!","role":"PROVIDER","per_minute_rate":"50.00"}'

# 2. Log in as the customer and recharge 300
TOKEN=$(curl -s -X POST $B/auth/token/ -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"Str0ng-Passw0rd!"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access"])')
REF=$(curl -s -X POST $B/wallet/recharges/ -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"amount":"300.00"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["reference"])')

# 3. Mock payment callback completes the recharge
curl -s -X POST $B/wallet/recharges/webhook/ -H 'X-Webhook-Secret: dev-webhook-secret' \
  -H 'Content-Type: application/json' -d "{\"reference\":\"$REF\",\"status\":\"success\"}"

# 4. Create a session, assign Dr. Bob, have him accept, then start (balance must be >= 250)
SID=$(curl -s -X POST $B/sessions/ -H "Authorization: Bearer $TOKEN" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s -X POST $B/sessions/$SID/assign/ -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"provider_id":<dr_bob user id from registration>}'
# ...provider logs in and calls POST /api/sessions/$SID/accept/...
curl -s -X POST $B/sessions/$SID/start/ -H "Authorization: Bearer $TOKEN"

# 5. After a few minutes, bill and end
curl -s -X POST $B/sessions/$SID/bill/ -H "Authorization: Bearer $TOKEN"
curl -s -X POST $B/sessions/$SID/end/ -H "Authorization: Bearer $TOKEN"
```

## Project layout

```text
config/          settings, root URLs, exception handler
apps/common/     domain exceptions shared by all apps
apps/accounts/   custom User (USER / PROVIDER), auth endpoints, permissions
apps/wallets/    Wallet, WalletTransaction ledger, RechargeTransaction, webhook
apps/consultations/
                 ConsultationSession, SessionBillingRecord, state machine,
                 billing services, management command
tests/           test suite (see table above)
docs/            diagrams and implementation decisions
```

## AI disclosure

AI coding tools were used to scaffold this project, draft the code and tests, and write these
docs. All of it was reviewed, and the test suite and a live HTTP smoke test were run before
handoff. The author can explain every module, including the locking strategy, idempotency layers,
and state machine.
