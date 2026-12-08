# 2026-12-07 · The trials after PR #41: ten findings fixed, and "What's left" checks before committing

**Branch:** `phase-10/trial-findings`

## Done

- **The owner's three trials after [PR #41](https://github.com/swerepo/swerepo/pull/41)** ran from main: services with a root `pyproject.toml` (taken all the way to GitHub, a fourth service added afterwards), services without one, and a plain repository with no `services/` (no regression against 0.2.0). They found ten gaps, all fixed (ADR-20261207-59b5, `tests/test_trial_findings.py`):
  1. "What's left" ran several commands together with commas: each command now has its own line;
  2. the step adding the tools CI runs came after commit and push: it now comes first, as one step;
  3. "can't tell" said "needs gh, logged in" when there was no GitHub repository yet: it now says why (no GitHub repository yet, never read with `--ci`, or needs `gh`);
  4. a service's starter `docs/PROGRESS.md` copied the root's Now: each starts with its own (`docs/progress-index@2`);
  5. CONTRIBUTING.md went stale without a word when a service was added: the plan names the commands it lacks;
  6. a uv workspace member went unnoticed: the plan and `check` name it and say to lock it on its own;
  7. adding a service pointed to moving the old spec: it now says to add the service to the root spec's Services list;
  8. the setup pull request's first CI failed `ci-ok` because the dependency graph was off: "What's left" puts `main` on GitHub first, turns on Dependabot alerts (and the dependency graph with them) before CI runs, then opens the pull request; `check` names the same order;
  9. with no root project, `check` said `ci – not chosen`: it now says CI waits for a root project and what to do meanwhile;
  10. "What's left" never said to run the tests or `swerepo check` before committing: it now names the commands AGENTS.md lists, then `swerepo check`, before the commit step.
- The spec (version 0.26) and CHANGELOG say so.
- **Copilot's review of [PR #42](https://github.com/swerepo/swerepo/pull/42)** (six findings, all fixed, a test each in `tests/test_trial_findings.py`):
  - a workspace member's folder is quoted in `check`'s `uv lock --directory` fix;
  - with `--path` from another folder, the first-push commands run in that folder, each in a subshell;
  - a rootless repository's own workflow that runs pytest is named, not said missing;
  - workspace members are matched as CI's lock-file detection matches them (`**`, and `*` within one folder);
  - a service added with its own `SPEC.md` is still named for the root spec's Services list;
  - with `--yes`, the alerts step is `swerepo init --only github --yes --apply-github`.

## Next

- A trial on an organisation's repository, then the 0.3.0 release (the owner's go-ahead).
- After 0.3.0: Dependabot #31 and #12; then v0.4, Phase 11.
