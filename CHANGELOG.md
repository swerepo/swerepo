# Changelog

All notable changes to this project are documented here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-05

Protected `develop` and `release` branches, Copilot's review on every push, and GitHub's security settings, for teams that work through an integration branch. Alpha: the standard may still change before 1.0. Upgrade with `uv tool upgrade swerepo`, then run `swerepo update` in each repository.

### Added

- **Protected `develop` and `release` branches** (`--protected-branches develop,release` on `init` and `update`; `none` goes back to the default branch alone): `develop` is protected like the default branch, squash merges only; `release` by a second ruleset, `swerepo-release`, merge commits only. `swerepo-setup` starts from `develop`, and the setup pull request targets it. Each ruleset is applied once `swerepo-ci.yml` is on its branches, with only those that have it.
- **Copilot on every push** (`--copilot-review-on-push`, on by default in `team` mode or where GitHub's rules already ask for it): CI's `copilot-review` waits for Copilot's review of the latest commit.
- **Copilot detection:** before writing the ruleset, `init` looks for signs of Copilot code review on GitHub and asks with what it found as the default.
- **Private vulnerability reporting, secret scanning and push protection** turned on through `gh`, each after its own yes, like Dependabot's switches.

### Changed

- Every workflow SWERepo writes runs on pushes to every protected branch, and the agent instructions name the protected branches and where pull requests go (unchanged without protected branches).
- CI's `copilot-review` reads the rules of every protected branch, never counts a pending review, and after its 20-minute wait says whether Copilot was asked at all.
- `check` warns about a `ruleset-release.json`, or a `swerepo-release` ruleset on GitHub, left once no release branches are named, and fails when the two ruleset files name one branch.
- `SECURITY.md`'s security contact defaults to GitHub's private reporting only on a public repository (the feature doesn't exist on private ones), accepts a link to a team's own page (`https://…`), and is asked again until the answer can be used.
- SWERepo's `.gitignore` block also ignores Python's compiled files and virtual environments (`__pycache__/`, `*.py[cod]`, `.venv/`): a compiled file keeps its source's full path. `swerepo update` brings it to existing repositories.

## [0.1.0] - 2026-12-03

The first release: SWERepo sets up a new or existing Python repository on GitHub to standard 1, checks it, and keeps it current. Alpha: the standard may still change before 1.0. Install it with `uv tool install swerepo`.

### Added

- **`swerepo init`** sets a repository up in six components, each optional (`--only`, `--no-<component>`), always showing its plan first (`--dry-run` stops there):
  - `docs`: `SPEC.md`, decision records (`docs/adr/`, with a generated index), a progress log, `CHANGELOG.md`, `CONTRIBUTING.md`;
  - `agents`: `AGENTS.md` with the working rules, `CLAUDE.md` and `GEMINI.md` pointing to it, for the editors you use (Claude Code, Cursor, VS Code Copilot, Antigravity, Gemini CLI, or `all`), and four runbooks for agents;
  - `ci`: `swerepo-ci.yml`, with lint (ruff, your own linters, or a gradual move to ruff), tests on the Python versions you support, a workflow audit, dependency review, SeamSpec's locked rules, the governance checks, Copilot's review, and one required check, `ci-ok`; ruff and pytest settings in `pyproject.toml` where you have none;
  - `security`: `SECURITY.md`, a privacy scan for personal email addresses, home-folder paths and obvious secrets, run in CI by `swerepo-privacy.yml`, and a `.gitignore` block;
  - `github`: the ruleset and merge settings as code (`.github/swerepo/`), applied through `gh` only after you say yes; Dependabot (grouped Python updates, each version a week old); Copilot review instructions; pull request and issue templates; CODEOWNERS for governance files;
  - `seamspec`: SeamSpec's locked rules, with four hygiene rules proposed for your approval, and the earned spec.
- **On an existing repository,** `init` writes on a `swerepo-setup` branch cut from the default branch, never replaces a file of yours (it adds marked blocks at the end; the one edit inside a file is `.seamspec` in your own ruff settings' `extend-exclude`, where SeamSpec is set up), applies GitHub's merge settings and Dependabot before the merge and the ruleset after it, each only with your yes, and ends with what's left: the steps before and after merging, including one ready command that opens the setup pull request with its description filled in.
- **`swerepo check`** reports what a repository meets, misses or has changed against standard 1, per component, as text or `--json`, with what to do next; `--ci` for GitHub Actions annotations, and `--base` for the pull-request rules (a progress entry; an ADR for a new dependency or a workflow change). It only reads, and reads GitHub only through `gh`.
- **`swerepo update`** (`-u`) brings what SWERepo wrote up to the current standard: it rewrites files nobody changed, merges the update into files you edited (after your yes), and never deletes or overwrites your own work. `swerepo diff` shows the merge first; `swerepo status` summarises.
- **`swerepo adr new`**, **`adr index`**, **`progress`**, **`threads <pr>`** (open review threads, read-only), **`privacy`** and **`hook install`** (a pre-push hook that refuses a push adding a key, a personal email address or a home-folder path).
