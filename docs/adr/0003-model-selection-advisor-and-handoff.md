# 0003: Model selection, executor and advisor roles, local discovery, handoff

Status: proposed for M3 (December 9, 2026). The owner approved the direction in
conversation; the details below are open to review before implementation.

## Context

PatchRelay must not depend on one model or one vendor, must let the owner choose the
reasoning effort, and must be able to hand a run from one provider to another. The
t3code repository (a control plane for coding agents) was studied for ideas. We adopt its
selection model, honest capabilities, usage-limit errors and eval shape. We do not
adopt its CLI-agent drivers: PatchRelay owns the tool loop and enforces permissions in
the application (see ADR 0002), which a CLI agent running its own tools would bypass.

## Model selection

`ModelSelection {provider, model, effort}`, stored in `RunSnapshot`, so a resumed run
keeps it. A catalog file lists each model's supported effort levels, context window and
prices. An adapter maps the level to its API (OpenAI `reasoning.effort`, Anthropic and
Bedrock thinking or effort settings). An unsupported level degrades to the nearest one
and the event log records that it did. Defaults are set per stage in the repository
profile; `POST /tasks` may override them.

The catalog (`run_worker/models.toml`) declares the effort levels of known models; the
worker reads it, never provider names. A model missing from it keeps the effort as
requested. The planning stage resolves the task's request, the repository profile and
the worker default into one pinned plan stored in the snapshot, so a resumed run keeps
its models. A `ProviderRegistry` builds adapters lazily; one that is missing or not
configured blocks the run instead of retrying.

## Executor and advisor

A stage is run by an **executor** model, which owns the tool loop. An optional
**advisor** is a stronger model, for example Opus advising a Sonnet executor.

- The advisor never calls tools and never edits. It receives context that PatchRelay
  builds (task, plan, current diff, check output) and returns guidance as text.
- The executor reaches it through an `ask_advisor` tool with a per-stage call limit.
  The worker also consults it at fixed points: before implementing and before a repair.
- Advisor tokens count against the run budget and are logged separately.
- The selection is `{executor, advisor | none}` per stage and is stored in the snapshot.
- The reviewer is its own selection and may differ from both.

This is also the first cost lever: the cheaper model does the long tool loop, and the
expensive one is paid for a few short consultations.

## Providers

Bedrock, Anthropic, OpenAI and Gemini, each an adapter of `ModelProvider`; the order
follows the credentials available. A `usage_limit` error subtype triggers failover to
another selection instead of a retry. Built: `UsageLimitError`, and `ModelPlan.failover`,
the models that take the stage over in order; it is pinned with the plan. The stage reruns
on the next model within the same attempt and says so in its summary; the last model's
error is an ordinary stage error. The adapters' mapping of provider errors to it is
unverified. Local discovery (`GET /providers`) lists API keys
in the environment and AWS credential files, probing passively: it starts no session,
calls no provider and returns only the names of what it found, never a value. Built:
`provider_service/`; not built: the probe of a local server. It reports the API
process's environment, which can differ from a worker's, and `ready` means an adapter
and a credential source exist, not that calls succeed.

## Handoff

`HandoffPackage v1` (`domain/handoff.py`) holds the exact snapshot and readable views
of it: goal, acceptance criteria, constraints, revision (branch, base and head SHA),
evidence, findings, hypotheses, completed operations, the operation that had started,
and the remaining work. Its content hash is a SHA-256 over the canonical JSON of
everything else.

- **Evidence is only what was observed on the current head.** Check results of an older
  head are left out. Reviewer findings count only if the review came after the last
  implementation; otherwise they become hypotheses. Hypotheses are never evidence.
- **The ledger** is `completed_operations` in the snapshot: the branch and each commit a
  stage made, with the Git object they left. `in_flight` is the started operation. No
  new table: a handoff needs no migration, and old snapshots load with defaults.
- **Import is a compare-and-swap.** One conditional `UPDATE` requires the exported
  `lease_generation`, `last_event_seq` and status, and no live lease. It raises the
  generation, which fences any former owner. Of two imports of one package, one wins; a
  second use of a package is a 409.
- **Workflow change, approved by the owner:** a handoff reopens a `queued` or `blocked`
  run at the stage that stopped it, with its budget unchanged. A running run, or one
  with a live lease, is refused. New models travel beside the package, since the hash
  seals it. They replace the request and clear the pinned plan, and the next stage
  pins them (advisor included). A handoff without models keeps the pinned plan.
- **Checks that need Git run in the worker, not in the API.** The API has no repository
  paths, because profiles belong to the worker. Before every stage the worker confirms
  that each recorded commit exists, that the head descends from the base, and that the
  head contains the last commit the ledger records (the owner may have added more). If not, the stage is blocked and not
  retried. A commit made just before a crash is still found by the step trailer.
- **Code versions.** The package version is a literal, and a policy the code does not
  know is refused at export, import and claim.
- **Framework checkpoints.** LangGraph only routes and persists nothing, so there is no
  checkpoint to put behind an adapter. If a framework with its own state replaces it,
  its state stays an implementation detail behind the snapshot.
- **Not built yet:** creating a run from a package on another instance, and the Git
  bundle that goes with it; and anything that produces hypotheses, since no agent does.

## Decision model

Phase 0 logs every model call (stage, role, model, effort, tokens, estimated cost,
outcome). Phase 1 is deterministic: stage routing, an escalation ladder on failed
checks, and cheap models for commit text and log summaries. Phase 2, a learned router,
waits for M5 evals and real data.

**Built (phase 0).** Each provider turn, executor or advisor, is a `ModelCall` (role,
selection with effort, tokens, cost) in the `calls` of the `stage.completed` event; the
stage's outcome is on that event. The cost is `tokens x price` from the catalog, where
`input_per_million` and `output_per_million` are optional per model. The bundled catalog
has no prices, because none was verified: an owner who wants costs adds them in the
models file, and a call without both prices has no cost, never a zero. `GET
/runs/{id}/usage` adds the log up by role and model and says how many calls were left
unpriced. A stage that raised an error never returned its calls, so they are not logged.

**Built (phase 1, the ladder).** `ModelPlan.repair` lists the implementer's models for
its 1st, 2nd... repair; the last one repeats. A repair is an implementer run that follows
a failed check or requested changes and has spent a repair from the budget; a round the
owner asked for spends none and starts again from the stage's own model. The ladder is
pinned with the plan, so a resumed or handed-over run climbs the same rungs. Not built:
cheap models for commit text and log summaries, since nothing in the system produces
either with a model yet.

## Consequences

CLI agents stay out of the core. They may return as an optional adapter that exports a
context package and receives a patch tied to a base SHA, as the system design describes.
