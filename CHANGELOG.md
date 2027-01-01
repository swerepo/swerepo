# Changelog

All notable changes to this project are documented here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **TypeScript and JavaScript projects,** with npm or pnpm, at the root or listed with `--projects` (ADR-20261226-1e88). CI runs the project's own scripts, or the tools it already uses (vitest, jest, biome, eslint, prettier, `tsc`), on each Node version it declares; a codebase with no linter starts with the files each change touches. yarn and bun aren't supported yet.
- **npm and pnpm workspaces:** one project until a package is listed; a listed package's jobs first build the packages it uses.
- **`--start typescript`** and `swerepo add service web --lang typescript`: a small project with vitest, biome and a type check, and no build step.
- **Dependabot, the new-dependency rule and the service boundaries** cover npm and pnpm projects; `swerepo check` says when a project's manager, lock file, Node versions or scripts changed since its CI was written, and when biome, prettier or eslint would rewrite locked rules.
- **Rules in TypeScript:** where SeamSpec has its vitest runner on, CI installs the root's project, and builds the workspace packages others use, so a locked rule can test its code.
- **The privacy scan reads npm:** a login with its value in an `.npmrc` is reported, and the people a `package.json` names are allowed, as are the addresses in the deprecation messages npm and pnpm copy into their lock files.
- **`swerepo init` mentions what it doesn't ask about:** in a terminal, the plan ends with the opt-in parts nobody has decided on, observability (`--observability`) and Helm chart checks (`--deploy`). It asks nothing, and scripts see no change (ADR-20261226-c3bb).

### Changed

- **Copilot is asked about needless complexity:** its review instructions name an option, a layer or an interface for a need nobody has yet.
- **A workspace's package nobody listed** (Cargo and uv too) counts as its workspace's: using it is no crossing, and what it uses itself is checked.
- **Agents follow the telemetry contract:** where `--observability` is on, `AGENTS.md` has a rule telling agents to wire in what `docs/OBSERVABILITY.md` describes when they build a service or add an endpoint, a queue consumer, a scheduled job or a call to another service. `swerepo update` brings it to a repository already set up (ADR-20261226-c09a).

### Fixed

- **The `governance` job no longer warns about tools missing from its own machine** (`golangci-lint`, and pnpm): `swerepo check --ci` leaves that to a person's `swerepo check`.
- **`swerepo init --only seamspec`** no longer says a proposed rule fails when SeamSpec is only waiting for you to confirm its test settings.

## [0.6.0] - 2026-12-26

### Added

- **Helm charts checked from the first day** (the opt-in `deploy` component, ADR-20261223-8c26): `--charts services/api,services/nightly=cron` says what is deployed. A new `charts` job, inside `ci-ok`, checks each chart with every environment's values, using Helm 4 (or `--helm 3`), kubeconform and kube-linter: valid Kubernetes objects, CPU and memory requests and limits, health probes and a non-root user. A project without a chart gets a starter; an existing one is never edited, and only warns until you set `enforce = true`. A pull request that makes a chart keep stored data, or opts out of a check, needs an ADR. SWERepo never deploys.
- **Service boundaries:** in a repository with several projects, `check` warns when one uses another's code (Python and Rust manifests, Go imports). `--shared packages/common` names the packages any of them may use; depending on one needs no ADR, since it isn't a new outside dependency.
- **Observability:** `--observability` writes `docs/OBSERVABILITY.md`, a starter for the team's OpenTelemetry contract, and `docs/agents/debug-and-trace.md`, a runbook from a trace ID to a tested fix, with its editor commands.
- **Two hygiene rules for SeamSpec,** proposed only where they apply: `service-boundaries` and `charts`.
- **`swerepo add service --chart service|cron|none`** says whether the new service is deployed; a terminal asks.

### Changed

