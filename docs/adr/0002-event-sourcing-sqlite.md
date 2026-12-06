# ADR 0002: Event sourcing on SQLite

Status: accepted

## Context

Jobs run for days or weeks and must survive restarts and `kill -9` without duplicating side effects. The target VPS has about 2 GB RAM and no spare capacity for a database server.

## Decision

- State is the fold of an append-only `events` table. Projections (tasks, approvals) update in the same transaction as the event insert.
- SQLite in WAL mode with a single writer, fed by an async write queue.
- Checkpoints every 50 events per job bound replay time.
- Tasks run under leases; expired leases return to `ready`. Side-effecting adapters take idempotency keys.
- All time reads go through a `Clock` interface (`SystemClock`, `SimClock`).

## Consequences

Cheap to run and easy to back up (`sqlite3 .backup`). Write throughput is limited to one writer, which is enough for a site team. Moving to Postgres later only touches `silp_db`.
