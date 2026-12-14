# PatchRelay

FastAPI app scaffolded with fastforge.

## Tasks and runs

Compose runs PostgreSQL, the migrations and the API. The worker runs on the host,
since it uses your git repositories and starts Docker containers for checks.

Register each repository in `~/.patchrelay/repositories.toml`:

```toml
[repositories.myproject]
path = "/absolute/path/to/myproject"
base_branch = "main"
protected_paths = [".github/**", "*.lock"]   # globs from the repository root

[[repositories.myproject.checks]]
id = "tests"
argv = ["python", "-m", "unittest", "-q"]
image = "python:3.13-slim"                   # must already hold the dependencies
timeout_seconds = 300
# network = true                             # off by default
```

```bash
export UV_ENV_FILE="environment/local/local.config.env environment/local/local.secret.env"
uv run local-run --build --detach
uv run local-worker   # migrates, then runs the worker; or: uv run python -m app.modules.execution.run_worker

curl -s http://127.0.0.1:8000/tasks -H 'content-type: application/json' \
  -d '{"repository":"myproject","title":"Fix the date parser"}'
curl -N http://127.0.0.1:8000/runs/<run_id>/events       # -H 'Last-Event-ID: 3' resumes
curl -s http://127.0.0.1:8000/runs/<run_id>              # snapshot.approval_request
curl -s http://127.0.0.1:8000/runs/<run_id>/approvals -H 'content-type: application/json' \
  -d '{"request_id":"...","head_sha":"...","decision":"approved"}'
```

An approved change of a local task stays on the local branch `patchrelay/<run_id>`;
nothing is pushed or merged. A task made from a GitHub issue is published instead (see
"GitHub"). Use `"decision":"changes_requested"` with a `comment` to send it back.

Checks see the repository read-only at `/workspace`, with a writable `/tmp`.

The default model is `fake:fake`: it only adds a note file. A model is written
`provider:model[@effort]` (effort is `low`, `medium` or `high`). The worker's default
is `RUN_WORKER_DEFAULT_MODEL`; a repository profile may set `[repositories.<name>.models]`
(a `default` and per-stage entries for `planning`, `implementing` and `reviewing`), and a
task may send `"models"` in `POST /tasks`, which outranks the profile. Planning pins the
result in the run, so a resumed run keeps its models. For a real model, in the worker's
shell (keys never go in a file in git):

```bash
export RUN_WORKER_DEFAULT_MODEL=openai:<model>@medium OPENAI_API_KEY=<key>
```

An advisor is a second model that guides the one doing the work, for example a strong
model advising a cheaper one. Set it with `RUN_WORKER_DEFAULT_ADVISOR=provider:model[@effort]`,
`advisor` in a profile's `models`, or `"models": {"advisor": {...}}` in a task; the task outranks the profile, which
outranks the worker default. The advisor never uses tools. The implementer
is always advised before it starts and before each repair, and may ask it up to two more
times per stage through `ask_advisor`; the planner may ask too. Its tokens are budgeted
apart (`advisor_tokens_remaining`) and logged as `advisor_usage` on each completed stage.
If the advisor fails, the stage goes on without advice and its context says so.

A run that is queued or blocked can be given to other models. `GET /runs/<id>/handoff`
returns a sealed package (goal, constraints, exact revision, evidence, hypotheses, the
ledger of what was done, the remaining work). `POST /runs/<id>/handoff` with
`{"package": ..., "models": {...}}` reopens the run for those models at the stage that
stopped it; a package that was changed, or made before the run moved, gets a 422 or a 409.

`GET /runs/<id>/usage` adds up every model call of a run, executor and advisor, by role
and model. Add `input_per_million` and `output_per_million` to a model in the file named by
`RUN_WORKER_MODELS_FILE` to get an estimated cost; the bundled catalog has no prices, so
without them the cost is `null` and `unpriced_calls` counts the calls left out. A task's
`models` may also hold `repair`, a list of models for the implementer's 1st, 2nd... repair
after a failed check, so a stubborn failure moves to a stronger model.