- **Design rules for agents:** `AGENTS.md` gains rule 12 (reuse before adding, the simplest design that meets the spec), rule 13 (the domain's rules apart from transport and storage) and, with several projects, rule 14 (a service uses another only through its contract). Copilot's review instructions ask for the same, and `swerepo update` brings both.
- **New specs** start with the domain's terms; a multi-service one also with which data each service owns. Existing specs aren't touched.
- **Python projects SWERepo starts** also get ruff's S110 and S112, which report errors caught and dropped.
- **Working rules for agents:** rule 5 in `AGENTS.md` now asks for a test with every change to behaviour, bug fixes included, besides running the full suite. `swerepo update` brings it to a repository already set up (ADR-20261213-ee68).
- **SeamSpec 0.1.3 by default:** `swerepo init` pins it in CI when no SeamSpec is installed (0.1.2 before). A repository already set up keeps its version (ADR-20261222-6753).

### Fixed

- **The plan** says when a file rewritten for what you asked, such as `AGENTS.md`, also gets this version's newer text.
- **A new repository's first branch** is the one its CI names. In a folder without git, `init` wrote a workflow for `main`, then git on Linux started `master`, so pushes ran no CI until the next `swerepo update`. `init` now starts the branch recorded in `.swerepo.toml`, else your own `init.defaultBranch`, else `main`.
- **Starting a project** lists `git init` among what it runs, before asking, when the folder isn't a git repository.
- **"What's left"** keeps GitHub's settings after `swerepo init --only seamspec` in a repository not pushed yet, and `swerepo add service` gives the line to add to the root spec's Services list.
- **`check`** no longer asks about `.seamspec` where only listed services have linters, and names `swerepo init --only seamspec` when SeamSpec's `pytest.ini` is missing, instead of "fix what seamspec doctor reports".
- **The plan** says SeamSpec joins the recorded components once it is set up.
- **`swerepo update`** advises `uv tool install seamspec@latest`: `uv tool upgrade` changes nothing for a SeamSpec installed at an exact version (ADR-20261223-1f92).

## [0.5.1] - 2026-12-09

### Fixed

- **The first push of a new repository:** where GitHub's empty repository reported its organisation's default name (`master`) while the repository was made on `main`, What's left said to commit on `master` and push `master`, which failed, and `swerepo-ci.yml` would have checked pushes to `master`. Before the first commit, SWERepo now uses the branch checked out, which the first push makes GitHub's default, and says when GitHub's name differs.
- **`check` before the first commit** says to commit first, then `gh repo create … --push`, instead of a push with nothing to push.

## [0.5.0] - 2026-12-09

### Added

- **Go and Rust projects,** at the root or listed with `--projects`: CI jobs with the same names and the same `ci-ok` (Go: `setup-go`, `gofmt`, `golangci-lint`, `go test`; Rust: `rustup`, `cargo fmt`, `clippy`, `cargo test` on the MSRV and stable, `--locked` when the repository has a `Cargo.lock` that git doesn't ignore), lint that only warns or checks what changed on a codebase never linted, Dependabot's `gomod` and `cargo`, their commands in `AGENTS.md` and `CONTRIBUTING.md`, the new-dependency rule on `go.mod` and `Cargo.toml`, and service docs. A Cargo workspace is one project, and any member can be listed as a service of its own.
- **Starting a project:** `swerepo init --start python|go|rust` or `--start <folder>=<stack>`, or a menu in a terminal when the folder has no project, starts each project with a first test and its development tools, so the first pull request is green. Inside a workspace that already exists, the new project is added as one member.
- **`swerepo add service [NAME] --lang …`** adds a service to a repository already set up, on a branch of its own.
- **SeamSpec without a Python project:** the locked rules run in a root `.venv`; `hygiene/ci-tests@3` accepts `go test` and `cargo test`, and `hygiene/privacy@2` allows `Cargo.toml`'s authors. SeamSpec 0.1 sets up no pytest runner there, so `init` proposes no hygiene rule and says why, and `init` and `check` give the four steps that turn the runner on. A proposal SeamSpec refuses now shows SeamSpec's reason.

### Fixed

- A new repository's "What's left" gave `gh repo create --source . --push`, which `gh` refuses without a visibility: it now gives `gh repo create --source . --remote origin --private --push` (`--public` on GitHub Free), and says to apply GitHub's settings right after the push, before Dependabot's first pull requests fail `dependency-review`.
- `swerepo add service`'s pull request description no longer reads like `init`'s: it counts the service's own files and SWERepo's, leaves out the editors and SeamSpec, and names its ADR as a step still to take.
- Clearer questions and messages: the security contact's refusal says `github` is the word for GitHub's private reporting; the Go module question says what a module path is; the start menu's answers are labelled as only the menu's; and `init` run from a branch of your own says that branch's commits won't be in `swerepo-setup`.

### Changed

- `.gitignore`'s block (`security/gitignore@3`) adds `target/`, `*.test` and `coverage.out` where a Go or Rust project exists; a Python repository keeps `@2`.
- A uv workspace member listed with `--projects` is no longer warned about.

## [0.4.0] - 2026-12-08

### Added

- **CI for monorepos without a root project:** with no project at the root, `swerepo-ci.yml` holds each listed project's lint, test and macOS jobs, and `ci-ok` is the required check again. The locked rules run in a root `.venv`; `[seamspec] project` installs one service into it for rules that import its code. A repository set up with 0.3 that way is told by `check` to run `swerepo init --only ci,github` (a warning).
- **Poetry and `requirements.txt` projects in CI,** at the root or listed: Poetry through `uvx poetry@<pin>` and pip projects through `uv venv` and `uv pip install`, so uv stays the only installer on the runner. `AGENTS.md`, `CONTRIBUTING.md` and "What's left" give each project's own commands. A pip project gets ruff and pytest at pinned versions when its requirements don't list them. A pip project without a `pyproject.toml` gets starter `ruff.toml` and `pytest.ini` files instead of one.
- **An optional type check** (`--typecheck ty|pyright|mypy`): a job per project, which only warns on an existing codebase until `swerepo init --typecheck-enforce`. `AGENTS.md` lists the command.
- **`swerepo progress new "Title"`** writes this pull request's progress entry, with the date and branch filled in.
- **Changelog fragments,** opt-in (`--changelog-fragments`): each pull request adds a file to `changelog.d/` with `swerepo changelog new "Line" --type fixed`, and `swerepo changelog release <version>` gathers them into `CHANGELOG.md`.
- **Editor commands** for the four runbooks, for each editor you use (Claude Code, Gemini CLI, Cursor, VS Code Copilot, Antigravity): starter files, yours to change.

### Changed

- A listed project never linted moves to ruff gradually in an existing codebase, as the root does.
- A new dependency in a Poetry project or in `requirements.txt` needs an ADR, like one in `[project] dependencies`; development groups and files don't.
- The label named in `[pr] skip_progress_label` now skips the progress rule: `check --ci` reads the pull request's labels on GitHub Actions.
- New ADR and progress file names are cut at a word boundary.
- `hygiene/ci-tests@2` accepts Poetry's and pip's test commands and repositories without a root project; where the locked `@1` no longer fits, `init --only seamspec` proposes the swap for you to approve.
- `swerepo-ci.yml`'s tool versions come from the lock files (`uv.lock`, `poetry.lock`) when there are some.
- Go and Rust come in 0.5 and TypeScript in 0.7: 0.4.0 is Phase 11 alone.

## [0.3.0] - 2026-12-07

Monorepos with several services, each with its own ADRs, spec and progress if you want them, and SWERepo inside an organisation: Copilot's review as advice where each person's own Copilot reviews, and GitHub's refusals explained. Alpha: the standard may still change before 1.0. Upgrade with `uv tool upgrade swerepo`, then run `swerepo update` in each repository.

### Added

- **Services keep their own ADRs, specs and progress** (`--service-docs` on `init` and `update`, opt-in; in a terminal, asked when two or more projects are listed): each project listed with `--projects` gets `docs/adr/` with its own index, a `SPEC.md` and `docs/PROGRESS.md` with its own `docs/progress/` entries (`swerepo progress --scope <project>`; a service's entry counts as the pull request's), and the root spec lists the services and the contracts between them. `swerepo adr new --scope <project>` writes into a project's folder; `swerepo adr index` regenerates every index, or one with `--scope`. `check` covers each project. A service whose ADRs already live in a folder of its own (`doc/decisions`, say) keeps it: SWERepo records it and follows it, adding nothing.
- **Copilot's review can be advisory** (`--copilot-advisory`): for organisations where each person's own Copilot reviews their pull requests, no rule requests the review, and CI waits only while one is coming, passing with a warning when none comes. A yes to "Copilot reviews pull requests here?" takes what GitHub shows: required where a rule or the settings ask for Copilot, advisory where Copilot reviewed recent pull requests without a rule.
- **Organisations:** GitHub's refusals (GitHub Free, single sign-on, missing rights, an organisation's enforced setting) are explained with the next step; the organisation's own rules on each protected branch are shown; a SWERepo ruleset that would leave a branch no merge method beside them is refused; CodeQL's default setup is offered, after its own yes, where a rule requires CodeQL and nothing runs it.

### Changed

- Dependabot covers every listed project's folder (`uv` or `pip`, each where it has its files); a repository without listed projects keeps its file as it is.
- A new dependency in a listed project's `pyproject.toml` needs an ADR, like one at the root (a warning until `[pr] enforce` is on).
- `--projects` works with `docs`, `agents` or `github` in the run, not only `ci`.
- "What's left" says to merge the setup pull request with Squash and merge, gives the whole command after each merge, and spells out the first pull request into a release branch. `check` warns, rather than fails, while the release ruleset waits for that first merge.
- A run asked to apply GitHub's settings that GitHub refused exits 1 and says why, instead of "Nothing to do.".
- CI's `copilot-review` warning, while nothing requests Copilot, lists the protected branches and says where to run `swerepo init --only github`.
- New setups' `CONTRIBUTING.md` starts with **After cloning**. It is a starter file, so an existing one keeps its text: add the section by hand if you want it, with `swerepo hook install` (where the `security` component is set up) and, where SeamSpec is, `uv tool install seamspec==<pin>` then `seamspec trust`.
- In a monorepo, `swerepo-ci.yml` still needs a root Python project (`pyproject.toml`); CI for monorepos without one comes in 0.4.
- With listed projects, the root's tests leave their folders out (`uv run pytest --ignore=<project>`, in CI and in the commands), so the root no longer collects a service's tests it can't import. `AGENTS.md`, `README.md`, `CONTRIBUTING.md` and the runbooks list each project's own install, test and lint commands, run from the root (a project uv doesn't install runs them in a subshell, `(cd <project> && …)`); a repository with no project at its root lists only theirs. `init --projects` brings the new commands in the same run, and `init --projects ''` drops them.
- With no root project, and so no `swerepo-ci.yml`, the ruleset doesn't require `ci-ok`, which nothing would report (it keeps the checks named under `[github] extra_required_checks`); `ci-ok` comes back once the workflow can be written.
- **A repository that grows services is told what to run:** `check` names the Python projects with the whole `swerepo init --projects … --service-docs` command (a warning; `--no-service-docs` answers it), and fails a `swerepo-ci.yml` whose root project is gone; once the workflow is deleted, CI's items wait for v0.4 as warnings. `AGENTS.md` gains a rule for every repository: after adding, moving or removing a project, run `swerepo check` and follow its Next. Working in a service, agents read its own progress, spec and ADRs first.
- `swerepo progress` refuses a progress entry linked out of the repository, as it refuses the file and the folder.
- **"What's left" checks before committing:**
  - the tools to add come first, then SeamSpec's rules, then a step that runs the tests and `swerepo check`, then the commit and the pull request;
  - each command is on a line of its own, never joined with a comma;
  - with no GitHub repository yet, it pushes the default branch first and turns on Dependabot alerts before CI's first run, so the setup pull request's `dependency-review` passes.
- `check`:
  - says why it can't tell (no GitHub repository yet, `--ci`, or gh);
  - says CI waits for v0.4, naming what nothing tests (or the repository's own workflow that runs pytest), where there's no root project, instead of "not chosen";
  - warns about a project that is a member of the root's uv workspace.
- **Adding a service later:**
  - its starter `docs/PROGRESS.md` begins with its own work;
  - the plan names the test commands `CONTRIBUTING.md` misses;
  - the plan says to add the service to the root spec's Services list.
- A Go, Rust or TypeScript project in a monorepo is named, with what to do: `--projects` says it lists Python projects, `check` says how to record it, and the root spec lists it among the services. A service's ADR index names the service.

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
