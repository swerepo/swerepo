# SWERepo

**Set up a repository the way an AI-assisted team should work, and keep it that way.**

SWERepo brings a new or existing repository on GitHub (Python, Go, Rust, TypeScript or JavaScript, alone or as services in a monorepo) up to one engineering standard, and keeps it there:
- CI with a single required check;
- branch rules with code review;
- decision records and a progress log;
- instructions every AI coding agent reads;
- rules you approve, locked with tests through [SeamSpec](https://github.com/seamspec/seamspec).

It shows its plan before it changes anything, never overwrites your own work, and changes GitHub only after you say yes.

> **Status: 0.6.0, Alpha.** The standard may still change before 1.0. The full design is in [SWEREPO-SPEC.md](https://github.com/swerepo/swerepo/blob/main/SWEREPO-SPEC.md).

SWERepo is an independent project. It is not part of, or endorsed by, SWE-agent, SWE-bench or Open SWE.

## Contents

- [Install](#install)
- [Quickstart](#quickstart)
- [How a setup goes](#how-a-setup-goes)
- [What it sets up](#what-it-sets-up)
- [Branch rules: solo and team](#branch-rules-solo-and-team)
- [Monorepos and services](#monorepos-and-services)
- [Locked rules with SeamSpec](#locked-rules-with-seamspec)
- [Keeping it current](#keeping-it-current)
- [Checking a repository](#checking-a-repository)
- [What SWERepo never does](#what-swerepo-never-does)
- [Commands](#commands)
- [Develop](#develop)

## Install

| You need | For |
|---|---|
| Python 3.11 or later | SWERepo itself |
| [uv](https://docs.astral.sh/uv/) | the projects it sets up: CI installs and tests them with uv |
| [GitHub CLI](https://cli.github.com/) (`gh`), logged in | anything on GitHub: reading the repository, applying branch rules and settings |
| [SeamSpec](https://github.com/seamspec/seamspec) (optional) | locked rules |

```bash
uv tool install swerepo
uv tool install seamspec==0.1.3   # optional: for locked rules
```

## Quickstart

In your repository, in a terminal:

```bash
swerepo check     # what the repository meets, misses or has changed; reads only
swerepo init      # set it up: shows the plan, asks, then writes
swerepo update    # later: bring what SWERepo wrote up to the current standard
```

`init` and `update` print their plan first; `--dry-run` prints it and stops. Without a terminal, `init` and `update` apply only with `--yes`, and change GitHub only with `--yes --apply-github`.

## How a setup goes

### An existing repository

```text
 swerepo init
   │
   ├─ a new branch: swerepo-setup, from your freshly fetched default branch
   ├─ a few questions: editors, security contact, mode, code owner, SeamSpec, test files with fake keys;
   │     with several services, their own specs and a telemetry guide
   ├─ the plan: every file it creates, every block it adds, every GitHub change;
   │     and from 0.7, the opt-in parts it didn't ask about
   │
   ├─ your yes ──► files written on swerepo-setup (yours kept: SWERepo only adds)
   ├─ GitHub, each change asked first:
   │     merge settings ............................ applied now
   │     Dependabot alerts, then security updates .. applied now
   │     branch ruleset ............................ waits: it needs swerepo-ci.yml on main
   ├─ SeamSpec set up; hygiene rules proposed for your review
   │
   └─ What's left:
         1. commit on swerepo-setup
         2. one ready command: push, and open the pull request
            (title and description filled in: gh asks nothing)
         ───────── merge the pull request once CI is green ─────────
         3. swerepo init --only github   ► the branch ruleset, now that CI is on main
```

Why the ruleset waits: it requires the `ci-ok` check. Applied before `swerepo-ci.yml` is on the default branch, it would block every pull request, the setup pull request included. Merge settings and Dependabot can't block anything, so they come in the first run; with Dependabot alerts on, the dependency graph is on too, so CI's dependency review passes on the setup pull request.

### A new repository

```text
 swerepo init                      (no commits yet, maybe no GitHub repository)
   ├─ no project yet: a menu starts one, or a monorepo with services
   ├─ files written on your default branch
   └─ What's left:
         1. commit them on main: the one commit that goes straight to it
         2. gh repo create --source . --remote origin --private --push
            (--public on GitHub Free, where rulesets need it; or git push, to an empty repository)
         3. swerepo init --only github            ► branch ruleset, merge settings, Dependabot
```

## What it sets up

Six components by default, and a seventh, `deploy`, when you ask for it. Each is optional: `--only ci,github` picks some, `--no-seamspec` leaves one out.

| Component | What you get |
|---|---|
| `docs` | `SPEC.md` (what the project does), decision records in `docs/adr/` with a generated index, a progress log (`docs/PROGRESS.md` and one entry per change in `docs/progress/`, `swerepo progress new "Title"` writes it), `CHANGELOG.md` (or, with `--changelog-fragments`, one file per change in `changelog.d/`), `CONTRIBUTING.md` |
| `agents` | `AGENTS.md` with the working rules and the project's commands, read by Cursor, VS Code Copilot and Antigravity; `CLAUDE.md` (Claude Code) and `GEMINI.md` (Antigravity, Gemini CLI) pointing to it, only for the editors you use; design rules (reuse before adding, the domain apart from transport and storage, services only through their contracts); four runbooks for agents in `docs/agents/` (a fifth, for debugging by trace, with `--observability`), and a command for each in every editor you use (`/swerepo:prepare-pr` in Claude Code and Gemini CLI, a prompt file in VS Code, a skill in Antigravity) |
| `ci` | `.github/workflows/swerepo-ci.yml`, and ruff and pytest settings in a marked block at the end of `pyproject.toml` where you have none: lint (ruff, your own linters, or a gradual move to ruff for a codebase never linted), tests on every Python version `requires-python` allows, for uv, Poetry and pip projects alike, an optional type check (`--typecheck ty`, `pyright` or `mypy`), macOS on pushes, a workflow audit (zizmor), dependency review, SeamSpec's locked rules, Copilot's review, and one required check, `ci-ok`, which fails if any job didn't do what it should |
| `security` | `SECURITY.md` (GitHub's private vulnerability reporting on a public repository; else an email address or a link to your team's page), a privacy scan for personal email addresses, home-folder paths and obvious secrets, an npm login in an `.npmrc` included (by file and line, never what was found), run in CI by `.github/workflows/swerepo-privacy.yml`, a `.gitignore` block, and `swerepo hook install` for a pre-push hook that refuses such a push |
| `github` | the branch rulesets and merge settings as code in `.github/swerepo/`, applied through `gh`; Dependabot's alerts and security updates, private vulnerability reporting, secret scanning and push protection, each turned on after your yes; Dependabot (each new version once it is a week old; Python's minor and patch updates as one pull request); Copilot review instructions; pull request and issue templates; CODEOWNERS for governance files |
| `seamspec` | SeamSpec set up for your editors, four hygiene rules proposed (no personal data, the ADR index, the changelog's `[Unreleased]`, CI still running the tests; with several services, that none uses another's code; with `deploy`, that CI still checks every chart), and `docs/EARNED_SPEC.md`, the readable list of the rules in force |
| `deploy` (0.6, only with `--charts` or `--deploy`) | a CI job that checks every Helm chart, with each environment's values, for valid Kubernetes objects, CPU and memory requests and limits, health probes and a non-root user; a starter chart for a service that has none. Your existing charts are never edited, and only warn at first |

Your own files are never replaced: where one exists, SWERepo adds its block at the end (for example, in `AGENTS.md` or `.gitignore`), or keeps it and says so. The one edit inside a file of yours: where SeamSpec is set up, `.seamspec` is added to your own ruff settings' `extend-exclude`, so ruff never touches locked tests.

## Branch rules: solo and team

| Rule | `solo` | `team` |
|---|---|---|
| Changes only through pull requests | ✓ | ✓ |
| `ci-ok` must pass | ✓ | ✓ |
| No force pushes, no deleting the default branch | ✓ | ✓ |
| Copilot reviews each pull request, and every review thread is resolved | ✓ | ✓ |
| One approving review, stale approvals dismissed on push | | ✓ |
| Code-owner review of governance files | | ✓ |
| Copilot reviews every push (CI waits for the latest commit's review) | off by default | ✓ |
| Merging | squash only | squash only |

Copilot's review needs GitHub Copilot code review on your account or organisation. `init` looks for signs of it on GitHub (Copilot's rules, its settings, or its reviews on recent pull requests) and, in a terminal, asks with what it found as the default; `--copilot-review` or `--no-copilot-review` decides without asking. Without Copilot's review, the ruleset leaves it out (in `solo`, the thread rule too), and CI doesn't wait for a review that would never come. Otherwise, once the ruleset is applied, CI's `copilot-review` job waits up to 20 minutes on every pull request and then fails, saying whether Copilot was asked at all. `--copilot-review-on-push` or `--no-copilot-review-on-push` chooses whether Copilot reviews every push. In an organisation where each person's own Copilot reviews their pull requests, `--copilot-advisory` makes the review advice: no rule requests it, and CI waits only while a review is coming. Where Copilot's review depends on each person's own licence, answer no: a pull request whose author has none would wait 20 minutes and fail. When a person's Copilot quota runs out, Copilot answers that it was unable to review, and `copilot-review` passes on that answer: read what Copilot wrote before you merge.

**Protected `develop` and `release` branches:** `--protected-branches develop,release` protects them beside the default branch. Feature branches start from `develop` and are squash-merged into it; `develop` is merged into `release` with a merge commit (a second ruleset, `swerepo-release`, allows merge commits only). Every workflow runs on pushes to each of them, and each ruleset is applied once `swerepo-ci.yml` has reached its branches.

The default follows who owns the repository: `solo` for a personal account, `team` for an organisation (`--mode` changes it). Merged branches are kept or deleted as your repository already does. Rulesets need a public repository, or a paid plan for a private one; `check` says so when they can't be enforced.

## Monorepos and services

A repository with several projects (Python, Go or Rust, and from 0.7 TypeScript and JavaScript), such as `services/orders/` and `services/payments/`, names them with `--projects services/orders,services/payments`. Each gets its own lint and test jobs in CI, its own commands in `AGENTS.md` and `CONTRIBUTING.md` (the root's tests leave its folder out), and Dependabot for its folder. `--service-docs` also gives each one its own ADRs (`swerepo adr new --scope services/orders "Title"`), `SPEC.md` and progress (`swerepo progress --scope services/orders`), while decisions across services stay at the root. Add a service later by listing it again with `--projects`; `swerepo check` says when one is missing.

Without a project at the root, CI holds only the services' jobs, each with its macOS tests, and `ci-ok` is required as usual; a service can be a uv, Poetry or `requirements.txt` project. The plan names a project in any other language as outside `ci-ok`.

**TypeScript and JavaScript** (0.7, npm or pnpm): CI runs the project's own scripts (`test`, `lint`, a format check, a type check), or the tools it already uses (vitest, jest, biome, eslint, prettier, `tsc`), on each Node version it declares. A codebase with no linter isn't red on the first day: biome checks only the files a change touches. An npm or pnpm workspace is one project until you list one of its packages; a listed package gets its own jobs, which first build the packages it uses. yarn and bun aren't supported yet.

**Starting from an empty folder** (0.5): in a terminal, `swerepo init` in a folder with no project asks what you are starting (one project, or a monorepo with services) and in which language, then starts each project (`uv init`, `go mod init`, `cargo init`, or from 0.7 a small TypeScript project with vitest and biome, each with a first test) and sets the repository up around it. `--start python|go|rust|typescript` or `--start services/orders=python` does the same without questions, and the menu prints the command its answers equal. `swerepo add service billing --lang rust` adds a service later, on a branch of its own; inside a Cargo workspace, a uv workspace, an npm workspace or a `go.work` it adds the service as a member. Where Helm charts are checked, `--chart service|cron|none` says how it runs.

**Keeping services apart** (0.6): `swerepo check` warns when one service uses another's code instead of its contract, read from each language's manifests and, for Go, TypeScript and JavaScript, its imports. `--shared packages/common` names a package they may all use.

**Observability** (0.6): `--observability` writes `docs/OBSERVABILITY.md`, a starter for your OpenTelemetry contract (names, propagation, what every log line carries, what must never be logged), and a runbook that takes an agent from a trace ID to a failing test and a fix. From 0.7, a rule in `AGENTS.md` tells agents to follow the contract when they build a service. SWERepo adds no telemetry package: that choice stays yours. In a terminal, `init` asks about it when each service gets its own ADRs and spec; any other repository turns it on with `swerepo init --observability`.

**Helm charts** (0.6): `--charts services/orders,services/nightly=cron` says what you deploy, a service or a scheduled job. CI then checks each chart with Helm 4 (`--helm 3` if your deployment tool uses Helm 3), kubeconform and kube-linter, inside `ci-ok`. A pull request that makes a chart keep stored data, or opts out of a check, needs an ADR. SWERepo never deploys anything: your own pipeline does. `init` asks about Helm only when it starts a new monorepo; in a repository already set up, `swerepo init --deploy` asks how each project runs.

## Locked rules with SeamSpec

```text
 SWERepo proposes a rule (or you, or your agent)   e.g. "no personal email addresses in tracked files"
   │   each rule is a plain sentence plus a test
   ▼
 seamspec review          you read the rule and its test, and approve or reject it: only a person approves
   │
   ▼
 locked                   the test runs when an agent finishes, before every commit, and in CI
   │
   ├─ a change breaks it ──► the commit or the pull request is stopped
   └─ the rule must change ──► a supersede, which you approve the same way
   │
 seamspec spec --out docs/EARNED_SPEC.md     the readable list of what is locked
```

After approving rules, refresh the earned spec before committing; CI checks it's current. SWERepo's "What's left" and `check` both say so.

## Keeping it current

Upgrade SWERepo, then update each repository, from its top-level folder:

```bash
uv tool install swerepo@latest
swerepo update --dry-run      # the plan; then swerepo update
```

```text
 swerepo update
   ├─ files SWERepo wrote and nobody changed ........ rewritten to the current templates
   ├─ files you edited .............................. three-way merge, shown first, applied after your yes
   ├─ a conflict, or an earlier version it can't rebuild ... left alone, and reported
   └─ never deletes a file, never touches one SWERepo didn't write
 swerepo diff      what update would change in the files you edited
 swerepo status    the components set up, the mode, and each file's state
```

Like `init`, `update` ends with one ready command for its pull request, on a branch of your own.

## Checking a repository

`swerepo check` reports, per component, what a repository meets (✓), misses (✗), has changed (~) or could update (↑), and ends with what to do next. It only reads: no file is written, and GitHub is read only through `gh`, with GET requests.

```bash
swerepo check                 # on your machine: files, and GitHub's live settings against the committed ones
swerepo check --json          # the same, for scripts and agents
swerepo check --ci            # in GitHub Actions: annotations, no GitHub API calls
swerepo check --base main     # the pull-request rules: a progress entry; an ADR for a new dependency, a workflow change or a chart that starts to keep data
```

In repositories set up with a released SWERepo, CI's `governance` job runs `swerepo check --ci` on each pull request.

## What SWERepo never does

- commit, push, merge, or open a pull request for you: it gives you the commands;
- change GitHub without your yes in a terminal, or `--yes --apply-github`;
- replace or delete a file of yours;
- approve a locked rule, or answer another tool's consent question for you;
- install a tool or change your project's dependencies;
- deploy anything: no release installed or upgraded, no manifest applied, no image built or pushed;
- repeat a secret, an email address or a path it found: findings name the file and line only.

## Commands

| Command | What it does |
|---|---|
| `swerepo init` | set a repository up (`--only`, `--no-<component>`, `--deploy`, `--start`, `--mode`, `--code-owner`, `--no-copilot-review`, `--copilot-review-on-push`, `--copilot-advisory`, `--protected-branches`, `--projects`, `--shared`, `--service-docs`, `--observability`, `--charts`, `--helm`, `--editors`, `--typecheck`, `--typecheck-enforce`, `--changelog-fragments`, `--dry-run`, `--yes`, `--apply-github`, `--json`) |
| `swerepo add service NAME` | add a service to a repository already set up (`--lang`, `--folder`, `--service-docs`, `--chart`, `--dry-run`, `--yes`) |
| `swerepo check` | report what the repository meets and misses (`--only`, `--json`, `--ci`, `--base`) |
| `swerepo update` (`-u`) | bring what SWERepo wrote up to the current standard (`--only`, `--dry-run`, `--yes`, `--merge`, `--apply-github`, `--protected-branches`, `--observability`, `--helm`) |
| `swerepo diff` | the merge `update` would make in files you edited |
| `swerepo status` | components, mode, versions, and files by state |
| `swerepo adr new "Title"` / `adr index` | a new decision record from the template (`--scope` for a service's own); regenerate the ADR index |
| `swerepo progress` / `progress new "Title"` | Now, Next and the latest progress entries; this pull request's entry, from the template (`--scope` for a service's own) |
| `swerepo changelog new "Line" --type added` / `changelog release <version>` | with `--changelog-fragments`: a fragment for this pull request; all of them into a new `CHANGELOG.md` section |
| `swerepo threads <pr>` | a pull request's open review threads, read-only |
| `swerepo privacy` | the privacy scan, on its own |
| `swerepo hook install` | the pre-push privacy hook |

`swerepo <command> --help` gives the details.

## Develop

```bash
git clone https://github.com/swerepo/swerepo.git && cd swerepo
uv sync
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run seamspec verify --all
```

SWERepo follows the standard it installs: branches and pull requests, an ADR for each decision, a progress entry for each change, and locked rules. See [CONTRIBUTING.md](https://github.com/swerepo/swerepo/blob/main/CONTRIBUTING.md).

## License

[Apache-2.0](https://github.com/swerepo/swerepo/blob/main/LICENSE)
