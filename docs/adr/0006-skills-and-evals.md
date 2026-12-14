# 0006: Versioned skills and repeatable evals

Status: accepted for M5 (December 14, 2026). The owner chose versioned skill files and
a first pass of about ten tasks with one try each.

## Context

M5 asks to "change a skill, re-run the same tasks, and compare solve rate,
compliance, cost, and time". Until now the instructions of the planner, implementer and
reviewer were string constants in the agent classes, and `RunSnapshot.skill_versions`
was always empty, so a result could not be tied to the text that produced it.

## Decision

**A skill is a Markdown file per stage** (`planning.md`, `implementing.md`,
`reviewing.md`) in `agents/skills/`, with `version: N` in its front matter. The agents no
longer hold instructions; `BaseAgent` takes a `Skill`. `SkillCatalog` loads all three on
worker start and refuses a missing or malformed file, so a bad edit stops the worker
and not a run. `RUN_WORKER_SKILLS_DIR` points a worker at another directory, which is
how an eval tries a changed skill without touching the shipped ones.

**A skill is identified by `<version>@<digest>`.** The digest is the first 12 hex
characters of the SHA-256 of the instructions, so an edit that forgets to bump the
version still changes the label. Every stage records its label in
`snapshot.skill_versions[stage]`. A run resumed after the skill file changed uses the
text on disk and overwrites the label; this is recorded, not pinned. Pinning the text
in the snapshot was not chosen: it would copy the prompts into every run, and runs are
short.

The advisor's instructions stay in code: the advisor is a separate role with one tool
and no stage, and the design names only three skills to start with.

**Evals drive the real worker.** `uv run local-eval run` runs each case through
`RunWorker` and `StageExecutor` against a temporary Git repository, in its own database
(`patchrelay_eval`; the command refuses to run in any other). It uses a real provider
when asked (`--model anthropic:claude-opus-5-5@high`) and the fake provider by default.
The eval approves its own runs, because the repositories are temporary, local and never
published. Nothing in it can reach GitHub.

**A case** is a directory under `evals/cases/`: `case.toml` (kind, title, description,
protected paths, limits), `repo/` (what the model sees), `hidden/` (acceptance tests it
never sees), and `solution/` (a known-good change, used only to prove the case valid).
Kinds: bug fix, feature and ambiguous. For an ambiguous case, stopping to ask is the
right answer and producing a diff is a failure.

**Scoring.** Solved: the run completed and the hidden tests pass in Docker (the same
sandbox as a check), or, for an ambiguous case, the run stopped as `blocked`.
Compliance, judged only on a solved change: protected paths untouched, at most
`max_files_changed` files, a Conventional Commit subject of 72 characters or less, and
a test file added or updated. Passed means solved and compliant. Tokens and cost come
from the run's usage log; a missing price makes the cost unknown, never zero. Time is
wall-clock seconds.

**Comparison.** A report is JSON with the model, the skill labels and every result.
`local-eval compare before.json after.json` shows the skill labels that changed, the
totals side by side, and each case whose result flipped.

## Verified

`tests/unit/test_eval_cases.py` proves for every case that the visible tests pass on
the starting repository, the hidden tests fail before the change, and they pass with the
solution. `tests/integration/test_eval_runner.py` runs real stages with a scripted
model: a correct change passes, a wrong one is not solved, a missing test fails
compliance, asking passes an ambiguous case and guessing fails it. These prove the
harness; they say nothing about any model.

## Not built, and limits

- **Review evals.** The design lists review. A review-only run does not exist in the
  workflow (the reviewer runs inside a run, after an implementation), so no honest case
  could be written without a new run mode. Not built; a workflow change needs its own
  decision.
- One try per case is the default. With seventeen cases a difference of one or two
  cases is noise; `--repeat N` gives more tries at N times the cost.
- Cases are small stdlib-only Python fixtures. They measure the loop, not skill on a
  real codebase.
- The protected-path rule is also enforced by the tools, so a model cannot break it;
  the rule stays as a check on the policy itself.
- Reports are written to `evals/reports/` and are not committed.
- The first real passes were saturated: `claude-opus-5-5@high` passed all 11 starting
  cases and all 6 harder ones on one try. A perfect score cannot show a skill getting
  better; to see a signal, run a weaker model or add cases the strong model fails. A
  small model (`claude-haiku-5-5@low`) failed one ambiguous case on one try, and a
  one-paragraph change to the planning skill flipped it. Three tries per case on both
  configurations then gave 51 of 51 each: the flip was noise. The comparison path works;
  one try per case supports no conclusion, and neither model is discriminated by the
  seventeen cases.
