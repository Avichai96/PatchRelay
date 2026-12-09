# 0002: Agents, tool-calling providers and where the worker runs

Status: accepted for M2 (December 8, 2026). The owner approved the agent layout; the
other choices are open to their review.

## Agents

`modules/execution/agents/` holds `BaseAgent` (abstract) and one subclass per role:
planner, implementer, reviewer. `BaseAgent` owns the tool loop and its limits; a
subclass declares its instructions, tools and how its answer becomes a stage result.
The provider is injected. `checking` and `delivering` need no model and no agent.

## ModelProvider contract

The M1 `complete(request)` call cannot express tool use. It becomes
`open(request) -> ProviderSession` and `session.send(tool_results) -> ProviderTurn`.
Every turn is a list of tool calls; the agent's answer is a call to its `finish` tool,
so no adapter parses free text. A provider keeps its own conversation items inside the
session. They never enter `RunSnapshot`: a resumed stage starts a new session.

## LangGraph

Adopted, as the design asks, to route stages (`run_worker/graph.py`). It runs without
a checkpointer: the snapshot is the only state of record. The approval interrupt is
the `waiting_for_approval` status with no lease, not LangGraph's `interrupt()`.
`domain/workflow.py` still decides every transition.

## Git as the recovery point

Each stage attempt gets a fresh detached worktree. The run's branch
`patchrelay/<run_id>` moves only through `git update-ref <new> <expected old>`, so a
stale worker, which the database lease cannot stop from touching files, cannot move
it. A commit carries `PatchRelay-Step`, and recovery adopts a commit that reached the
branch before the database.

## Where the worker runs

The worker runs on the host. In a container it would need the Docker socket, which is
root-equivalent, and a mount of every target repository. The M1 `worker` compose
service is removed; compose still runs PostgreSQL, migrations and the API.

## Repository profiles

A task names a repository; paths, checks and protected paths come from the owner's
profile file (`RUN_WORKER_REPOSITORIES_FILE`), never from the task, the model or the
repository under work. Check commands run in Docker without a network by default.

## Frozen transactions

A worker stopped inside an open write (SIGSTOP, a sleeping laptop) kept its run's row
locked, so no other worker could claim it. Every connection now sets
`idle_in_transaction_session_timeout` (`POSTGRES_IDLE_TRANSACTION_SECONDS`, 10).

## Repair budget

Automatic repairs (a failed check or a blocking finding) are bounded. A change the
owner requests spends none and renews them, so it cannot leave a run blocked for good.

## Trade-offs

- A stage interrupted mid-way repeats its model calls.
- `apply_patch` is an exact text replacement, not a unified diff.
- A protected path is refused outright; pausing for its approval comes later.
