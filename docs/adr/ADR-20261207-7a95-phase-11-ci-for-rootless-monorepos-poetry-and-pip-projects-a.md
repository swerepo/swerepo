---
id: ADR-20261207-7a95
title: "Phase 11: CI for rootless monorepos, Poetry and pip projects, and agent ergonomics"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-07
scopes: [swerepo/ci.py, swerepo/init.py, swerepo/check.py, swerepo/commands.py, swerepo/adr.py, swerepo/progress.py, swerepo/changelog.py, swerepo/prrules.py, swerepo/standard.py, swerepo/templates/]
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
2. **One package-manager table** for CI and the docs: uv (`uv sync`, `uv run`), Poetry through `uvx poetry@<pin>` (pinned in `[tools] poetry`, P11-D11), and pip through `uv venv` and `uv pip install -r` with `uv run --no-project`. uv stays the only installer on the runner.
3. **`--typecheck ty|pyright|mypy|none`**, default none, advisory first on a codebase with errors.
4. **`swerepo progress new`** and word-boundary slugs for new ADR and progress file names.
5. **Changelog fragments, opt-in** (`changelog.d/`, `swerepo changelog new|release`), without towncrier.
6. **`--pr` is not built** (the owner, 2026-12-07): SWERepo keeps its promise never to commit, push, merge or open a pull request, guarded by `inv_85e2dc65`; §19.8 is answered "no". `init` keeps printing the commands for each step.
7. **Editor commands** as starter files that point at the runbooks: written when missing, by `init` and `update`, never changed, and missing ones only a warning in `check`, for the editors `[agents] hosts` records (P11-D07, P11-D14).
8. **Smaller items:** `hygiene/ci-tests@2`; the skip-progress label read by `check --ci` from the pull request's event payload, with no workflow change (P11-D04); `ci.tools` from the lock files (P11-D10).
9. **Release plan** (the owner, 2026-12-07): 0.4.0 is Phase 11 alone; Phase 12 is 0.5.0, Phase 13 is 0.6.0, Phase 14 is 0.7.0.

**Alternatives considered:**
- **Install Poetry with pip or pipx on the runner.** A second installer to pin and cache; `uvx` runs a pinned Poetry with what is already there.
- **`--pr`, an opt-in that commits, pushes and opens pull requests.** Breaks the promise and a locked rule, and stops half-way on signing, single sign-on, or a step that needs the previous pull request merged.
- **towncrier for fragments.** A dependency and a config file for what twenty lines of code do.
- **A root `pyproject.toml` written by `init` for rootless monorepos.** It would make the root look like a project it isn't, and tools would try to build it.

## As built

- **Templates:** `ci/workflow@5` and its job fragments (`job-lint`, `job-test`, `job-test-macos`, `job-typecheck`, `lint`, `lint-gradual`), `seamspec/workflow@3` (the same environment setup as the `seamspec` job, one function for both, P11-D13), `agents/block@6`, `agents/prepare-pr@6`, `docs/progress-entry@2` with `docs/progress-new`, `docs/changelog-fragments@1`, `hygiene/ci-tests@2`, and one starter per editor (`agents/command-claude`, `-gemini`, `-cursor`, `-vscode`, `-antigravity`). `ci/job-governance@5` and the Copilot jobs' `@5` are unchanged copies of `@4`, as every fragment gets one with the workflow's version; no `hygiene/changelog@2`.
- **`check` without a root project:** a missing `swerepo-ci.yml` there is a warning with the whole fix (`swerepo init --only ci,github`, with `--projects …` when none is listed), since the repository may have been set up with 0.3; once SWERepo has written one for the listed projects (recorded with `root = "false"`), deleting it fails `check`, as the ruleset requires `ci-ok` (review P11-F06).
- **The type checker:** opt-in with `--typecheck` only; `init` asks nothing in the terminal, and a checker the project already configures is a plan note (review P11-F05).
- **A locked hygiene rule outgrown:** `ci-tests@1` no longer fits a repository without a root project or with a Poetry or pip project, so `init --only seamspec` proposes `@2` to supersede it, as `adr-index@2` does, and `check` says why.
- **Editor command formats, checked against each editor's documentation on 2026-12-07:**
  - Claude Code: `.claude/commands/<namespace>/<name>.md`, frontmatter `description` optional ([slash commands](https://docs.claude.com/en/docs/claude-code/slash-commands)). Still supported; skills are now the recommended format, so a later version may move to them.
  - Gemini CLI: `.gemini/commands/<namespace>/<name>.toml`, `prompt` required, `description` optional, run as `/<namespace>:<name>` ([custom commands](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/custom-commands.md)).
  - VS Code Copilot: `.github/prompts/<name>.prompt.md`, all frontmatter optional ([prompt files](https://code.visualstudio.com/docs/copilot/customization/prompt-files)).
  - Antigravity: `.agents/skills/<folder>/SKILL.md`, `description` required, `name` optional ([skills](https://antigravity.google/docs/skills)); workflows (`.agent/workflows/`) are deprecated in favour of skills.
  - Cursor: `.cursor/commands/<name>.md`, plain Markdown, no frontmatter required, run as `/<name>`. Its commands page redirected when the build read it; the reviewer checked it against Cursor's documentation in review P11-F.

## Enforced Invariants

Locked by the owner on 2026-12-08: inv_a512fc6f (replaces inv_9f582759: a rootless `init` now writes the workflow), inv_b55c3d80 (replaces inv_09cc1c20: `ci-ok` in v0.4's workflow shapes), inv_d60c0b08 (uv the only installer, each manager's commands, for root and listed projects and in every job) and inv_1819b583 (`progress new`). The first versions of the last two, inv_2ded779c and inv_00947cf4, were rejected: SeamSpec's reviewer found their tests too weak.

## Consequences

- Monorepos without a root project and Poetry or pip projects get the same CI as uv projects, and `ci-ok` back in the ruleset.
- More template versions (listed under As built) for `update` to offer; a locked `hygiene/ci-tests@1` that no longer fits needs the person's approval of a supersede.
- The rootless `seamspec` job installs one project at most until SeamSpec has per-folder runners: revisit then.
