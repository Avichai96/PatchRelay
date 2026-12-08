# Handoff

Updated December 8, 2026.

## State

- Task and milestone: **M1 (end-to-end scaffold) is implemented and verified** with the
  fake provider. M2 has not started.
- Branch: `main`. **Tested SHA:** the commit titled
  `feat(execution): add end-to-end task execution flow`, the first on the branch. Only
  documentation (`AGENTS.md` and this file) changed after the checks below ran.

## Completed

- `POST /tasks`, `GET /runs/{id}`, `GET /runs/{id}/events` (SSE, `Last-Event-ID`).
- Tables `tasks`, `runs`, `run_events`, with an Alembic migration.
- Domain: transition rules, bounded attempts and repairs, `RunSnapshot v1`,
  `ModelProvider`; deterministic fake adapter.
- Worker: renewable lease with heartbeat and generation, fenced writes, recovery from
  the last completed stage, release on SIGTERM.

## Decisions

- [ADR 0001](adr/0001-postgres-queue-worker.md): PostgreSQL-polling worker.
- Alembic switched on although the scaffold was created without it
  ([FastForge setup](FASTFORGE.md)).
- Stages are `planning → implementing → checking → reviewing`, then `completed`. The
  approval gate from the design's flow arrives with M2.
- LangGraph is not used yet: M1 has no interrupts. The rules it must call are in
  `domain/workflow.py`.
- An expired lease cannot write, even if no other worker has claimed the run.

## Verification

Environment for each command: see [FastForge setup](FASTFORGE.md#verified-commands)
(`POSTGRES_PORT=5433`). All provider results come from the **fake provider**; the
database, API and worker processes are real.

| Command | Result |
| --- | --- |
| Baseline before M1: `uv run format`, `uv run --with mypy mypy --strict src` | passed; no pre-existing failures; the scaffold had no tests |
| `uv run format` | passed |
| `uv run --with mypy mypy --strict src migrations` | passed (58 files) |
| `uv run alembic upgrade head`, `uv run alembic check` | passed, no drift |
| `uv run pytest` | 19 passed |

The suite before the last two changes (one validation test, and the worker surfacing
unexpected heartbeat errors) passed 5 times in a row (18 tests).

Where each acceptance criterion is checked, in `tests/integration/`:

| Criterion | Test |
| --- | --- |
| Task submitted and completed | `test_a_submitted_task_is_completed_by_a_worker` |
| Disconnect and replay in order | `test_reconnecting_with_last_event_id_replays_what_was_missed` |
| One owner at a time | `test_concurrent_claims_give_one_run_to_one_worker` |
| Owner killed, second worker resumes, one result | `test_a_second_worker_resumes_after_the_owner_is_killed` |
| Stale owner cannot write | `test_a_stale_owner_that_wakes_up_cannot_write`, `test_every_write_of_a_former_owner_is_refused` |

Also run by hand on the Compose stack with two workers. On the final code, the owner
exercise below completed a run. On the code before the last two changes, the owner container was killed during `implementing` (`docker kill`); the other worker
claimed at lease expiry (generation 2), reran only that stage as attempt 2, and the run
ended with one `run.completed`.

Unverified: loss of the database during a run; many concurrent SSE clients; the `dev`,
`test` and `prod` environments.

## Known limits

- `POST /tasks` is not idempotent: a client that retries it gets a second run.
- No cancel, answers or approval endpoints; no `approvals`, `operations` or `outbox`
  tables. `ModelProvider` has no tool definitions or tool requests yet.
- A browser `EventSource` reconnects after the stream ends and gets an empty stream;
  the UI should close it on `run.completed`, `run.failed` or `run.blocked`.
- A worker frozen inside an open claim or write transaction keeps that row locked until
  its connection drops; there is no `idle_in_transaction_session_timeout`.

## Owner exercise

Follow one task from the API through a worker to the event stream (about a minute):

```bash
export APP_PORT=8010 POSTGRES_PORT=5433
docker compose up --build --detach --scale worker=2
curl -s --retry 20 --retry-delay 1 --retry-all-errors http://127.0.0.1:8010/health
RUN_ID=$(curl -s http://127.0.0.1:8010/tasks -H 'content-type: application/json' -d '{"title":"Fix the date parser"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["run_id"])')
curl -sN --max-time 5 http://127.0.0.1:8010/runs/$RUN_ID/events
curl -sN -H 'Last-Event-ID: 3' http://127.0.0.1:8010/runs/$RUN_ID/events
curl -s http://127.0.0.1:8010/runs/$RUN_ID | python3 -m json.tool
docker compose logs worker
docker compose down
```

The second stream starts at event 4. The worker log shows which one claimed the run.

## Owner requirements for M2 agents

Requested by the owner on December 8, 2026; not implemented yet.

- Put the agents in their own package, in the right place in the module layout.
- Give them one abstract base class that the different agents inherit from.

Proposed shape, to confirm with the owner and record in an ADR before building:

- `src/app/modules/execution/agents/`: `base.py` (`BaseAgent`, abstract), then one file
  per role: `planner.py`, `implementer.py`, `reviewer.py`.
- `BaseAgent` owns the common flow: build the `ProviderRequest`, call the provider,
  return the stage's `ProviderResponse`. A subclass declares its stage, instructions and
  allowed tools (the reviewer: read-only, fresh context).
- The `ModelProvider` is injected, not inherited, so any role runs on any provider.
- `checking` runs the repository's checks and needs no agent.
- Transition rules stay in `domain/workflow.py`; agents decide no status or stage.

## Next action

Start M2: confirm the agent layout above, then build the Git worktree per run, tools,
the first real `ModelProvider` adapter, Docker checks, review and approval. It needs
model credentials from the owner.
