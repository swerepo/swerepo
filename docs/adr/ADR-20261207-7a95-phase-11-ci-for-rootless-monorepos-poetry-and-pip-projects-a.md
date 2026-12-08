---
id: ADR-20261207-7a95
title: "Phase 11: CI for rootless monorepos, Poetry and pip projects, and agent ergonomics"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-07
scopes: [swerepo/ci.py, swerepo/init.py, swerepo/commands.py, swerepo/adr.py, swerepo/progress.py, swerepo/templates/]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261207-7a95: Phase 11: CI for rootless monorepos, Poetry and pip projects, and agent ergonomics

## Context

Spec §20 puts Phase 11 in v0.4 (ADR-20261204-a8d1): CI for Poetry and `requirements.txt` projects, monorepo CI without a root `pyproject.toml` (deferred by P10-D12, option B), an opt-in type checker (§19.4), `swerepo progress new`, changelog fragments (§19.10), `--pr` per component (§19.8) and editor commands around the `docs/agents/` runbooks. Today `ci.install_command` refuses Poetry and projects with no `[project]` table, and a monorepo without a root project gets no `swerepo-ci.yml`.

The full design, with what was checked first, is in `CODE_REVIEW.md` (review P11-D), archived to `docs/reviews/phase-11.md` when the phase ends.

## Decision

Accepted after Gemini's design review (P11-D, two rounds, 2026-12-07) and the owner's two choices (points 6 and 9). The findings' answers in the review refine these points (P11-D01 to P11-D14):

1. **Rootless CI** (`ci/workflow@5`): no root lint or test jobs when the root has no Python project; per-project `test-macos-<job>`; the `seamspec` job runs in a root virtual environment with pytest, plus at most one project named by `[seamspec] project`; `ci-ok` stays the one required check.
2. **One package-manager table** for CI and the docs: uv (`uv sync`, `uv run`), Poetry through `uvx poetry@<pin>` (pinned in `[ci] poetry`), and pip through `uv venv` and `uv pip install -r` with `uv run --no-project`. uv stays the only installer on the runner.
3. **`--typecheck ty|pyright|mypy|none`**, default none, advisory first on a codebase with errors.
4. **`swerepo progress new`** and word-boundary slugs for new ADR and progress file names.
5. **Changelog fragments, opt-in** (`changelog.d/`, `swerepo changelog new|release`), without towncrier.
6. **`--pr` is not built** (the owner, 2026-12-07): SWERepo keeps its promise never to commit, push, merge or open a pull request, guarded by `inv_85e2dc65`; §19.8 is answered "no". `init` keeps printing the commands for each step.
7. **Editor commands** as starter files that point at the runbooks.
8. **Smaller items:** `hygiene/ci-tests@2`, the skip-progress label in the governance job, `ci.tools` from `uv.lock`.
9. **Release plan** (the owner, 2026-12-07): 0.4.0 is Phase 11 alone; Phase 12 is 0.5.0, Phase 13 is 0.6.0, Phase 14 is 0.7.0.

**Alternatives considered:**
- **Install Poetry with pip or pipx on the runner.** A second installer to pin and cache; `uvx` runs a pinned Poetry with what is already there.
- **`--pr`, an opt-in that commits, pushes and opens pull requests.** Breaks the promise and a locked rule, and stops half-way on signing, single sign-on, or a step that needs the previous pull request merged.
- **towncrier for fragments.** A dependency and a config file for what twenty lines of code do.
- **A root `pyproject.toml` written by `init` for rootless monorepos.** It would make the root look like a project it isn't, and tools would try to build it.

## Enforced Invariants

None yet. With the code: a replacement for inv_09cc1c20 covering the rootless and type-check shapes of `ci-ok`, and rules for the install commands of each manager and for `progress new`.

## Consequences

- Monorepos without a root project and Poetry or pip projects get the same CI as uv projects, and `ci-ok` back in the ruleset.
- More template versions (`ci/workflow@5`, `ci/job-project@5`, `ci/job-governance@5`, `agents/block@6`, `agents/prepare-pr@6`, `docs/progress-entry@2`, `hygiene/ci-tests@2`) for `update` to offer.
- The rootless `seamspec` job installs one project at most until SeamSpec has per-folder runners: revisit then.
