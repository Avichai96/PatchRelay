# Handoff

Updated December 13, 2026.

## State

- Task and milestone: **M3 (model selection, advisor, handoff) is built and verified with
  scripted providers, and the OpenAI path ran once for real.** The key is in
  `environment/local/local.secret.env` (ignored by git). On December 13, 2026,
  `openai:gpt-5.5@medium` fixed the demo repository's `add()` bug end to end: plan,
  patch, registered check in Docker (passed), review (no findings), and an approval
  request for a one-line diff. The run was left waiting for the owner's approval. The
  usage log counted 11 calls, 8,265 input and 500 output tokens, with no cost because no
  prices are set. The first attempt failed on `credit_balance_exhausted`, which is how the
  usage-limit code was found.
- Also run for real that day, on the same demo repository: an advised run (`gpt-5.5`
  executor, `gpt-5.4-mini` advisor: one advisor call of 341 input and 94 output tokens,
  advisor budget charged apart), and a handoff (a run blocked on the missing provider
  `anthropic` was exported, imported with `openai:gpt-5.5@medium`, resumed at planning,
  and reached the same one-line diff; a second import of the package is refused). The
  A fourth run proved the portability test on real models: `gpt-5.5` planned,
  implemented and passed the check (commit `db513e3aeb`, in the ledger), the run blocked
  at review on an uninstalled provider, and after a handoff `gpt-5.4@medium` reviewed the
  same head, so the approval request names that SHA. This is two models of one vendor, so
  the criterion of two real providers stays open until a second vendor answers a call.
  The four runs wait for the owner's approval; nothing was approved on their behalf (the
  session's permission check refused it, correctly: approval is the owner's). Not run
  for real: failover and Bedrock (`Operation not allowed`).
