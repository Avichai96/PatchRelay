# 0007: A GitHub App instead of a personal token

Status: accepted for M4 (December 14, 2026). The owner asked for the GitHub App
provider after the first real runs worked with a personal token.

## Context

The design (section 4, steps 1, 2 and 4) calls for a GitHub App: a short-lived
installation token with only the permissions the work needs, the installation id
checked on every delivery, and the token kept inside the integration. The first real
runs used a personal access token, which has broad and long-lived rights. The code
already routed every request through a `TokenProvider`, so this adds a provider and
changes no caller.

## Decision

**`AppTokenProvider` mints installation tokens.** It signs a JWT with the App's private
key (RS256, `iss` is the App id, issued 60 seconds in the past for clock drift, valid 9
minutes, under GitHub's 10), finds the installation, and exchanges the JWT at
`POST /app/installations/{id}/access_tokens`.

**The token is narrowed twice.** Its body names one repository (`repositories:
[name]`) and exactly `contents: write`, `pull_requests: write` and `issues: read`, the
three operations the design lists. A token for one run's repository cannot touch another,
even if the installation covers both.

**Tokens live in memory only.** One token per repository is cached until five minutes
before GitHub's `expires_at`, then replaced. A lock makes a burst of callers mint once.
Nothing is written to disk, the database, a run snapshot or a log. The git push still
receives the token only in the environment of that one process (ADR 0004).

**The private key is a file, never text in the environment.** `GITHUB_APP_PRIVATE_KEY_FILE`
is read each time a token is minted, so rotating the key needs no restart. A missing or
unusable key raises `GitHubAuthError` with a fixed message: no path, no key text, and
the original error is chained without either.

**Selection is explicit.** With `GITHUB_APP_ID` and `GITHUB_APP_PRIVATE_KEY_FILE` both
set, the App is used and `GITHUB_TOKEN` is ignored. Otherwise the personal token works as
before. There is no silent fallback from a broken App to the personal token: that would
hide a misconfiguration behind broader rights.

**Installation.** `GITHUB_APP_INSTALLATION_ID` fixes the installation; if unset it is
found per repository with `GET /repos/{owner}/{name}/installation` (authenticated by the
JWT) and remembered. An App that is not installed on a repository gets 404, which blocks
the run like any other refusal (ADR 0004).

**The webhook checks the installation.** When `GITHUB_APP_INSTALLATION_ID` is set, a
delivery from any other installation, or with none, is stored as `ignored` with the
reason "not from the configured installation" and starts nothing. It is checked before
the label and actor rules.

**One HTTP class.** `GitHubHttp` sends every request and maps statuses (401/403 auth,
404 not found, 422 rejected, other errors) for both the client and the provider, so the
two cannot disagree.

## Verified

`tests/unit/test_github_app.py` (mock transport, a generated RSA key): the JWT is signed
and short-lived; the token request is narrowed; a configured installation is not looked
up and a discovered one is looked up once; the cache holds until the margin; a burst
mints once; one token per repository; not-installed and rejected apps are refused;
malformed repository names never reach GitHub; a missing or garbage key leaks neither
path nor text; the client picks the App over the personal token.
`tests/integration/test_webhook.py` checks the installation filter in a real process.
**No real GitHub App was used.** These prove the mechanism against GitHub's documented
shapes, not against GitHub.

## Not built

- **Repository id check.** The design also validates the repository id. A delivery here
  is matched to a profile by the repository's name, and the installation check plus the
  actor list bound who can start work. An id on the profile would close the rename case.
- **Per-run permission narrowing.** Every token carries the same three permissions; a
  read-only stage (import) could use `issues: read` alone.
- **A shared cache across processes.** The API, webhook app and worker each mint their
  own tokens; that is a few extra requests, not a correctness problem.
- **Webhook secret per App.** The webhook secret stays one shared value.
