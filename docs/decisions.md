# Key implementation decisions

## 1. Architecture: thin views, service layer, database as the final guard

Views only parse input, check roles, and render output. Every rule lives in
`apps/*/services.py` (plus the transition table in `apps/consultations/state_machine.py`).
Each mutating service runs in one `transaction.atomic()` block and locks rows with
`SELECT ... FOR UPDATE`. Database constraints back up the rules, so a bug in application code
still cannot produce a negative balance, two active sessions, or a double-charged minute.

Domain errors (`apps/common/exceptions.py`) carry no DRF dependency. A single exception handler
in `config/exceptions.py` turns them into JSON with a stable `code` field, for example
`invalid_state_transition`, `insufficient_balance`, or `active_session_exists`. Invalid
transitions and other rule violations return HTTP 400.

## 2. Lifecycle as a transition table

All status changes go through `next_status(current, action)`. Each action lists the states it
can start from, so the allowed moves are visible in one place and tested directly. Anything
not in the table is rejected with 400 and a message that says which states the action is
allowed from.

## 3. Locking order and concurrency

Every flow that moves money locks the session first, then the wallet. Using one order everywhere
prevents deadlocks. `start_session` locks the wallet before checking for another active
session, so two concurrent starts for the same user are serialised. The partial unique index is
a second guard against that race.

SQLite ignores `SELECT ... FOR UPDATE`, which is acceptable for local development and tests.
Use PostgreSQL (`DB_ENGINE=postgres`) when real concurrency matters.

## 4. Idempotency, in layers

| Risk | Protection |
| :--- | :--- |
| Same recharge webhook delivered twice | The recharge row is locked. Once it is `success`, a repeat returns `already_processed: true` and touches no balance. |
| Conflicting webhook (success then failed) | Rejected with 400. The state is terminal, and the wallet is not touched. |
| Same minute billed twice | `billed_minutes` is a watermark. Charging only starts after it, and the `(session, minute)` unique constraint enforces it at the DB. |
| Same debit written twice | `WalletTransaction.reference` is unique (`session:<id>:minute:<n>`). |

## 5. Billing rule

- Minute *N* is billable once the session has run for *N* × 60 seconds. This is floor division,
  so a partial minute is not charged. The brief's example (3 minutes = ₹150) is satisfied.
- Due minutes are charged in order. `bill` can be called at any time, including many times per
  minute, and charges only what has become due since the last call.
- Each charge is one wallet debit, one `WalletTransaction` row, and one `SessionBillingRecord`
  row, all in the same transaction.
- If the next due minute cannot be paid, the session ends right then. `ended_by = system`,
  `end_reason = "Insufficient Balance"`, and the wallet is left unchanged.
- `ended_at` is the time the system detects the shortfall. `actual_duration_seconds` is the
  elapsed talk time at that moment, and `billed_minutes` is the paid time. Talk time after the
  last payable minute is recorded but not charged.

## 6. Rate and cost

The provider's rate is copied onto the session at assignment, as `per_minute_cost`. Changing
the rate later affects only new assignments. The cost is frozen when the session starts, and
billing reads only the session's copy.

Minimum balance to start is `SESSION_MIN_BALANCE_MINUTES (5) × per_minute_cost`. Money is
`Decimal` with two decimal places throughout. Floats are never used.

## 7. Mock recharge

Recharge creation returns `pending` with a random reference. Completion happens only through
the webhook. The webhook authenticates with a shared secret header (`X-Webhook-Secret`), which
stands in for a real gateway's HMAC signature, and is compared in constant time. The webhook
does not use JWT, because the payment provider is not a user.

## 8. Roles and authorisation

Roles live on the user model (`USER` / `PROVIDER`). Two layers apply:

1. **Role checks** (`IsCustomer`, `IsProvider`) decide whether an endpoint is open to a role at all.
2. **Participation checks** decide whether a session is visible. Only its user and its assigned
   provider can see it. Anyone else gets 404, so session IDs do not leak. Ownership is checked
   again inside each service, which returns 403 when a participant tries an action reserved for
   the other party.

Self-registration lets a caller choose `PROVIDER`. That is fine for this assignment. In
production, provider accounts would be created or approved by an admin.

## 9. Scheduled billing

`POST /api/sessions/{id}/bill/` triggers billing synchronously. A participant can call it, and
so can `manage.py bill_active_sessions`, which should run every minute from cron. The brief
rules out production-grade workers. In production this would be a periodic Celery beat task.
Ending a session also settles any due minutes first, so the user is never undercharged at
checkout.

## 10. Testing approach

Tests drive the real HTTP API through DRF's `APIClient`. `tests/base.py` patches
`django.utils.timezone.now` with a controllable clock, so per-minute billing is deterministic
and fast with no `sleep` calls. The six required scenarios are in `tests/test_required_scenarios.py`,
one test per scenario. Edge cases sit in the other test modules. The test suite uses a fast password
hasher so the suite runs in seconds.

## 11. Known limitations

- No refunds, disputes, or partial-minute proration.
- Billing has no background worker in the assignment scope, so billing only happens when `bill`
  or the management command runs. An unattended session accrues no charges until one of them runs.
- The mock webhook uses a static shared secret, which is fine for local development only.