- The Anthropic adapter (`client/anthropic_client/`, the official `anthropic` SDK) is
  written from the `claude-api` skill. First real run (run `1aa49156-7cba-4b97-9464-c67a21f8a12b`,
  `claude-sonnet-5-5@medium` for every stage): the demo bug was fixed end to end, the
  run reached `waiting_for_approval` with the one-line diff, 8 calls, 12,219 input and
  774 output tokens, estimated cost 0.032178. This verifies, against the real API: the
  SDK's request and auth (the key is also accepted both as `x-api-key` and as `Bearer`
  on `/v1/models`), `output_config.effort`, `tool_choice: auto` giving a tool call, the
  replay of assistant content between turns, and the usage counts. Not verified: the
  credit-balance error text that maps to a usage limit, `claude-opus-5-5` itself (only
  Sonnet ran), and the prices (the skill's cached table, 2026-11-03). The run is
  waiting for the owner's approval; it was not approved here. The adapter does not
  enable the server-side refusal fallbacks (`ModelPlan.failover` is the application's own
  route for a usage limit only; a refusal is a stage error). This is the first run on a
  second real vendor. Cross-vendor handoff, run `05971df8-1d77-4750-bbd7-0962523c797a`: `gpt-5.5@medium` planned
  and implemented (commit `46adbe7c54`, checks passed), the reviewing stage blocked on an
  uninstalled provider (`gemini`), the package was exported and imported with
  `claude-sonnet-5-5@medium` for reviewing, and Anthropic reviewed the same head; the
  approval request names `46adbe7c54`. This closes the two-real-providers criterion for
  OpenAI and Anthropic. It also showed that an unknown model on an installed provider
  (`claude-x`) fails the stage on the API's 404 and ends the run as `failed`, which a
  handoff cannot import (409); only an uninstalled provider blocks.
- Migrations in the run scripts: `uv run local-migrate` (starts PostgreSQL with
  `--wait`, then `alembic upgrade head`; its arguments go to alembic) and
  `uv run local-worker` (the same, then the host worker). Compose already ran the
  `migrate` service before the API. Verified on an empty database (three revisions
  applied, five tables), on the current one (no change) and with `current`; the worker
  started after the migration. `uv run local-run` now builds first, because a stale image lacked the newest revision
  and its `migrate` service failed. Not built: a check in the worker or API that refuses to
  start on an out-of-date schema.
- M4 is built and committed (`a4095d4`, `f300b78`, `e0a954e`, `5a58365`, pushed to
  `origin/master`). Tests use fakes; one real issue-to-PR run has also been made (below):
  - Publication ([ADR 0004](adr/0004-publication.md)): `delivering` pushes the approved
    SHA to `patchrelay/<run_id>` on `https://github.com/<owner>/<name>.git` and opens a
    draft PR that says `Closes #N`, only for a task made from an issue whose profile
    names that repository (`run_worker/publisher.py`). The token goes to `git` in that
    process's environment (`GIT_CONFIG_*`, an `http.extraHeader`), not in argv or a URL.
    It reads the remote branch first (same SHA: no push; another SHA: blocked), and looks
    up the PR by head and base in any state before opening one, so a repeat opens none.
    GitHub refusals (401/403/404/422) block the run; other failures retry. The approval
    target names the repository and the draft PR. `RunResult.pull_request_url` holds it.
  - One active run per issue: `runs.issue_key` and a partial unique index
    (migration `027f2864c377`); `POST /tasks/from-issue` answers 409 naming the run.
  - Webhook ([ADR 0005](adr/0005-webhook-intake.md)): `POST /webhooks/github`, HMAC over
    the raw body, label `GITHUB_TRIGGER_LABEL`, senders `GITHUB_TRIGGER_ACTORS` (none
    allowed by default), deliveries stored by id in `webhook_deliveries` (migration
    `e363d621079f`) in the run's own transaction, so a redelivery repeats the first answer.
  - **First real run (December 14, 2026).** Issue `Avichai96/test-code-factory#1`
    ("Add POST /text/reverse ...") was imported with `POST /tasks/from-issue`; run
    `58491800-8f56-4627-8fc4-18c76879ab9a`, task `eb4122e3-1b4b-429b-8980-403b4c7fc44b`,
    model `anthropic:claude-opus-5-5@high` (worker started with
    `RUN_WORKER_DEFAULT_MODEL=anthropic:claude-opus-5-5@high uv run local-worker`).
    The model produced commit `11871df` (endpoint, `TextTools.reverse`, four tests); the
    `tests` check passed in Docker (8 passed, no findings). The owner approved it, the
    worker pushed `patchrelay/58491800-...` and opened draft PR #2
    (https://github.com/Avichai96/test-code-factory/pull/2); the run is `completed`.
    So the token's permissions suffice (push, PR lookup, PR creation) and a draft PR was
    accepted. Evidence: the worker log lines (GET `/pulls?head=...` 200, POST `/pulls`
    201) and `GET /runs/<id>`. Not checked by me: the PR body text on GitHub. The owner
    merges by hand; PatchRelay never merges.
  - **Second real run (December 14, 2026).** Issue `Avichai96/test-code-factory#3`
    ("Add GET /text/stats ...") through the API in Docker (profiles mount), run
    `900383e6-39ad-441d-bbb8-be47239835a4`, task `5e4afbb2-ae4f-4e9d-8668-89fe2a8dcf82`,
    same model and worker. First attempt, no findings; commit `f50fb9f` (endpoint,
    `TextTools.stats`, five tests); the `tests` check passed in Docker (13 passed). The
    model added a `max_length=10_000` limit the issue did not ask for; the owner
    approved it as is. Published as draft PR #4
    (https://github.com/Avichai96/test-code-factory/pull/4), run `completed`. PR #2 of
    the first run had been merged by the owner before this run started, and the test
    clone was fast-forwarded to it, so the model started from `main` with
    `/text/reverse`. Evidence: worker log (GET `/pulls?head=...` 200, POST `/pulls` 201)
    and `GET /runs/<id>`. The PR body was not read by me.
  - Setup found by this run, then fixed (uncommitted): the API in Docker could not see
    `~/.patchrelay/repositories.toml`. `compose.yaml` now mounts `${PATCHRELAY_HOME:-~/.patchrelay}`
    read-only at `/profiles` and sets `RUN_WORKER_REPOSITORIES_FILE` for the app, so
    `uv run local-run` imports issues; checked live (an unregistered repository now gets
    "is not registered", not `FileNotFoundError`). The profiles' `path` values stay host
    paths; only the worker uses them. The worker's default model is still `fake:fake`
    unless `RUN_WORKER_DEFAULT_MODEL` is set.
  - Startup schema guard (uncommitted): `core/startup/schema.py` (`SchemaGuard`) compares
    `alembic_version` with the newest revision in `migrations/`; the API lifespan and the
    worker refuse to start with `SchemaOutOfDateError` naming both revisions and
    `uv run local-migrate`. No migrations directory: a warning, no check. Tests:
    `tests/integration/test_schema_guard.py` (4). `uv run pytest`: 244 passed in 269 s at that point;
    format and `mypy --strict` clean.
  - **Public receiver and first real webhook run (December 14, 2026).** The main API
    has no login, so a tunnel must never point at it. `src/app/webhook_main.py` is a
    second app that serves only `/health` and `POST /webhooks/github`; `compose.yaml`
    has it as the `webhook` service on `127.0.0.1:${WEBHOOK_PORT:-8001}`
    (`docker compose up --build --detach webhook`). `cloudflared tunnel --url
    http://127.0.0.1:8001` (installed with Homebrew, quick tunnel, no account) gave a
    temporary URL; the owner added a GitHub webhook on `Avichai96/test-code-factory`
    (`Issues` event, JSON, the secret from `local.secret.env`, which now holds
    `GITHUB_WEBHOOK_SECRET` and `GITHUB_TRIGGER_ACTORS=Avichai96`). Deliveries seen in
    `webhook_deliveries`: `ping`, `opened` and `status_changed` ignored with a reason,
    and the `labeled` event for issue #5 answered 202 and queued run
    `6a241880-45e2-425c-890e-4898aa490240` (task `e0a70714-0fc9-4dd6-9907-91f62e211f0b`).
    The model added GET `/text/upper` (commit `c431f41`, three tests, `tests` check
    passed, 11 passed, no findings; again an unrequested `max_length=10_000`). The owner
    approved it; the worker opened draft PR #6
    (https://github.com/Avichai96/test-code-factory/pull/6) and the run is `completed`.
    The error handlers moved to `core/startup/errors.py` so both apps share them.
    The quick tunnel's URL changes on every restart and dies when the Mac sleeps; then
    the GitHub webhook must be given the new URL. Not checked by me: the PR body on
    GitHub; a redelivery of a real delivery from GitHub's "Recent Deliveries".
  - Test isolation: the integration harness strips `GITHUB_TOKEN`,
    `GITHUB_WEBHOOK_SECRET`, `GITHUB_TRIGGER_ACTORS` and `GITHUB_TRIGGER_LABEL` from the
    environment of the processes it starts (a real secret in the env file had broken
    `test_without_a_secret_every_delivery_is_refused`).
  - Not built: the GitHub App provider, installation and repository id checks, a
    stable (named) tunnel or deployment of the receiver.
- M5 is built and **not committed** (December 14, 2026, on top of `39b5a0d`;
  [ADR 0006](adr/0006-skills-and-evals.md)):
  - Skills: `agents/skills/{planning,implementing,reviewing}.md` with a `version` in
    front matter; `SkillCatalog` loads them at worker start (a bad file stops the
    worker); agents take a `Skill` and no longer hold instructions; each stage records
    `<version>@<digest>` in `snapshot.skill_versions`; `RUN_WORKER_SKILLS_DIR` selects
    another directory. The advisor's prompt stays in code.
  - Evals: `src/app/modules/evaluation/` (`EvalCase`, `EvalRepository`, `Grader`,
    `EvalRunner`, `EvalReport`, `Comparison`, `EvalCli`); `uv run local-eval
    list|run|compare`; own database `patchrelay_eval`; 17 cases in `evals/cases/`
    (7 bug fix, 7 feature, 3 ambiguous; 6 of them are the harder ones below), each with hidden tests and a `solution/`.
    `commits/AvichaiCohen/2026-12-14.md` holds the FF003 reason for
    `scripts/local.py::evaluate`; `evals` is excluded from ruff.
  - **Real baseline** (`anthropic:claude-opus-5-5@high`, skills 1@0bef194c00cb /
    1@4e9d68a43c68 / 1@e2e345436289, one try per case): 11 of 11 passed, 254,165 tokens,
    $1.39 (estimate from the catalog), 296 s; a calibration run of one case cost $0.14.
    Report `evals/reports/base.json` (gitignored). The suite is saturated: it cannot show
    a skill getting better. Six harder cases were added (a bug whose cause is in a second
    file, a stale cache key, a visible test that encodes the bug, pagination with edge
    rules, a keyword-only option that must keep positional callers working, and a task
    that the repository's own rules say to stop and ask about). The same model passed
    all six on one try (`evals/reports/hard-base.json`: 159,550 tokens, $0.88, 193 s), so
    the suite is still saturated for this model.
  - **First skill comparison, and its correction (December 14, 2026, real model).** With
    `anthropic:claude-haiku-5-5@low` one try per case gave 16 of 17: it failed
    `ambiguous-faster-report` by guessing (`haiku-low`, $0.054). A copy of the skills with
    one paragraph added to `planning.md` (stop with `blocked` when the task gives no
    target; label `1@0bef194c00cb` -> `1@9f33e7b8562a`) gave 17 of 17, and `local-eval
    compare` named that case. **That flip was noise.** Three tries per case on both
    configurations gave 51 of 51 each (`haiku-low-x3`: 1,131,336 tokens, $0.155, 860 s;
    `haiku-low-tuned-x3`: 1,111,021 tokens, $0.152, 790 s), so the original skills did not
    fail that case in three more tries and the paragraph changed nothing measurable. This
    proves the compare path works and that one try per case supports no conclusion; it
    does not show a skill improving. Neither `claude-opus-5-5@high` nor
    `claude-haiku-5-5@low` is discriminated by the 17 cases; a harder suite or a still
    weaker model is needed. The tuned skills are not in the repository; the copy was in a
    scratch directory.
  - Not built: review evals (no review-only run mode exists; a workflow change needs its
    own decision).
- GitHub App provider is built, verified against mocks only, and **not committed**
  (December 14, 2026; [ADR 0007](adr/0007-github-app-provider.md)):
  - `AppTokenProvider` (`github_client/token.py`) signs an RS256 JWT (valid 9 minutes),
    finds the installation (or uses `GITHUB_APP_INSTALLATION_ID`), and mints an
    installation token narrowed to one repository and `contents: write`,
    `pull_requests: write`, `issues: read`. Tokens are cached in memory until five
    minutes before expiry and never stored; the key is read from
    `GITHUB_APP_PRIVATE_KEY_FILE` on each mint and never appears in an error.
    `GITHUB_APP_ID` plus the key file select the App and make `GITHUB_TOKEN` ignored.
    `GitHubHttp` (`github_client/http.py`) now sends every request and maps statuses.
  - The webhook ignores a delivery whose installation is not `GITHUB_APP_INSTALLATION_ID`
    (or has none) when that is set.
  - New dependency: `pyjwt[crypto]` (with `cryptography`) in `pyproject.toml` and `uv.lock`.
  - Compose gives the API and webhook containers `GITHUB_APP_PRIVATE_KEY_FILE:
    /profiles/github-app.pem`, i.e. `~/.patchrelay/github-app.pem` on the host.
  - **No real GitHub App was used.** Tests: `tests/unit/test_github_app.py` (16),
    `tests/integration/test_webhook.py` (one new test). `uv run pytest`: 337 passed in
    300 s; format and `mypy --strict` clean.
  - Not built: the repository id check, per-stage permission narrowing, and a cache
    shared between processes.
- Finding, fixed: the implementing stage got `rate_limit_exceeded` (429) twice and
  succeeded on its third and last attempt, because a rate limit spent a stage attempt.
  The OpenAI adapter now waits as `Retry-After` asks (else 1, 2, 4... seconds) and tries
  again up to `OPENAI_MAX_ATTEMPTS` (6) times, for 429, 502, 503 and 504. A wait over
  `OPENAI_MAX_WAIT_SECONDS` (60) is left to the stage's own backoff. Verified with a mock
  transport only; the next real run will show it. Up to 6 waits of 60 s can approach the
  900 s stage timeout on a very slow stage; not changed.
- Branch: `master`, at `5a58365` (pushed); the results below were measured on the same
  tree before it was split into commits. Earlier results for M3 are kept further down.
- Verification, from the repository root with
  `UV_ENV_FILE="environment/local/local.config.env environment/local/local.secret.env"`
  and Postgres up (`docker compose up --detach --wait postgres`):
  `uv run format` passed, `uv run --with mypy mypy --strict src migrations` passed, `uv run pytest` gave 302 passed in 296 s (December 14, 2026, on the tree
  with M5 uncommitted; 250 passed in 279 s before it, with the schema guard, the receiver and the test isolation; `mypy --strict`: 147 files
  clean). It was 240 passed in 271 s on December 13 with the M4 work.
  Before M4 it was 218 passed. Three tests failed once each under machine load in an
  earlier run and passed alone; the cause is not found.

## Completed

- M3 so far (see ADR 0003 and the "Next action" list): model selection with effort, the
  Bedrock adapter (unverified), the advisor, handoff between providers, `GET /providers`,
  the model call log with `GET /runs/{id}/usage`, the repair ladder, idempotent
  `POST /tasks`, usage-limit failover, retry backoff and a worktree sweep.
- Earlier:

- M1: task API, persisted runs, leases, SSE replay.
- `BaseAgent` with planner, implementer and reviewer; tools `read_file`, `search_code`,
  `apply_patch`, `get_diff`, `run_check`.
- A branch and disposable worktrees per run; a commit is the recovery point and is
  adopted after a crash.
- Registered checks in Docker (no network, read-only mount); bounded repair loop.
- `POST /runs/{id}/approvals`, idempotent and bound to the request and head SHA; a
  moved branch invalidates the approval.
- OpenAI Responses adapter; LangGraph routing.
- Fix: a worker frozen inside a write no longer keeps its run locked.

## Decisions

[ADR 0001](adr/0001-postgres-queue-worker.md),
[ADR 0002](adr/0002-agents-tools-and-local-execution.md). The owner approved the agent
layout. Open to their review: the host worker, LangGraph without a checkpointer, and
refusing (not pausing on) protected paths.

## Verification

Environment: [FastForge setup](FASTFORGE.md#verified-commands). Database, git, Docker,
API and worker processes are real; **every model answer is a fake or a script**.

| Command | Result |
| --- | --- |
| `uv run format` | passed |
| `uv run --with mypy mypy --strict src migrations` | passed (84 files) |
| `uv run alembic upgrade head`, `uv run alembic check` | passed, no drift |
| `uv run pytest` | 54 passed, three runs in a row |
| Owner exercise below | completed one run |

One earlier run failed once in `test_a_stale_owner_that_wakes_up_cannot_write`. It did
not reproduce in repeats. Its duration pointed to a locked row, which
`test_a_worker_frozen_inside_a_write_does_not_keep_the_run` reproduced and now covers;
that this was the cause of that one failure is an inference.

| Requirement | Tests |
| --- | --- |
| Bug fixed, checked, reviewed, delivered | `integration/test_code_fix.py` |
| Failing check and requested changes loop back | `integration/test_code_fix.py` |
| Commit adopted once after a crash | `test_a_commit_made_before_a_crash_is_adopted_once` |
| Paths, symlinks, protected files, tool allowlist | `unit/test_tools.py` |
| M1 leases, recovery, replay | `integration/test_acceptance.py`, `test_lease.py` |
| OpenAI request shape and errors | `unit/test_openai_client.py` (mock transport) |

**Unverified:** the OpenAI adapter against the real API, including its `usage` field
names (the token budget depends on them); loss of PostgreSQL or Docker during a run;
checks that need dependencies or a network.

## Known limits

- No cancel or answers endpoints, so a run cannot pause to ask a question.
- No `operations` or `outbox` tables from the design; the commit trailer covers the one
  external action so far.
- No export/import; one provider adapter. Both are M3.
- `POST /tasks` is idempotent only when the client sends an `Idempotency-Key`. There is
  no authentication: the approver is `owner`.
- The API accepts any well-formed repository name; the worker blocks unknown ones.
- A run keeps its `patchrelay/<run_id>` branch; nothing cleans old branches. A worker
  removes worktrees older than twice the stage timeout when it starts, not while it runs.
- A failed model call repeats the whole stage, after a wait that doubles from
  `RUN_WORKER_RETRY_BACKOFF_SECONDS` (default 2) up to `..._MAX_SECONDS` (default 60).
  The calls of a stage that errored are not in the usage log.
- Failover on a usage limit is verified for one real code only: OpenAI answered 429
  `credit_balance_exhausted`, which is mapped. `insufficient_quota`,
  `billing_hard_limit_reached` and Bedrock's `ServiceQuotaExceededException` come from
  documentation, not from a real refusal.
  The next stage starts on the primary model again, since nothing marks it as spent.
- The approval diff is cut at 200,000 characters, with a notice.

## Owner exercise

One task from the API to an approved commit, killing the worker on the way. It uses
the fake provider, which only adds a note file: submitting a real bug waits for a model
API key.

```bash
export APP_PORT=8010 POSTGRES_PORT=5433 UV_ENV_FILE="environment/local/local.config.env environment/local/local.secret.env"
export DEMO=$(mktemp -d)
export RUN_WORKER_REPOSITORIES_FILE=$DEMO/repositories.toml RUN_WORKER_WORKTREE_ROOT=$DEMO/worktrees
export RUN_WORKER_LEASE_SECONDS=6 RUN_WORKER_HEARTBEAT_SECONDS=2 FAKE_PROVIDER_DELAY_SECONDS=3
docker compose up --build --detach
uv run python -c 'import os, pathlib; from tests.repos import DemoRepository, PASSING_TEST; DemoRepository(pathlib.Path(os.environ["DEMO"]), test=PASSING_TEST)'
curl -s --retry 20 --retry-delay 1 --retry-all-errors http://127.0.0.1:8010/health

uv run python -m app.modules.execution.run_worker > $DEMO/first.log 2>&1 &
RUN_ID=$(curl -s http://127.0.0.1:8010/tasks -H 'content-type: application/json' -d '{"repository":"demo","title":"Add a note"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["run_id"])')
curl -sN --max-time 5 http://127.0.0.1:8010/runs/$RUN_ID/events | grep '^event:'
pkill -9 -f 'app.modules.execution.run_worker'

uv run python -m app.modules.execution.run_worker > $DEMO/second.log 2>&1 &
curl -sN --max-time 30 http://127.0.0.1:8010/runs/$RUN_ID/events | sed -n 's/^data: //p' | python3 -c 'import sys,json; [print(e["seq"], e["type"], e["stage"], e["attempt"], "resumed" if e["data"].get("resumed") else "") for e in map(json.loads, sys.stdin)]'

curl -s http://127.0.0.1:8010/runs/$RUN_ID > $DEMO/run.json
python3 -c 'import os,json; s=json.load(open(os.environ["DEMO"]+"/run.json"))["snapshot"]; print(s["approval_request"]["diff"]); [print(c["check_id"], c["status"], "exit", c["exit_code"], c["head_sha"]) for c in s["checks"]]'
BODY=$(python3 -c 'import os,json; a=json.load(open(os.environ["DEMO"]+"/run.json"))["snapshot"]["approval_request"]; print(json.dumps({"request_id":a["request_id"],"head_sha":a["head_sha"],"decision":"approved"}))')
curl -s http://127.0.0.1:8010/runs/$RUN_ID/approvals -H 'content-type: application/json' -d "$BODY"
curl -sN --max-time 20 http://127.0.0.1:8010/runs/$RUN_ID/events | grep '^event:' | tail -3
git -C $DEMO/demo log --oneline --all
pkill -f 'app.modules.execution.run_worker'; docker compose down
```

Expect a second `run.claimed` marked `resumed` about six seconds after the kill, then
the interrupted stage as attempt 2. A stream of a run awaiting approval stays open, so
`curl` ends at its `--max-time`. `pkill` stops every PatchRelay worker on the machine.

## Next action

1. M3 follows `docs/adr/0003-*`. Step 1a (model selection, effort, provider registry,
   catalog) is done. The Bedrock adapter is written and unit-tested against a stand-in
   client; it has never called Bedrock (see the smoke test in `docs/adr/0003-*` order),
   and the `output_config.effort` field is unverified (the account answers every Converse
   call with `Operation not allowed`; the owner chose to move on). Step 1c (advisor) is
   done and tested with the fake provider only: `agents/advisor.py`, `tools/advice.py`,
   `ModelPlan.advisor`, `Budget.advisor_tokens_remaining`. Step 2 (handoff) is built and tested with scripted providers: see ADR 0003.
   Step 3 (`GET /providers`) is done: `provider_service/`. It reports, per provider, the
   credential variable names and files found (never their values) and the bundled
   catalog models; it calls nothing, so `ready` for Bedrock does not mean it works. It
   describes the API process's environment, which may differ from a worker's. The local
   server probe named in ADR 0003 is not built.
   Step 4 (cost log and repair ladder) is done: `domain/calls.py`, `run_service/usage.py`,
   `ModelPlan.repair`. Prices exist only if the owner adds them; none are bundled. Not
   built: cheap models for commit text and log summaries.
   Step 5 is done: `Idempotency-Key` on `POST /tasks` (migration `c4f1a9d2b7e3`),
   `ModelPlan.failover` with `UsageLimitError`, retry backoff, and a worktree sweep at
   worker start. What is left needs the outside world: a real provider run (OpenAI key or
   working Bedrock), the Anthropic and Gemini adapters, and a real repository.
2. With a key and model from the owner (`OPENAI_API_KEY`, and `RUN_WORKER_DEFAULT_MODEL`, exported in
   the worker's shell), fix one small bug end to end and check each of these, none of
   which is verified:
   - `include: ["reasoning.encrypted_content"]` is accepted by the chosen model (a model
     without reasoning may refuse it).
   - The reviewer's `finish` schema, which has nested `$defs`/`$ref`, is accepted.
   - `usage` has `input_tokens` and `output_tokens`; the token budget relies on them.
   - The 900-second stage timeout is enough: a stage may take 40 turns of up to 180
     seconds each.
3. Then M3: second provider, export and import, cross-provider tests.

## M4 next action and exercise

Next: the owner reviews and merges PR #4 and PR #6 by hand (PR #2 is merged), then
`git pull` in the test repository. Commit the GitHub App work when the owner asks. To use it, the owner creates the App
(README, "GitHub App"), installs it on `Avichai96/test-code-factory`, and sets
`GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY_FILE` and `GITHUB_APP_INSTALLATION_ID`; then one
run proves it. Then, by the owner's
choice: harder eval cases and a second pass with a changed skill (the M5 exercise:
`cp -r src/app/modules/execution/agents/skills /tmp/skills-b`, edit one file, `uv run
local-eval run --label tuned --model <model> --skills /tmp/skills-b`, then `uv run
local-eval compare evals/reports/base.json evals/reports/tuned.json`; note that one try
per case cannot show an effect, use `--repeat 3`), a named tunnel for the receiver, Gemini, Bedrock and the Git-bundle handoff.
The six runs waiting for approval from earlier sessions are still waiting.

Exercise (about ten minutes, no GitHub needed). Run
`uv run pytest tests/unit/test_publisher.py -q`, then open
`src/app/modules/execution/run_worker/publisher.py`. Change
`publish` so it skips `find_pull_request`; `test_publishing_again_changes_nothing` now
fails with two pull requests. Put it back, and
explain why the pull request is looked up by head and base rather than remembered.
