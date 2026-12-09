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
another selection instead of a retry. Local discovery (`GET /providers`) lists API keys
in the environment, AWS credentials and a local server, probing passively: it starts no
session and never reads or stores credentials in the repository.

## Handoff

`HandoffPackage v1`: the snapshot, a manifest, a content hash, constraints, hypotheses,
verified findings with evidence references, and the exact head SHA (plus a Git bundle
across machines). Import checks the schema version, the hash and that the head descends
from the base, then takes ownership by compare-and-swap on the lease generation. An
`operations` ledger records completed external actions: resume skips completed ones and
checks started ones against the real state before repeating them.

## Decision model

Phase 0 logs every model call (stage, role, model, effort, tokens, estimated cost,
outcome). Phase 1 is deterministic: stage routing, an escalation ladder on failed
checks, and cheap models for commit text and log summaries. Phase 2, a learned router,
waits for M5 evals and real data.

## Consequences

CLI agents stay out of the core. They may return as an optional adapter that exports a
context package and receives a patch tied to a base SHA, as the system design describes.
