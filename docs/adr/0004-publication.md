# 0004: Publishing an approved change as a draft pull request

Status: accepted for M4 (December 13, 2026). The owner asked for the publication
stage in conversation; the webhook and delivery de-duplication are not part of it.

## Context

A run that came from a GitHub issue ends today with a local branch. The design (section
4, step 5) wants it pushed and opened as a draft pull request that links the issue,
and wants a repeated request to leave at most one pull request.

## Decision

**Publication is part of `delivering`.** No new stage and no new status. Delivering
already runs after the approval and already checks that the branch is still at the
approved head. Publishing happens after that check, and only when the task came from a
GitHub issue and its profile names a GitHub repository. A local run finishes exactly
as before and never touches GitHub. A stage added after `delivering` would also have
swept the runs already waiting for approval into it.

**What is pushed.** The approved head SHA, as `<sha>:refs/heads/<branch>`, never the
branch name, so nothing can slip in between the check and the push. A push is never a
force push.

**Where the credential goes.** Not to `origin`: the owner's clone may hold their own
credentials, and a push through it would bypass the fine-grained token. The worker
pushes to `https://github.com/<owner>/<name>.git`, with credential helpers off, and
passes the token from `TokenProvider` through `GIT_CONFIG_*` environment variables as
an `http.extraHeader`. The token is never in argv, in a URL, in `.git/config` or in an
error message. The base URL is a setting, so tests push to a local bare repository.

**Repeating is safe.** Before pushing, the worker reads the branch on the remote:
at the approved SHA means nothing to push; at any other SHA means the run is blocked,
because someone else owns that branch. Before opening a pull request it looks one up by
head and base, in any state, and reuses it. A worker that stopped after the push and
before the pull request therefore finishes with exactly one pull request.

**The approval names the publication.** For a GitHub run the approval target reads
`<owner>/<name>: <branch> -> <base>, as a draft pull request`, so the owner approves
exactly what will happen.

**The ledger keeps Git objects only.** The pull request number and URL go in the
run's result and in the stage's event, not in `completed_operations`, whose entries are
resolved as Git revisions on every resume.

**One active run per issue.** `runs.issue_key` (`owner/name#number`) is set when a run
is made from an issue, with a partial unique index over the runs that are not in a
terminal status. The database refuses a second one, so two requests cannot race; the
route answers 409 and names the run that is active. A finished run frees the issue.

## Consequences

- A draft pull request needs a public repository or a plan that allows drafts. GitHub
  answers 422 otherwise, and the run is blocked with that reason.
- A rejected token or missing permission blocks the run. A network failure is retried
  by the stage's usual attempts.
- The webhook, its HMAC check and delivery de-duplication remain to be built; they
  reuse the one-run-per-issue rule.
- A GitHub App replaces `StaticTokenProvider` later without touching this code.
