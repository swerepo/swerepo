---
id: ADR-20261206-408d
title: "The services trial: root tests skip listed projects, each gets its own commands, no ci-ok without CI"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-06
scopes: ["swerepo/ci.py", "swerepo/init.py", "swerepo/github.py", "swerepo/rebuild.py", "swerepo/check.py", "swerepo/templates/ci/workflow/4.yml"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261206-408d: The services trial: root tests skip listed projects, each gets its own commands, no ci-ok without CI

## Context

Before releasing 0.3.0, the owner asked for a trial of Phase 10 on a multi-service repository: two Python services and one Rust service, once with a root `pyproject.toml` and once without (spec §11). `init --projects <the Python services> --service-docs` found two blockers and four smaller gaps:

1. **With a root project,** the root's `test` and `test-macos` jobs ran `uv run pytest` from the root, which also collected each listed service's tests. Those can't import their packages there, so the setup pull request's CI would fail.
2. **Without a root project,** no `swerepo-ci.yml` is written (v0.4, Phase 11), but the ruleset still required `ci-ok`. A ruleset requiring `ci-ok` waits until the workflow is on the branch (ADR-20261126-df4d), so it would never be applied, and the branch never protected.
3. AGENTS.md and CONTRIBUTING.md gave `uv sync` and `uv run pytest` at a root with no project, and no commands for a service.
4. A plain `init` without a root project never mentioned the services, `--projects` or v0.4.
5. A Rust service: `--projects` refused it with "has no pyproject.toml", `check`'s next step suggested `--projects` for it, the plan named an internal phase, and the root spec left it out.
6. Each service's ADR README named the root project, and `check`'s index lines didn't say whose.

## Decision

1. **The root's tests leave the listed projects out** with `--ignore=<project>` on the `test` and `test-macos` steps of `ci/workflow@4` (unreleased), and on the agents' Test command. Each listed project's own job tests it with its own dependencies. A pytest setting in the root `pyproject.toml` would also cover a plain local `pytest`, but it would need a new `ci/pyproject` version that every repository's `update` would offer, and none where the person keeps their own pytest settings. The locked `hygiene/ci-tests` rule accepts arguments after `uv run pytest`.
2. **Each listed project gets its own line of commands,** run from the root with `--directory` (`uv sync`, `uv run pytest`, and its lint as its CI job runs it). With no project at the root, only theirs are listed. This brings forward part of Phase 11's "matching commands" because the commands were otherwise wrong.
3. **A repository that can't have `swerepo-ci.yml`** (no project at its root that uv installs, or no Python versions to test) gets a ruleset requiring no `ci-ok`. `github.Settings` has `ci_ok`, recorded among the ruleset's inputs only when false, so earlier records rebuild unchanged. `ruleset@3` (unreleased) then drops the checks rule when nothing else is required. A repository that can have the workflow but hasn't written it yet (`init --only github` first) keeps requiring `ci-ok` and waits, as locked rule `inv_85e2dc65` requires.
4. **The plan and `check` name what is there:** the CI note names the Python projects below a rootless root, with `--projects` and `--service-docs` for what works now. A project of another language is refused by `--projects` with its language and v0.5, pointed to `[projects] not_covered` or `[github] extra_required_checks`, and listed, unlinked, in the root `SPEC.md`.
5. **A service's ADR README names the service,** and `check` names it in its index line.
6. **"What's left" adds each listed project's tools** (`uv add --directory <project> --dev …`) beside the root's: found re-running the trial, where only the root's ruff was named.

**Alternatives considered:**
- **`ci_ok` from the components chosen in the run.** That broke the locked rule: `init --only github` on a Python repository would drop `ci-ok`, then never add it back.
- **Refusing `--service-docs` without a root project.** The docs and Dependabot work there now. Only CI waits for v0.4.

## Enforced Invariants

None yet. `tests/test_services_trial.py` covers each finding. Once merged, the ruleset without `ci-ok` and the root's `--ignore` could be proposed as SeamSpec rules.

## Consequences

- **Spec:** §6.6 (commands), §11 (the trial's fixes), §12 (the ruleset without `swerepo-ci.yml`) and Appendix A record it.
- **Repositories set up with 0.2:** unchanged. Their workflow template, ruleset inputs and commands are rebuilt as recorded.
- **When v0.4 brings CI to a rootless monorepo,** `ci_ok` turns true once the workflow can be written, and `init --only github` adds `ci-ok` back to the ruleset.
