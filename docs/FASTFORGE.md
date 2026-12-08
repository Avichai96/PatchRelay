# FastForge setup

FastForge v0.2.0 (`fastforge add --help --ai` prints it). Package `app`, ORM
`sqlmodel`. `fastforge <command> --help --ai` documents the generated conventions.

## Commands used for M1

The scaffold was created before M1 (`fastforge create app`, without `--migrations`).

```bash
fastforge add postgres
fastforge create module execution
fastforge create service task --module execution --router --no-ui -d postgres
fastforge create service run --module execution --router --no-ui -d postgres
```

## Differences from the generated output

- **Migrations were switched on by hand.** The design requires Alembic, but the app was
  created without `--migrations`. `migrations/`, `[tool.alembic]`, the `migrate`
  compose service, `dependencies.py` and the `migrations/env.py` entries in
  `commits/fastforge/` were copied from a throwaway app made with
  `fastforge create app patchrelay --migrations`, and `[tool.fastforge] migrations` is
  now `true`, so later commands follow it.
- The execution router has no `/execution` prefix: the design names `/tasks` and
  `/runs`.
- The generated CRUD routes, `name` column, trigram indexes and `utils.py` files were
  removed.
- `modules/execution/domain/` holds the rules and contracts (no framework or database).
- The worker is hand-written; see [ADR 0001](adr/0001-postgres-queue-worker.md).
- `tests/` was added (FastForge writes none), with a per-file ruff ignore for it.

## Verified commands

Port 5432 was taken on the development machine, hence `POSTGRES_PORT=5433`. A variable
set in the shell wins over the env files.

```bash
export UV_ENV_FILE="environment/local/local.config.env environment/local/local.secret.env"
export POSTGRES_PORT=5433 APP_PORT=8010

uv run format                                   # ruff, pylint, scripts/rules.py
uv run --with mypy mypy --strict src migrations
docker compose up --detach --wait postgres
uv run alembic upgrade head
uv run alembic check                            # models match the migrations
uv run pytest                                   # needs the postgres service
docker compose up --build --detach --scale worker=2   # the whole stack
docker compose down                             # keeps the database volume
```

On the host instead of in compose: `uv run fastapi dev --port 8010` and
`uv run python -m app.modules.execution.run_worker`.