`POST /tasks` takes an optional `Idempotency-Key` header. A repeat of the same request
returns the first answer (200 instead of 201) and queues nothing; the same key with a
different request is a 409. A task's `models` may hold `failover`, models that take a stage
over, in order, when its own model reports that its quota or credit is used up. A failed
stage is retried after a wait of `RUN_WORKER_RETRY_BACKOFF_SECONDS` (default 2), doubling
up to `RUN_WORKER_RETRY_BACKOFF_MAX_SECONDS` (default 60). A worker removes worktrees left
by a killed one when it starts.

`GET /providers` lists each provider with its state (`ready`, `unconfigured` or
`no_adapter`), the names of the credential variables and files found, and its catalog
models. It makes no call to any provider and shows no value, only names. It describes
the API's own environment, so a worker started elsewhere may differ.

For Anthropic's own API, use `anthropic:claude-opus-5-5@high` and set `ANTHROPIC_API_KEY`
(in the ignored `environment/local/local.secret.env`). The adapter uses the official SDK,
sends no forced tool choice (the newest models refuse it), replays thinking blocks
unchanged, and maps `effort` to `output_config.effort`. It has never called the real API:
it is tested against a mock transport only.

For Bedrock, use `bedrock:<model id or inference profile>@effort`. Credentials come
from boto3's usual lookup (a profile, environment or SSO), never from this repository;
`BEDROCK_REGION` (default `us-east-1`) and `BEDROCK_PROFILE` pick where and as whom.

That sends the task, repository files the agents read, the diff and check output to
the provider. Known models and their effort levels are in
`run_worker/models.toml`; `RUN_WORKER_MODELS_FILE` adds your own.

## GitHub

Give a profile `github = "owner/name"` and put a fine-grained token (Issues read,
Contents write, Pull requests write, for that repository only) in `GITHUB_TOKEN` in the
secret env file. Then:

```bash
curl -s http://127.0.0.1:8000/tasks/from-issue -H 'content-type: application/json' \
  -d '{"url":"https://github.com/owner/name/issues/7"}'
```

When the run is approved, the worker pushes the approved commit to the branch
`patchrelay/<run_id>` and opens a draft pull request that says `Closes #7`. It never
force-pushes and never merges; repeating it opens no second pull request. An issue has
one active run at a time (409 otherwise). The approval request names the repository
and says a draft pull request will be opened.

A label can start a run too. Set `GITHUB_WEBHOOK_SECRET` and
`GITHUB_TRIGGER_ACTORS=login1,login2` for the API, and point a GitHub `issues` webhook
at `POST /webhooks/github` (JSON, the same secret). Adding the label
`patchrelay:run` (`GITHUB_TRIGGER_LABEL`) queues the run. Nobody may trigger one until
actors are listed.

GitHub must reach the route, but the main API has no login, so never put a tunnel in
front of it. `docker compose up --build --detach webhook` starts a second app
(`src/app/webhook_main.py`) on `127.0.0.1:8001` that serves only `/health` and
`POST /webhooks/github`. Point a tunnel at that port, for example
`cloudflared tunnel --url http://127.0.0.1:8001` (no account; the URL changes on every
start), and give GitHub `https://<tunnel>/webhooks/github`, content type
`application/json`, the secret, and the `Issues` event only.

### GitHub App (instead of a personal token)

A GitHub App gives short-lived tokens narrowed to one repository and to Contents write,
Pull requests write and Issues read ([ADR 0007](docs/adr/0007-github-app-provider.md)).
Create it under your account's Settings, Developer settings, GitHub Apps:

1. Permissions: Contents *Read and write*, Pull requests *Read and write*, Issues
   *Read-only* (Metadata read-only is added for you).
