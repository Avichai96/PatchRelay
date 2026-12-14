# 0005: Starting a run from a GitHub label

Status: accepted for M4 (December 13, 2026). The owner asked for the next stage after
publication in conversation.

## Context

The design (section 4, steps 2 and 3) lets a label on an issue start work, and
requires the delivery to be verified, de-duplicated by its id, and limited to one
active run per issue. Local URL import already works without an inbound endpoint.

## Decision

**One route, `POST /webhooks/github`.** It reads the raw body, so the signature is
checked against the bytes GitHub sent and not a re-serialisation. The HMAC-SHA256 is
compared in constant time. With no `GITHUB_WEBHOOK_SECRET` the route refuses every
delivery (503); a wrong signature is a 401 and nothing is stored.

**What starts work.** Only an `issues` event with action `labeled` and the label
`GITHUB_TRIGGER_LABEL` (default `patchrelay:run`), on a repository a profile registers,
by a sender listed in `GITHUB_TRIGGER_ACTORS`. With no actors listed nobody can start
a run, so enabling the webhook never lets anyone with access queue work. Everything
else that is correctly signed is acknowledged as `ignored`, with the reason.

**The task comes from GitHub's API, not from the delivery.** The delivery only names
the repository and issue number; the importer reads the issue with the integration's
token, as `POST /tasks/from-issue` does. Text in a delivery is never task data.
Installation and repository ids from the design arrive with the GitHub App; with a
single token, the registered repository and the actor list are the checks.

**Each delivery is remembered once.** `webhook_deliveries` is keyed by GitHub's
`X-GitHub-Delivery`. A run that a delivery queues commits in the same transaction as
its row, so there is no moment when one exists without the other. A redelivery finds
the row and returns the first answer with `duplicate: true`; it queues nothing and
does not call GitHub. A concurrent copy that loses the race reads the winner's row.

**A different delivery for a busy issue queues nothing.** The one-active-run-per-issue
rule of ADR 0004 holds across both entry points, so a second label, a removed and
re-applied label, or a URL import while a run is active each answer `busy` with the
active run. A finished run frees the issue.

**What is stored and what is retried.** Final decisions are stored: queued, ignored,
busy, rejected (closed, missing or unregistered). A failure to reach GitHub, or the
database, is a 502 or 503 and stores nothing, so GitHub's "redeliver" button works.

## Consequences

- A GitHub-side trigger needs a public HTTPS receiver or a relay in front of the API.
  This change does not provide one; it was tested with signed local requests only.
- The secret and the actor list are settings, so rotating either is a restart.
- The GitHub App will add installation and repository id checks and replace the token.
