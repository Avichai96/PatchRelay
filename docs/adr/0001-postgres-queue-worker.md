# 0001: The run worker is a PostgreSQL-polling process, not a taskiq task

Status: accepted for M1 (December 8, 2026)

## Problem

`fastforge create worker` generates a taskiq task on a Redis or SQS queue. The system
design keeps task state, queue entries, leases, events and the outbox in one PostgreSQL
database.

## Alternatives

1. Use the FastForge worker and keep leases in PostgreSQL. This adds a broker, and a
   run's state and its queue entry could no longer change in one transaction.
2. Hand-write a worker that claims rows from `runs`.

## Choice

Option 2. `src/app/modules/execution/run_worker/` follows the FastForge worker layout
(`config.py`, `exceptions.py`, `worker.py`) and replaces `task.py` with a polling
process (`process.py`, `__main__.py`).

- Claim: `SELECT ... FOR UPDATE SKIP LOCKED` on the oldest run that is queued or whose
  lease expired, on the database's clock. Each claim increments `lease_generation`.
- Fencing: every later write is an `UPDATE` guarded by owner, generation, status and an
  unexpired lease. State and events commit together.

## Trade-offs

- Idle workers poll (`RUN_WORKER_POLL_SECONDS`). `LISTEN/NOTIFY` can be added if the
  latency or load matters.
- No taskiq dashboard or built-in retries; the attempt budget lives in the domain.