2. Subscribe to the `Issues` event. Webhook URL `https://<tunnel>/webhooks/github`,
   content type JSON, and a secret (the same `GITHUB_WEBHOOK_SECRET`).
3. Generate a private key and keep the `.pem` outside the repository, for example
   `~/.patchrelay/github-app.pem` with mode 600.
4. Install the App on the repository, and note the App id and the installation id (the
   number at the end of the installation's settings URL).
5. In `environment/local/local.secret.env` set `GITHUB_APP_ID`,
   `GITHUB_APP_PRIVATE_KEY_FILE` (the host path) and `GITHUB_APP_INSTALLATION_ID`. With
   an App id and a key file set, `GITHUB_TOKEN` is ignored. Compose reads the key from
   `~/.patchrelay` inside its containers as `/profiles/github-app.pem`.

## Skills and evals

Each model role starts from a versioned skill file in
`src/app/modules/execution/agents/skills/` (`planning.md`, `implementing.md`,
`reviewing.md`). A run records every skill as `<version>@<digest>` in
`snapshot.skill_versions`. `RUN_WORKER_SKILLS_DIR` points a worker at another directory.

The evals run fixed tasks through the real worker and score them; see
[ADR 0006](docs/adr/0006-skills-and-evals.md):

```bash
uv run local-eval list
uv run local-eval run --label base --model anthropic:claude-opus-5-5@high
cp -r src/app/modules/execution/agents/skills /tmp/skills-b   # edit a file in it
uv run local-eval run --label tuned --model anthropic:claude-opus-5-5@high --skills /tmp/skills-b
uv run local-eval compare evals/reports/base.json evals/reports/tuned.json
```

A real model spends credits: measure one case first (`--cases bugfix-leap-year`). The
runs use the database `patchrelay_eval` and Docker (`python:3.13-slim`) for checks.

## Run

```bash
uv run local-build   # docker compose build
uv run local-run     # docker compose up
```

Both pass their arguments on to `docker compose`, e.g. `uv run local-run --build --detach`.
Then open http://127.0.0.1:8000/docs. `fastforge add` puts each client's services in
`compose.yaml`; AWS clients share one [Floci](https://github.com/floci-io/floci) emulator,
and `docker/floci/ready.d/` creates their resources once it is up. If a host port is
taken, pick another in the shell or in a `.env` file next to `compose.yaml`, e.g.
`POSTGRES_PORT=5433`.

To run only the app on the host, against the services in compose, point `uv run` at the
local files once per shell:

```bash
export UV_ENV_FILE="environment/local/local.config.env environment/local/local.secret.env"
uv run local-migrate   # starts postgres if it is down, then alembic upgrade head
uv run fastapi dev
```

`uv run local-migrate` passes its arguments to alembic (`uv run local-migrate downgrade -1`).
`uv run local-worker` migrates the same way and then runs the worker on the host. Under
`uv run local-run` the compose `migrate` service runs first, and the API waits for it.

## Workers

`fastforge create worker <name> --module <module> --queue redis|sqs` adds a taskiq task in
`src/app/modules/<module>/<name>_worker/`, and asks for the queue when `--queue` is
missing. Each queue's broker lives in `src/app/core/queues/<queue>_queue/`:

| Queue | Broker | Results | Worker service |
| --- | --- | --- | --- |
| `redis` | a Redis stream, with the Redis client's settings | kept in Redis for `TASKIQ_REDIS_RESULT_TTL` seconds | `redis-worker` |
| `sqs` | an SQS queue, with the SQS client's settings | none | `sqs-worker` |

The first worker on a queue adds its broker, its client if the app lacks it, and its worker
service in `compose.yaml`; the first queue also adds the taskiq-admin dashboard, which is at
http://127.0.0.1:3000/tasks after `uv run local-run --build`. Floci creates the SQS queue
locally; every other environment needs it in AWS, named by `TASKIQ_SQS_QUEUE_NAME`. To run a
worker on the host, with UV_ENV_FILE set as above:

```bash
docker compose up --detach redis taskiq-admin   # or floci for the SQS worker
uv run taskiq worker app.core.queues.redis_queue:redis_broker app.tasks
```

Queue a task with `await <name>_task.kiq(<Name>Event(...))`; `src/app/tasks.py`
imports every worker's task, so each worker process finds its own. `taskiq` is held below
0.13 in `pyproject.toml` until taskiq-aio-sqs supports it; lift the bound then.

## Settings

Settings come from environment variables only; every `config.py` names the variables it
reads, and an unset or empty one keeps its default. Each environment has a directory under
`environment/` with two files:

| File | Holds | Git |
| --- | --- | --- |
| `<env>.config.env` | hosts, ports, names and flags | tracked |
| `<env>.secret.env` | passwords and keys | ignored, except `local.secret.env` |

`local` feeds `uv run` and `compose.yaml`, which points the app at its own services, so its
secrets are the same throwaway ones the compose services use. `dev`, `test` and `prod` feed
each environment's deployment, which injects the real secrets.

`fastforge add` appends each client's variables to the matching file of every environment:
values in `local`, empty keys in the others. A variable already in a file keeps its value,
and a variable set in the shell wins over the files.

## Lint

```bash
uv run format
```

It runs `ruff check --fix` and `ruff format`, then pylint for the two checks ruff lacks:
code repeated across files for over 15 lines, and modules over 800 lines. Pylint checks
each Lambda on its own, since a Lambda shares no code with the app or another Lambda. The
pre-commit hook in `.pre-commit-config.yaml` runs it before each commit; if the project was
not in git when it was created, install the hook with `uv run pre-commit install`.

Last, `scripts/rules.py` checks the error handling ruff can't:

- FF001: a public function in a `router.py`, `service.py`, `worker.py`, `task.py` or
  `client.py` that awaits has a `try`/`except`, which raises that layer's own error from
  what it catches: a client its `<Name>ClientError`, a service its `<Name>Error`, a router
  an error from `core/exceptions.py`, and a worker its `<Name>WorkerError`.
- FF002: an `except` in those files raises, re-raises or logs, and never swallows.
- FF003: a function outside any class and without a decorator has a reason. In a terminal,
  `uv run format` asks for one and saves it in `commits/<git user.name>/<date>.md`, which
  the hook stages with the commit; without a terminal, it fails. fastforge keeps its own
  reasons in `commits/fastforge/`.

Silence one on one line with `# noqa: FF001`, and say why in a comment above it.

The rules live under `[tool.ruff]` and `[tool.pylint]` in `pyproject.toml`: modern syntax
for the Python in `requires-python`, FastAPI's `Annotated` dependencies, no blocking calls
in async code, complexity limits, and docstrings with an imperative summary line. Banned
APIs catch Pydantic 1 and SQLAlchemy 1 leftovers, and `os.environ` reads that bypass the
settings classes.

## Add code

```bash
fastforge create module <name>
fastforge create service <name> --module <module>
fastforge create worker <name> --module <module> --queue redis|sqs
fastforge add postgres   # or mongo, dynamodb, redis, s3, sqs
fastforge add lambda <name>
fastforge add cognito --claims claims.json
fastforge add traces      # OpenTelemetry, with the Aspire Dashboard on http://127.0.0.1:18888
```

Each module lives in `src/app/modules/<module>/`, each service in
`src/app/modules/<module>/<name>_service/`, each worker in
`src/app/modules/<module>/<name>_worker/`, each queue in
`src/app/core/queues/<queue>_queue/`, each client in
`src/app/client/<name>_client/`, and each Lambda in `lambdas/<name>/`.
Cognito sign-in lives in `src/app/core/cognito/`, and its middleware in
`src/app/core/startup/middlewares.py`.
