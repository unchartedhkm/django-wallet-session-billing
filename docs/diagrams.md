# Diagrams

## Session state machine

```mermaid
stateDiagram-v2
    [*] --> unassigned
    unassigned --> assigned: assign (user picks provider, cost quoted)
    assigned --> accepted_by_provider: accept (assigned provider)
    accepted_by_provider --> in_progress: start (user; balance >= 5 x cost; no other active session)
    in_progress --> completed: end (user or provider)
    in_progress --> completed: system end (next due minute unaffordable)
    unassigned --> cancelled: cancel
    assigned --> cancelled: cancel
    accepted_by_provider --> cancelled: cancel
    completed --> [*]
    cancelled --> [*]
```

Notes:

- `bill` is allowed only while `in_progress`. It charges any due minutes and leaves the status unchanged.
- Any action not shown in the diagram returns HTTP 400 `invalid_state_transition`.

## Recharge state machine

```mermaid
stateDiagram-v2
    [*] --> pending: POST /api/wallet/recharges/
    pending --> success: webhook success (wallet credited once)
    pending --> failed: webhook failed (no credit)
    success --> success: duplicate webhook (already_processed = true)
    failed --> failed: duplicate webhook (already_processed = true)
    success --> failed: conflicting webhook (400)
    failed --> success: conflicting webhook (400)
```

## Entity relationship diagram

```mermaid
erDiagram
    USER ||--o| WALLET : "owns"
    USER ||--o{ RECHARGE_TRANSACTION : "initiates"
    USER ||--o{ CONSULTATION_SESSION : "books as customer"
    USER ||--o{ CONSULTATION_SESSION : "serves as provider"
    WALLET ||--o{ WALLET_TRANSACTION : "ledger entries"
    CONSULTATION_SESSION ||--o{ SESSION_BILLING_RECORD : "one per billed minute"
    WALLET_TRANSACTION ||--|| SESSION_BILLING_RECORD : "debit for minute"

    USER {
        int id PK
        string username
        string role "USER or PROVIDER"
        decimal per_minute_rate "providers only"
    }
    WALLET {
        int id PK
        int user_id FK "unique"
        decimal balance "CHECK balance >= 0"
    }
    WALLET_TRANSACTION {
        int id PK
        int wallet_id FK
        string tx_type "recharge or session_billing"
        decimal amount "CHECK amount > 0"
        decimal balance_before
        decimal balance_after
        string reference "unique idempotency key"
    }
    RECHARGE_TRANSACTION {
        int id PK
        int user_id FK
        decimal amount
        string reference "unique"
        string status "pending, success, failed"
    }
    CONSULTATION_SESSION {
        int id PK
        int user_id FK
        int provider_id FK "nullable"
        string status
        decimal per_minute_cost "frozen at start"
        datetime started_at
        datetime ended_at
        int billed_minutes
        decimal total_billed_amount
        int actual_duration_seconds
        string ended_by "user, provider, system"
        string end_reason
    }
    SESSION_BILLING_RECORD {
        int id PK
        int session_id FK
        int minute_number "UNIQUE with session_id"
        decimal amount
        int wallet_transaction_id FK "unique"
    }
```

Database constraints that enforce the rules even if application code is wrong:

| Rule | Constraint |
| :--- | :--- |
| Balance never negative | `CHECK (balance >= 0)` on `wallet` |
| One active session per user | Partial `UNIQUE (user_id) WHERE status = 'in_progress'` |
| A minute is charged once per session | `UNIQUE (session_id, minute_number)` |
| A money movement is applied once | `UNIQUE (reference)` on `wallet_transaction` |
| A recharge reference is unique | `UNIQUE (reference)` on `recharge_transaction` |
| Providers have a positive rate | `CHECK (role = 'USER' OR per_minute_rate > 0)` on `user` |
