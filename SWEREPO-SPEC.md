# SWERepo — Specification

**Status:** released as `swerepo 0.6.0` (Alpha); v0.7 (Phase 14, TypeScript and polyglot monorepos) built, not released; the owner reviews each change · **Version:** 0.36 · **Date:** 2026-12-31
**Name:** SWERepo, command `swerepo`, at `github.com/swerepo/swerepo` (renamed from Golden Repo in v0.6, ADR-20261120-1a27)
**What changed:** Appendix A. **How the BLUEPRINT's ideas were handled:** Appendix B.

---

## Contents

1. [Summary](#1-summary)
2. [Problem](#2-problem)
3. [Goals and non-goals](#3-goals-and-non-goals)
4. [Who uses it, and how](#4-who-uses-it-and-how)
5. [Principles](#5-principles)
6. [The SWERepo standard](#6-the-swerepo-standard)
7. [Command line](#7-command-line)
8. [Components](#8-components)
9. [The state file: `.swerepo.toml`](#9-the-state-file-swerepotoml)
10. [Existing repositories](#10-existing-repositories)
11. [Monorepos](#11-monorepos)
12. [GitHub integration](#12-github-integration)
13. [SeamSpec integration](#13-seamspec-integration)
14. [Specs: SPEC.md](#14-specs-specmd)
15. [`swerepo check`](#15-swerepo-check)
16. [Updating](#16-updating)
17. [Safety, privacy and trust](#17-safety-privacy-and-trust)
18. [How it is built](#18-how-it-is-built)
19. [Open questions](#19-open-questions)
20. [Roadmap](#20-roadmap)
21. [Risks](#21-risks)
- [Appendix A: Revision history](#appendix-a-revision-history)
- [Appendix B: The BLUEPRINT's ideas](#appendix-b-the-blueprints-ideas)

---

## 1. Summary

**SWERepo sets up a repository the way an AI-assisted team should work, and keeps it that way.**

One command, `swerepo init`, brings a new or existing repository (Python, Go, Rust, TypeScript or JavaScript, alone or as services in a monorepo) up to an agent-first engineering standard: strong CI, branch rules with code review, decision records (ADRs) and a progress log, instructions for AI agents (`AGENTS.md`, `CLAUDE.md`), a spec of what the project does (`SPEC.md`), and rules that agents can't quietly break (SeamSpec). `swerepo check` reports what a repository is missing. `swerepo update` (`-u`) brings it up to the latest standard, one part at a time, merging improvements into files people have edited where it can.

In one line: **a template tells you how to start; SWERepo also tells you where you stand, and brings you back.**

The standard (§6) is the product; the command line is how it is delivered.

---

## 2. Problem

- **Good engineering practice is spread across dozens of files and settings.** CI matrices, branch rules, review requirements, PR templates, decision records, changelogs, security policies. Most repositories have some of these, few have all, and almost none keep them current.
- **AI coding agents make the gaps expensive.** An agent with no written rules forgets agreements, rewrites tests to make them pass, commits personal data, adds a dependency for a ten-line problem, skips decision records and pushes straight to `main`. The practices that used to be "nice to have" are now how a team keeps control.
- **Templates only help on day one.** A template repository or a project generator creates files once. It can't tell you what an existing repository is missing, it can't update a repository when the standard improves, and GitHub's "Use this template" copies files only: no rulesets, no merge settings, no review rules.
- **Existing tools each cover one slice.** OpenSSF Scorecard scores security posture; github/safe-settings and the Probot Settings app manage GitHub settings as code across an organisation; Copier and cookiecutter generate projects. None of them writes rules for agents, adopts an existing repository's conventions, or checks and updates a single repository from a local command.
- **The owner has already worked out a standard the hard way.** SeamSpec's own repository (branches and PRs only, a Copilot review on every PR, an ADR for every decision, a progress log, a CI matrix with a single required check, a release workflow with a human approval step, SeamSpec enforcing its own rules) and lessons from dogfooding (privacy checks before commits, noreply commit emails, CI for a private repo). SWERepo turns that into something anyone can apply in minutes.

---

## 3. Goals and non-goals

**Goals (v0.1)**

1. `swerepo check` reports, without changing anything, which parts of the standard a repository meets, misses, or has changed (§15). Built first: it forces the standard to be exact enough for a machine to test.
2. `swerepo init` sets up a Python repository, new or existing, to the SWERepo standard (§6), asking before anything that leaves the repository. From v0.5, Go and Rust repositories too, and from v0.7 TypeScript and JavaScript, and in a folder with no project yet it can start one (`--start`, §10).
3. `swerepo update` brings a repository up to the current standard, all at once or one component at a time (`-u --seamspec`), showing the plan first and merging into edited files where the merge is clean (§16).
4. Safe on established repositories: never overwrites a person's change, adds beside existing CI instead of editing it, adopts existing conventions (§10).
5. Works for one person and for teams: a `solo` and a `team` mode for branch rules (§12).
6. Every part optional; every run repeatable; every change shown before it is made.

**Non-goals**

- **Not a build system, package manager or framework.** It writes configuration and documents and calls other tools' setup commands; it doesn't replace uv, pytest, ruff or SeamSpec.
- **Not a release tool.** It never sets up publishing to PyPI or any other registry: a project that publishes sets that up itself (ADR-20261124-152d).
- **Not a deployment tool.** It checks the Helm charts a team deploys with, and starts them (§6.9). It never installs or upgrades a release, applies a manifest, builds an image or signs in to a cluster (ADR-20261223-8c26 point 7; `inv_73907857`).
- **Not an AI tool.** SWERepo calls no language model. It writes instructions *for* agents; it doesn't run them (like SeamSpec's model-free core).
- **Not a policy engine for an organisation.** v0.1 works on one repository at a time. Running `check` across many repositories is a later feature (§20).
- **Not every language.** Python first; Go and Rust from v0.5. TypeScript and JavaScript, with npm or pnpm, from v0.7; yarn and bun not yet (§20).
- **Not a replacement for review.** It sets up the review process; people still review.
- **Not a lock against an agent using the person's own login.** It makes breaking the process visible; hard locks need a second identity (§17).

---

## 4. Who uses it, and how

| Who | Scenario | Commands |
|---|---|---|
| A developer starting a project | Empty folder or a fresh `uv init` project | `swerepo init` (offers `git init` if needed) |
| A team with an established repository | Years of history, existing CI, some docs, no agent instructions | `swerepo check`, then `swerepo init --only docs,agents`, … one PR per step |
| A solo developer with agents | Agents open PRs; the person reviews and merges | `swerepo init --mode solo`, or `--mode team` with agents under their own identity (§17) |
| A platform or DevEx team | Wants every repository in the company on the same standard | `swerepo check --json` in a script or in CI; later, a multi-repo report (§20) |
| Anyone, months later | The standard improved, or SeamSpec released a new version | `swerepo update`, or `swerepo -u --seamspec` |
| A maintainer keeping it honest | CI fails if the repository drifts from the standard or a PR skips the process | `swerepo check --ci --base <ref>` in the CI workflow (§15) |

---

## 5. Principles

1. **Show, then do.** Every command that changes something prints its plan first. `--dry-run` prints the plan and stops. Without a terminal, it never asks; it either has the flags it needs or stops.
2. **Never overwrite what a person changed.** SWERepo records a fingerprint of every file and block it writes (§9). A file nobody changed can be updated; a file someone edited is updated only by a clean three-way merge shown in the plan, and otherwise left alone and reported (§16).
3. **Add beside, don't edit.** In an existing repository, SWERepo adds its own workflow files and marked blocks; it doesn't rewrite your workflows, your README or your configuration. One exception, one entry: where SeamSpec is set up, `.seamspec` is added to your own ruff settings' `extend-exclude`, so ruff never touches locked tests (§6.3). A second, on one path you ask for: a project started with `--start` inside a Cargo workspace, a uv workspace, a `go.work` or an npm workspace that already exists adds itself as one `members` or `workspaces` item (or one `use` line), and the lockfile gains only its entries (§10).
4. **Ask before anything outside the repository.** GitHub settings, installing a tool, a network call to a service: each needs a yes, or an explicit flag. Nothing is ever committed, pushed, published or merged by SWERepo.
5. **Everything optional.** Each component (§8) can be skipped (`--no-seamspec`) or applied alone (`--only seamspec`).
6. **Repeatable.** Running `init` twice changes nothing the second time. `init` on a repository already at the standard is the same as `update`.
7. **Small, reviewable steps.** On an established repository, the recommended path is one component per pull request (§10).
8. **Honest reporting.** `check` says "missing", "changed by you", "outdated" or "can't tell (needs GitHub access)", never a vague score. The documentation says plainly what the rules can and can't stop (§17).
9. **Built for parallel work.** Several agents on several branches at once is the normal case. Nothing in the standard asks every PR to edit the same lines of the same file (§6.5).
10. **Few tools to install.** Python, uv, git and `gh`, and for a Go, Rust, TypeScript or JavaScript project the toolchain it needs anyway (`go`, `golangci-lint`, `cargo`, `node` with npm or pnpm). Anything else (SeamSpec, scanners) belongs to an optional component or runs through `uvx`.
11. **Model-free, no telemetry.** No language model calls, no usage tracking, no data leaves the machine except the GitHub calls you approve.
12. **Dogfooded.** SWERepo's own repository is set up by SWERepo, and its CI runs `swerepo check --ci` on itself.

---

## 6. The SWERepo standard

The standard is versioned (`standard = 1` in v0.1) and listed in full here. Each item belongs to one component (§8). Six components make up the default; a seventh, `deploy` (§6.9), is there only for a repository that asks for it.

**A new Python project after `swerepo init`, all components:**

```text
<project-root>/
├── AGENTS.md                      # the working rules (marked block)
├── CLAUDE.md                      # @AGENTS.md + SeamSpec's block
├── GEMINI.md                      # points to AGENTS.md (only if Antigravity or Gemini is used)
├── CHANGELOG.md  CONTRIBUTING.md  SECURITY.md  README.md
├── SPEC.md                        # what the project does and is for (§6.7)
├── .swerepo.toml                   # what SWERepo applied (§9)
├── docs/
│   ├── PROGRESS.md                # Now / Next (edited rarely)
│   ├── progress/                  # one entry per PR (§6.5)
│   ├── agents/                    # runbooks agents read on demand (§6.6)
│   ├── EARNED_SPEC.md             # rules SeamSpec enforces today (§6.8)
│   └── adr/                       # README (with generated index), TEMPLATE, ADRs
├── .github/
│   ├── swerepo/                # ruleset.json, repo-settings.json (§12)
│   ├── workflows/                 # swerepo-ci.yml, swerepo-privacy.yml
│   ├── copilot-instructions.md    # what Copilot review should and shouldn't comment on
│   ├── CODEOWNERS  pull_request_template.md  dependabot.yml  ISSUE_TEMPLATE/
└── .seamspec/                     # written by SeamSpec (§13)
```

### 6.1 Git and GitHub (component `github`)

- **Branch rules as code:** `.github/swerepo/ruleset.json` (the ruleset) and `.github/swerepo/repo-settings.json` (merge settings), committed and reviewed like any other change, applied through `gh` (§12). Two modes:
  - **`solo`**: changes only through pull requests; required status check `ci-ok` (§6.2); no force pushes; no branch deletion; Copilot code review requested on every pull request where the account has it, unless Copilot's review is advisory (§12); review threads must be resolved when Copilot review is on, advisory included.
  - **Protected branches** (`--protected-branches develop,release`, v0.2's Phase 9, ADR-20261203-f409): the first name is the integration branch (`develop`), the others are release branches. `ruleset.json` protects the default and integration branches, squash merges only; `.github/swerepo/ruleset-release.json` (the ruleset `swerepo-release`) protects the release branches with the same rules, merge commits only, since GitHub takes only the merge methods every ruleset on a branch allows.
  - **`team`**: everything in `solo`, plus one approving review, stale approvals dismissed on push, and code-owner review (which, with the CODEOWNERS below, applies to governance files only).
- **Merge settings:** squash merging only (and merge commits once there is a release branch); merged branches kept or deleted as the repository already does: read from GitHub when `repo-settings.json` is first written, and GitHub's default (kept) for a new repository; the committed file decides from then on (ADR-20261201-dc05). Auto-merge stays off (SWERepo never merges, and doesn't make merging unattended).
- `.github/copilot-instructions.md`: tells Copilot review to skip style that ruff already checks, and to comment on missing ADRs and progress entries, behaviour changes without tests or without a spec update (§6.7), changes to locked rules or CI, and security problems. From `github/copilot-instructions@3` (v0.6, ADR-20261223-8c26) also on a helper or type that repeats one already here, a domain rule placed inside a request handler or a query, an error caught and dropped, personal data or a secret written to a log, with several projects one service reaching into another's code or tables, and with `deploy` a chart that starts to keep state without an ADR; from `@4` (v0.7) also on an option, a layer or an interface for a need nobody has yet, saying what to remove. Needed because resolved threads are required: every comment blocks the merge until answered.
- `.github/pull_request_template.md`: what changed, spec and decisions touched, checklist (tests pass locally, progress entry added, ADR if needed, spec updated when behaviour changed (§6.7), review threads answered).
- `.github/CODEOWNERS` for governance paths only: `/.github/`, `/.swerepo.toml`, `/AGENTS.md`, `/CLAUDE.md`, `/docs/adr/`, `/docs/agents/`, `/.seamspec/` and `/docs/EARNED_SPEC.md`. The spec (§6.7) is deliberately not among them: feature pull requests update it, without a code owner's review (ADR-20261124-4d76). The owner is asked for, never guessed from git config. The default: for a user's repository, its owner from `gh`; for an organisation's, its one team with admin or maintain access (secret teams left out), else the `gh` login when GitHub confirms its write access; the question lists the teams with write access (ADR-20261201-dc05). The question's examples (`@login`, `@org/team`) are refused, and with `gh`, so is an owner GitHub says can't be one; an owner without write access yet, or one that can't be checked, is written with a note (§12). `check` reports a rule in SWERepo's block with no owner, an owner GitHub can't read, or the examples, offline too (ADR-20261126-a7ce).
  - The lines go in a marked block (`# swerepo:begin` … `# swerepo:end`) **at the end of the file**, in a new CODEOWNERS or an existing one, because in CODEOWNERS the last matching line wins. A team's own lines (per-folder owners) stay above the block.
  - If lines are later added below the block, `check` reports `~ CODEOWNERS: lines after the SWERepo block can override governance owners`, naming any that do.
  - Service folders in a monorepo (§11) are never assigned: which team owns a service is the team's decision. With listed projects, the plan says once how to add a line of their own above the block (`services/x/ @org/team`; ADR-20261204-8a90).
- `.github/ISSUE_TEMPLATE/` for bugs and features.
- **Dependabot alerts and security updates** on GitHub, turned on by `init` with the merge settings, in the same run as the files, so the setup pull request's `dependency-review` finds the dependency graph on (the ruleset alone waits, §12; ADR-20261201-dc05) (each shown and asked; `PUT repos/<repo>/vulnerability-alerts`, then `PUT repos/<repo>/automated-security-fixes`, since GitHub refuses security updates while alerts are off; the dependency graph comes on with the alerts). A refusal (permissions, a plan, an organisation's policy) doesn't stop `init`: the closing reminder names the Settings path. `check` reports them as a warning (`github.dependabot-alerts`; ADR-20261126-df4d).
- `.github/dependabot.yml`: weekly updates for GitHub Actions and Python dependencies, each new version proposed once it is 7 days old (`cooldown`), since a broken or malicious release is usually pulled by then. Security updates don't wait (ADR-20261123-cc8d). Python's minor and patch updates come as one pull request (`groups`); each major version, and each action's update (a new pinned commit that runs in CI with a token), stays a pull request of its own (ADR-20261201-dc05).
  - **Every listed project is covered** (`github/dependabot@3`, v0.3, ADR-20261204-8a90): one entry per Python ecosystem, `uv` for each folder (the root and each listed project) with a `uv.lock`, `pip` for each with a `pyproject.toml` or `requirements*.txt` and no `uv.lock`, unless it is a member of a uv workspace whose root `uv.lock` covers it. `/` is listed only where the root itself has that ecosystem's files. A list of several folders is written as `directories:`; a repository whose only Python entry is `/` keeps `github/dependabot@2`'s file unchanged, and one with no Python files gets GitHub Actions alone. The folders are recorded in the file's `inputs`, so `update` rebuilds exactly what was written.
  - **Go and Rust** (`github/dependabot@4`, v0.5, ADR-20261208-4d3b): `gomod` and `cargo` entries beside `uv` and `pip`, each with the same cooldown and its minor and patch updates grouped, one folder per Go module and per Cargo root (a listed workspace member is its workspace's folder, once). Written only when a Go or Rust project exists, so a Python repository keeps `@2` or `@3` byte for byte.
  - **TypeScript and JavaScript** (`github/dependabot@5`, v0.7, ADR-20261226-1e88): an `npm` entry, which covers pnpm too, with the same cooldown and grouping: a workspace once at its root, each other project its own folder. Written only when a Node project exists.
- Commits under a noreply address: `check` warns when recent commits use a personal email address (lesson from SessionWalk), and also when the repository's `git config user.email` is one, so a new repository with no commits yet is caught before its first commit. `init` shows the same warning, with the command to set a noreply address for this repository, before it prints the steps that start with a commit (§12).

### 6.2 CI (component `ci`)

- `.github/workflows/swerepo-ci.yml`:
  - **lint**: ruff lint and format check, or the project's existing linters (§6.3);
  - **tests**: pytest through uv on Linux, on every Python version the project supports. The versions come from `requires-python` (for a new project, `>=3.11`, so 3.11 to 3.14), up to the newest version standard 1 knows; SWERepo never changes a declared range. A project without tests fails this job (pytest exits 5 when it collects none): the plan and `check` say so, and `prepare-pr.md` tells agents to write a real test, never to mask the job; SWERepo writes no test itself (ADR-20261125-5f22);
  - **tests-macos**: on pushes only, to the default branch and any protected branch (macOS minutes cost about ten times more on private repositories); without a root project, one per listed project (`test-macos-<project>`, v0.4);
  - **typecheck** (v0.4, opt-in with `--typecheck`, §19.4): ty, pyright or mypy, and `typecheck-<project>` for each listed project. Each checker runs in the project's own environment, so it sees the installed packages: a uv project that doesn't list it adds the pinned version (`[tools]`) with `uv run --with`, a Poetry or pip project with `uv pip install` before the check; mypy runs as `mypy .` when its settings name no files or packages. On a new repository the job fails on errors; on an existing codebase it only warns (`continue-on-error` and a `::warning`) unless every covered project already configures that checker, until `swerepo init --typecheck-enforce` (recorded as `[ci] typecheck_advisory`). A checker the local `Type check:` command won't find is a plan note and a `check` warning, with the command that adds it: mypy on any project that doesn't list it, ty or pyright on a Poetry or pip one;
  - **workflow-audit**: `zizmor` on `.github/workflows/`, run through `uvx` at a pinned version;
  - **governance**: on pull requests, `swerepo check --ci --base <base branch> --author <login>` at a pinned SWERepo version (§15; an unreleased SWERepo doesn't add this job unless asked);
  - **seamspec**: SeamSpec's locked rules, inside `ci-ok` so a failing rule blocks the merge (ADR-20261122-4a06): `seamspec doctor --ci`, `seamspec verify --all --ci` and `seamspec spec --check docs/EARNED_SPEC.md` (§6.8) at the pinned SeamSpec version (`[tools] seamspec`: the version already recorded, else the one installed when `init` runs, else 0.1.3). The job is always in the workflow: without `.seamspec/config.toml` it says so and passes, so setting SeamSpec up later needs no workflow change;
  - **dependency-review**: on pull requests to public repositories, GitHub's `dependency-review-action` (fails on new dependencies with known vulnerabilities). On private repositories it needs a paid GitHub plan, so the job is skipped there by a condition in the workflow;
  - **charts** (v0.6, only with `deploy`, §6.9): every recorded Helm chart, rendered and checked by `helm lint --strict`, kubeconform and kube-linter;
  - **one lint and one test job per project** listed with `--projects` (§11);
  - **copilot-review**: where the `github` component turns Copilot review on, pull requests wait for Copilot's review inside `ci-ok`, of the head commit when an active rule on a protected branch asks Copilot to review every push (`review_on_push`), else of any commit; a pending review never counts (`ci/job-copilot-review@3`, review P9-D change 2): the job asks GitHub every 30 seconds for up to 20 minutes, and a later push passes at once. A draft fails at once, and the workflow runs again when it is marked ready for review (ADR-20261123-a359). While no active rule on the default branch requests Copilot's review (the ruleset not applied yet, or a private repository on GitHub Free, where rulesets aren't available, known only by GitHub's exact answer: `gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)` as the whole of `gh`'s stderr, so any change in GitHub's text fails the job), the job passes at once, with a `::warning` that GitHub's settings may not be applied and the command to apply them (none on GitHub Free's answer; ADR-20261126-df4d), and says how to ask Copilot anyway (`gh pr edit <number> --add-reviewer @copilot`): it reads the rules of the default branch and of each protected branch written into the workflow once, never the pull request's base, so retargeting can't skip the wait, and any other failed read fails (ADR-20261126-c228). After 20 minutes without the review, one GraphQL read of the pull request's requested reviewers says whether Copilot was asked at all: if not, the message names both causes (no Copilot code review here, or a removed request). Pull requests opened by Dependabot (`dependabot[bot]`) pass at once while every commit is Dependabot's, verified and committed by GitHub itself, on a branch in the repository, and fail at once with any other commit: a dependency update's pull request holds only Dependabot's commits. GitHub never requests Copilot's review for them, and the person who merges reviews the update (ADR-20261123-cc8d). From `ci/job-copilot-review@4` the warning while nothing requests Copilot names the protected branches as a list and says to run `swerepo init --only github` once the workflow is on the branch a pull request merges into;
  - **`copilot-review`, advisory** (`ci/job-copilot-advisory@4`, v0.3; ADR-20261204-8a90): where Copilot's review is advisory (§12), the job of the same name waits only while a review of the head commit is coming: Copilot among the requested reviewers, or a pending Copilot review. It passes as soon as Copilot's review of the head commit is in, and passes with a `::warning` when no review is coming (after one more read 30 seconds later, since Copilot is asked a moment after the pull request opens) or after 20 minutes. An earlier commit's review never ends the wait while Copilot is asked; with none coming, it passes with a `::warning` saying an earlier commit was reviewed, and how to ask for a new review. It never fails for a missing review, a failed read included; a draft fails at once, as above, and a pull request Dependabot opened passes at once, since the job blocks nothing that matters there;
  - **`ci-ok`**: a single aggregating job (`if: always()`) that reads every job's result: each must succeed, except a job skipped by design (macOS off pushes, governance off pull requests, dependency review off pull requests to public repositories), which must be skipped; failed, cancelled or unexpectedly skipped jobs fail it. The ruleset requires only `ci-ok`, so adding a job never means editing GitHub settings.
- **Installing the project** (v0.4, ADR-20261207-7a95): one table of package managers, for CI and the agents' commands alike, with uv the only installer on the runner:

  | Manager | Found by | Install | Run |
  |---|---|---|---|
  | uv | a `uv.lock` (the project's own or its workspace's), or a `[project]` table and no other lock | `uv sync --locked` (`uv sync` without a lock) | `uv run <tool>` |
  | Poetry | a `poetry.lock`, or a `[tool.poetry]` table | `uv venv && uvx poetry@<pin> install` | `uvx poetry@<pin> run <tool>` |
  | pip | a `requirements.txt` or a `setup.py`, and neither of the above | `uv venv && uv pip install -r requirements.txt [-r <dev file>] [&& uv pip install -e .]` | `uv run --no-project <tool>`; pytest as `python -m pytest` |

  Poetry's pin is `[tools] poetry`, moved by `update` like the other pins; its jobs set `VIRTUAL_ENV` to the project's own `.venv`, as an absolute path. A pip project's install adds the tools its jobs run (pytest, ruff, mypy for the type check) at SWERepo's pins when its requirement files don't list them, and the project itself when it is buildable. A Poetry project's Python versions come from `[tool.poetry.dependencies] python` (`^`, `~`, `*`, `||` and ranges). A recorded install line that isn't one of these shapes is refused. Projects none of them install get no jobs, and the plan says why.
- **Without a root project** (v0.4): when the root has none of these (no `pyproject.toml`, or a uv workspace's root without `[project]`) and `--projects` lists projects below it, the workflow holds only theirs: `lint-<project>`, `test-<project>` and `test-macos-<project>` each, the shared jobs, and `ci-ok`, again the ruleset's one required check. With nothing listed that gets jobs, no workflow is written and the plan says to list them. The same holds from v0.5 when no project is Python, or the root's is Go or Rust: the `seamspec` job makes a root `.venv` (`uv venv`) and installs pytest and pytest-xdist into it, after the one listed project `[seamspec] project` names, when set, so the locked rules can import it; `VIRTUAL_ENV` is never left set for `seamspec verify`. More than two listed projects means that many macOS jobs per push, and the plan says so. Lint and tests run the project's own tools through `uv run`; the plan names those missing from its dependencies (`uv add --dev pytest ruff`, or `uv add --directory <folder> --dev …` for a listed project), since SWERepo never edits dependencies, except in a project it starts itself (§10). `check` says the same as a warning (`ci.tools`), never failing `--ci`: CI fails without them anyway, and a tool installed through another package would be reported though CI runs it (§15, ADR-20261126-a7ce).
- **Go and Rust projects** (`ci/workflow@6`, v0.5, ADR-20261208-4d3b): a project has a stack, `python`, `go` or `rust`, read from its manifest (`go.mod`, `Cargo.toml`) and recorded with its inputs; the root has one stack or none (a Python root keeps the root beside a `go.mod` or `Cargo.toml`, named in the plan; Go before Rust at a root with both). Its jobs have the same names (`lint`, `test`, `test-macos`, and `-<project>` for a listed one) and the same `ci-ok`:
  - **Go:** `actions/setup-go` from the project's `go.mod` (its cache only when `go.sum` exists), `gofmt -l` and `golangci-lint` through its action, run in the project's folder, and `go test ./...`;
  - **Rust:** a `rustup` step installing the pinned stable (`1.100.1` in this version) or the MSRV leg with clippy and rustfmt, unless a `rust-toolchain.toml` sets the toolchain; `cargo fmt --all --check`, `cargo clippy --workspace --all-targets -- -D warnings` and `cargo test --workspace`, with `--locked` only when git lists `Cargo.lock` (committed, or present and not ignored); tests run on the MSRV (`rust-version` in `[package]` or `[workspace.package]`) and on the pin;
  - **a Cargo workspace** at a folder is one Rust project: its members are neither offered nor reported as uncovered. Its members are the crates its `members` take and its `exclude` doesn't, and, as Cargo counts them, every path dependency of its own package or of a member that lies inside its folder and isn't excluded. A member named with `--projects` (or started there) gets jobs of its own, `-p <crate>` from the workspace's folder, and the workspace's jobs leave it out (`--exclude`; `cargo fmt` names the packages it still covers, as it has no `--exclude`). A workspace whose members are all listed has no jobs of its own, and listing a virtual workspace together with all its members is refused. Each Go module is its own project; `go.work` isn't one;
  - **a codebase never linted isn't red on day one** (as for ruff, §6.3): with no golangci, rustfmt or clippy settings in a repository with commits, Go lints only what a change touched (against the base on pull requests, the commit before on pushes) and Rust's fmt and clippy are advisory (a `::warning`). `lint = "strict"` (`[values]` for the root, `[projects.inputs."<project>"]` for a listed one), then `swerepo update --only ci,agents`, makes them required;
  - every action is pinned to a commit, and nothing is installed with pip, pipx, Poetry, brew or apt;
  - a Python-only workflow stays `ci/workflow@5`, so its render never changes.
- **TypeScript and JavaScript projects** (`ci/workflow@8`, v0.7, ADR-20261226-1e88): one stack, `node`, read from `package.json`, with npm or pnpm. A root `package.json` that only holds tools (prettier, commit hooks) isn't a project; a folder with a Python, Go or Rust project keeps that one, and the plan names the other. yarn and bun are named as not supported, and so are two managers' lock files with no `packageManager` that decides. The jobs have the same names and the same `ci-ok`:
  - **the project's own scripts first:** `test`, `lint`, a format check (`format:check`, `check:format`, `prettier:check`) and a type check (`typecheck`, `type-check`, `check-types`), then the tools it depends on (vitest or jest; biome or eslint, each with its settings file; biome or prettier; `tsc --noEmit`). A script that changes files is never used, also when it does so through another (`npm run fix`, `pnpm fix`) or through its `pre` or `post` script, where the project's npm or pnpm runs those. With project references the type check is `tsc -b --noEmit`, and `tsc -b` before TypeScript 5.6, which refuses the other. CI downloads no tool the project lacks, but for one biome, pinned, where there is no linter. The choices are recorded, so CI is as thorough as the project's own scripts;
  - **the Node versions the project declares:** its `.nvmrc` or `.node-version` alone, else each supported line (22, 24, 26) `engines.node` allows, else the newest LTS. A line is tested at its newest version, or, where the range stops inside it, at the versions of it the range allows (`22.18.0`, or `>=22.4.0 <22.10.0`);
  - **the lock file decides the install** (`npm ci`, `pnpm install --frozen-lockfile`); without one, a plain install, and the plan and `check` ask for it. pnpm is installed with npm, at the version `packageManager` or `devEngines` names, or a pinned one where they name none (or `*`), with no third-party action;
  - **a codebase never linted isn't red on day one:** with no linter, biome lints only the files a change touches, and types with no script of their own only warn, until `lint = "strict"`. A project SWERepo starts is strict from the first day. biome takes the nearest `biome.json`, so one above a service can leave it out: the job then warns that it linted nothing, and the plan and `check` (`ci.node-lint:<project>`, a warning) say so, also when that file is biome 1's, which the pinned biome refuses. The way out is a `biome.json` of the service's own holding `{}`, and, unless the one above names the service's folder or one above it as left out, `"!<folder>"` at the end of its `files.includes`, or biome stops there at a second root configuration;
  - **an npm or pnpm workspace** is one project at its root until `--projects` lists a member. A listed member's jobs install the whole workspace at its root, build the workspace packages it uses, directly or through another, in order, and run its checks in its folder; the root's jobs then check each other member that has code, if only tests, in its own folder, and leave the root's own scripts out, since they would run the listed members again. A workspace whose other members are all listed or recorded as not covered has no jobs of its own: listing it is refused, and `check` says so when one already listed gets there. Code generated outside `build` (such as `prisma generate`) isn't guessed: put it in `build`;
  - **formatters leave SWERepo's files alone:** where CI runs prettier, or a workspace's own script does while its listed packages have the jobs, a marked block in `.prettierignore` names the files SWERepo and SeamSpec write, and "Before merging" gives the command that formats the new files left to the team. biome's settings are JSON, with no place for a block, so the plan and "What's left" give the entries to add to `files.includes`: SWERepo's and SeamSpec's folders, and Markdown and YAML, which biome checks from 2.6 on. Biome 1 is told the folders in its own words, under `files.ignore`, and no Markdown or YAML, which it doesn't read. Entries its settings already cover aren't asked for.
- **`ci/workflow@7`** (v0.6, ADR-20261223-8c26) is `@6` with the `charts` job, used only when there are charts to check, so a repository without `deploy` keeps its workflow byte for byte.
- Every workflow SWERepo writes (`swerepo-ci.yml`, `swerepo-privacy.yml`, `seamspec.yml`) runs on pushes to the default branch and every protected branch (`ci/workflow@3`; v0.3's `ci/workflow@4` brings the advisory Copilot job and the new warning, its other fragments unchanged). A branch name YAML would read as something other than text (`null`, `on`, `yes`, one starting with a digit, `.`, `+` or `-`) is written there in double quotes, so the workflow stays valid; every other name is written as it is.
- Actions pinned to commit SHAs, `permissions: contents: read` by default, `persist-credentials: false` on checkout, `concurrency` to cancel superseded runs, a `timeout-minutes` on every job.
- The type checker is an option (§19).

### 6.3 Code quality (component `ci`)

- Settings for ruff and pytest in a **marked block at the end of `pyproject.toml`** (`# swerepo:begin` … `# swerepo:end`; ADR-20261122-4a06): `[tool.ruff]` only when ruff is chosen and not configured, `[tool.pytest.ini_options]` only when the project has no pytest configuration. The person's text above it is kept byte for byte; if the block would clash with their TOML, it isn't added and the plan says so. The block holds only tables under `tool.ruff` and `tool.pytest`, so editing those is an ordinary edit. A table another tool appends inside it (`uv add` puts `[dependency-groups]` at the end of the file) is named by `check`, `init` and `update` with the fix, "move it above `# swerepo:begin`"; the file is then left byte for byte, never merged, rewritten or offered for deletion, and SWERepo never moves the table itself. The project's dependencies are read from the whole file, so a table there still counts (ADR-20261125-5f22 point 5).
- **Projects that already lint.** SWERepo looks for existing linters and formatters (ruff, black, isort, flake8, pylint) in `pyproject.toml`, `setup.cfg`, `tox.ini`, `.flake8` and `.pre-commit-config.yaml`:
  - **ruff already configured:** its configuration is kept as it is; the lint job runs it.
  - **other tools found:** the person chooses (shown in the plan; the default is the first):
    1. **keep them**: no ruff settings are added; the lint job runs the detected tools through `uv run`, and they are recorded under `[adopted] linters`;
    2. **move to ruff gradually**: ruff settings are added, matched to the existing line length where it can be read (ruff takes the target version from `requires-python`), and ruff checks **only the Python files each change touches** (a pull request against its base, a push against the commit before it), so existing code isn't flagged all at once. SWERepo never reformats or edits code to make it pass.
  - **nothing found:** ruff. In a new project (no commits yet) it checks every file; in a repository with commits, a codebase that has never been linted, it moves to ruff gradually as in option 2, so CI isn't red on day one. The plan says how to check every file later: fix the codebase in one pull request, then set `lint = "ruff"` under `[values]` and run `swerepo update --only ci,agents`, so the agents' commands follow (ADR-20261125-5f22). A listed project (`--projects`) that has never been linted moves to ruff gradually in an existing codebase as well (v0.4, review P11-D09): the plan says so, and how to check every file there (set `lint = "ruff"` under `[projects.inputs."<project>"]`, then `swerepo update --only ci,agents`).
- **Go and Rust** (v0.5) keep their own settings: SWERepo writes no `.golangci.yml`, `rustfmt.toml` or `clippy.toml`, and a project with none of them in a repository with commits lints gradually (§6.2).
- **TypeScript and JavaScript** (v0.7) keep their own settings and scripts: SWERepo writes no eslint, prettier, biome or tsconfig file for an existing project (§6.2).
- The pytest section is added only when the project has no pytest configuration of its own (`pytest.ini`, `setup.cfg`, `tox.ini`, `pyproject.toml`).
- **A Python project SWERepo starts** (`--start`, `add service`; v0.6, ADR-20261223-8c26) also gets `extend-select = ["S110", "S112"]` in its ruff settings: a `try` whose `except` only passes or continues is reported (`ci/ruff@2`). It is recorded with that block's inputs, so an existing project never gets it from `update`. Go's `errcheck` and `clippy` already report dropped errors.
- **Locked SeamSpec tests are never linted or reformatted** (SeamSpec's ADR-20261013-c3f7). SeamSpec records a hash of each approved rule test, and any edit, even whitespace, counts as tampering. A `ruff format .` run by an agent would break every lock, and `seamspec init` 0.1.2 doesn't add the exclusion to the repositories it sets up. So:
  - SWERepo's ruff settings include `extend-exclude = [".seamspec"]`;
  - with kept linters (black, flake8, …), the lint job passes the exclusion on the command line, and `check` reports `~` with the one-line change to make when a tool's own settings would still touch `.seamspec/` locally. SWERepo doesn't edit those tools' settings itself;
  - an existing ruff configuration of the project's own gets `.seamspec` added by `init`, never asked, where SeamSpec is set up: after SeamSpec's own setup, and only if it is still missing (a later SeamSpec may add it itself). It is the smallest possible edit, every other byte kept: one line, `extend-exclude = [".seamspec"]` with a comment, first in `[tool.ruff]` (or at the top of `ruff.toml`), or one item added to an existing `extend-exclude` array. A file it can't edit that way (a byte-order mark, mixed line endings, an inline table, `[tool.ruff.lint]` without a `[tool.ruff]` header, a quoted key, an array without a trailing comma) is left as it is, with the line to add as a step by hand, and `check` reports it until then (ADR-20261201-dc05).
- Optional pre-commit configuration that runs the same checks locally.

### 6.4 Security and privacy (component `security`)

- `SECURITY.md`: how to report a vulnerability. The contact is asked for: GitHub's private vulnerability reporting (no address is published; the default with a GitHub remote unless GitHub says the repository is private, since the feature exists on public repositories only), an email address, a link to the team's own page (`https://…`), or a placeholder to fill in (ADR-20261122-a48e, ADR-20261204-6fe7). The question asks again until the answer is one of these, and refuses `github` on a private repository. Written once; the person's from then on.
- A privacy check (`.github/workflows/swerepo-privacy.yml` and the same check locally as `swerepo check --only security`): no personal email addresses, no home-folder paths, no obvious secrets (private keys and well-known token formats) in tracked files and in untracked files git would add. `[privacy] allow_paths` globs read as git's (`*` within a folder, `**` across folders). Findings name the file and line, never what was found. When every finding is an address or a path, `init`'s plan also says how to clear a placeholder: a reserved example domain, the `swerepo: allow-privacy` marker, or `[privacy] allow_paths` (never with a key among them, and never in `check`'s finding, which names places only; ADR-20261125-5f22). Lesson from SessionWalk, where personal details had to be removed from history. The workflow needs a SWERepo it can install, as the `governance` job does (§15); on pull requests, `governance` reports the same findings inside `ci-ok`.
  - **Allowed by default:** noreply addresses (`users.noreply.github.com`), reserved example domains (`example.com`, `example.org`, …), emails in `[project].authors` and `maintainers` in `pyproject.toml`, from v0.5 in `[package] authors` of a tracked `Cargo.toml`, and from v0.7 of the `author`, `contributors` and `maintainers` in a tracked `package.json` and in a package's deprecation message, which npm and pnpm copy into their lock files, the contact in `SECURITY.md`, and placeholder home paths (`/Users/me`, `/home/user`, `C:\Users\you`, `~`).
  - **npm logins** (v0.7): an `_authToken`, `_auth` or `_password` with its value in any `.npmrc`. `${NPM_TOKEN}` only names a variable and is fine; a default written into it (`${NPM_TOKEN:-…}`, and pnpm's `${NPM_TOKEN-…}`) is a value.
  - **Allowed by the person:** files or globs listed under `[privacy] allow_paths` in `.swerepo.toml`, and a single line marked with a `swerepo: allow-privacy` comment. Allowances name files, never the addresses themselves, so no personal data goes into `.swerepo.toml`.
  - **Test files, offered in a terminal:** when every finding is in a test file (in a `tests`, `test` or `testing` folder, or named `test_*.py`, `*_test.py`, `*_test.go` or `conftest.py`; never pytest's `testpaths`), `init` offers to list exactly those files under `[privacy] allow_paths`, default no. It names the files and the count of each kind, never what was found, and says that a real key there would then go unnoticed. Never offered for a path `allow_paths` would read as a pattern or can't hold (glob or control characters, undecodable bytes), never without a terminal, and asked only when `security` is set up in that run, named, or other changes are there anyway (ADR-20261126-df4d).
- **A pre-push privacy hook** (ADR-20261123-24e0): `swerepo hook install` writes a git `pre-push` hook that runs the same scan on the lines each commit about to be pushed adds, so a key, a personal email address or a home-folder path never reaches GitHub. It shows the kind, the commit and `file:line`, never what was found.
  - **Pre-push, not pre-commit,** because SeamSpec owns the pre-commit hook. A pre-push hook of the person's own is never replaced; the command prints the line to add to it instead.
  - **Runs SWERepo** through the recorded `privacy_command`, else `swerepo`.
  - **What counts as new:** commits the remote being pushed to doesn't have, and the lines a merge adds that no parent had.
  - **Fails closed** when SWERepo can't run. `git push --no-verify` skips it on purpose.
  - **Per clone:** hooks aren't tracked, so each clone installs its own; locally, `check` reminds as a warning, never with `--ci`.
- **GitHub's secret scanning and push protection, and private vulnerability reporting** (free on public repositories): read from GitHub and, when off, each offered with its own request and turned on only after its own yes, like Dependabot's switches (§12, review P9-D change 5); `check` reports whether they are on when it can read the setting.
- `.gitignore` entries for local secrets and machine-specific files (`.env`, editor and agent machine configs), and Python's compiled files and virtual environments (`__pycache__/`, `*.py[cod]`, `.venv/`: a compiled file keeps its source's full path, which the privacy scan can't read), in a marked block (`security/gitignore@2`, ADR-20261204-6fe7). With a Go or Rust project, `security/gitignore@3` adds `target/`, `*.test` and `coverage.out` (v0.5); With a Node project, `security/gitignore@4` adds `node_modules/`, `coverage/` and `*.tsbuildinfo`, never `dist/`, which some projects commit on purpose (v0.7). The privacy scan skips `target/` folders, and in the run that writes `@3` or `@4` it leaves out untracked files, which the new lines will ignore.

### 6.5 Documents (component `docs`)

Designed so that parallel branches don't collide: each PR adds its own files, and shared indexes are generated.

- `README.md` when there is none: what it is, install, test, contributing. An existing README is never edited (principle 3; ADR-20261121-6c3d).
- `docs/adr/`: `README.md` (format, naming, and an index between `<!-- swerepo:adr-index:begin -->` markers, **generated** by `swerepo adr index`) and `TEMPLATE.md`. Naming follows SeamSpec's convention: `ADR-YYYYMMDD-xxxx-short-title.md` (the random `xxxx` keeps two branches from picking the same name), statuses `PROPOSED | ACCEPTED | SUPERSEDED | REJECTED`. `swerepo adr new "title"` creates one from the template. When two branches both add an ADR, the index conflict is fixed by rerunning `swerepo adr index`. An existing ADR folder is adopted instead (§10); its index is generated only if the person agrees.
- **Service docs** (v0.3, opt-in with `--service-docs`, §11; ADR-20261204-8a90): each listed project also gets `<project>/docs/adr/` (its own `README.md` with an index, and `TEMPLATE.md`) and a `<project>/SPEC.md` when it has no spec. `swerepo adr new --scope <project> "title"` writes into that project's folder and updates its index (without `--scope` it writes only the root's, so a project's folder that leads out of the repository stops only that project's `adr new --scope` and `adr index`); `swerepo adr index` regenerates every index SWERepo keeps (the root's and each project's), and `--scope` limits it to one. `--scope` names a listed project while service docs are on; anything else is wrong usage (exit 2). The root keeps decisions that cross services. Each listed project also keeps its own progress (ADR-20261207-b1dd): `<project>/docs/PROGRESS.md` (Now and Next, a starter, or its own `PROGRESS.md` at its root, which is followed; a project that keeps its ADRs outside `docs/` gets `PROGRESS.md` at its root, so SWERepo adds no `docs/` folder to it) and `progress/` beside that file for one entry per pull request that stays inside it; the root's progress holds the changes that cross services, and `swerepo progress --scope <project>` shows a project's own. A project's own ADR folder is found as the root's is (`docs/adr` whose README has no SWERepo index, or `doc/adr`, `docs/decisions`, `doc/decisions`, `docs/architecture/decisions`, `adr`), recorded as `[projects.adopted."<project>"] adr_dir` (relative to the project) and followed: nothing is added to it, `check` counts its records (any `.md` but README and the template) and asks for no index there, and `adr index` without `--scope` and `hygiene/adr-index@2` skip it while it has no index of SWERepo's (`adr index` keeps the root's own folder the same way while service docs are on).
- **Progress:**
  - `docs/PROGRESS.md`: **Now** and **Next**, short, edited only when priorities change.
  - `docs/progress/YYYYMMDD-<slug>.md`: **one new file per deliverable PR** (what was done, branch or PR, ADRs and locked rules touched, what's next). Never edited by later PRs, so parallel branches never conflict. `swerepo progress new "Title"` (v0.4) writes it from `docs/progress-new@1` with the date and the branch filled in (`--scope <project>` for a listed project's own, with service docs), adding `-2`, `-3` when the name is taken (by a file or a link to nothing). `--path` and `--scope` work before `new` as after it; given in both places with different values, they are refused. New ADR and progress file names are cut at a word boundary, at most 60 characters.
  - `swerepo progress` prints Now, Next and the latest entries, for people and agents. It reads nothing that leads out of the repository (the file, the folder or an entry linked out of it): it exits 1 and names it.
- `CHANGELOG.md` in the Keep a Changelog format, with an `[Unreleased]` section.
- **Changelog fragments** (v0.4, opt-in with `--changelog-fragments`, recorded as `[docs] changelog = "fragments"`; §19.10): a pull request adds `changelog.d/YYYYMMDD-<slug>.<type>.md` (`swerepo changelog new "Line" --type added|changed|deprecated|removed|fixed|security`, `-2` on a clash) instead of editing `CHANGELOG.md`, so pull requests don't collide on its lines. `swerepo changelog release <version>` moves every fragment into a new `## [<version>] - <date>` section under the kept `## [Unreleased]`, in Keep a Changelog's order, merging lines already under Unreleased (blank lines between them kept), and deletes the fragments (`--dry-run` shows the section); it refuses a version that isn't one, a section that exists, or nothing to release, and writes nothing when `CHANGELOG.md` or a fragment changed after it read them. The release pull request's exemption from `pr.changelog` needs a new section whose heading is a version (`## [Notes]` isn't one). `changelog.d/README.md` (a starter) keeps the folder in git. `hygiene/changelog@1` is unchanged.
- `CONTRIBUTING.md`: branches and PRs only, branch naming, the PR template, ADR and progress rules, keeping the spec current (§6.7), how reviews are answered, which mode the repository uses and what it means (§17). From v0.3 (`docs/contributing@3`) it starts with **After cloning**: `swerepo hook install` where `security` is set up (git doesn't clone hooks), and `uv tool install seamspec==<pin>` then `seamspec trust` where SeamSpec is; its branch rule names the protected branches. It is a starter file, so an existing `CONTRIBUTING.md` keeps its text and the changelog says what to add by hand.
- `SPEC.md` (§6.7): a starter spec when the repository has none; with service docs, from `docs/spec-system@1` (§11).
- `LICENSE` only when the person adds one: SWERepo never picks a license, and the plan notes when there is none (ADR-20261121-6c3d).
- **Service boundaries** (v0.6, ADR-20261223-8c26): with two or more projects (the listed ones, and the root when it holds one: a workspace's manifest with no package of its own isn't one), a service uses another only through its contract in the root spec, never its code. `check` reads what each language must declare and warns, never failing (`docs.boundaries.<project>`):
  - **Python:** a dependency on another project by path or `file:` URL, or by a name a uv source maps to it, in any dependency table or `requirements*.txt`; and a pytest `pythonpath` that lands in one;
  - **Go:** an `import` of another project's module in any `.go` file outside `vendor/` and `testdata/`, since a `go.work` lets one use another with nothing in its `go.mod`;
  - **Rust:** a `path` dependency, inherited ones included;
  - **TypeScript and JavaScript** (v0.7, ADR-20261226-1e88): a `package.json` dependency on another project's package through their workspace or by path, a `tsconfig*.json` whose `paths`, `references` or `extends` lead into it, and an import by relative path into it. A project at the root counts like any other. Settings in a folder around a project aren't a use, nor is a tsconfig that only lists projects inside its own folder, nor a workspace member's tsconfig that points at its workspace's root. An import by an alias, or of a package no `package.json` declares, isn't seen. SeamSpec's own rules (`tests/seamspec/`, `.seamspec/`) may test any project: SeamSpec keeps them at the root.
  - **A workspace's member nobody listed** (Cargo, uv, npm or pnpm; v0.7) counts as its workspace's: the listed members may use it, and what it uses itself is checked.

  **Shared packages** (`--shared packages/common`, recorded as `[projects] shared`, a subset of `listed`) may be used by any project; one that uses a service is a crossing. A shared package has CI jobs, a Dependabot entry, commands and the dependency rule like any project, no spec, ADRs or progress of its own, and is never deployed by itself. What the check can't see, a shared table or a call to an internal endpoint, stays with the agents' rule 14 and review.
- **Observability** (v0.6, opt-in with `--observability`, recorded as `[docs] observability`; ADR-20261223-8c26): `docs/OBSERVABILITY.md`, a starter and the team's from then on, one for the repository, since a trace crosses services. It holds the telemetry contract: where each language's one setup module lives, service names, propagation (`traceparent` over HTTP and in message metadata; a scheduled job starts a trace of its own), the attributes every span and log line carries, what never goes into telemetry (secrets, personal data, request bodies), errors recorded and never dropped, no exporter without an endpoint, and where to look for local, staging and production. SWERepo adds no OpenTelemetry package: that is the team's choice, with an ADR. `agents` writes the runbook that goes with it, and the rule that sends agents to the contract (§6.6). `--no-observability` deletes no file.
- **PR rules checked in CI** (`check --base`, §15):
  - every PR adds a progress entry, unless one of its commits carries the trailer `Progress: none` (for typo fixes and other small changes; it works in a local `check` as well as in CI). With service docs, an entry in the own progress folder of a listed project the pull request touches (or whose folder holds every change, a backfilled entry) counts too; an entry is a Markdown file right in the folder, as `swerepo progress` reads them (ADR-20261207-b1dd, review P10-T10);
  - with changelog fragments on, every PR adds one (`pr.changelog`), unless progress is skipped (any way), a commit carries `Changelog: none`, or `CHANGELOG.md` gains a version's section (the release pull request);
  - a PR that adds a runtime dependency (a new name under `[project].dependencies`, not a version change; for Poetry, when there is no `[project].dependencies`, a key of `[tool.poetry.dependencies]` other than `python` and not `optional = true`; for pip, a name in `requirements.txt`, not the development files, whose unreadable lines are named by number only) adds or changes an ADR in the same PR. Each listed project's `pyproject.toml` counts on its own (v0.3, `pr.dependencies.<project>`): an ADR in the root's ADR folder satisfies any project, and one in a project's own folder satisfies only that project, while service docs are on. From v0.5 the rule reads `go.mod` (direct `require` lines, single or in a block; `// indirect`, `tool`, `replace` and the other directives ignored) and `Cargo.toml` (`[dependencies]`, `[build-dependencies]`, their `[target.'…']` forms and `[workspace.dependencies]`, by the crate's real name when renamed with `package`, a `path`-only entry left out, `{ workspace = true }` read through the workspace's manifest at the same revision); `[dev-dependencies]` need none. From v0.6 the repository's own shared packages (`[projects] shared`) need none either: a Go module by its path, and a Python one where every source the manifest gives it leads into the shared folder (a path, a `file:` URL, the uv workspace, or Poetry's own table for the same place), so one of the same name from an index still needs its ADR. What was shared is read at the merge base too: replacing a shared package by an outside one of the same name needs an ADR even when the change also removes its folder and its entry, and a package that is no longer shared but still comes from the same folder is no new dependency. A workspace's rule covers its manifest and its unlisted members; a listed member has its own; In a `package.json` (v0.7), a new name in `dependencies`, `optionalDependencies` or `peerDependencies` counts, `devDependencies` and the repository's own packages don't. A workspace's package is its own with a plain version too where that version's range holds the package's own (`*` holds any), as npm decides it; in pnpm only where its settings link members too (`linkWorkspacePackages`, or `.npmrc`'s `link-workspace-packages` before pnpm 11) or `packageManager` names a pnpm before 9. Otherwise both take it from the registry. CI's builds and the boundaries read it the same way. A front end bundled by Vite often lists everything under `devDependencies`, and the rule can't tell which of those reach users.
  - a PR that changes a CI workflow (`.github/workflows/`) adds or changes an ADR in the same PR, because weakening CI is a change to the process. Changes SWERepo made itself (the file matches the render recorded in `.swerepo.toml`) and changes by bots (Dependabot's action updates) don't count.
  - with `deploy` (v0.6, ADR-20261223-8c26), a PR whose change makes a chart **keep state** (a new `PersistentVolumeClaim`, `StatefulSet`, `volumeClaimTemplate(s)` or mounted `persistentVolumeClaim` in its templates or values, or `enabled: true` new under a `persistence` key in its values files, a dotted `persistence.enabled` included), or **opts out of a check** (a new `ignore-check.kube-linter.io` annotation), adds or changes an ADR in the same PR (`pr.deploy.<project>`; comments don't count). The root's ADR folder satisfies any chart, a service's own only a chart that service alone uses, while service docs are on. So does a change to `.github/swerepo/kube-linter.yaml` other than SWERepo's own (`pr.deploy.checks`, an ADR at the root), a file kept from before SWERepo included. A chart split from a shared one that is still deployed counts as new; one renamed with its service doesn't, when a file that kept state is at the same place in it, whole or in part. What retired charts held accounts for as much in the charts that replace them, and no more. A values file counts from the day it is recorded, so recording one that already turns storage on needs an ADR too. A changed CPU or memory value needs none: tuning one after measuring is routine, and removing one fails the `charts` job. State a value of another name turns on isn't seen; Copilot's instructions cover it;
  - The spec (§6.7) has no pull-request rule: refactors and bug fixes change code without changing intended behaviour, and a warning on each of them would teach people to ignore warnings (ADR-20261124-4d76).

### 6.6 Agent instructions (component `agents`)

- **Which editors.** `init` asks which agents and editors the project uses (Claude Code, Cursor, VS Code Copilot, Antigravity or Gemini CLI), pre-filled from what it finds (`.cursor/`, `.vscode/`, `.agents/`, existing agent files), and records the answer under `[agents] hosts`; `--editors` sets them without asking, also to change a recorded choice (§7); they are recorded only when `agents` writes their files. Dropping an editor leaves its file in place, as the person's now: SWERepo stops managing it and `check` doesn't miss it. Choosing it again manages its SWERepo block again when the block is as SWERepo wrote it; adding a non-Claude editor where SeamSpec is set up runs `seamspec init` again for it (§13). Files are written only for the editors chosen: no speculative `GEMINI.md`, because other tools read its presence as a sign that Antigravity is in use (SeamSpec does, §13).
- **One source, no copies.** The rules live in a marked SWERepo block (`<!-- swerepo:begin -->` … `<!-- swerepo:end -->`) in `AGENTS.md`, which Cursor, VS Code Copilot, Antigravity and others read directly. `CLAUDE.md` (when Claude Code is chosen) holds `@AGENTS.md` (Claude Code expands the import) beside SeamSpec's Claude block and anything already there. `GEMINI.md` (when Antigravity or Gemini is chosen) points to `AGENTS.md`. Nothing is duplicated, so nothing needs to be kept in sync.
- **With SeamSpec and several editors**, `AGENTS.md` also holds SeamSpec's block for the other editors (`/seamspec-*` commands) and `CLAUDE.md` its Claude block (`/seamspec:*`). Through the import, Claude Code reads both: the same protocol twice with two spellings of each command. Claude-only projects don't have this (no SeamSpec block in `AGENTS.md`). For mixed projects, whether it confuses agents is measured in a real session (§19.9); if it does, the fallback is to render SWERepo's block into both `AGENTS.md` and `CLAUDE.md` instead of importing. Both copies are fingerprinted, so `check` reports either one drifting.
- The block states the working rules, learned on SeamSpec and SessionWalk:
  1. Start by reading `docs/PROGRESS.md` and the latest entries in `docs/progress/` (or run `swerepo progress`).
  2. Never push to the default branch; one branch and one PR per piece of work. With protected branches, never to any of them, and work branches start from the integration branch (`agents/block@4`, `agents/prepare-pr@4`; the words are unchanged without them).
  3. Add one progress entry in `docs/progress/` in the same PR as the work (`Progress: none` trailer only for trivial changes). From `agents/block@6` (v0.4) it names `swerepo progress new "Title"`, and with changelog fragments on, says that a change people would notice adds a fragment (`swerepo changelog new`).
  4. Any change to the design, the process (CI workflows included), or the runtime dependencies gets an ADR (`swerepo adr new`).
  5. Every change to behaviour, bug fixes included, comes with a test that covers it (from `agents/block@7`, ADR-20261213-ee68). Run the full test suite before saying tests pass, even for docs-only changes.
  6. Before committing: no personal emails, home paths, keys or passwords in the change.
  7. Answer every review thread (fix it and reply with the commit, or reply why not) before asking for a merge; `swerepo threads <pr>` lists the open ones. (The block names `swerepo threads` from the template version that ships with it, Phase 5.)
  8. Never publish a package, approve a deployment or merge without the person's explicit go-ahead.
  9. When a test fails, fix the code; never weaken the test to make it pass (and, with SeamSpec, never edit a locked rule's test: request a supersede).
  10. A change to behaviour, CLI flags, APIs or configuration updates the spec (`SPEC.md`, or the adopted file, §6.7) in the same PR.
  11. After adding, moving or removing a project (a `pyproject.toml`, `Cargo.toml`, `go.mod` or `package.json`) or a folder of services, run `swerepo check` and follow its Next, telling the person when it says to run `swerepo init` or `swerepo update` (v0.3, `agents/block@5`, every repository: the one that grows services later is a repository with one project today; ADR-20261207-b1dd).
  12. Before adding a helper, a type or a dependency, search the repository for one that does the job; choose the simplest design that meets the spec, with no option, layer or interface for a need nobody has yet (v0.6, `agents/block@8`, ADR-20261223-8c26).
  13. Keep the domain's rules (what the spec describes) apart from transport and storage: handlers, consumers, queries and file writes call the domain code, never the reverse (v0.6).
  14. With two or more projects: a service uses another only through its contract in the root spec, never its code, its tables or its internal endpoints; what several need goes in a shared package (v0.6, §6.5).
  15. With observability on (§6.5): when building a service, or adding an endpoint, a queue consumer, a scheduled job or a call to another service, wire in the telemetry `docs/OBSERVABILITY.md` describes in the same PR, and log nothing it forbids (v0.7, ADR-20261226-c09a). It is number 14 with one project. The block's template stays `agents/block@8`: only the repositories with observability on get the text, at their next `swerepo update`.

  Rules 12 to 15 apply to what a change adds; nothing asks a team to restructure code it already has.

  With service docs (§11; `agents/block@5`, `record-adr@2`, `update-spec@2`), rule 4 adds that a decision staying inside a listed service goes in that service's own ADR folder (`swerepo adr new --scope <service> "Title"`) and one crossing services stays at the root; rule 10 adds that a change inside one service updates that service's spec, and one crossing services, or changing a contract between them, updates the root spec. Rule 1 adds that, working in a listed service, an agent also reads its own progress, spec and ADR index (`swerepo progress --scope <service>`), and rule 3 that a change staying inside one service adds its progress entry in that service's own `docs/progress/`, one crossing services at the root (ADR-20261207-b1dd). `record-adr.md`, `update-spec.md` and `prepare-pr.md` (`@5`) say the same. Without service docs rules 1 to 10 are unchanged.
- **Commands** are listed in the block, so agents never guess them: install (`uv sync`), test (`uv run pytest`), lint (`uv run ruff check` and `uv run ruff format --check`), check (`swerepo check`), and with `--typecheck` a `Type check:` line. A Poetry or pip project's commands follow the manager table (§6.2). They are rendered from what the project uses; an existing Makefile or task runner is listed instead when one is detected. With listed projects (§11), the root's test command leaves their folders out (`--ignore`), each gets a line of its own commands run from the root (`uv sync --directory <project>`, `uv run --directory <project> pytest`, its lint), and a repository with no project at its root lists only theirs: the listed ones, else each Python project found, so `AGENTS.md`, `CONTRIBUTING.md` and the runbooks name the same commands; a project uv doesn't install (Poetry's) gets its own commands run in its folder (`cd <project> && …`), and a root `Cargo.toml` or `package.json` isn't a root project. A Go project's commands are `go mod download`, `go test ./...`, `gofmt -l .` and `golangci-lint run` (with the base branch as a placeholder on the gradual lint); a Rust project's are `cargo build`, `cargo test`, `cargo fmt` and `cargo clippy`, with the same `-p`, `--workspace`, `--exclude` and `--locked` as CI (v0.5); a listed one runs in its folder, a Cargo member from its workspace's. `init --projects` naming other projects than recorded brings the new commands into `AGENTS.md` and `prepare-pr.md` in the same run, as `update` does (review P10-T01 to T03). Without `ci`, `check` warns (`agents.tools`) when `uv sync` won't install the tools they run through `uv run`, in `init`'s words (ADR-20261126-a7ce). With `deploy`, each chart's `helm lint --strict` and `helm template … | kube-linter` lines are listed too, with its own values (v0.6).
- **Runbooks on demand:** step-by-step guides in `docs/agents/`, plain Markdown that every agent can read, so the block stays short. One line in the block points to them:
  - `prepare-pr.md`: branch, tests (and, with none yet, a real first test, never a masked job), progress entry, ADR if needed, the spec when behaviour changed, PR template; if the PR approves or supersedes SeamSpec rules, regenerate `docs/EARNED_SPEC.md` in the same PR (`seamspec spec --out docs/EARNED_SPEC.md`);
  - `address-review.md`: `swerepo threads`, fix or reply to each thread with the commit, summary comment;
  - `record-adr.md`: when an ADR is needed, `swerepo adr new`, index, superseding;
  - `update-spec.md`: what belongs in the spec and what doesn't; on an existing codebase, start from the part a change touches instead of describing everything at once.
  - `debug-and-trace.md` (v0.6, only with observability on, §6.5; ADR-20261223-8c26): from a trace ID to the first span that failed, the contract at that boundary, the smallest failing test, a fix that hides nothing, and the test kept;
  The runbooks stay the single source.
- **Editor commands** (v0.4, ADR-20261207-7a95): for each chosen editor, four thin commands, `prepare-pr`, `address-review`, `record-adr` and `update-spec` (and `debug-and-trace` with observability, v0.6), each saying "follow `docs/agents/<runbook>.md`":
  - Claude Code: `.claude/commands/swerepo/<name>.md` (frontmatter `description`), run as `/swerepo:<name>`;
  - Gemini CLI: `.gemini/commands/swerepo/<name>.toml` (`description`, `prompt`), run as `/swerepo:<name>`;
  - Cursor: `.cursor/commands/swerepo-<name>.md`;
  - VS Code Copilot: `.github/prompts/swerepo-<name>.prompt.md` (frontmatter `description`);
  - Antigravity: `.agents/skills/swerepo-<name>/SKILL.md` (frontmatter `name`, `description`).
  They are starter files: written when missing, by `init` and `update`, and never changed afterwards, so a team can tune each editor's wording. `check` warns, never failing, when one of a chosen editor's is missing (`agents.commands`, fix `swerepo init --only agents`): the paths when four or fewer are missing, otherwise each editor with how many. A `.gemini/` folder counts as Gemini CLI in use.
- Wording is kept short (a target of under 40 lines for the block): agents read it every session, and long instructions cost tokens and attention (§19.9).

### 6.7 Specs (components `docs` and `agents`)

- **`SPEC.md`** at the root: what the project does and is for, in short sections (purpose, who it's for, behaviours, out of scope, open questions). `docs` writes it from a starter template when the repository has no spec; it is the person's from then on (§14, ADR-20261124-4d76).
- **An existing spec is used** instead (§14): a root `SPEC.md` as it is, or a single `docs/SPEC.md` or root `*-SPEC.md` recorded as `[adopted] spec` (§9). When there are several, SWERepo lists them and the person records one.
- **Kept current by the agents' rule** (§6.6, rule 10), `prepare-pr.md`, `update-spec.md`, the PR template's checklist, Copilot's review instructions and CONTRIBUTING, not by a CI check.
- **With service docs** (v0.3, §11): each listed project keeps its own `SPEC.md` (or one adopted under `[projects.adopted."<project>"] spec`, relative to the project), and the root spec, when SWERepo writes it, comes from `docs/spec-system@1`: what spans services, the services listed with links to their specs, and the contracts between them. An existing root spec is never touched.
- **New starters name the domain's words** (v0.6, `docs/spec@2`, `docs/spec-system@2`; ADR-20261223-8c26): a spec starts with a Domain terms section, each word with one meaning, used the same in code; the root spec of a multi-service repository with Shared terms, and with which data each service owns. Existing specs aren't touched.

### 6.8 Locked rules (component `seamspec`)

- SeamSpec set up through its own command (§13), in enforced mode, its locked rules run by the `seamspec` job in `swerepo-ci.yml` (§6.2; ADR-20261122-4a06). When SeamSpec needs a workflow of its own (the component without `ci`, or strict mode), SWERepo writes `.github/workflows/seamspec.yml` from its own template, with actions pinned to commits, so it passes the workflow audit. It runs the same steps as the `seamspec` job, `seamspec spec --check` included (from `seamspec/workflow@3`, v0.4, the same environment setup, rendered by one function, for uv, Poetry, pip and rootless repositories), and once written `update` keeps it current, also after `ci` is added; it isn't written when `requires-python` allows no Python version standard 1 knows (ADR-20261124-cd64).
- **`docs/EARNED_SPEC.md`**: the rules SeamSpec enforces today, written by `seamspec spec --out docs/EARNED_SPEC.md` and checked in CI with `seamspec spec --check docs/EARNED_SPEC.md`. Reviewers see a change to the enforced rules as a readable diff, next to what `SPEC.md` (§6.7) says was planned.
- The **hygiene rule pack** proposed as SeamSpec rules, for the person to approve, each only when its component is set up (ADR-20261124-cd64):
  1. `hygiene/privacy`: no personal email addresses or home-folder paths in tracked files (same allowances as §6.4, `[privacy] allow_paths` included). With `security`. From v0.5 (`hygiene/privacy@2`) it also allows `Cargo.toml`'s authors; in SeamSpec's copy of the staged files it skips Cargo's build folder (a `target/` holding Cargo's `CACHEDIR.TAG`), never a staged `target/` of other files; a locked `@1` is kept until a tracked `Cargo.toml` declares authors, then `@2` is proposed to supersede it, as for `adr-index`. From v0.7 (`hygiene/privacy@3`) it also allows the people a tracked `package.json` names and the deprecation messages in npm's and pnpm's lock files, and refuses an npm login in an `.npmrc` (§6.4); a locked `@1` or `@2` is kept until a `package.json` or such a message names an email address.
  2. `hygiene/adr-index`: every ADR file is listed in the ADR index (`[adopted] adr_dir` respected). With `docs`, and only when the ADR README has the index markers. From v0.3 (`hygiene/adr-index@2`, under the same name) it also covers each listed project's own index while service docs are on, read from `.swerepo.toml` at the root, so SeamSpec's one runner checks every service. Its scope is the root's ADR folder, every Markdown file and `.swerepo.toml`, so a change in any project's ADR folder runs it. A repository whose locked rule is still `@1` keeps it while only the root has an index; once a listed project has one, `check` warns that the locked rule checks only the root's index, and `init --only seamspec` proposes `@2` and asks SeamSpec to supersede `@1` with it (`seamspec supersede <id> --request --replacement <id>`): the person approves the swap in `seamspec review`, and `@1`'s test is never changed. Nothing is proposed again while `@2` waits, or after the person rejects it. From v0.6 (`hygiene/adr-index@3`) it leaves shared packages out, which have no ADRs of their own; a locked `@2` is kept until a shared package has no index, then `@3` is proposed to supersede it.
  3. `hygiene/changelog`: `CHANGELOG.md` keeps an `[Unreleased]` section. With `docs`.
  4. `hygiene/ci-tests`: the CI workflow still runs the test suite (`test`, and `test-<project>` for each listed project) and `ci-ok` still depends on each (so an agent can't quietly weaken CI). With `ci`. From v0.4 (`hygiene/ci-tests@2`) it accepts each manager's test command (`uv run [options] pytest`, `uv run --no-project python -m pytest`, `uvx poetry@<version> run pytest`) and asks for the root's `test` only when the root holds a Python project or nothing is listed. A repository whose locked rule is still `@1` keeps it while it fits; once the root has no project, or Poetry or pip runs a project's tests, `check` warns why and `init --only seamspec` proposes `@2` to supersede `@1`, as for `adr-index`. From v0.5 (`hygiene/ci-tests@3`) it accepts each stack's runner (`go test`, `cargo test`, and pytest's), and no test step that only lists, builds or skips the tests (pytest's `--collect-only`, Go's `-c`, `-n` and `-list`, Cargo's `--no-run`, `--list` and `--ignored`); a locked `@1` or `@2` is superseded by `@3` only once a project it covers is Go or Rust. From v0.7 (`hygiene/ci-tests@4`) it accepts `npm test`, `pnpm test`, vitest and jest, run in the project's own folder; while members of a workspace are listed, each other member that has tests needs its own. `--if-present` counts only where it can't hide a deleted script, and flags that run nothing are refused. What a project's own `test` script does isn't judged. Offered once a Node project is covered.
  5. `hygiene/service-boundaries` (v0.6, ADR-20261223-8c26): no project uses another's code unless it is a shared package (§6.5). With `docs` and two or more projects, and proposed only while `check` finds no crossing, so it never starts out failing. From v0.7, `@2` reads TypeScript and JavaScript too, and workspaces' unlisted members, but not SeamSpec's own rules.
  6. `hygiene/charts` (v0.6): with `deploy`, and proposed only once every project is deployed, shared or recorded as not deployed and every chart enforces. It fails when a chart stops enforcing; when the `charts` job no longer covers a recorded chart with all three tools, is masked, allowed to fail or missing from `ci-ok`'s needs; when an `if:` may leave its step out, a tool's failure is swallowed before it is reported or reported in a pipe, where it is lost, or kube-linter's own line leaves out more than a scheduled job's probes; when the job's loop over the charts sits where it may not run, is cut short, or has its charts or its result changed; and when the kube-linter file drops a required check or gains an `exclude` or `ignorePaths`. It guards the check instead of rendering charts, since a rule can't rely on Helm being installed. From v0.7, `@2` counts a Node project at the root.
- A rule the repository already locks for one of these is **adopted** instead of proposed again: `[seamspec.adopted]` in `.swerepo.toml` names it (§9).
- **Without a Python project** (v0.5): the rules still run with pytest, in the root `.venv` the `seamspec` job makes (§6.2); a rule about Go or Rust behaviour tests it from outside, through the built program. Per-service SeamSpec setups follow SeamSpec's own support for services. SeamSpec 0.1 sets its pytest runner up only for a Python project at the root, so there `init` proposes no rule until the person turns the runner on (§13, ADR-20261208-445f).
- **Rules written in TypeScript** (v0.7): where SeamSpec has its vitest runner on (`[runners.vitest]`, set up for a root `package.json` with vitest), the `seamspec` job also sets Node up, installs the root's project and builds the workspace packages that others use, in order, so a locked rule can import the project's code or any of its packages'. A package under `[projects] not_covered` is built only where a covered one uses it. SeamSpec's vitest runner is for the root only. SWERepo's own hygiene rules stay pytest's.
- **The rule tests run in the target repository**, so they use only the Python standard library and pytest: no PyYAML or other packages the project may not have. Rule 4 checks the workflow by matching the text of the job and `needs:` lines SWERepo wrote, not by parsing YAML. The bundled tests pass ruff's check and format before they ship, since a locked test can't be tidied afterwards.

### 6.9 Helm charts (component `deploy`)

Opt-in (v0.6, ADR-20261223-8c26): `--deploy`, `--only deploy` or `--charts`. It needs `ci`, chosen in the run or recorded, since the charts are checked there. A repository without it sees no file, question or finding about it, not even "not chosen" (`inv_7152ab34`). SWERepo checks charts and starts them; the team's own pipeline deploys them.

- **What is deployed.** `--charts services/api,services/nightly=cron` names each deployed project (`.` is the root's) and its kind: `service`, the default, or `cron`, a scheduled job. The other projects are recorded as `[deploy] not_deployed`. In a terminal, `init --only deploy` asks how each project runs and says what each answer does, and the start menu asks "Deploy them with Helm?" (default no) first. Enter takes the kind of the chart a project has, else what its folder's name suggests: `cron` with a word such as `cron`, `job` or `nightly` in it, `service` otherwise. A project added later is `deploy.undecided` until someone says. From v0.7 the root's project may be a TypeScript or JavaScript one.
- **An existing chart is adopted, never edited:** found in the service's own folder, `charts/<service>/` or `deploy/helm/<service>/`; for the root in `chart/`, `deploy/helm/`, `charts/<repository>/` or `deploy/helm/<repository>/`, or the only chart when the root is the only project. A library chart or another chart's dependency isn't one. Several candidates, or a chart no project's name matches, are asked about, or named with the line to record. Its path and values files must stay inside the repository.
- **A project without one gets a starter chart** in `<service>/chart/`, the team's from then on: a Deployment and a Service, or a CronJob. A folder that already holds a chart SWERepo doesn't deploy by itself, such as a library chart, is refused (exit `2`), never written into; for a project `--start` or `swerepo add service` starts, before its starter runs. It is written from SWERepo's templates, so Helm isn't needed.
  - CPU and memory requests and limits, a liveness and a readiness probe (none on a scheduled job), and Kubernetes' "restricted" profile: a non-root user, a read-only root file system, no capabilities, no service-account token, and a size-limited `/tmp`.
  - `OTEL_SERVICE_NAME` is always set; with an empty `otel.endpoint` the exporters are `none` (§6.5).
  - The image is a placeholder on a reserved domain, so the chart passes its checks on day one and can't pull a stranger's image. "What's left" lists what the team supplies: the image, the port and the health paths. SWERepo writes no Dockerfile.
  - A queue worker is a `service` with `service.enabled: false`, and `exec` probes when it has no port.
- **The `charts` job** (`ci/workflow@7`, inside `ci-ok`; `inv_15cd3b49`) takes each chart with `values.yaml` alone, then with each `values-*.yaml` or recorded values file on top: `helm lint --strict`; `helm template`; kubeconform `-strict`, which catches a misspelled field, and a misspelled kind in one of Kubernetes' own API groups (a custom resource passes); and kube-linter with `.github/swerepo/kube-linter.yaml`: CPU and memory requests **and** limits, both probes (not for `cron`) and a non-root user. Every chart runs before the job fails, so one run shows every problem.
  - The three tools are downloaded from their projects at the versions in `[tools]`, for `amd64` or `arm64`, and checked against pinned SHA-256 sums. No third-party action, and no secret or token. kubeconform's schemas come from a pinned commit.
  - **Helm 4, or 3** (`--helm 3`, recorded through `[tools] helm`): render with the major version that deploys. Helm 3's announced support ended on 2026-11-11.
  - A chart's missing dependencies are fetched first (`helm dependency build`), from `https://` repositories without a login; one that needs a login or is named by an alias is reported.
  - An exception is kube-linter's own annotation on the object, with its reason, and needs an ADR (§6.5).
- **An adopted chart only warns at first** (`enforce = false`), chart by chart; a starter chart fails from the first day. To enforce one: `enforce = true` in `.swerepo.toml`, then `swerepo update --only ci,deploy`.
- `init` or `update` of `deploy` alone brings the workflow along for the `charts` job only, and refreshes `AGENTS.md`'s commands.

---

## 7. Command line

```
swerepo init     [--only C,...] [--no-C ...] [--mode solo|team] [--code-owner @LOGIN] [--no-copilot-review]
                 [--copilot-advisory|--no-copilot-advisory]
                 [--copilot-review-on-push|--no-copilot-review-on-push] [--protected-branches B,...]
                 [--projects P,...] [--shared P,...] [--service-docs|--no-service-docs] [--observability|--no-observability]
                 [--charts P[=cron],...] [--helm 4|3] [--with-governance] [--adopt NAME=ID ...]
                 [--editors E,...] [--typecheck ty|pyright|mypy|none] [--typecheck-enforce]
                 [--changelog-fragments|--no-changelog-fragments] [--start STACK|FOLDER=STACK ...] [--go-module PATH]
                 [--dry-run] [--yes] [--apply-github] [--path DIR] [--json]
swerepo add service [NAME] [--lang python|go|rust|typescript] [--folder DIR] [--service-docs|--no-service-docs] [--go-module PATH]
                 [--chart service|cron|none] [--dry-run] [--yes] [--path DIR] [--json]   a service on a set-up repository (v0.5)
swerepo check    [--only C,...] [--base REF] [--author LOGIN] [--skip progress] [--json] [--ci] [--path DIR]
swerepo update   [--only C,...] [--enforce-pr-rules] [--editors E,...] [--dry-run] [--yes] [--merge] [--apply-github]
                 [--copilot-advisory|--no-copilot-advisory] [--copilot-review-on-push|--no-copilot-review-on-push]
                 [--service-docs|--no-service-docs] [--protected-branches B,...] [--typecheck …] [--typecheck-enforce]
                 [--changelog-fragments|--no-changelog-fragments] [--observability|--no-observability] [--helm 4|3]
                 [--path DIR] [--json]
swerepo -u       (short for `update`; `swerepo -u --seamspec` = `update --only seamspec`)
swerepo diff     [FILE ...] [--path DIR]   what update would change in files you edited, and any merge conflicts
swerepo status   [--path DIR] [--json]     components applied, mode, standard version, tool versions, files by state
swerepo progress [-n N] [--scope P]  Now, Next and the latest N progress entries (a listed project's own)
swerepo progress new TITLE [--scope P]  this pull request's progress entry, from the template (v0.4)
swerepo changelog new LINE --type T  a changelog fragment (v0.4, with --changelog-fragments)
swerepo changelog release VERSION [--dry-run]  the fragments into a new CHANGELOG.md section
swerepo adr new TITLE [--scope P]    a new ADR from the template, with a fresh name (P: a listed project's own folder)
swerepo adr index [--scope P]        regenerate every ADR index SWERepo keeps, or only project P's
swerepo threads PR                   open review threads of a PR, compact (read-only; through `gh`)
swerepo privacy [--pre-push]         the privacy scan; with --pre-push, of the commits git is about to push
swerepo hook install                 the pre-push privacy hook (never replaces a hook of yours)
swerepo --version
```

- **Components** (`C`): `docs`, `agents`, `ci`, `security`, `github`, `seamspec` (ADR-20261124-152d), the default; and `deploy` (v0.6, ADR-20261223-8c26), only when asked for or already recorded. `--only` selects; `--no-<component>` skips. `--seamspec` alone is shorthand for `--only seamspec` (and so for each component), on `init` and `check`.
- **`--mode`**: `solo` or `team` (§12). Default: `solo` for a repository owned by a user, `team` for one owned by an organisation; always shown in the plan.
- **`--code-owner`**: the CODEOWNERS owner of governance files, `@login` or `@org/team`, or `none` (§6.1). Default: the repository's owner when that is a user; for an organisation's repository, in a terminal, its one admin or maintain team, else the `gh` login with write access; never guessed from git config. Without one, CODEOWNERS isn't written, and `check` warns without failing. The question's examples, and with `gh` an owner GitHub says can't be one (no such user, an organisation, a team of another organisation or on a user's repository, no such team you can see), are wrong usage (exit `2`); in a terminal the question is asked again (ADR-20261126-a7ce).
- **`--no-copilot-review`**: a ruleset without Copilot review, and no wait for it in CI (§12). Without it or `--copilot-review`, before `ruleset.json` exists, `init` reads whether Copilot reviews pull requests there and, in a terminal, asks "Copilot reviews pull requests here?" with that as the default (§12). A yes takes the kind the detection found, required or advisory, and the line before the question says which.
- **`--copilot-advisory`** / **`--no-copilot-advisory`** (v0.3): whether Copilot's review is advisory: no ruleset rule requests it, and CI waits only while a review is coming, never failing for a missing one (§6.2, §12). `--copilot-advisory` turns Copilot's review on as advisory; with `--no-copilot-review` it is wrong usage (exit `2`). `--copilot-review` alone means required. Default: the recorded choice, else the detection (§12). Recorded as `[github] copilot_advisory`.
- **`--copilot-review-on-push`** / **`--no-copilot-review-on-push`**: whether Copilot reviews every push to a pull request, and CI waits for the review of the latest commit (§12). Default: the recorded value, else the live rules when `ruleset.json` is first written, else on in `team` and off in `solo`.
- **`--protected-branches develop,release`**: the long-lived branches protected beside the default branch (§6.1, §12), recorded in `[github] protected_branches` whatever `--only` says. The first is the integration branch; the setup branch is cut from it and pull requests target it, so it must exist on GitHub first (SWERepo never creates branches there). Empty or duplicate names, names that aren't plain branch names, and `swerepo-setup` are wrong usage. `none` goes back to the default branch alone, recorded as `protected_branches = []`, and goes with no other name (review P9-F05). Given on a repository already set up, it also rewrites the workflows, the settings files, `AGENTS.md`'s block and the runbooks wherever nobody changed them since SWERepo wrote them (review P9-F06).
- **`--editors`**: the editors in use, comma-separated (`claude`, `cursor`, `vscode`, `antigravity`, `gemini`), `all`, or `none` (§6.6). It replaces the recorded ones without the terminal question, so a script or an agent can choose them; the plan shows the change (ADR-20261125-5f22). It needs the `agents` component in the run; repeated names count once, and an empty list, or `all` or `none` with other names, is wrong usage. The terminal question shows each editor's real name (Claude Code, Cursor, VS Code Copilot, Antigravity, Gemini CLI) with the word to type.
- **`--typecheck ty|pyright|mypy|none`** (v0.4): adds a type check to CI (§6.2), recorded as `[ci] typecheck`; `none` removes it. It needs `ci` in the run. **`--typecheck-enforce`** makes an advisory type check fail the job (`[ci] typecheck_advisory = false`); without a checker it changes nothing and says so. A checker a project already configures is named in the plan.
- **`--changelog-fragments`** / **`--no-changelog-fragments`** (v0.4): changelog fragments on or off (§6.5), recorded as `[docs] changelog`; they need `docs` in the run.
- **Without a terminal**, `init` applies only with `--yes`; otherwise it prints the plan and exits `2` without writing (ADR-20261121-6c3d).
- **`--yes`** answers yes to SWERepo's own questions in scripts. It never answers another tool's consent (SeamSpec's consent to run tests stays a person's answer; §13), and it never changes GitHub: the ruleset and merge settings wait, shown as needing `--apply-github`.
- **`--apply-github`**, with `--yes`, also applies the rulesets, merge settings, Dependabot's alerts and security updates, private vulnerability reporting, secret scanning and push protection on GitHub (§12). A ruleset that requires `ci-ok` waits until `swerepo-ci.yml` with its `ci-ok` job is on one of its branches, and is then sent with only the branches that have it, `--apply-github` included (ADR-20261126-df4d, ADR-20261203-f409); the other settings don't wait, since none can block a pull request (ADR-20261201-dc05). Without `--yes` and without a terminal it changes nothing and exits `2`; in a terminal each change is shown as JSON and asked about whatever the flags (ADR-20261125-5f22 point 5).
- **`--json`** prints one machine-readable result (plan, changes, findings) for scripts; after `init` or `update`, it carries the setup branch (`branch`) and what's left (`next`), and after `init` the setup pull request (`pull_request`: title, the description's first two sentences, where it was written, and the ready command), or null.
- **The setup branch** (ADR-20261126-df4d): when `init` writes in a repository with commits, it writes on `swerepo-setup`, cut from the integration branch (the default branch without protected branches) freshly fetched (offline, the local copy, said so), never from the branch checked out; run from a branch of the person's own, it says so first (what is committed only there won't be in it). A terminal asks first; `--yes` makes it and says so; on `swerepo-setup` a later stage carries on. It stops, writing nothing, when `swerepo-setup` exists elsewhere, when tracked files have uncommitted changes, with a merge or rebase in progress (either rebase backend), or when the default branch tracks a file that is here untracked or ignored, which a switch would replace; it never stashes or commits, and runs git with the repository's hooks off. Before the first write, a no at "Apply?", nothing to do, Ctrl-C or an error (also a file appearing while "Apply?" waits) switches back and removes the untouched branch, unless going back would replace a file made meanwhile: then the branch is kept and said so. A new repository (no commits) stays put. `update` never switches.
- **The SeamSpec question:** in a terminal, when SeamSpec comes in by default and isn't set up, `init` asks "Set SeamSpec up too?"; a no is recorded (`[seamspec] declined`) until `--only seamspec`. Without a terminal, the plan says it's on by default (§13).
- **What's left:** `init` and `update` end with the steps before merging and after (with the exact commands, such as `swerepo init --only github`), in colour only in a real terminal (never with `NO_COLOR`, `--json` or `TERM=dumb`). A run that wrote nothing (GitHub only) suggests no commit or pull request, and any GitHub change said no to, skipped or not answered keeps `swerepo init --only github` there: before merging when it can be applied now, after merging for a ruleset that waits for `swerepo-ci.yml` (ADR-20261201-dc05). A run without the `github` component (`init --only seamspec`) keeps GitHub's step too when the component is recorded and the repository isn't on GitHub yet: no remote, or a GitHub remote and no commit (ADR-20261223-1f92).

  Before merging, the steps run in the order the work happens (ADR-20261207-59b5):
  - what to add: the tools CI runs (the root's and each listed project's `uv add`, in one step), a first test, the privacy findings;
  - SeamSpec's rules, approved, with the earned spec refreshed;
  - **check it works:** the tests and full lint the agents' commands list, each project's too, then `swerepo check`, whose GitHub items wait for their step;
  - then the commit, the push and the pull request.

  A step with several commands shows them one a line under it, never joined with a comma. With no GitHub repository yet, the steps create it (private; public on GitHub Free, where rulesets need it), push the default branch first so it stays GitHub's default (before the first commit, `check` says to commit first, then `gh repo create … --push`), and turn on Dependabot alerts with `swerepo init --only github` before CI's first run where CI has dependency-review (the dependency graph comes with them; with `--yes`, `--apply-github` too). Only then do they open the pull request. With `--path` from another folder, each of these commands runs there, in a subshell.
- **The setup pull request** (ADR-20261201-dc05, ADR-20261201-8142): after `init` wrote files in a repository with commits and a GitHub remote, the description is written from the repository's pull-request template and what `init` did (fixed phrases and values SWERepo chose, never a finding's text) into git's own folder (`.git/swerepo/pr-body.md`, never tracked). `init` shows the title, the description's first two sentences and "(description prefilled from a template)", and the step before merging is one ready command, `git push -u origin <branch> && gh pr create --repo … --base … --head <branch> --title "…" --body-file …`, so `gh` asks nothing; when the file can't be written, `--body ""` keeps it from opening an editor. SWERepo itself never commits, pushes or opens the pull request (§5, §19.8). `update` writes none.
- **`update`'s pull request** (review P8-T): where `init` would give its ready command (files written, commits, a GitHub remote), `update` gives one too, with the title `Bring the files SWERepo manages up to date` and a fixed one-sentence description on the command line (`--body`), since `update` writes nothing inside `.git`. Like `init`, it uses the default branch from the one resolver (in a repository with no commit yet, the branch checked out, which the first push makes GitHub's default, noting a different name GitHub or `.swerepo.toml` gives; else recorded, else GitHub's, else the clone's).
- **`--projects`**: in a monorepo, the project folders (Python, from v0.5 Go and Rust, and from v0.7 TypeScript and JavaScript) that get their own CI jobs and settings (§11). Accepted when `ci`, `docs`, `agents` or `github` is in the run (so `init --only docs,agents --projects …` works on the staged path, §10), and recorded under `[projects] listed`; `update` takes none: a project is added with `init --projects`.
- **`--service-docs`** / **`--no-service-docs`** (v0.3): each listed project gets its own ADR folder and spec (§6.5, §11), recorded as `[projects] service_docs`. It needs listed projects (given or recorded) and `docs` in the run, or it's wrong usage (exit `2`); `--no-service-docs` needs `docs` too, since both change the agents' wording. A listed project's folder since deleted is left out of a run that wasn't given `--projects`. In a terminal, when two or more projects are listed and nothing is recorded, `init` asks "Give each service its own ADRs and spec?" (default no). `--no-service-docs` keeps the files already written; `check` stops asking for them and `adr new --scope` is refused.
- **`--shared P,…`** (v0.6, ADR-20261223-8c26): packages any project may use (§6.5), recorded as `[projects] shared`. Each is listed as `--projects` would.
- **`--observability`** / **`--no-observability`** (v0.6): the telemetry contract and the debugging runbook (§6.5, §6.6). It needs `docs` in the run. In a terminal it is asked once, when service docs are on or being turned on (default yes); `--yes` alone leaves it off. The answer refreshes `AGENTS.md`'s runbooks in the same run.
- **`--charts P[=cron],…`** (v0.6): what is deployed with Helm (§6.9); it turns `deploy` on. A shared package, a folder that isn't a listed project, `--no-deploy` beside it, or `deploy` without `ci` is wrong usage (exit `2`), refused before any branch or starter runs.
- **What `init` didn't ask about** (v0.7, ADR-20261226-c3bb): in a terminal, a whole `init` (no `--only`) with something to do shows "Also available, once this is applied:" after its plan, naming `--observability` and `--deploy` while nobody has said yes or no to them, by flag, record or answer; Helm only with a project to deploy. It asks nothing. `--yes`, `--dry-run`, `--json`, `update` and `add service` never show it.
- **`--helm 4|3`** (v0.6): the major version of Helm the `charts` job uses, 4 unless given; it needs `deploy`.
- **`--start python|go|rust|typescript|none`** and **`--start <folder>=<stack>`** (v0.5, `typescript` from v0.7, repeatable; ADR-20261208-4d3b, ADR-20261226-1e88): start a project at the root or in a folder, then set the repository up around it (§10). Each started folder is listed as if named with `--projects`. `none` starts nothing. `--start` needs `ci` in the run; a place already holding a project of that stack has nothing to start, and another stack there, a file the starter would create, a folder outside the repository, a name that isn't plain (letters, digits, `.`, `_`, `-` and `/`, starting with a letter or a digit) or one whose jobs would take another's name (`swerepo-ci.yml`'s own, or another listed project's) is wrong usage (exit `2`), refused before any branch or starter runs (review P12-F02); so is `--service-docs` or `--no-service-docs` without `docs`, or `--service-docs` with no project listed (review P12-F08). A listed project's macOS job is `test-macos-<project>` only when the root has no jobs of its own, and is checked then too (P12-F09). Without a terminal it needs `--yes`; `--yes` alone never starts a project.
- **`--go-module PATH`** (v0.5): the module path of a Go project `--start` makes (with several, the prefix each folder is added to). Default: the path of the `origin` remote; without one, asked in a terminal, and under `--yes` the folder's name made safe. Before asking, `init` says that a module path is usually the repository's address without `https://` (`github.com/<owner>/<repository>`), and that the folder-name default builds and tests the same but can't be fetched by others.
- **The start menu** (v0.5): in a terminal, without `--dry-run`, `--start` or `--projects`, before `.swerepo.toml` exists, with `ci` in the run and no project of any stack found, `init` asks "No project here yet. What are you starting?": 1, one project; 2, a monorepo with services; 3, nothing yet (the default where the repository has commits, so Enter changes nothing). Then the language of each project (python, go, rust or typescript; one whose tool is missing is shown as not installed and refused), for a monorepo the folder for services (`services`; `.` for the top level, recorded as `[projects] services_folder`) and service names until a blank one, service docs (default yes), and for Go the module path or prefix when there is no `origin`. The answers only fill in `--start`, `--go-module` and `--service-docs`: one plan, one `Apply?`. The menu's answers are printed as flags ("The start menu's answers as flags: …"), and again at the end, saying that later questions are asked each time.
- **`swerepo add service`** (v0.5): adds a service to a repository already set up (`.swerepo.toml` exists), as `init --start <folder>=<stack>` does, running only the components recorded. `NAME` goes under the recorded services folder (`services` by default, recorded the first time); `--folder` gives the whole path instead and must end in `NAME` when both are given; in a terminal what wasn't given is asked, without one the name (or `--folder`) and `--lang` are required (exit `2`). With `deploy` recorded, `--chart service|cron|none` says whether it is deployed (v0.6); a terminal asks, and without an answer "What's left" keeps the question. Service docs are asked when it adds the first service, and only when the `docs` component is recorded (review P12-F08). It cuts a branch of its own, `add-service-<name>`, only from the default branch, a protected branch or a detached HEAD (as the setup branch, §7); on a feature branch the work goes on that branch. Its pull request is the service's own: titled `Add the <name> service`, its description saying which service it adds, how many files start it and how many of SWERepo's files it created, rewrote or added a block to (never the editors or SeamSpec, set up already), and its ADR as a step still to take (`swerepo adr new "Add the <name> service"`, then named there), under its own headings when the repository has no SWERepo template, and "What's left" records the change first (`swerepo adr new "Add the <name> service"` and `swerepo progress new` with the same title, when the `docs` component is recorded), then gives the line to add to the root spec's Services list, which is the person's file (ADR-20261223-1f92), then the check, the commit and the pull request.
- **`--enforce-pr-rules`**: switches the pull-request rules from warnings to failures (§10).
- **`--with-governance`**: adds the `governance` CI job even when this SWERepo build is unreleased (§15).
- **`threads`** only reads: it never replies to or resolves a thread.
- **Exit codes:** `0` done or nothing to do; `1` `check` found something missing or `init/update` couldn't complete, or GitHub refused a setting the person asked to apply (§12); `2` wrong usage.

**Example: a new project**

```
$ swerepo init
SWERepo · plan for /Users/me/code/invoices (new Python project, git: yes, GitHub: me/invoices, mode: solo)
  docs      create  SPEC.md, docs/adr/README.md, docs/adr/TEMPLATE.md, docs/PROGRESS.md, docs/progress/, CHANGELOG.md,
                    CONTRIBUTING.md
  agents    create  AGENTS.md (rules, commands), CLAUDE.md (@AGENTS.md), docs/agents/ (4 runbooks)   [editors: Claude Code, Cursor]
  ci        create  .github/workflows/swerepo-ci.yml (Python 3.11–3.14);  update pyproject.toml ([tool.ruff], [tool.pytest])
  security  create  SECURITY.md, .github/workflows/swerepo-privacy.yml;  update .gitignore
  github    create  .github/swerepo/ruleset.json, repo-settings.json, copilot-instructions.md,
                    PR template, CODEOWNERS (owner: me), issue templates, dependabot.yml
            ask     apply ruleset "swerepo" on main (PRs only, ci-ok required, Copilot review, threads resolved)
            ask     merge settings (squash only, merged branches kept as GitHub has them)
  seamspec  run     seamspec init (asks its own questions);  propose 4 hygiene rules
Apply? [y/N]
```

---

## 8. Components

Each component has the same four parts: what it **writes**, what it **runs**, what it **asks**, and what `check` **looks for**.

| Component | Writes | Runs | Asks | Check looks for |
|---|---|---|---|---|
| `docs` | ADR folder (README with index, template), PROGRESS, `docs/progress/`, CHANGELOG, CONTRIBUTING, README and `SPEC.md` (when missing) | — | — (a missing license is noted, never picked) | each file present; a spec present (`SPEC.md` or the adopted one); ADR index matches the ADR files; CHANGELOG has `[Unreleased]`; with `--base`: progress entry added, ADR for new dependencies |
| `agents` | AGENTS.md block, CLAUDE.md import, GEMINI.md (each only for the editors chosen), `docs/agents/` runbooks | — | which agents and editors are in use | block and runbooks present and current; CLAUDE.md imports AGENTS.md; listed commands still exist |
| `ci` | `swerepo-ci.yml`; ruff and pytest settings (per project in a monorepo) | — | keep existing linters or move to ruff gradually (the type checker is `--typecheck` only; a checker the project configures is a plan note) | workflow present, current or merged; `ci-ok` aggregates every job; Python versions match `requires-python`; the project has tests and the tools its jobs run are installed (warnings); every project root covered by a required check or recorded as not covered |
| `security` | SECURITY.md, privacy workflow, `.gitignore` block | the privacy scan once, to report findings before committing | the security contact | files present; privacy scan clean; secret scanning on (if readable) |
| `github` | `.github/swerepo/*.json`, copilot-instructions, PR template, CODEOWNERS, issue templates, dependabot | `gh` to apply the merge settings and Dependabot's alerts and security updates, and the ruleset once `swerepo-ci.yml` with `ci-ok` is on the default branch | **the mode, the code owner, the ruleset, the merge settings and Dependabot's switches** (always shown first; applied only after a terminal yes or `--yes --apply-github`); extra required checks in a monorepo | files present; SWERepo's CODEOWNERS block last, its owners readable and, with `gh`, known to GitHub; ruleset applied, or waiting for a GitHub repository; live ruleset and settings match the committed files (needs `gh`); plan limits explained |
| `seamspec` | `docs/EARNED_SPEC.md` (through SeamSpec, after the first review; SeamSpec writes its other files) | `seamspec init`; `seamspec propose` for the rule pack; `seamspec review` if the person agrees; `seamspec spec --out` | whether to set SeamSpec up, when it comes by default; SeamSpec asks its own consent; SWERepo asks before proposing and before starting the review | SeamSpec set up; CI pin matches the installed SeamSpec; plugin current; hygiene rules locked; earned spec current (`seamspec spec --check`) |
| `deploy` (v0.6, opt-in, §6.9) | a starter chart for a deployed project without one; `.github/swerepo/kube-linter.yaml`; the `charts` job, through `ci` | — (the chart tools run in CI) | for each project: a service, a scheduled job or not deployed; which chart is whose, when unclear | each deployed project's chart present; every project decided; the `charts` job in `ci-ok`; charts that only warn; the tools on this machine |

**Generated files** are rendered from templates bundled in the package, with a few values filled in (project name, Python versions, default branch, code owner, mode). Every released template version stays in the package, so an earlier render can always be rebuilt for a three-way merge (§16). Templates are plain files at `swerepo/templates/<component>/<name>/<version>[.<ext>]` with `@@name@@` placeholders and no logic; a missing value is an error, and a released version never changes (ADR-20261120-b25a).

---

## 9. The state file: `.swerepo.toml`

Committed with the repository, so every clone and CI knows what was applied.

```toml
standard = 1                      # version of the SWERepo standard
swerepo = "0.1.0"              # version that last wrote this file
components = ["docs", "agents", "ci", "security", "github", "seamspec"]
mode = "solo"

[values]                          # what templates were rendered with (all already in the repository's files)
project = "invoices"
python = ["3.11", "3.12", "3.13", "3.14"]
default_branch = "main"
ci_install = "uv sync --locked"   # how CI installs the project (§6.2)
lint = "ruff"                     # ruff | kept | gradual (§6.3)
governance_command = ""           # how swerepo-ci.yml runs SWERepo; "" until a released one can be pinned (§15)
privacy_command = ""              # the same for swerepo-privacy.yml (§6.4)
privacy_python = "3.14"           # the Python swerepo-privacy.yml runs on (each workflow keeps its own snapshot)
code_owner = "@me"
ci_copilot_advisory = "true"      # swerepo-ci.yml's Copilot job is the advisory one (§6.2); written once advisory

[ci]                              # v0.4 (§6.2)
typecheck = "ty"                  # ty | pyright | mypy; absent: none
typecheck_advisory = true         # the type check only warns, until --typecheck-enforce

[docs]
observability = true              # v0.6: docs/OBSERVABILITY.md and its runbook (§6.5)
changelog = "fragments"           # v0.4: changelog.d/ fragments (§6.5); "file" or absent: CHANGELOG.md edited in place

[files."docs/adr/TEMPLATE.md"]
template = "docs/adr-template@1"
rendered = "9f2c…"                # hash of the template's own output (the merge base)
written = "9f2c…"                 # hash of what SWERepo wrote (differs after a merge)

[files.".github/workflows/swerepo-ci.yml"]
template = "ci/python@1"
rendered = "a41b…"
written = "a41b…"

[blocks."AGENTS.md"]
template = "agents/block@1"
rendered = "0c7e…"                # of the block content only
written = "0c7e…"
inputs = { commands = "…", project = "invoices" }  # the values this render used, nothing more (§16)

[blocks."pyproject.toml"]            # ruff and pytest settings (§6.3)
template = "ci/pyproject@1"
rendered = "77d0…"
written = "77d0…"

[tools]
seamspec = "0.1.1"                # the version the CI workflow pins
poetry = "2.5.2"                  # v0.4: the Poetry CI runs through uvx; also ty, pyright, and ruff, pytest, mypy for pip projects
helm = "4.3.3"                    # v0.6, with deploy: the charts job's tools, also kubeconform and kube-linter

[seamspec]
initialised = "0.1.2"             # the SeamSpec version `seamspec init` last ran with; an upgrade reruns it (§13)
hosts = ["antigravity"]           # the editors `seamspec init` set up, once it succeeds; an editor added reruns it (§13)
declined = true                   # a terminal's no to setting SeamSpec up: left out until `init --only seamspec` (§13)
project = "services/api"          # v0.4, without a root project: the listed project the seamspec job installs (§6.2)

[seamspec.adopted]                # hygiene rules a locked rule of the repository's own already covers (§6.8)
privacy = "inv_62d51113"

[adopted]
adr_dir = "doc/decisions"         # an existing convention SWERepo follows instead of its own (§10)
spec = "INVOICES-SPEC.md"         # the project's existing spec, instead of a new SPEC.md (§6.7)
progress_dir = "docs/changes"     # where per-PR progress entries go, if not docs/progress
linters = ["black", "flake8"]     # kept instead of ruff (§6.3)

[agents]
hosts = ["claude", "cursor"]      # editors chosen (§6.6); passed to `seamspec init --hosts`

[privacy]
allow_paths = ["tests/fixtures/**"]

[pr]
enforce = false                   # warn-only at first in an existing repository (§10)
warn_since = 2026-11-19
exempt_authors = ["dependabot[bot]"]
skip_progress_label = "no-progress"   # optional; the commit trailer `Progress: none` always works

[github]
copilot_review = true             # the ruleset requests Copilot's review, and CI waits for it (ADR-20261123-a359)
copilot_advisory = true           # v0.3: no rule requests it; CI waits only while a review is coming (§12); once on
extra_required_checks = []        # monorepo: other workflows' checks required beside ci-ok (§11)

[projects]                        # monorepos only (§11)
ignore = []                       # folders that are not projects, besides tests/, docs/, tools/ … (§11)
listed = []                       # Python projects with their own SWERepo jobs
not_covered = []                  # project roots knowingly outside every required check
shared = []                       # v0.6: packages any project may use, a subset of listed (§6.5)
service_docs = true               # v0.3: each listed project keeps its own ADRs and spec (§11)
services_folder = "services"      # v0.5: where `swerepo add service` puts a service; "." for the top level (§7)

[projects.adopted."services/api"] # a listed project's own conventions, relative to it (§11)
adr_dir = "doc/decisions"
spec = "API-SPEC.md"

[projects.inputs."services/api"]  # what a listed project's jobs were rendered from (§11)
python = ["3.12", "3.13", "3.14"]
install = "uv sync --locked"
lint = "ruff"                     # ruff | kept | gradual (v0.4)
linters = []

[projects.inputs."services/billing"]  # v0.5: a Rust project (a Go one records stack and lint alone)
stack = "rust"                    # python (also when absent) | go | rust | node
lint = "gradual"                  # strict | gradual (§6.2)
msrv = "1.85"                     # its rust-version, for the MSRV leg
crate = "billing"                 # a workspace member: its package and its workspace's folder
cargo_root = "services"
locked = "true"                   # git lists Cargo.lock: --locked
toolchain_file = "false"          # a rust-toolchain.toml sets the toolchain

[projects.inputs."apps/web"]      # v0.7: a TypeScript or JavaScript project
stack = "node"
lint = "strict"                   # strict | gradual (§6.2)
manager = "npm"                   # npm | pnpm
node = ["22", "24", "26"]         # the lines tested, or the path of its .nvmrc or .node-version
lock = "package-lock.json"        # "" while it has none
checks = ["script:test", "script:lint", "tool:tsc"]  # what its jobs run, from a fixed list
workspace = "."                   # a workspace member: its workspace's folder
builds = ["packages/common"]      # the packages built before its checks, in order

[deploy]                          # v0.6, only with the deploy component (§6.9)
not_deployed = ["services/admin"]

[deploy.charts."services/api"]    # "." for the root's project
path = "services/api/chart"
kind = "service"                  # service | cron
enforce = true                    # false: its problems only warn (an adopted chart, at first)
values = ["deploy/env/prod.yaml"] # values files kept outside the chart, besides its own values-*.yaml
```

- **Hashes are of normalised content** (SHA-256, 64 hex characters, ADR-20261120-9495): UTF-8, no byte-order mark, LF line endings, trailing whitespace removed from each line, exactly one final newline. Line-ending conversion and end-of-file fixers don't make a file look edited. A formatter that changes more than that (reflowing Markdown, reformatting YAML) does, and `check` reports it as `~`; the generated files are written to pass ruff and common formatters unchanged.
- **What is recorded:** files SWERepo keeps current (the ADR README and TEMPLATE, the `docs/agents/` runbooks, workflows, settings) and its blocks. Starter files it writes once (README, PROGRESS, CHANGELOG, CONTRIBUTING, SPEC.md, the first progress entry, `changelog.d/README.md`, the editor commands, `docs/OBSERVABILITY.md`, starter charts) are the person's from then on and not recorded. The ADR README's generated index is left out of its hash (ADR-20261121-6c3d).
- **Edited or not:** a file whose current hash equals `written` was not edited since SWERepo last wrote it. Otherwise a person changed it, and `update` merges (§16).
- **Read and written with tomlkit**, so comments and unknown keys survive; validated on load; an older SWERepo never overwrites a file a newer one wrote (ADR-20261120-ecf7).
- **No secrets, no personal data** ever go in this file. `[values]` holds only what is already in the repository's own files.
- Deleting `.swerepo.toml` makes the next run treat every existing file as the person's own (safe default).

---

## 10. Existing repositories

Established repositories are a first-class case, not an afterthought.

**Detection, before any plan:**

| What | How | Effect |
|---|---|---|
| Project type | `pyproject.toml`, `setup.py`, `requirements*.txt`, `uv.lock`, `poetry.lock`; from v0.5 `go.mod` and `Cargo.toml`; from v0.7 `package.json` | the project's stack (§6.2); other languages reported as unsupported |
| Python versions | `requires-python` (or classifiers) | CI matrix built from it; never changed |
| Linters and formatters | ruff, black, isort, flake8, pylint settings and pre-commit hooks | kept, or a gradual move to ruff, as the person chooses (§6.3) |
| Existing CI | `.github/workflows/*.yml`, other CI files | never edited; `swerepo-ci.yml` added beside; overlaps reported ("you already run pytest in `tests.yml`") |
| Existing docs | ADR-like folders (`docs/adr`, `doc/adr`, `docs/decisions`, `adr/`), CHANGELOG, CONTRIBUTING, SECURITY, a spec (`SPEC.md`, `docs/SPEC.md`, `<PROJECT>-SPEC.md`), a progress or status file | adopted and recorded under `[adopted]`; missing pieces only |
| Agent files | CLAUDE.md, AGENTS.md, GEMINI.md, `.cursor/rules`, `.github/copilot-instructions.md` | marked block or import added; existing text kept; conflicts reported (an existing `copilot-instructions.md` gets a marked block, not a new file) |
| Branch rules and merge settings | existing rulesets, classic branch protection, merge settings (through `gh`) | added to, never replaced; differences shown; changing merge settings is asked separately |
| Monorepo | several project roots (§11) | reported; repository-level parts set up once at the root; listed Python projects get their own jobs and settings; uncovered projects named |
| SeamSpec | `.seamspec/` | not re-initialised; checked and updated instead |

**PR rules start as warnings.** In an existing repository, the pull-request rules (§6.5: progress entry, ADR for new dependencies and workflow changes) start in warn-only mode (`[pr] enforce = false`): the `governance` job reports them as warnings on the PR without failing, so teammates' PRs don't start failing the day the CI PR merges. The team switches them on in a later PR, by setting `enforce = true` or running `swerepo update --enforce-pr-rules`. The switch is always a commit, never a date that passes: CI never starts failing on its own. `check` shows how long the rules have been warn-only (`warn_since`). New projects start with `enforce = true`.

**Not a git repository:** in an empty folder or a project without git, `init` offers `git init` (a yes, or `--yes`), listed in the plan, and first among what `--start` or the start menu runs (ADR-20261223-1f92). The branch it starts is the person's own `init.defaultBranch`, else `main`, whatever git's own default is (`master` on Linux), so it is the one the workflow names, with `--start` too; a branch recorded in `.swerepo.toml` comes first (v0.6). In a folder that holds other repositories, it stops (SeamSpec 0.1.1's lesson).

**No project yet** (v0.5, ADR-20261208-4d3b): with no project of any stack, the plan says so and names `--start python`, `go`, `rust` or `typescript` (and `--start <folder>=<stack>` for services); in a terminal the start menu asks (§7). Nothing runs before `Apply?` and the setup branch; `--dry-run` previews the starters and the components after them. Each starter runs whole in a temporary folder outside the repository, and its files move in only once every step passed, so a starter that fails leaves nothing in its folder: `init` then stops before SWERepo writes anything, says what the earlier starters made, and keeps the machine's paths out of the error and of a settle note (the repository, the temporary folder and any home folder; review P12-F03). Afterwards `init` plans against the projects now there, and the summary lists the starters it ran.
- **Python:** `uv init --package --name <name> --no-readme --vcs none --no-workspace`, `uv add --dev pytest ruff` (the one place SWERepo adds dependencies: the person asked for the project, and CI needs them to pass), one starter test importing the package uv made, and `uv sync --locked`, so the first pull request is green. Each service gets its own `uv.lock`.
- **Go:** `go mod init <module>`, then `main.go` and `main_test.go`. The module is the repository's path from `origin`, else `--go-module` or the menu's answer, and in a monorepo the prefix plus the service's folder. Inside a `go.work` with an older `go` line than the local Go's, the module's line is lowered to the workspace's (`go mod edit -go`), since Go refuses a module that needs a newer Go than its workspace; it is never raised (review P12-F06).
- **Rust:** `cargo init --vcs none --name <name>`, a `main.rs` with a test, and `cargo generate-lockfile`.
- **TypeScript** (v0.7): SWERepo writes a small project itself, since `npm init` leaves a test that fails and no TypeScript: `package.json`, `tsconfig.json`, `biome.json`, two source files and a test. npm, vitest, biome and `tsc`, no build step: Node runs the source. `npm install --package-lock-only` records the versions in the temporary folder, and `npm ci` installs them once the files are in place. Inside a pnpm workspace that names the folder it uses pnpm; one that doesn't name it refuses the start, with the line to add. A workspace can't hold two packages of one name: the new one is named for its folder, then for its whole path, and refused when both are taken. A registry set in a project's own `.npmrc` isn't used while the versions are recorded. Below other biome settings its `biome.json` says `"root": false`, except where those leave its folder out or are biome 1's: biome would then check nothing in it, or refuse to run.
- **Inside a workspace that already existed** (a Cargo workspace, a uv workspace, a `go.work`, and from v0.7 an npm workspace), when its members don't already cover the folder: SWERepo inserts one `members` item (or one `members` line where the table had none, or one `use` line in `go.work`), every other byte kept and the result read back before anything moves; a manifest it can't edit that way refuses the start with nothing written. Then, only when the lock exists, `uv lock` (from the cache first, `--offline`) or `cargo update --workspace --offline` adds the new member's entries without upgrading anything.

**Recommended path for a team (printed by `check`):**

1. `swerepo check` — the report, shared with the team.
2. `swerepo init --only docs,agents` — one PR, on the `swerepo-setup` branch `init` cuts from the default branch (§7). Low risk, immediate value for agents.
3. `swerepo init --only ci,security` — one PR. New checks run beside the old ones; nothing old is removed.
4. `swerepo init --only seamspec` — one PR, plus the team reviewing the proposed rules in `seamspec review`.
5. `swerepo init --only github` — the ruleset, merge settings and Dependabot, once the new CI is on the default branch and trusted (§12).

**What it never does in an existing repository:** edit an existing workflow, rewrite the README, rename folders, change Python versions the project already declares, remove anything, or rewrite git history.

**Large repositories:** the privacy scan and `check` read only tracked files and skip vendored and generated folders (configurable). SeamSpec rules should be few and fast at first (the rule pack plus a handful of critical rules), because locked tests run at every agent stop and every commit.

---

## 11. Monorepos

A **monorepo** holds several projects in one repository, for example `services/orders/`, `services/payments/` and `web/`, each with its own dependencies and tests.

- **Detection:** more than one project root below the repository root: folders with a project manifest, Python's (`pyproject.toml`, `setup.py`, `Pipfile`, or `setup.cfg` / `requirements*.txt` with Python source in the folder) or another language's (`package.json`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle`, `Gemfile`). Folders under `tests/`, `test/`, `testing/`, `fixtures/`, `examples/`, `example/`, `docs/`, `doc/`, `tools/`, `scripts/`, `vendor/` and `third_party/` are not projects, nor are folders listed in `[projects] ignore`; files are listed through git, so ignored folders never count (ADR-20261120-25b5).
- **v0.1:**
  - reports the layout;
  - sets up the repository-level parts (docs, agents, security, GitHub, the CI aggregator) once, at the root. One ADR folder, one progress folder and one root `SPEC.md` serve every project; one progress file per PR keeps many teams from colliding;
  - adds a lint and test job per Python project only when `--projects` lists them (a folder with a `pyproject.toml`, also under a folder detection skips, such as `tools/`), each running in its own folder; the list is recorded under `[projects] listed`;
  - **settings per project:** ruff and pytest settings (§6.3) go into each listed project's own `pyproject.toml`, with that project's own linter detection and choice. Exception: when the root `pyproject.toml` already holds `[tool.ruff]` (for example a uv workspace root), the ruff settings go there once and projects inherit them, as ruff looks for the nearest configuration;
  - **projects outside `ci-ok`:** every project root not covered by a SWERepo job (another language's, or one not listed) is named in the plan. Its own existing CI keeps running, but the ruleset requires only `ci-ok`, so a failure there wouldn't block a merge. `init` lists the job names of the workflows that cover that folder and asks whether to require them too (recorded under `[github] extra_required_checks`, added to the ruleset beside `ci-ok`). The person can instead record the project as knowingly uncovered (`[projects] not_covered`). Until one of the two, `check` reports `✗ web/ not covered by any required check`;
  - for SeamSpec, explains its current limit (one test setup per repository; per-folder runners are on SeamSpec's roadmap) and sets it up for one project root the person chooses.
- **v0.3, Phase 10** (§20, ADR-20261124-2452, ADR-20261204-a8d1, ADR-20261204-8a90): `swerepo adr new --scope <path>`, opt-in two-tier ADRs (`--service-docs`: the root `docs/adr/` for decisions across services, `services/<name>/docs/adr/` for each service's own), Dependabot and the new-dependency rule covering every listed project. `swerepo-ci.yml` still expects a root Python project (`pyproject.toml`) in v0.3, and the plan says so (naming v0.4); `docs`, `agents` and `github` still record the listed projects when no workflow is written, and the SeamSpec runner step says to install pytest at the root; monorepo CI without a root `pyproject.toml` comes in v0.4, Phase 11 (§20). SeamSpec stays one setup per repository until SeamSpec has per-folder runners.
  - **Service docs are opt-in** (`--service-docs`, §7), so `--projects` alone behaves as in v0.2. With them, `docs` writes each listed project's `docs/adr/` and `SPEC.md` (§6.5, §6.7), `agents` says where a decision or a spec change goes (§6.6), and `check` covers each project (§15). A project listed later gets its folders the next time `docs` runs; until then `check` reports them missing, with `swerepo init --only docs` as the fix.
  - **A project's own conventions** are recorded under `[projects.adopted."<project>"]` (`adr_dir`, `spec`), relative to the project and kept inside it (§9). Several candidate specs in a project are listed, never guessed, as at the root (§14).
  - **Dependabot** lists every listed project's folder (§6.1), and **the new-dependency rule** checks each listed project's `pyproject.toml` on its own (§6.5).
  - **CODEOWNERS** stays governance-only: the plan says how to give a service to its team with a line of their own (§6.1).
  - **What the owner's multi-service trial fixed before 0.3.0** (2026-12-06):
    - the root's `test` and `test-macos` steps run `uv run pytest --ignore=<project>` for each listed project, which its own job tests with its own dependencies (from the root, its imports fail);
    - the commands (§6.6) give each listed project a line of its own, run from the root with `--directory`, and with no project at the root list only theirs;
    - with no `swerepo-ci.yml` possible (no project at the root uv installs), the ruleset requires no `ci-ok`, which nothing would report (§12), recorded as `ci_ok = "false"` among its inputs;
    - with no root project and Python projects below it, the plan's CI note names them, with `--projects` for Dependabot and `--service-docs` now and their CI in v0.4;
    - a project of another language named in `--projects` is refused as one, naming the languages `--projects` takes, the plan and `check` point it to `[projects] not_covered` or `[github] extra_required_checks`, and the root `SPEC.md` lists it, unlinked, beside the listed services;
    - each listed project's ADR README names the project, and `check`'s index line says whose index it is;
    - "What's left" gives each listed project's own `uv add --directory <project> --dev …` for the tools its jobs run, beside the root's.
  - **Services keep their own progress, and a repository that grows services is told what to run** (ADR-20261207-b1dd, 2026-12-07):
    - with service docs, each listed project keeps its own `docs/PROGRESS.md` and `docs/progress/` (§6.5), and the agents' rules say to read them and where an entry goes (§6.6);
    - `check` warns, never fails, when Python projects of the repository's own exist and service docs were never answered, with the whole `swerepo init --projects … --service-docs` command (`--no-service-docs` answers it); each uncovered Python project's fix is the whole `init --projects …` command;
    - `check` fails `swerepo-ci.yml` when its root jobs install a root project that is gone (code moved into `services/`): give the root a project again, or delete the workflow and run `init --only github`, which drops `ci-ok` (§12). On that path (a set-up repository with no `swerepo-ci.yml`, no project of any kind at its root, and Python projects below it), the workflow and each listed project's jobs wait for v0.4 as warnings, as on a repository set up that way from the start, and the root's gone `pyproject.toml` block and workflow are named as gone with the root project; an unlisted Python project still fails until it is listed or recorded as not covered, and a root with a project of its own (Poetry's, `setup.py`, `Cargo.toml`) isn't that path (reviews P10-T08, P10-T12);
    - `init --projects` naming other projects than recorded also rewrites an unchanged `.github/dependabot.yml` and pull-request template; an `AGENTS.md` block the person edited is kept for `update`, and the plan still says so (review P10-T09);
    - when `docs` writes a service's first spec beside a root spec that doesn't link the services, the plan says to move what each service does into its own spec; earlier ADRs stay at the root as history.
  - **What Copilot's review of PR #41 fixed:**
    - `README.md`, `CONTRIBUTING.md` and `prepare-pr.md` name every command in one place, the root's (when it has a project) and then each listed project's, so following them tests the projects the root's pytest leaves out;
    - a project uv doesn't install runs its commands in a subshell, `(cd <project> && …)`, so each command still starts at the root; a folder whose name isn't a plain one (spaces, `;`, `..`) gets no commands, since its name would run as a command of its own;
    - `init --projects ''` lists none: the commands, Dependabot and the pull-request template drop the projects listed before;
    - `check` fails a workflow whose root project is gone only while the workflow is as SWERepo wrote it: an edited one may install and test in a service now.
  - **What the owner's trials after PR #41 fixed** (ADR-20261207-59b5): A, services with a root project and a service added later, on GitHub; B, services and no root project; C, a plain repository, which differed from 0.2.0's only where intended.
    - **CI that waits isn't "not chosen":** with no root project, `check` warns that CI waits for v0.4 and names every project below the root that nothing tests on pull requests (another language's too), instead of `ci – not chosen`; a workflow of the repository's own that runs pytest is named instead, with `[github] extra_required_checks` to require its checks.
    - **A uv workspace member is named:** a Python project that is a member of the root's uv workspace (`[tool.uv.workspace] members`, less `exclude`, as `uv init` adds one unasked) is named by init's plan and warned by `check`, with how to take it out or keep the root's lock current (from v0.5, only while it isn't listed: a listed member has its own jobs).
    - **A service's own starter:** its `docs/PROGRESS.md` begins with its own work (`docs/progress-index@2`), not the root's setting up.
    - **A service listed later:**
      - when `CONTRIBUTING.md`, the person's starter, misses a test command the others now name, the plan names those commands;
      - where the root spec has a `## Services` list, the plan says to add the new service there, with its line.
    - **"Can't tell" says why:** "no GitHub repository yet", "never read with --ci", or "needs gh, logged in".
- **v0.4, Phase 11** (ADR-20261207-7a95): what v0.3 left waiting now works.
  - **No root project:** `swerepo-ci.yml` holds each listed project's jobs and no root ones, `ci-ok` is required again, and the `seamspec` job runs in a root `.venv` (§6.2). A repository set up with 0.3 that way is told by `check` that `swerepo-ci.yml` is missing (a warning, with `swerepo init --only ci,github`, and `--projects …` when none is listed); once SWERepo has written one for the listed projects, deleting it fails `check`, since the ruleset requires `ci-ok` (review P11-F06); a listed project waits for the workflow as a warning, not a failure. Locally, the plan says how to run the locked rules without a root project.
  - **Any Python project:** a listed folder may be a Poetry or pip project (§6.2); two folders whose job names would be the same are refused.
  - **Per-project type checks and gradual ruff** (§6.2, §6.3).
- **v0.5, Phase 12** (ADR-20261208-4d3b): Go modules and Rust crates are projects like Python's. `--projects` and `--service-docs` take them, each gets its jobs (§6.2), its commands (§6.6), its Dependabot entry (§6.1) and its own new-dependency rule (§6.5), and a Cargo workspace's members are its own unless listed. A monorepo can start from an empty folder and grow a service at a time: `init --start services/<name>=<stack>` (or the menu), then `swerepo add service <name> --lang <stack>` (§7). A service in a workspace that already exists joins it (§10).
- **v0.6, Phase 13** (ADR-20261223-8c26): services stay apart and are ready to deploy. `check` warns when one uses another's code, and `--shared` names the packages they may share (§6.5); one telemetry contract covers them all (§6.5); each deployed service has a chart CI checks (§6.9), and `add service` asks about it (§7). SeamSpec stays one setup at the root.
- **v0.7, Phase 14** (ADR-20261226-1e88): TypeScript and JavaScript projects are projects like the others, so one repository can hold a pnpm workspace, a Go module and a Python service, each with its own jobs (§6.2), commands (§6.6), Dependabot entry (§6.1), dependency rule and boundaries (§6.5). An npm or pnpm workspace's members are its own unless listed, as a Cargo workspace's are.
- **Two-tier specs, also v0.3, Phase 10** (ADR-20261124-4d76): a multi-service monorepo keeps a root `SPEC.md` for what spans services (system-wide behaviour, contracts between services) and `<service>/SPEC.md` in each listed service folder, beside that service's `docs/adr/`, so each team edits its own spec without merge conflicts. Inside a service, `<service>/SPEC.md` is the spec for that service's behaviour; the root `SPEC.md` covers what crosses services. The root file comes from a second template (`docs/spec-system@1`, listing the services and the contracts between them), each service's from `docs/spec@1`; a service that keeps its spec elsewhere is adopted under `[projects.adopted."<service>"] spec`. A single-service repository keeps one root `SPEC.md`.

---

## 12. GitHub integration

- **Through `gh`**, the GitHub CLI, using the person's own login. SWERepo stores no token.
- **No GitHub repository yet** (a new project): `init` writes the `github` files, marks the ruleset and merge settings as waiting in the plan ("waiting: no GitHub repository"), and ends by printing the next steps for the person (an empty GitHub repository already set as `origin` gets `git push -u origin <branch>` in place of step 2):
  1. commit the files to the default branch (the only commit that goes straight to it, since no rules exist yet);
  2. create the repository and push (`gh repo create --source . --remote origin --private --push`, `--public` instead on GitHub Free, where rulesets need a public repository; `gh` requires a visibility); SWERepo never creates repositories or pushes;
  3. run `swerepo init --only github` in a terminal (or with `--yes --apply-github`) to apply the ruleset and merge settings. Where CI runs `dependency-review`, the step says to run it right after the push: Dependabot opens its first pull requests within minutes, and their `dependency-review` fails until Dependabot alerts turn the dependency graph on; a next step says to re-run the failed jobs of any opened before.
  Until then, `check` reports `✗ ruleset not applied (no GitHub repository yet)` (the `github` component set up, and no GitHub remote).
- **On GitHub, but without `gh`** (not installed or not logged in): the plan says the settings wait for `gh`, and the next steps are the usual branch and pull request, then `gh auth login` and `swerepo init --only github`.
- **Before the ruleset is applied**, nothing requests Copilot's review, so CI's `copilot-review` passes without waiting (§6.2, ADR-20261126-c228). Wherever `init` or `update` leaves the ruleset unapplied while the workflow waits for Copilot (held for `--apply-github`, a terminal no, `gh` missing or logged out, or waiting for `swerepo-ci.yml` on the default branch), the next steps say so and give `gh pr edit <number> --add-reviewer @copilot` to ask for a review anyway; never under `--no-copilot-review` or with Copilot's review advisory, nor when GitHub's `swerepo` ruleset already requests Copilot. After an apply, a ruleset just sent counts as requesting Copilot only when it is active and has the `copilot_code_review` rule (review P10-D06).
- **The ruleset only once `swerepo-ci.yml` is on the branch** (ADR-20261126-df4d, ADR-20261201-dc05): while the committed ruleset requires `ci-ok` and `swerepo-ci.yml` with a job reporting the check `ci-ok` (its `name:`, else its id; a name with an expression or a matrix can't be told, and waits) isn't on the default branch on GitHub (read through the Contents API, GET only), the ruleset waits, `--apply-github` included: applied before, it would lock every pull request, since nothing else reports `ci-ok`. A repository that can't have `swerepo-ci.yml` (no project at its root uv installs: a monorepo of services, until v0.4) gets a ruleset requiring no `ci-ok`, with no checks rule when nothing else is required, so it is applied and still protects the branch (§11). The merge settings and Dependabot don't wait: neither can block a pull request, and the setup pull request's `dependency-review` needs the dependency graph that comes on with the alerts. A ruleset that requires no `ci-ok` is applied as before. The closing reminder gives the step after merging: `swerepo init --only github`. Protection is per branch (ADR-20261203-f409): the workflow is read for each branch a ruleset names (`?ref=<branch>`); a ruleset waits while none has it and is sent with only those that do, its committed file still naming them all; a branch still waiting is a note in the plan and a warning in `check` (`github.ruleset.waiting`), never a failure, since in some teams' flow nothing ever merges into the default branch. Cutting never opens a branch (review P9-F01): a branch GitHub's live ruleset already protects (named, or taken in by its patterns: `~ALL`, a glob such as `refs/heads/release/*`, less its `exclude`) stays in what is sent, with a note that its pull requests can't merge until `ci-ok` is back there (in `check` a failure, `github.ruleset.ci-ok`, while the live ruleset is active and requires `ci-ok`); and while any branch's state, or which branches the live ruleset's patterns take in, can't be read, the whole ruleset waits (`?` in `check`, with no comparison, never a failure). When `swerepo-release` waits, the closing reminder says to apply it once the integration branch is merged into a release branch. Whether the settings are applied is GitHub's own answer, read each time: `[github] applied` is no longer written, and one already recorded is ignored.
- **Dependabot alerts and security updates** are part of the same step, in the same run as the files (§6.1): read first (a 204 or `enabled: true` from anyone; a 404 means off only for an admin, else "can't tell" and the reminder asks an admin), then each shown as its request and asked, alerts first; security updates are asked only once alerts are on or turned on in that run (when the alerts can't be read, security updates that are off wait for them), and GitHub's 422 "Vulnerability alerts must be enabled…" is said as "alerts first". `--yes --apply-github` turns on both. GitHub's "Vulnerability alerts are disabled." reads as off whoever asks (checked by the owner on a private Free-plan repository, 2026-11-27).
- **Private vulnerability reporting, secret scanning and push protection** (review P8-T; turned on through the API in v0.2, review P9-D change 5): read from GitHub with GET only, and each that is off asked like Dependabot's switches, sent only after its own yes: private vulnerability reporting (`PUT repos/<repo>/private-vulnerability-reporting`) on a public repository whose `SECURITY.md` sends reports to GitHub, or has none; secret scanning (`PATCH repos/<repo>` with that one setting); push protection the same way, asked only once secret scanning is on or turned on in that run. SWERepo never sends `advanced_security`. A 403, 404 or 422 becomes a step by hand with the Settings path; no answer or a 5xx keeps `swerepo init --only github` in the reminder. They are read and asked about when this run sets up `security`, or `.swerepo.toml` records it, so `swerepo init --only github` asks on a repository set up with it; `--no-security`, components recorded without `security`, and a first run that leaves it out leave all three alone (review P9-F04). GitHub's answer replaces the note `init` writes without it when `SECURITY.md` points to private vulnerability reporting; when GitHub can't say (not an admin, no `gh`), that note stays; `check` reports private vulnerability reporting as a warning (`security.private-reporting`).
- **The setup flow's steps** (v0.3, review P10-D change B): after the push-and-open command, a step says to merge the setup pull request once CI passes with Squash and merge (`gh pr merge <branch> --squash`, with `--repo` and the `cd` when the ready command has them), since GitHub's button may offer a merge commit before the ruleset limits it. Every step after a merge gives the whole command, `git switch <integration branch> && git pull && swerepo init --only github`, the branch quoted when the shell needs it. With release branches, the first pull request into the first one is spelled out: open it (`gh pr create --base <release> --head <integration> --fill`), ask Copilot on it when Copilot is required and no active rule there asks already (`swerepo-release` can't exist before this merge), merge it with Create a merge commit, then apply the release ruleset.
- **GitHub's refusals, explained in one place** (v0.3, `github.explain`, ADR-20261204-8a90 point 4): GitHub Free (rulesets need a public repository or a paid plan), single sign-on (`gh auth refresh -h github.com`, then authorise the organisation in the browser), missing rights (a repository admin, or a role that can edit rules), and an organisation's enforced setting ("set by your organisation: nothing to do here", a note, never a failure). `init`, `update` and `check` use the same words. When GitHub says the person isn't an admin, the plan says so once before asking, and nothing is blocked, since an organisation's custom role can edit rules. Each setting is sent when its question is answered; the first refusal that would refuse the rest too (GitHub Free, single sign-on, missing rights) stops the run's other GitHub writes, so no more questions follow it. A run that was asked to apply (`--apply-github`, or a yes in a terminal) and was refused still shows what it applied, the refusal and "What's left", and exits `1`; "Nothing applied: <cause>" replaces the summary only when no file and no setting was applied, never "Nothing to do.". `--yes` alone, `--dry-run`, a ruleset waiting for `swerepo-ci.yml` and an organisation's enforced setting exit `0`.
- **The organisation's rules are read and shown, never managed** (v0.3, ADR-20261204-8a90 point 5): `init` and `check` read `rules/branches/<branch>` once per protected branch (GET, cached for the run) and use each rule's `ruleset_source_type`. The organisation's rules on a branch are listed as information ("organisation rules on develop: …, shown, not managed", `github.organisation.<branch>`), never as missing or drift. A ruleset of SWERepo's that would leave a branch no merge method beside the organisation's `pull_request` rule (one without `allowed_merge_methods` allows all three) is refused before asking, and `check` fails it (`github.ruleset.clash`), with the fix: set `allowed_merge_methods` in the committed file to a method the organisation allows, in a pull request. A branch whose rules can't be read says nothing, and never stops the comparison.
- **CodeQL** (v0.3): where an active rule on a protected branch requires code scanning by CodeQL (or names no tool), no workflow of the repository's has a step that uses `github/codeql-action/…` (a comment or a word naming it doesn't count), and `code-scanning/default-setup` says `not-configured` with a language to scan, `init --only github` offers CodeQL's default setup (`PATCH repos/<repo>/code-scanning/default-setup` with `{"state": "configured"}`), shown and asked like Dependabot's switches, applied only after its own yes and never with `--yes` alone. GitHub's answer is reported as "GitHub started turning it on". `check` warns while such a rule has nothing running CodeQL (`github.codeql`), and says `?` when the setup can't be read. Without such a rule nothing is offered.
- **Settings as code.** The ruleset and merge settings live in `.github/swerepo/ruleset.json` and `repo-settings.json`. They are the source of truth: a person may edit them (SWERepo then treats them like any edited file), `init`/`update --only github` applies them, and `check` compares the live settings with them. Two edits are never applied, and `check` reports them: a ruleset renamed away from `swerepo`, and fields in `repo-settings.json` beyond the merge settings (such as `private`).
- **The rulesets** are named `swerepo` and, with release branches, `swerepo-release`, so reruns find and update their own rulesets and never touch others. `swerepo` targets the default branch and the integration branch; `swerepo-release` the release branches (§6.1). The default branch named after the first protected branch (GitFlow's `develop,main`) moves to `swerepo-release`; two files naming one branch are refused, since no merge method would be left there. A `ruleset-release.json` whose branches are no longer named is kept, with a note, and not applied. `check` follows `init` there (review P9-F02): with no release branches named it never asks to apply `swerepo-release`, and warns about a `ruleset-release.json` still in the repository (`github.ruleset-release.unused`) and a `swerepo-release` ruleset still on GitHub (`github.ruleset-release.live`); with release branches named, a missing file is a failure; and two files naming one branch fail `check` (`github.ruleset-release.overlap`), offline too. While `swerepo` is applied and `swerepo-release` waits for its first merge, the normal state until the integration branch is merged into a release branch, `check` warns (`github.ruleset-release.waiting`, v0.3) with the whole command for after that merge; an active `swerepo-release` whose branch lost `swerepo-ci.yml` still fails (`github.ruleset-release.ci-ok`, P9-F01).

| Rule | `solo` | `team` |
|---|---|---|
| Changes only through pull requests | ✓ | ✓ |
| Required status check `ci-ok` | ✓ | ✓ |
| No force pushes, no branch deletion | ✓ | ✓ |
| Copilot code review requested automatically (where available) | ✓ | ✓ |
| Review threads resolved before merge | ✓ (when Copilot review is on) | ✓ |
| Approving reviews required | 0 | 1 |
| Stale approvals dismissed on push | — | ✓ |
| Code-owner review (governance paths, §6.1) | — | ✓ (only once CODEOWNERS names a real owner) |
| Branch up to date before merge | — | — (option; costly with many PRs) |

- **Why two modes:** GitHub doesn't let a person approve their own pull request, so a required approval would stop a solo developer from ever merging. A Copilot review doesn't count as an approval.
- **`team` mode for one person:** when agents work under their own GitHub identity (§17), the person is not the author, can approve, and `team` mode gives a real lock.
- **Copilot review: required, advisory or off** (v0.3, ADR-20261204-8a90 point 6). **Required** (0.2.0's yes): the ruleset requests Copilot's review and CI waits for it (§6.2). **Advisory**, for organisations where each person's own Copilot reviews their pull requests and someone without Copilot credits gets none: no `copilot_code_review` rule, CI waits only while a review is coming and never fails for a missing one, and resolved threads stay required in both modes, so comments that do come are answered. **Off** (`--no-copilot-review`), where the account or organisation has no Copilot code review: no rule (and no required thread resolution in `solo`), and CI doesn't wait. Recorded as `[github] copilot_review` (true or false, as in 0.2.0) plus `copilot_advisory`, which is written into a file's inputs only when on, through new builders (`github/ruleset@3`, `github/ruleset-release@2`), so earlier renders never change.
- **What a yes means** (review P9-D change 4; P10-D, the owner's answer): before `ruleset.json` exists, with no flag or record deciding, `init` reads what GitHub shows: **required** on an active `copilot_code_review` rule (an organisation's included), a 200 from the admin read of `copilot/code-review/settings`, or when GitHub couldn't be read (0.1.0's default); **advisory** when every protected branch's rules and the last 30 pull requests were read (one GraphQL query), nothing asks for Copilot, and Copilot reviewed one of them; **off** when every protected branch's rules and the last 30 pull requests were read and Copilot reviewed none (a branch whose rules couldn't be read means required). The question stays "Copilot reviews pull requests here?", word for word, with the detection as its default (no only for off); the line before it says what was found, and for advisory: "Copilot reviewed recent pull requests but no rule asks for it: CI will wait only while a review is coming (advisory). --no-copilot-advisory makes every pull request wait for one." A yes takes the detected kind. Once `ruleset.json` exists, it decides (P5-F10): a `copilot_code_review` rule means required; none, with `copilot_advisory` recorded, advisory; none otherwise, off.
- **Copilot on every push** (review P9-D change 3, `github/ruleset@2`): whether the rule sets `review_on_push`, so Copilot reviews each new commit and CI waits for the latest one's review. In order: the flag, else `[github] copilot_review_on_push` (recorded from the committed ruleset), else the live rules on the protected branches when `ruleset.json` is first written or rebuilt, else on in `team` and off in `solo`. `check` warns (`github.copilot-on-push`) when another ruleset asks for every push while the file says not.
- **Always shown first, and applied only when asked for by name** (ADR-20261125-5f22 point 5): in a terminal, the exact ruleset and settings as JSON, each with its own confirmation. Without a terminal, only `--yes --apply-github` applies them; `--yes` alone writes the files and leaves GitHub as it is, with the settings shown as waiting, so a second run says "Nothing to do." and a check run never changes a live repository (SeamSpec dead end `de_00bb3c21`). `--apply-github` without `--yes` exits `2`.
- **Plan limits are explained, not hidden:** on a private repository on GitHub's Free plan, rulesets and required checks aren't enforced; `check` says "set up, but not enforced on this plan".
- **Bypass list:** empty by default (an admin bypass would show "merge anyway" to the admin).
- **`swerepo threads <pr>`** reads open review threads through `gh api graphql` and prints each with its file, line and last comment, so agents and people can answer every thread. It never replies or resolves.
- **How the settings are applied** (ADR-20261123-4e40): the JSON is built in Python (`github/ruleset@3`, `github/ruleset-release@2`, `github/repo-settings@2`, versioned like templates; `@3` and `ruleset-release@2` equal `@2` and `@1` unless Copilot's review is advisory or there is no `swerepo-ci.yml` (no `ci-ok` required then, ADR-20261206-408d); `@2` equals `@1` without protected branches or Copilot on every push; `@2` keeps merged branches as the repository has them, and `update` moves an `@1` file the person already matches to it without writing it, ADR-20261201-dc05), and what is applied is the committed file once it exists, a person's edits included. The ruleset named `swerepo` is updated in place when it exists, so a hand-made one is adopted, and created when it doesn't; other rulesets are never touched. `check` compares the live ruleset and merge settings with the committed files through `gh`, with GET requests only and never with `--ci`, and reports secret scanning, push protection and the dependency graph the same way.
- **The code owner on GitHub** (ADR-20261126-a7ce): `check` looks up each owner in SWERepo's CODEOWNERS block, the same way and only with `gh` logged in. A person must exist and have write access (the repository's owner needs no call; without push access, only whether the login exists can be read). A team must belong to the organisation that owns the repository, be visible and have write access; a team GitHub hides from someone outside the organisation is "can't tell", never refused. `init` refuses an owner GitHub says can't be one and writes the others; offline, it accepts the owner with a note and `check` looks it up once it can. A recorded example owner (`@login`) is asked about again in a terminal, and nothing is written from it otherwise.

---

## 13. SeamSpec integration

SWERepo uses SeamSpec only through its public command line; SeamSpec needs no changes.

- **Requires** the `seamspec` command. If missing, the plan prints how to install it (`uv tool install seamspec==<pin>`); SWERepo never installs or upgrades it, a change to the person's whole machine (ADR-20261124-cd64).
- **Asked first** (ADR-20261126-df4d): in a terminal, when SeamSpec comes in by default (not named with `--only`) and isn't set up, `init` asks "Set SeamSpec up too?" beside its other questions. A no leaves it out and is recorded as `[seamspec] declined = true`, so later runs don't ask again and say it was left out; `init --only seamspec` sets it up and clears the record. Without a terminal nothing is recorded, and the plan says SeamSpec is on by default and `--no-seamspec` leaves it out.
- **`init --only seamspec`** runs `seamspec init --mode enforced --no-ci --hosts <editors>` (its locked rules run in `swerepo-ci.yml`, §6.2; without the `ci` component it keeps SeamSpec's own workflow, `--ci`, and says nothing else runs them), passing the non-Claude editors chosen in the `agents` component (§6.6: `cursor`, `vscode`, `antigravity`), so SeamSpec sets up the same editors SWERepo does. Without `--hosts`, SeamSpec detects editors by their folders, which don't exist yet in a new project, and would treat a `GEMINI.md` as Antigravity. It runs in the person's terminal, so SeamSpec's own consent screen ("Allow automatic test runs?") is answered by the person: SWERepo never passes `--accept-auto-run`, and `--yes` never answers it. Without a terminal, or with `--yes`, it isn't run: the plan shows the command and the component waits until `.seamspec/config.toml` exists. `--mode enforced` is passed on a first setup only; an existing mode, `strict` included, is never lowered. A repository where SeamSpec is already set up is adopted without rerunning it (ADR-20261124-cd64), unless a non-Claude editor is added (`--editors`): then `seamspec init` runs again, in the person's terminal, with the new `--hosts` (ADR-20261125-5f22 point 5). What it set up is recorded under `[seamspec] hosts` only once it succeeds, so an editor added while it waits is still set up on a later run.
- **Strict mode** always adds SeamSpec's own workflow and a CODEOWNERS block. SWERepo writes the workflow first from its own pinned template, which SeamSpec keeps; an unpinned one SeamSpec already wrote is reported, never replaced. SeamSpec's CODEOWNERS block is reported when it comes after SWERepo's governance block or still names `@your-team/leads` (a failure in `team` mode, where it would block merges). With `ci`, the locked rules run in both workflows (ADR-20261124-cd64).
- **Without a Python project** (v0.5): a `[seamspec] project` that is Go or Rust gets a plan note, since the `seamspec` job installs only a Python one; with no Python project, the locked rules run in a root `.venv` with pytest (§6.2), and `check` doesn't ask for `.seamspec` in a ruff configuration no project has.
- **Without SeamSpec's pytest runner** (v0.5, ADR-20261208-445f): `seamspec init` 0.1 sets `[runners.pytest]` up only when the root has a `pyproject.toml`, `setup.py`, `setup.cfg` or `requirements*.txt`, and has no option to ask for one, so a repository without a root Python project (a monorepo of services, Python ones included, or a single Go or Rust project) gets none, and SeamSpec refuses every hygiene rule. SWERepo never edits `.seamspec/config.toml`. Instead:
  - With no `[runners.pytest]` and no Python project at the root, `init` proposes nothing and says why once (from v0.7 in its plan too, where the rules are `waiting`: a run with nothing else to do changes nothing, cuts no branch and prints the steps), with the steps, which "What's left" lists too: onto `swerepo-setup` when the repository has commits and isn't on it already (`git switch swerepo-setup` when it exists, else `git switch -c swerepo-setup <integration branch>`, from `origin/` when the clone has it, never from the branch checked out; on a branch of the person's own with uncommitted work, such as `add service`'s, the steps wait until it is merged, under "After merging", and start with `git switch <integration branch> && git pull`); uncomment the `[runners.pytest]` table in `.seamspec/config.toml`; `uv venv` and `uv pip install` pytest and pytest-xdist at CI's pins (unless SeamSpec already finds `pytest`, looking past `.venv` while another virtualenv is activated, as it does); then `swerepo init --only seamspec` in a terminal. It reruns `seamspec init` whenever `[runners.pytest]` names `.seamspec/pytest.ini` and the file isn't there, since only `seamspec init` writes it, and then proposes the rules; until then `check` names that command (`seamspec.pytest-ini`) instead of the doctor's runner error (ADR-20261223-1f92). The person approves the runner and the rules in `seamspec review`.
  - `check` reports each hygiene rule as "not proposed: SeamSpec has no pytest runner" and gives the steps once, as `seamspec.runner` (a warning), never `swerepo init --only seamspec` alone.
  - When SeamSpec refuses a proposal for any reason, `init` shows SeamSpec's own reason (its last `seamspec:` line, with no machine path, at most 200 characters).
  - Once SeamSpec can set a runner up without a root project, `init` asks it to and the steps go away.
- **Beside a vitest runner** (v0.7): `seamspec init` sets up only `[runners.vitest]` in a TypeScript project and leaves no pytest table to uncomment, so the steps print the `[runners.pytest]` table to add beside it. The plan also says when the project's own tests would run `tests/seamspec` too.
- **`CLAUDE.md` and `AGENTS.md`:** SeamSpec keeps writing its own blocks; SWERepo's block and the `@AGENTS.md` import sit beside them, outside SeamSpec's markers.
- **The earned spec** (§6.8) is written **after** the first review, so it isn't empty and immediately stale:
  1. `init --only seamspec` runs `seamspec init`, then proposes the hygiene rules;
  2. it offers to run `seamspec review` in the person's terminal now (the person approves or rejects each rule; SWERepo never answers for them);
  3. after the review, it writes `docs/EARNED_SPEC.md` with `seamspec spec --out`. If the person postpones the review, it writes the file with the rules approved so far (none yet) and says what's left, before committing: `seamspec review`, then `seamspec spec --out docs/EARNED_SPEC.md` (CI's `spec --check` fails on a stale one). The review is offered only where SeamSpec can find the test runner its rules use (`pytest`, looked up as SeamSpec does: the project's `.venv`, `venv` or `node_modules/.bin`, the first two skipped while a virtualenv is activated, then `PATH`). Where it can't, nothing is verified or reviewed, and the step starts with what installs it: `uv sync`, `uv add --dev pytest` first when `uv sync` won't install it, or the project's own way (ADR-20261201-dc05, review P8-T).
  CI runs `seamspec spec --check` at the pinned SeamSpec version: the `seamspec` job in `swerepo-ci.yml` (§6.2), or SWERepo's `seamspec.yml` without the `ci` component (§6.8). Whenever `seamspec review` later approves or supersedes rules, the same PR regenerates the file; CI fails if it doesn't.
- **The hygiene rule pack** (§6.8) is proposed with `seamspec propose --json -`, each rule with its test bundled in SWERepo (`hygiene/<name>@<version>`, recorded as the rule's origin reference), using only the standard library and pytest, linted, and checked to pass on the repository before proposing. A hygiene rule already covered by a locked rule of the repository's own is adopted instead: asked once per rule in a terminal, or given with `--adopt NAME=ID`, and recorded under `[seamspec.adopted]`. SWERepo never approves: the person runs `seamspec review`, ideally after the agent's `/seamspec:explain`.
- **`swerepo -u --seamspec`** brings a repository to the installed SeamSpec version:
  1. reports the installed SeamSpec version against the CI pin (no PyPI lookup: SWERepo makes no network call except through `gh`);
  2. tells the person to upgrade the tool itself (`uv tool install seamspec@latest`, which also moves a tool installed at an exact version, ADR-20261223-1f92), a machine-wide change SWERepo doesn't make on its own;
  3. reruns `seamspec init` in the person's terminal (which moves the Claude Code plugin to the new version and refreshes SeamSpec's blocks and host files);
  4. moves the version pin to the installed version, never backwards: `[tools] seamspec`, the `seamspec==x.y.z` pin in `swerepo-ci.yml` (and in SWERepo's `seamspec.yml`, if any) and their records, together. `ci` is brought along for the pin only: its recorded workflow is rebuilt from its recorded template and inputs with only the pin changed, and nothing else of `ci` is touched. When a recorded workflow can't take the pin (a conflict, an earlier render that can't be rebuilt, or `--no-ci` leaving it out), the pin doesn't move either;
  5. runs `seamspec doctor` and reports the result.
- **`check`** reports: SeamSpec set up, mode, CI pin versus installed version, plugin current (from `seamspec doctor`), hygiene rules locked, adopted, proposed or missing, proposals waiting for review, the earned spec current, and strict mode's workflow and CODEOWNERS block. It runs only `seamspec --version`, `doctor --json` (naming the checks that warn, never SeamSpec's messages) and `spec --check`, which write nothing, and with `--ci` runs no SeamSpec command at all.

---

## 14. Specs: SPEC.md

- **One Markdown file and one rule** (ADR-20261124-4d76): the spec says what the project does, the ADRs say why it was decided that way, the progress entries say what each change did, and `docs/EARNED_SPEC.md` says what SeamSpec enforces today (§6.5, §6.8).
- **Written once, then the person's:** `docs` writes `SPEC.md` from the template `docs/spec@1` only when no spec exists, and never records or updates it (§9).
- **Finding the spec** (`init` and `update` alike; ADR-20261124-4d76, review P8-D04):
  1. `[adopted] spec`, when set, is the spec; nothing is looked for.
  2. Otherwise the candidates are the root `SPEC.md`, `docs/SPEC.md` and any root `*-SPEC.md`, whatever their case; `docs/EARNED_SPEC.md` never counts.
  3. None: the starter `SPEC.md` is written, and nothing is recorded.
  4. One: a root `SPEC.md` is kept as the default, with nothing recorded; any other is recorded as `[adopted] spec`.
  5. Several: none is guessed. The plan lists them and how to record one, no `SPEC.md` is written, and `check` reports `✗ docs.spec` until the person chooses.

  The path reaches the templates that name the spec, so recording it later brings them in line through `update`.
- **Kept current by the people and agents who change behaviour:** the agents block's rule 10, `prepare-pr.md`, the `update-spec.md` runbook and the PR template's checklist (§6.6, §6.1). A change to the spec alone needs no ADR.
- **What `check` looks for:** that the spec file exists (`docs.spec`). There is no pull-request rule comparing code changes with spec changes, by the owner's choice: refactors and bug fixes would trigger it constantly.
- **Not a governance path:** the spec isn't in SWERepo's CODEOWNERS block (§6.1).
- **OpenSpec** isn't part of standard 1. It was planned as an optional component, and its public documentation showed Node.js 22, skills installed in the person's home folder by default, old marker blocks removed from `CLAUDE.md` and `AGENTS.md` without asking, and usage statistics on by default. SeamSpec's OpenSpec importer, for teams that use OpenSpec on their own, is listed under Later with no phase (§20, ADR-20261206-d2d7).

---

## 15. `swerepo check`

Read-only. Never changes a file, never calls GitHub without `gh` already logged in, never installs anything.

```
$ swerepo check
SWERepo · check · /Users/me/code/legacy-api (standard 1, mode: team)
  docs      ✓ ADRs (adopted: doc/decisions, 41 files, index matches)
            ✓ spec (adopted: LEGACY-API-SPEC.md)
            ✗ docs/PROGRESS.md missing
            ✓ CHANGELOG.md has [Unreleased]
  agents    ✗ AGENTS.md missing · ✓ CLAUDE.md (no import of AGENTS.md)
  ci        ✗ swerepo-ci.yml missing (you run pytest in tests.yml: kept)
  security  ✗ 2 personal email addresses in tracked files (README.md:12, setup.cfg:4)
  github    ✓ PR template · ✗ ruleset "swerepo" missing · ? Copilot review (no access to read it)
  seamspec  ✗ not set up
6 missing, 0 changed by you, 0 outdated. Next: swerepo init --only docs,agents; clear the privacy findings (swerepo privacy)
```

- **Statuses:** `✓` meets the standard · `✗` missing · `~` changed by you (kept) · `↑` outdated (an update is available) · `?` can't tell (says why) · `–` not chosen.
- **`--json`** gives the same findings for scripts and dashboards. Each finding carries `fix`: `init`, `apply-github`, or a short step in plain words or a command.
- **Tools and code owners** (ADR-20261126-a7ce): `ci.tools` (and `ci.tools.<folder>` for a listed project) warns when the tools the recorded workflow runs aren't among what `uv sync` installs, while the workflow is as SWERepo wrote it (newer action pins aside); `agents.tools` does the same for `AGENTS.md`'s commands when `ci` doesn't speak for them. `github.code-owner` reports a code owner GitHub doesn't know or that can't own files here (§12). A warning never hides a blocking finding on the same file.
- **GitHub's settings and the workflow** (ADR-20261126-df4d): while GitHub has no `swerepo` ruleset and `swerepo-ci.yml` with `ci-ok` isn't on the default branch, `github.ruleset` says it waits, with "merge the setup pull request, then swerepo init --only github"; an enforced, active ruleset requiring `ci-ok` on a branch without it is blocking (`github.ruleset.ci-ok`, pull requests can't merge), while one not enforced or not requiring `ci-ok` yet waits; can't tell is `?` under `github.ruleset.ci-ok`, never blocking, and GitHub's default branch is never repeated unless it is a plain name. With protected branches each branch is judged on its own (§12): a branch the live ruleset already protects that lost `ci-ok` is that blocking finding, named for that branch, whether or not another branch is ready, and a branch it doesn't protect is the `github.ruleset.waiting` warning; a branch, or a live pattern, that can't be read makes the whole comparison `?`. While no branch is ready, `init` holds the ruleset, so `check` reports those findings and compares nothing. `github.ruleset-release.*` follows `init` on the release ruleset (§12). `github.dependabot-alerts` warns while Dependabot's alerts or security updates are off, never failing.
- **v0.5's items** (ADR-20261208-4d3b): `check` reads each project's stack. A Go or Rust root is never told its project is gone; `ci.linter` names gofmt and golangci-lint, or rustfmt and clippy; tests are `*_test.go`, and `.rs` files in `tests/` or with `#[test]` or `#[cfg(test)]`, and the warning says `go test` and `cargo test` pass with none; the Python matrix reads Python jobs only; `ci.rust-toolchain` compares each Rust project's recorded toolchains with its `rust-version` and toolchain file now; a Cargo member is its workspace's; a workflow of the repository's own that runs `go test` or `cargo test` counts as testing, and one named under `extra_required_checks` hears it can move into `swerepo-ci.yml`. `ci.tools.<stack>` warns, never failing, when `go`, `golangci-lint` or `cargo` isn't on this machine's `PATH`, and is left out with `--ci`, whose machine runs none of them (v0.7). `dependabot@4` and `gitignore@3` are compared only where a Go or Rust project exists, and the hygiene rules say why a locked earlier version no longer fits (§6.8).
- **v0.7's items** (ADR-20261226-1e88): `ci.node.<project>` says when a Node project moved on since `swerepo-ci.yml` was written (its manager, lock file, Node versions, or what its jobs run), `ci.node-workspace` when its workspace did (the packages built first, the members checked), both with `swerepo update`; `ci.node-lock` warns without a lock file. A project with no test is named, with whether its test command fails or passes with none. Where SeamSpec is set up, `ci.seamspec-excluded:<tool>` names the root's biome, prettier or eslint when it would rewrite locked rules in `.seamspec` or `tests/seamspec`, with the line to add. `ci.tools.node` names `node`, `npm` or `pnpm` missing on this machine.
- **v0.6's items** (ADR-20261223-8c26): `docs.boundaries.<project>` (a warning, with both ways out: a shared package, or `--shared`); `docs.observability` while it is on; and with `deploy`: `deploy.chart.<project>` (a failure: a deployed project without its `Chart.yaml` or a values file recorded for it, or a path that leads out of the repository; Helm needs no `values.yaml`, and a chart that reads one fails in the `charts` job), `deploy.kube-linter` (a failure: `.github/swerepo/kube-linter.yaml` missing, recorded or not), `deploy.job` (the `charts` job missing, behind what is recorded, or not in `ci-ok`'s needs), and as warnings `deploy.undecided`, `deploy.enforce` (charts that still only warn). On a machine without Helm or kube-linter, `deploy.tools` says how to run the chart commands there too; it is no gap, since CI checks the charts. `check` doesn't judge what a chart holds: that is the `charts` job's work, since the answer would depend on what is installed and kubeconform uses the network.
- **v0.4's items** (ADR-20261207-7a95): `agents.commands` (a warning) for a chosen editor's missing commands; `ci.workflow` missing without a root project is a warning with the whole fix (a failure once SWERepo wrote it for the listed projects), and the root's jobs aren't asked for there; `ci.typecheck` follows `[ci] typecheck`; the hygiene rules say why a locked `@1` no longer fits (§6.8).
- **v0.3's items** (ADR-20261204-8a90, ADR-20261207-b1dd): with service docs, `docs.adr.<project>`, `docs.adr-index.<project>`, `docs.spec.<project>` and `docs.progress.<project>` for each listed project, like the root's, with `swerepo init --only docs` (or `swerepo adr index --scope <project>`) as the fix; `docs.services` (a warning) while Python projects of the repository's own exist and service docs were never answered, with the whole `swerepo init --projects … --service-docs` command; `ci.workflow` fails when its root jobs install a root project that can't be installed any more; `github.organisation.<branch>` (information), `github.ruleset.clash` (a failure), `github.codeql` (a warning) and `github.ruleset-release.waiting` (a warning) (§12). The Copilot job is checked against the choice: an advisory job while the ruleset requires Copilot's review is a failure, since pull requests would merge without the review the rule asks for; a waiting job while advisory is recorded is a warning.
- **"Next:"** names what fixes the gaps that fail `check`: `swerepo init --only …` for the first group of components `init` can fix, then each other step once, such as applying GitHub's settings (one step: what can be applied now, and the ruleset again once the setup pull request merges when it waits, ADR-20261201-dc05), `swerepo adr index`, or a step that is the person's ("turn on GitHub's dependency graph", "clear the privacy findings"). Those steps are fixed phrases, never a finding's own text, so nothing found is repeated there (ADR-20261125-5f22 point 5).
- **`--ci`** for a workflow: exits 1 on `✗` in chosen components; reports `↑` and `~` without failing. Never needs GitHub access (GitHub checks are skipped with `?`).
- **Pinned in CI.** `swerepo-ci.yml` runs a pinned SWERepo version (`uvx swerepo==x.y.z`), moved only by `swerepo update`. A new SWERepo release or standard never turns a repository's CI red by itself.
- **Before SWERepo is published** (as SeamSpec decided in its ADR-20261011-a9f3): a released SWERepo pins itself, as above. An unreleased build (a `.dev` or local version, which PyPI doesn't have) doesn't add the `governance` job, and says why. Asked for explicitly (`--with-governance`), it writes an install from the SWERepo repository (`uvx --from git+https://…@main swerepo`), with a comment and a line in the output saying the CI must be able to read that repository and what to change after the release. SWERepo's own repository runs `uv run swerepo` from its own checkout instead, so it always checks itself with the code under review.
- **`--base REF`** adds the pull-request rules (§6.5), comparing the working tree with `REF` (the merge base with it):
  - a new file in `docs/progress/` (or the adopted progress location, or with service docs a listed project's own `docs/progress/`), unless a commit since `REF` carries `Progress: none`, `--skip progress` is given, or (v0.4) the pull request carries the label named in `[pr] skip_progress_label`: `check --ci` on GitHub Actions reads the labels from the event payload `GITHUB_EVENT_PATH` names, at run time, so nothing from a label reaches a shell and a changed label takes effect on the next run. An unset, unreadable or malformed payload means no labels, silently; the path is never printed. A match is reported as "progress skipped by the label <name>". A blank label counts as unset;
  - with changelog fragments on, a new fragment in `changelog.d/` (§6.5);
  - an ADR added or changed when the runtime dependencies gain a new package name (`[project].dependencies`, Poetry's or `requirements.txt`, §6.5), in the root's project or, each on its own, a listed project's;
  - an ADR added or changed when a file in `.github/workflows/` changed, except files that match SWERepo's recorded render;
  - with `deploy`, an ADR added or changed when a chart starts to keep state or opts out of a check (§6.5);
  - the ADR index matches the ADR files.
  With `[pr] enforce = false` (existing repositories at first, §10), these findings are warnings: printed, shown as annotations on the PR, but not failing `--ci`.
  Skipped for pull requests by bots listed under `[pr] exempt_authors` (default `dependabot[bot]`, passed in by the workflow) while every commit on the branch is the bot's own, and for diffs that touch only lockfiles.
- **What this version checks** is listed in `swerepo/standard.py`. A check that only a later version adds would show as `?` naming that version, never silently skipped; standard 1 has none left (ADR-20261124-152d). The header names the folder, not its absolute path, and the commit-email check counts addresses without printing them (ADR-20261120-fc5a). `--base` runs at the repository's top level; its mechanics (merge base vs working tree, PEP 503 dependency names, `--author` for the bot exemption) are in ADR-20261120-5e21. `--json` prints one JSON value and nothing else, also with `--ci`.
- **No score.** A number invites gaming and hides what matters; the list says what to do next.

---

## 16. Updating

- **`swerepo update`** (`-u`) re-renders every applied component with the current templates and standard, and, for each file, block or section:
  - unchanged since SWERepo wrote it → replaced with the new render;
  - changed by a person → **three-way merge** with `git merge-file`: the base is the earlier render (rebuilt from the recorded template version and `[values]`, checked against `rendered`), "ours" is the person's file, "theirs" is the new render. A clean merge is shown as a diff in the plan and applied on the person's yes in a terminal; without one, only with `--yes --merge`, so `--yes` alone never merges into a person's edits. A workflow that differs only by newer action pins (Dependabot's) is updated with `--yes` alone (ADR-20261124-7afa). A conflict leaves the file as it is, is reported as `~ conflict`, and `swerepo diff` shows the change to apply by hand. SWERepo never writes conflict markers into a file;
  - new item in the standard → added (shown in the plan);
  - item removed from the standard → reported, never deleted automatically.
- **Per component:** `swerepo -u --seamspec`, `-u --ci`, `-u --agents`, …
- **Each record keeps the inputs its render used** (`inputs` in `.swerepo.toml`), so a partial run or a conflict never stops another file's earlier render from being rebuilt. `update` renders with the project as it is now: its commands, the Python versions `requires-python` allows, and SWERepo's own released CI pin (`init` keeps the recorded ones and notes the change); the default branch stays recorded. A merge or rewrite that would leave a JSON or TOML file unparseable is reported, never written. An earlier render whose fingerprint doesn't match the record is never merged against: the file is reported as "can't merge" and left alone.
- **The standard's changelog** ships with the package, so `update` can say why something changed ("standard 2: CI adds Python 3.15").
- **Version pins** of other tools (SeamSpec's CI pin, SWERepo's own pin in CI) are updated only through `update`, always shown first. **Action pins** (`uses: owner/action@<commit>  # v<version>`) are also moved forward by Dependabot. `update` keeps the newer of the repository's and the template's and never moves one backwards: one version pinned to two commits, or any other change on a pin line, is a conflict. `check` counts pins that are only newer as current (ADR-20261123-f571).

---

## 17. Safety, privacy and trust

- **No language model, no telemetry, no account.** SWERepo reads files, writes files and runs the commands listed in its plan.
- **Network:** only `gh` calls for GitHub (with the person's yes), the optional PyPI version lookup, installing a missing tool (asked first), and the commands a starter runs after `Apply?` (`uv`, `go`, `cargo`, `npm`, `pnpm`, which may fetch packages; v0.5).
- **Never** commits, pushes, merges, publishes, deploys, approves a deployment, approves a SeamSpec rule, resolves a review thread, or answers another tool's consent.
- **Personal data:** the privacy component exists because personal details leak into repositories; SWERepo itself writes no personal data (the code owner and security contact are asked for; commits are the person's own).
- **Refuses the wrong folder:** in a folder that holds other repositories, it stops; outside a git repository, it offers `git init` (§10).
- **Templates are data, not code:** rendering fills in values; it never executes anything from a template.

### What the rules can and can't stop

The rules make breaking the process **visible**; they make it **impossible** only where a different identity has to act.

- **An agent using the person's own GitHub login** (the usual set-up for Claude Code, Cursor and others on a laptop) can do anything the person can: reply to and resolve review threads, and merge once `ci-ok` passes and the required approvals are met (none in `solo` mode). The process still leaves a trail (the PR, the threads, the progress entries, SeamSpec's lock files), and `ci-ok` still has to pass, but nothing stops a merge.
- **Hard locks** are the rules that need someone else: a required approval (`team` mode), code-owner review on governance files, and SeamSpec's locked tests in CI (an agent can't change one without the change showing in the diff and failing verification).
- **For a hard lock as one person:** run agents under their own GitHub identity (a machine account, or a GitHub App) and use `team` mode with yourself as the code owner and approver. CONTRIBUTING explains this, and `check` reports the mode in place.
- **Copilot's review, advisory** (§12) gives visibility, not a lock: an author whose own Copilot is off, or out of credits, gets no review, and the pull request merges with a warning on it. In `team` mode a peer's approval still gates the merge, and in both modes resolved threads stay required, so comments Copilot does post block until answered. A team that needs every pull request reviewed chooses required.
- **Editor hooks that block commands** (for example denying `git push` to `main`) are only speed bumps: there are many ways to write the same command. They are not part of standard 1 (§20); the server-side ruleset is the guard.

---

## 18. How it is built

- **Python ≥ 3.11, uv, a single package** (`swerepo`), command `swerepo`; dependencies kept small: a command-line library, a format-preserving TOML library, and the standard library. Three-way merges use `git merge-file` (git is already required).
- **Templates** under `swerepo/templates/<component>/`, versioned (`ci/python@1`); every released version kept.
- **Modules:** `detect` (§10), `plan` (what to change), `render` (templates and normalised hashes), `merge` (three-way), `apply` (writes, with fingerprints), `state` (`.swerepo.toml`), `check` (§15), `github` (`gh` calls, threads), `docs` (ADR index, progress), `tools` (the SeamSpec bridge), `cli`.
- **Tests:** pytest with fixture repositories (empty folder without git, fresh `uv init` project with no GitHub remote, an established project with its own CI, black and flake8, ADRs in `doc/decisions`, a CLAUDE.md and an existing CODEOWNERS, a monorepo with a TypeScript folder and a uv workspace root, two branches that each add an ADR and a progress entry), a fake `gh` and a fake `seamspec` on `PATH`, plus one test against the real SeamSpec. Merge tests cover clean merges, conflicts and line-ending changes.
- **Its own repository** is set up by SWERepo (dogfooding), uses SeamSpec on its own rules, and follows the process it installs: branches and PRs, Copilot review, ADRs, progress entries, a release workflow with a human approval (its own, never part of the standard: ADR-20261124-4699). It doubles as the public example of the standard.
- **Published on PyPI** only with the owner's explicit go-ahead for each release (as for SeamSpec).

---

## 19. Open questions

1. **Name.** *Decided:* **SWERepo**, package and command `swerepo` (ADR-20261120-1a27), renamed from the working name Golden Repo before anything was published: "golden repo" is a generic, crowded term, and the GitHub organisation name `goldenrepo` was taken. Reserved on PyPI with a 0.0.1 placeholder the owner publishes (ADR-20261119-d68b). (Earlier reasoning, still true: not `golden`, because "golden files" and "golden tests" already mean snapshot testing in Python.)
2. **Where it lives.** *Decided:* its own organisation, public: `github.com/swerepo/swerepo` (ADR-20261119-13fc, names from ADR-20261120-1a27).
3. **License.** *Decided:* Apache-2.0, like SeamSpec (ADR-20261119-7384).
4. **Type checker.** None by default, mypy, pyright or ty. Proposal: none in standard 1, offered as an option. *Decided:* opt-in `--typecheck ty|pyright|mypy`, none by default, advisory first on an existing codebase (v0.4, ADR-20261207-7a95; §6.2).
5. **Secret scanning.** *Decided* (ADR-20261123-24e0): GitHub's secret scanning and push protection, plus SWERepo's privacy scan in CI and in a local pre-push hook. gitleaks stays an option for later, for git history and its longer list of formats (it's a separate binary).
6. **OpenSpec.** *Dropped from v0.1* (ADR-20261124-4d76): a native `SPEC.md` instead (§14). Its public documentation showed Node.js 22, skills in the person's home folder by default and usage statistics on by default.
7. **Copilot review in rulesets.** *Decided:* rule `copilot_code_review` (parameters `review_on_push`, `review_draft_pull_requests`); it requests a review when the pull request author has Copilot code review access, so the account check is GitHub's. This repository uses it on every pull request with resolved threads required (ADR-20261120-2e50). `review_on_push` is set from v0.2 (§12, ADR-20261203-f409).
8. **Should SWERepo create the branch and PR for each step** (`--pr`, through `gh`), or leave git to the person? Proposal: leave it to the person in v0.1. *Decided: no* (the owner, 2026-12-07; ADR-20261207-7a95). SWERepo keeps its promise never to commit, push, merge or open a pull request (§5, `inv_85e2dc65`): `init` prints the ready commands, and agents run them. An opt-in would also stop half-way on signing, single sign-on, or a step that needs the previous pull request merged.
9. **Agent instructions length.** The target is under 40 lines; measure with real sessions how much is followed. In the same sessions, check whether Claude Code reading both SeamSpec blocks through `@AGENTS.md` (mixed-editor projects, §6.6) causes confusion; if it does, switch to rendering SWERepo's block into both files.
10. **Changelog fragments.** `CHANGELOG.md [Unreleased]` is edited by many PRs and conflicts like the old progress log did. Proposal: keep Keep a Changelog in standard 1; offer fragments (`changelog.d/`, compiled at release) as an option later. *Decided:* opt-in fragments without towncrier (v0.4, ADR-20261207-7a95; §6.5).
11. **Default mode for user-owned repositories with agent identities.** If SWERepo can tell that recent PRs come from a machine account, should it propose `team` mode?

---

## 20. Roadmap

**v0.1 — Python, one repository**
Built in this order: `check` (with `--base`); then `init`, `update`/`-u` with three-way merge, `diff`, `status`, `progress`, `adr`, `threads`; components `docs`, `agents`, `ci`, `security`, `github` (both modes); then `seamspec`; then the native `SPEC.md` in `docs` and `agents` (ADR-20261124-4d76). Six components in all: no `openspec` and no `release` (ADR-20261124-152d). Existing-repository detection and adoption; `.swerepo.toml`; tests on fixture repositories; dogfooded on its own repository and on one established repository of the owner's.

Each phase after v0.1 is closed by a peer review (ADR-20261124-2452).

**v0.2**, Phase 9 (ADR-20261203-5e26):
- **Phase 9, enterprise multi-branch governance** (built for 0.2.0, ADR-20261203-5e26, ADR-20261203-f409): long-lived environment branches (`develop` for staging, `release` for production) chosen with `--protected-branches`; two rulesets, `swerepo` (squash only) and `swerepo-release` (merge commits only), `deletion` included, so `delete_branch_on_merge` never deletes `develop`; merge commits allowed in `repo-settings.json` once there is a release branch; every workflow's `push.branches` and the agent instructions kept in step (§6.2, §6.6, §12); each ruleset sent once `swerepo-ci.yml` reaches one of its branches, with only those branches, and `swerepo-setup` cut from `develop` (ADR-20261126-df4d). With it, the changes first planned as 0.1.1: Copilot on every push and CI waiting for the head commit's review, Copilot detection, and private vulnerability reporting, secret scanning and push protection through the API.

**v0.3**, Phase 10 and the trial findings (ADR-20261204-a8d1):
- **Phase 10, multi-service monorepos and federated ADRs:** `swerepo adr new --scope <path>`; opt-in two-tier ADRs when `--projects` lists several roots (the root `docs/adr/` for decisions across services, `services/<name>/docs/adr/` for each service's own, so teams don't collide on one index and CODEOWNERS works per service); Dependabot and the new-dependency rule covering every listed project, with SeamSpec still one setup per repository (§11, ADR-20261204-8a90); two-tier specs, a root `SPEC.md` for what spans services and `<service>/SPEC.md` for each listed service (§11, ADR-20261124-4d76).
- **The trial findings** (the owner's trial runs of 0.2.0 and one work repository): the setup pull request's merge method and the steps after merging, the first `develop` → `release` pull request, `check` while the release ruleset waits, the `copilot-review` warning, `CONTRIBUTING.md`'s steps after cloning, GitHub Free's refusal; and for repositories in an organisation, single sign-on, admin rights, the organisation's own rules and security settings, CodeQL, and Copilot's review billed to each person. Designed with Phase 10 (review P10-D).

**v0.4**, Phase 11 (moved from v0.3, ADR-20261204-a8d1; released alone, ADR-20261207-7a95):
- **Phase 11, broader Python and ergonomics for agents:** Poetry and `requirements.txt` projects in CI; monorepo CI without a root `pyproject.toml` (§11); an opt-in type checker (`--typecheck ty|pyright|mypy`, §19.4); `swerepo progress new`; changelog fragments (§19.10); editor commands around the `docs/agents/` runbooks (§6.6). `--pr` per component was dropped (§19.8).

**v0.5**, Phase 12 (the owner's order, 2026-12-07; built, ADR-20261208-4d3b):
- **Phase 12, Go and Rust stacks:** first-class support for Go (`go.mod`) and Rust (`Cargo.toml`) repositories, alone (no Python) or in monorepos: CI generation (`go test` and `golangci-lint`, `cargo test` and `clippy`), `gomod` and `cargo` in Dependabot, matching `AGENTS.md` and `CONTRIBUTING.md` commands, and `--projects` / `--service-docs` on Go and Rust folders; with it, starting a project (`--start` and the start menu) and `swerepo add service` (§7, §10). Before 0.5, pure Go or Rust repositories get SWERepo's docs, agent rules, privacy and secret scanning, templates, merge settings and Copilot rules out of the box, keep their own CI workflow, and name its check in `ruleset.json` (`extra_required_checks` in mixed monorepos; §11, §12).

**v0.6**, Phase 13 (built, ADR-20261223-8c26):
- **Phase 13, production-ready services, observability and modular design (DDD):** design rules for agents and reviewers (reuse before adding, the domain apart from transport and storage, services only through their contracts; §6.6) and the domain's terms in new specs (§6.7); service boundaries checked from manifests and Go imports, with `--shared` packages (§6.5); a telemetry contract with a tracing runbook (`--observability`, §6.5); and an opt-in `deploy` component that adopts or starts Helm charts and checks CPU and memory limits, probes and a non-root user in CI from the first day (§6.9). Narrower than first planned here: `check` doesn't judge what a chart holds (§15), and an ADR is asked for stored state and opted-out checks, not for every changed CPU or memory value. `import-linter` isn't used: it covers only Python.

**v0.7**, Phase 14 (built, ADR-20261226-1e88):
- **Phase 14, TypeScript and polyglot monorepos:** TypeScript and JavaScript projects with npm or pnpm, alone or in monorepos: CI from their own scripts, workspaces, `npm` in Dependabot, the dependency and boundary rules, `--start typescript`, and rules SeamSpec runs with vitest. yarn and bun are not supported. (SeamSpec's OpenSpec importer, once planned here, is under Later: ADR-20261206-d2d7.)

**Later**
`swerepo check` across many repositories (an organisation report); more languages beyond Python, TypeScript, Go and Rust; GitLab and other forges; organisation-specific standards (a company's own additions on top of the standard). SeamSpec's OpenSpec importer, for teams that keep their specs in OpenSpec, once SeamSpec ships it and the owner plans it into a phase (ADR-20261206-d2d7). Optional components, each only if dogfooding shows it earns its cost: more local git hooks (pre-commit or prek: blocking commits on `main`; gitleaks; the privacy check already runs before a push, §6.4), editor hooks that block risky commands, coverage on changed lines, Conventional Commits.

---

## 21. Risks

| Risk | Mitigation |
|---|---|
| Many project templates and repository tools already exist (Copier, cookiecutter, OpenSSF Scorecard, safe-settings) | SWERepo's difference: agent-first (instructions, ADR and progress discipline, locked rules, review), works on existing repositories, checks and updates a single repository locally instead of generating once or scoring |
| The standard goes stale | Versioned standard with its own changelog; dogfooded on its own and the owner's repositories; `update` with merging makes improvements cheap to adopt |
| Teams resist a big change | `check` first, then one small PR per component; nothing removed or edited |
| Breaking someone's repository | Plans shown first, `--dry-run`, never overwriting edited files (clean merges only, shown first), never editing existing CI, fixtures for established repositories |
| Parallel branches conflicting on shared files | One progress file per PR; generated ADR index; random ADR suffixes |
| Files reported as edited when they weren't | Normalised hashes; generated files written to pass common formatters |
| A SWERepo release turning CI red | SWERepo pinned in CI; `↑` reported, not failed |
| A solo developer locked out of merging | `solo` mode by default on user-owned repositories |
| People believing the rules stop an agent that uses their login | §17 says plainly what is and isn't a lock; `check` reports the mode |
| Copilot review threads blocking merges with noise | `copilot-instructions.md` tuned to skip style; thread resolution required only where Copilot review is on |
| Dependence on other tools (gh, SeamSpec) changing | Use only their documented commands; test against fakes and one real version; report clearly when a tool is missing or too old (SeamSpec 0.1.1's `--json` lesson) |
| An existing codebase failing a new linter on day one | Existing linters kept by default; a move to ruff checks only the files each PR changes (§6.3) |
| Teammates' PRs failing new PR rules on day one | Warn-only mode in existing repositories, switched on by a commit (§10) |
| A monorepo project silently outside the required checks | Named in the plan; its checks required or knowingly recorded as not covered (§11) |
| Too many tools to install | Python, uv, git and `gh` only; others optional or through `uvx` |
| Two projects to maintain | Small scope for v0.1; shared release process and habits with SeamSpec |
| Over-long agent instructions | One short block in AGENTS.md, measured in real sessions (§19.9) |

---

## Appendix A: Revision history

### 0.35 → 0.36

1. **Phase 14, built for 0.7.0** (ADR-20261226-1e88, review P14-D): TypeScript and JavaScript projects with npm or pnpm (§1, §3, §6.1, §6.2, §6.3, §10, §11); npm logins and a `package.json`'s people in the privacy scan (§6.4); boundaries and dependencies (§6.5); `hygiene/ci-tests@4`, `service-boundaries@2`, `charts@2` and `privacy@3`, and rules written in TypeScript (§6.8, §13); `--start typescript` (§7, §10); the state file's Node keys (§9); `check`'s new items (§15).
2. **Gemini's code review, round 1** (§6.2, §6.5; review P14-F): the pnpm step reads what `init` reads; a workspace with nothing left to check has no jobs; pnpm's plain versions come from the registry unless linked; scripts are followed through pnpm's short form; a root project and a tsconfig that lists projects count in the boundaries; `docs/EARNED_SPEC.md` is left out of prettier, Biome 1 gets its own words, and the team's new files their formatting command.
3. **Copilot's review of the pull request** (§6.2, §6.4, §6.5, §10; swerepo/swerepo#73): a workspace's package counts as its own only within the version asked for; CI tests no Node version `engines.node` refuses; `pre` and `post` scripts are read; `tsc -b` before TypeScript 5.6; members that only hold tests are tested; a login in quotes or as pnpm's default is found.
4. **Copilot is asked about needless complexity** (§6.6): an option, a layer or an interface for a need nobody has yet, as rule 12 of `AGENTS.md` asks of agents.

### 0.34 → 0.35

1. **`init` names the opt-in parts it didn't ask about** (§7, ADR-20261226-c3bb): observability and Helm, in a terminal, after the plan.

### 0.33 → 0.34

1. **Agents follow the telemetry contract** (§6.5, §6.6, ADR-20261226-c09a): with observability on, a last rule in the `AGENTS.md` block tells agents to wire in what `docs/OBSERVABILITY.md` describes. Until now only the debugging runbook named it.

### 0.32 → 0.33

1. **Phase 13** (ADR-20261223-8c26, review P13-D): §6.9 and the `deploy` component; service boundaries, `--shared` and observability (§6.5); rules 12 to 14 and the fifth runbook (§6.6); domain terms (§6.7); two hygiene rules, six in all, and `hygiene/adr-index@3` (§6.8); `--charts`, `--helm`, `--observability` and `add service --chart` (§7); the state file's new keys (§9); `check`'s new items (§15); `ci/workflow@7` with the `charts` job (§6.2).
2. **Not a deployment tool** is a non-goal of its own (§3), locked as `inv_73907857`.
3. **§20's Phase 13** says what was built, and where it is narrower than planned.

### 0.31 → 0.32

1. **The third blank-repository trial's small findings** (§7, §10, §13; ADR-20261223-1f92): `git init` listed among what a start runs; the plan says SeamSpec is recorded once it is set up; `check` no longer asks about `.seamspec` where only services have linters, and names `swerepo init --only seamspec` when the runner's `pytest.ini` is missing; "What's left" keeps GitHub's step after a run without the `github` component before the first push, and gives the Services list's line after `add service`.
2. **Upgrading SeamSpec** (§13): the advice is `uv tool install seamspec@latest`; `uv tool upgrade` changes nothing for a tool installed at an exact version.

### 0.30 → 0.31

1. **SeamSpec 0.1.3 is the default** (§6.2, ADR-20261222-6753): `init` pins it in CI when no SeamSpec is installed (0.1.2 before). A repository already set up keeps the version it recorded.

### 0.29 → 0.30

1. **A test with every change to behaviour** (§6.6, ADR-20261213-ee68): rule 5 of the `AGENTS.md` block asks for a test that covers each change to behaviour, bug fixes included (`agents/block@7`). Until now the rules asked only to run the suite and never to weaken a test.

### 0.28 → 0.29

1. **The first push of a new repository** (§7; the trials of 0.5.0, findings h and d): an empty repository on GitHub reports its organisation's default name (such as `master`) for a branch that doesn't exist, so SWERepo told a repository made on `main` to commit on `master` and push `master`. With no commit yet, the default branch is now the branch checked out, and the plan says when GitHub's name or the recorded one differs. `check`'s step to create the repository commits first when nothing is committed yet.

### 0.27 → 0.28

1. **Phase 12, built for 0.5.0** (§1, §3, §5, §6.1 to §6.8, §7, §9, §10, §11, §13, §15, §17, §20; ADR-20261208-4d3b, review P12-D):
   - Go and Rust projects: a stack per project, `ci/workflow@6`'s jobs, Cargo workspaces and their listed members, gradual lint on a codebase never linted;
   - `github/dependabot@4` and `security/gitignore@3`, only where a Go or Rust project exists;
   - the new-dependency rule on `go.mod` and `Cargo.toml`; Go and Rust commands; `check` reading each stack;
   - SeamSpec without a Python project, `hygiene/ci-tests@3` and `hygiene/privacy@2`;
   - starting a project (`--start`, `--go-module`, the start menu), the one exception to "never edits dependencies" and the one to "add beside" (a workspace that already exists gains the new member);
   - `swerepo add service` and `[projects] services_folder`;
   - a listed uv workspace member is no longer warned about.
2. **Gemini's code review, round 1** (§6.2, §6.6, §7, §10; review P12-F): a Go or Rust repository's ruleset requires `ci-ok` from the first run; a start `init` would refuse is refused before anything runs; a starter's error names no path of the machine's; the gradual lint's way out names `swerepo update --only ci,agents`; a repository with no root project lists its Go and Rust projects' own commands; `add service` without `docs` names no ADR; a `go.work`'s version only ever lowers a new module's. Round 2 (§7, §6.5): the service-docs flags and question, and macOS job names, are checked before any start; the new-dependency rule reads which workspace a crate belongs to at each revision, and a `**` glob never makes a workspace its own member. Round 3: `--projects core/` is `core` before any start, as after; a crate in a nested Cargo workspace counts for that workspace only, never for an outer one whose globs span it. Copilot's review of the pull request (§6.2, §6.5, §9): a member's path dependency inside the workspace's folder is a member too, for its jobs and the new-dependency rule; the base revision's file list is read as git writes it, so a folder named outside ASCII is found; `hygiene/privacy@2` scans a staged `target/` and skips only Cargo's own build folder.
3. **The blank-repository trials of 0.5.0.dev0** (§6.8, §13; ADR-20261208-445f): without a Python project at the root, SeamSpec 0.1 has no pytest runner, so `init` proposes no hygiene rule and says why with the steps, `check` names the runner (`seamspec.runner`), and a refused proposal shows SeamSpec's reason.
4. **The blank-repository trials, wording and steps** (§7, §12; review P12-T): the security contact's refusal names `github` as the word for GitHub's private reporting (never on a private repository, and the two words in any case); the menu's answers are printed as flags, labelled as only the menu's; a new repository's step creates it with a visibility (`gh repo create --source . --remote origin --private --push`) and applies GitHub's settings right after the push, before Dependabot's first pull requests; `add service`'s description counts its own files and SWERepo's, and names its ADR as a step; the Go module question explains a module path; `init` from a branch of the person's own says that branch is left out of `swerepo-setup`.

### 0.26 → 0.27

1. **Phase 11, built for 0.4.0** (§6.2, §6.3, §6.5, §6.6, §6.8, §7, §9, §11, §15, §19; ADR-20261207-7a95, review P11-D):
   - CI without a root project, and for Poetry and pip projects, through one package-manager table with uv as the only installer;
   - an opt-in type checker, advisory first on an existing codebase;
   - `swerepo progress new` and word-boundary file names;
   - opt-in changelog fragments, with the `pr.changelog` rule;
   - editor commands around the runbooks, as starter files;
   - `hygiene/ci-tests@2`, the skip-progress label read from the pull request's event, `ci.tools` from the lock files, per-project gradual ruff, and runtime dependencies only for Poetry and pip.
2. **`--pr` is not built** (§19.8), and **0.4.0 is Phase 11 alone**: the owner's order puts Phase 12, Go and Rust, in 0.5, Phase 13, services and DDD, in 0.6, and Phase 14, TypeScript, in 0.7 (§20).

### 0.25 → 0.26

1. **What the trials after PR #41 found** (§6.6, §11, §15; ADR-20261207-59b5):
   - "What's left" adds, checks, then commits, one command a line, and puts a new repository on GitHub with its default branch first and Dependabot alerts on before CI's first run;
   - "can't tell" says why;
   - CI waiting for a root project is said, not "not chosen";
   - a uv workspace member is named;
   - a service's starter progress, a stale `CONTRIBUTING.md` and the root spec's Services list are covered when a service is added.

### 0.24 → 0.25

1. **SeamSpec's OpenSpec importer moves from Phase 12 to Later,** with no phase or release, by the owner's decision after Phase 10 was merged (§14, §20; ADR-20261206-d2d7). Phase 12 is TypeScript and polyglot monorepos.
2. **The multi-service trial's findings fixed** (§6.6, §11, §12): the root's tests leave the listed projects out, each project's own commands, no `ci-ok` required without `swerepo-ci.yml`, the plan naming services and other languages, and each service named in its own ADR README and in `check`. Gemini's review of them (P10-T01 to T07): commands for a project uv doesn't install and with no root project, `init --projects` bringing the commands, `ci-ok` back once the workflow can be written, the root's own tests, and the snapshot covering a ruleset without `ci-ok`.
3. **Services keep their own progress, and a repository that grows services is told what to run** (§6.5, §6.6, §7, §11, §15; ADR-20261207-b1dd): each service's `docs/PROGRESS.md` and `docs/progress/`, `progress --scope`, the pull-request rule counting a service's entry, the agents' rules 1, 3 and the new 11, and `check` naming the services, the broken workflow and the whole command. Gemini's second round (P10-T08 to T11): `ci` warning, not failing, on the path without a root project; Dependabot and the pull-request template following `init --projects`; a service's progress entry counting only for a service the change touches, and only right in its folder; progress files leading out of the repository refused. Its third (P10-T12, T13): only a set-up repository with nothing at its root waits for v0.4, an unlisted service still fails, and a backfilled service entry counts.
4. **Phase 14 added to the roadmap** (§20, `v0.6`): SOLID/DRY/KISS/reuse-first and DDD bounded-context rules and boundary checks; OpenTelemetry observability contract (`docs/OBSERVABILITY.md`) and a step-by-step `docs/agents/debug-and-trace.md` runbook; and opt-in Helm deployment with Day-1 CPU/memory resource, probe and security-context checks (`--deploy`).

### 0.23 → 0.24

v0.3: Phase 10 and the trial findings (review P10-D; ADR-20261204-8a90, ADR-20261204-a8d1):

1. **Services keep their own ADRs and specs, opt-in** (`--service-docs`): `adr new --scope`, `adr index` for every index, `docs/spec-system@1` at the root, the agents' wording, `check` per project, and `hygiene/adr-index@2` covering each index (§6.5 to §6.8, §7, §9, §11, §15).
2. **Every listed project covered** by Dependabot (`github/dependabot@3`) and by the new-dependency rule, each project on its own; `--projects` accepted with `docs`, `agents` or `github` (§6.1, §6.5, §7).
3. **CI in a monorepo still needs a root Python project** in v0.3; without one, v0.4, Phase 11 (§11, §20; P10-D12, option B).
4. **Copilot's review required, advisory or off,** with the detection deciding what a yes means and an advisory job that never fails for a missing review (§6.2, §7, §9, §12, §17).
5. **GitHub's refusals explained in one place,** the run's other writes stopped after the first, and exit `1` when what was asked for was refused (§7, §12).
6. **The organisation's rules shown, never managed;** a merge-method clash refused; CodeQL's default setup offered where a rule requires it (§12, §15).
7. **The setup flow's steps:** Squash and merge, the whole command after each merge, the first pull request into a release branch, and the release ruleset's wait as a warning (§12, §15).
8. **`CONTRIBUTING.md`'s "After cloning"** and the `copilot-review` warning's wording (§6.2, §6.5).
9. **The roadmap:** v0.4 is Phases 11 and 12, and v0.5 is Phase 13, Go and Rust (§20).
10. **Code review round 1 (P10-F):** listed projects recorded without a workflow; a service's own ADR folder found, recorded and followed; `--no-service-docs` needs `docs`; GitHub's dependent questions held back when the setting they need didn't come on; Dependabot's workspace coverage as uv reads it; the advisory job's earlier-commit warning (§6.2, §6.5, §7, §11).

### 0.22 → 0.23

v0.2's Phase 9 and the changes first planned as 0.1.1 (review P9-D; ADR-20261203-5e26, ADR-20261203-f409):

1. **Protected `develop` and `release` branches** (`--protected-branches`), with two rulesets, `swerepo` and `swerepo-release` (§6.1, §7, §12).
2. **Each ruleset sent with only the branches `swerepo-ci.yml` is on;** a branch still waiting is a note and a warning; a branch GitHub already protects, by name or by a pattern, is never cut, and a branch or a pattern that can't be read holds the ruleset (§12; review P9-F01, PR #33 review).
3. **Every workflow runs on pushes to every protected branch,** names YAML would misread quoted; the agent instructions name them (§6.2, §6.6).
4. **Copilot on every push,** and CI waiting for the head commit's review across the protected branches' rules (§6.2, §7, §12).
5. **Copilot detection** before `ruleset.json` exists, asked in a terminal with the evidence as the default (§7, §12).
6. **Private vulnerability reporting, secret scanning and push protection** turned on through the API, each after its own yes, where `security` is set up (§6.4, §12; review P9-F04).
7. **`check` follows `init` on `ruleset-release.json`:** warnings once no release branches are named, a failure for a missing file or one naming a `swerepo` branch (§12; review P9-F02).
8. **`--protected-branches none`** goes back to the default branch alone (§7; review P9-F05).
9. **`SECURITY.md`'s contact follows the repository's visibility and takes a link;** the `.gitignore` block ignores Python's compiled files and virtual environments (`security/gitignore@2`) (§6.4; ADR-20261204-6fe7, from the owner's trial before the release).

### 0.21 → 0.22

From setting a fresh established repository up end to end (the owner's decision on 2026-12-02; review P8-T):

1. **SeamSpec's review only where its test runner is found;** otherwise what to install first (§13).
2. **The earned spec refreshed after a later review,** said in "What's left" and in `check`'s warning (§13).
3. **`update` gives a ready pull-request command,** with the default branch from the one resolver (§7).
4. **Private vulnerability reporting, secret scanning and push protection** read from GitHub and named when off (§12).

### 0.20 → 0.21

From setting an established repository up end to end with the setup flow (the owner's decisions, 2026-12-01; ADR-20261201-dc05, after Gemini's design review P8-R):

1. **Only the ruleset waits** for `swerepo-ci.yml` on the default branch; merge settings and Dependabot are offered in the same run, and the reminder places each step before or after merging (§6.1, §7, §8, §12).
2. **Merged branches kept or deleted as the repository already does** (`github/repo-settings@2`) (§6.1, §12).
3. **`.seamspec` added to the project's own ruff settings**, one entry, every other byte kept, where SeamSpec is set up (§5, §6.3).
4. **`check`'s "Next:" names GitHub's step once** (§15).
5. **Editors: `all`, and real names** (§7).
6. **A code-owner default for an organisation's repository** from its teams (§6.1, §7).
7. **The setup pull request prefilled**, with one ready command; SWERepo still never commits, pushes or opens it (§7).
8. **Python's minor and patch Dependabot updates grouped**; majors and actions stay one each (§6.1).

### 0.19 → 0.20

From setting SWERepo up on a second established repository (the owner's decisions, 2026-11-26; ADR-20261126-df4d, after Gemini's design review P8-S):

1. **A SeamSpec question** in a terminal; a no is recorded (`[seamspec] declined`) until `--only seamspec` (§7, §9, §13).
2. **Test files and the privacy scan:** a terminal offers to list the test files holding every finding under `[privacy] allow_paths`, files and counts only (§6.4).
3. **GitHub's settings wait for `swerepo-ci.yml` with `ci-ok` on the default branch,** `--apply-github` included; a closing reminder lists what's left before and after merging, in colour only in a real terminal; `[github] applied` is no longer written (§7, §9, §12, §15).
4. **Dependabot alerts and security updates** are turned on with the ruleset, with consent (§6.1, §12, §15).
5. **`copilot-review` warns** until GitHub's settings are applied (§6.2).
6. **The setup branch** `swerepo-setup`, cut from the freshly fetched default branch; `update` never switches (§7, §10).
7. **Protection per branch,** ready for Phase 9 (§12, §20).

### 0.18 → 0.19

From dogfooding on an established repository (the owner's choice, 2026-11-26; ADR-20261126-a7ce, after Gemini's design review P8-K):

1. **`check` warns about the tools CI runs that `uv sync` won't install** (`ci.tools`, per project, never failing `--ci`), in `init`'s words, with a runnable fix; `agents.tools` does the same for the agents' commands without `ci` (§6.2, §6.6, §15).
2. **A code owner GitHub doesn't know is caught:** `check` reads SWERepo's CODEOWNERS block offline (no rules, no owner, an unreadable owner, the question's examples) and, with `gh`, looks each owner up; `init` refuses an owner GitHub says can't be one, and the examples, and accepts one it can't check with a note (§6.1, §7, §12, §15).

### 0.17 → 0.18

From dogfooding on an established repository (the owner's choice, 2026-11-26; ADR-20261126-c228, after Gemini's design review P8-C):

1. **The Copilot wait passes while no ruleset requests Copilot's review:** `copilot-review` reads the default branch's active rules once and passes at once without a `copilot_code_review` rule, so the pull request that adds SWERepo, and every one before the ruleset is applied, isn't red. A private repository on GitHub Free passes only on GitHub's exact "Upgrade to GitHub Pro" answer, so any change in GitHub's text fails the job; any other failed read fails (§6.2).
2. **`init` and `update` say so** where they leave the ruleset unapplied, with the command to ask Copilot anyway (§12).

### 0.16 → 0.17

From dogfooding on an established repository (the owner's choices, 2026-11-25; ADR-20261125-5f22):

1. **A codebase never linted moves to ruff gradually:** a repository with commits and no linter gets ruff on the files each change touches, so CI isn't red on day one; a new project still gets full ruff (§6.3).
2. **A project without tests is warned:** the plan and `check` say the `test` job fails until there is one, and `prepare-pr.md` tells agents to write a real test, never to mask the job (§6.2, §6.6, §8).
3. **Applied for real, step 1:** `--editors` on `init` and `update` (§6.6, §7); the agents' plan says which tools their commands need that `uv sync` won't install.
4. **Smaller:** the tools note names an optional extra `uv sync` doesn't install; privacy findings say how to clear one that isn't personal (§6.4); "dependency graph off" is said once.
5. **Applied for real, the rest** (ADR-20261125-5f22 point 5, after Gemini's design review): GitHub's settings change only with a terminal yes or `--yes --apply-github`, never with `--yes` alone (§7, §12); a table another tool appends inside SWERepo's `pyproject.toml` block is named and left alone (§6.3); `check`'s "Next:" names what fixes each gap (§15); `--editors` needs `agents`, a dropped editor's file becomes the person's, and an added one runs `seamspec init` again (§6.6, §13).

### 0.15 → 0.16

Decisions for Phase 8 (the owner's, 2026-11-24):

1. **A native `SPEC.md` instead of OpenSpec** (ADR-20261124-4d76): `docs` writes a starter `SPEC.md` or adopts an existing spec (`[adopted] spec`); the agents block, `prepare-pr.md`, a new `update-spec.md` runbook and the PR template carry the rule that a change to behaviour updates it; `check` looks only for the file, with no pull-request rule; it stays out of CODEOWNERS; two-tier specs planned for v0.2, Phase 10 (§1, §6, §6.1, §6.5, §6.6, §6.7, §8, §9, §10, §11, §14, §19.6, §20).
2. **Six components** (ADR-20261124-152d): `openspec` and `release` removed; SWERepo never sets up package publishing (§3, §5, §7, §8, §9, §15, §18, §20, §21, Appendix B).
3. **SWERepo's own releases** (ADR-20261124-4699): `release.yml` in this repository only, publishing the approved, attested build through trusted publishing (§18).
4. **Two rules guard the shipped package** (ADR-20261124-41e9): nothing outside `swerepo/` in the wheel and no publishing in the code; released templates and the renders built in code never change, checked against every `v*` tag.
5. **After Gemini's design review** (`P8-D01` to `P8-D09`): how the spec is found when there are none, one or several candidates (§6.7, §14); Copilot's instructions and CONTRIBUTING mention the spec (§6.1, §6.5); §15's example and its rule for later checks; the release workflow's job graph, checksums, `main`-ancestry check, uncached setup, the locked rules at the tag and a protected `v*` tag (ADR-20261124-4699); each release's snapshot of the renders built in code, required and checked before its tag (ADR-20261124-41e9).

### 0.14 → 0.15

Decisions for Phase 7 and v0.2:

1. **The `seamspec` component** (ADR-20261124-cd64): `seamspec init` only in the person's terminal, never `--accept-auto-run`; SWERepo never installs or upgrades SeamSpec and makes no PyPI lookup; `--mode enforced` on a first setup only, strict never lowered; SeamSpec's own workflow, when needed, written by SWERepo with pinned actions; strict mode's CODEOWNERS block checked; the hygiene rules named, scoped to their components, and adopted when a locked rule already covers one (`--adopt`, `[seamspec.adopted]`); `-u --seamspec` moves the pin forward with `ci` brought along for it (§6.8, §7, §9, §13).
2. **v0.2 as Phases 9 to 12** (ADR-20261124-2452): multi-branch governance, multi-service monorepos and federated ADRs, broader Python and ergonomics for agents, TypeScript; editor wrappers around the runbooks move from Later to v0.2 (§11, §12, §19, §20).

### 0.13 → 0.14

Decisions from building Phase 6 (`update`, merge, `diff`, `status`):

1. **Merging into a person's edits needs a deliberate yes** (the owner's choice; ADR-20261124-7afa): a terminal yes after the diff, or `--yes --merge`; `--yes` alone never merges. Pins-only differences (Dependabot's) update with `--yes` alone (§7, §16).
2. **Action pins** (ADR-20261123-f571): `update` keeps the newer pin and never moves one backwards; one version pinned to two commits is a conflict; `check` counts newer pins alone as current (§16).
3. **Per-record `inputs`** (the owner's watchout; ADR-20261124-7afa point 10): each record keeps the values its render used, so shared `[values]` keys can move on without losing another file's merge base. Older records get them on the next `update` when they rebuild the recorded render, from `[values]` as recorded before the run. `update` renders with the project's current commands and Python versions, and moves SWERepo's own CI pin to a release (§9, §16).
4. **`diff` and `status`** take `--path`; `status` takes `--json`; neither calls GitHub (§7).

### 0.12 → 0.13

1. **Dependency bots and the Copilot wait** (the owner's choice; ADR-20261123-cc8d): pull requests by `dependabot[bot]` pass `copilot-review` at once, and Dependabot waits 7 days before proposing a new version (§6.1, §6.2).

### 0.11 → 0.12

1. **A pre-push privacy hook** (the owner's choice; ADR-20261123-24e0): `swerepo hook install` and `swerepo privacy --pre-push`. The scan runs before a push, so leaks are caught before they reach GitHub; `check` reports a missing hook locally (§6.4, §7). This answers open question 5 (§19).

### 0.10 → 0.11

Decisions from building Phase 5 (`init` for `github`; `threads`):

1. **The github component** (ADR-20261123-4e40): JSON settings built in Python and versioned like templates; a hand-made `swerepo` ruleset adopted; `check` reading GitHub only with `gh` and never with `--ci`; the dependency graph reported (§6.1, §12, §15).
2. **Merges wait for Copilot's review** (the owner's choice; ADR-20261123-a359): a `copilot-review` job inside `ci-ok`, in `ci/workflow@2` (§6.2).
3. **New flags** `--code-owner` and `--no-copilot-review`; `[github] copilot_review` (§7, §9).

### 0.9 → 0.10

Decisions from building Phase 4 (`init` for `ci` and `security`):

1. **SeamSpec's locked rules run inside `swerepo-ci.yml`** (the owner's choice; ADR-20261122-4a06): an always-present `seamspec` job under `ci-ok`, and `seamspec init --no-ci` (§6.2, §6.8, §13).
2. **The workflow** (ADR-20261122-4a06): composed from templates at one version number; `ci-ok` checks each job's result against what was expected; installs with uv; jobs per listed project (§6.2, §11).
3. **ruff and pytest settings as a marked block** at the end of `pyproject.toml`, replacing `[sections]` (§6.3, §9).
4. **The security component** (ADR-20261122-a48e): the contact defaults to GitHub's private vulnerability reporting; the privacy scan also reads untracked files git would add and reports obvious secrets, naming files and lines only (§6.4).

### 0.8 → 0.9

Decisions from building Phase 3 (`init` for `docs` and `agents`; `adr`; `progress`):

1. **How `init` applies** (ADR-20261121-6c3d): a plan first; managed files recorded, starter files not (§9); existing files only gain a marked block at the end; without a terminal, `--yes` or exit 2 (§7); an existing README is never edited and no license is picked (§6.5, §8); shorthand component flags on `init` and `check` (§7).
2. **`adr new`, `adr index`, `progress`** (ADR-20261121-0b7e): SeamSpec's ADR names, the index generated in file-name order with `SUPERSEDED by <id>`, progress read-only.

### 0.7 → 0.8

Decisions from building Phase 2 (`swerepo check`):

1. **The report** (ADR-20261120-fc5a): findings per component, chosen components, `?` for checks a later phase adds, exit codes, plain text and JSON, no absolute paths or email addresses in output (§15).
2. **Pull-request rules** (ADR-20261120-5e21): the diff is the working tree against the merge base; new dependencies by normalised name; `--author` (new flag, §7) for the bot exemption; `[adopted] progress_dir` (§9).
3. **From Phase 2's review:** `--base` runs at the repository's top level; `--json` with `--ci` prints JSON only; workflows SWERepo *added* are exempt like those it modified (as §6.5 already said).

### 0.6 → 0.7

Decisions from building Phase 1:

1. **Fingerprints:** SHA-256 of normalised UTF-8 text; marked blocks found by comment-style markers (ADR-20261120-9495, §9).
2. **Templates:** plain files with `@@name@@` placeholders, versioned by file name (ADR-20261120-b25a, §8).
3. **`.swerepo.toml`:** tomlkit, validated, never overwritten by an older SWERepo (ADR-20261120-ecf7, §9).
4. **Detection:** read-only, git-listed files, conventional non-project folders and `[projects] ignore`, Python versions read with `packaging` (ADR-20261120-25b5, §9, §11).

### 0.5 → 0.6

1. **Renamed from Golden Repo to SWERepo** (ADR-20261120-1a27): package and command `swerepo`; `.swerepo.toml`; `swerepo:begin` markers; `swerepo: allow-privacy`; `swerepo-ci.yml` and `swerepo-privacy.yml`; `.github/swerepo/`; the ruleset `swerepo`; "the SWERepo standard". Spec file renamed to `SWEREPO-SPEC.md`.
2. **Decided:** the license (Apache-2.0, ADR-20261119-7384), the name and hosting (§19.1, §19.2), reserving the PyPI name with a placeholder (ADR-20261119-d68b).

### 0.4 → 0.5

Implementation-time watchouts, checked against SeamSpec's source.

1. **Editors are asked, not assumed.** `init` asks which agents and editors are in use and writes `GEMINI.md` only for Antigravity or Gemini, since SeamSpec reads a `GEMINI.md` as Antigravity. The choice is passed to `seamspec init --hosts`. Mixed-editor projects, where Claude Code reads both SeamSpec blocks through the import, are measured in §19.9, with a fallback (§6.6, §13, §19.9).
2. **Unreleased SWERepo in CI:** no `governance` job unless asked (`--with-governance`, installing from the repository), following SeamSpec's ADR-20261011-a9f3; SWERepo's own repository uses `uv run swerepo` (§6.2, §7, §15).
3. **`.seamspec/` excluded from linting and formatting**: `extend-exclude` in SWERepo's ruff settings, a command-line exclusion for kept linters, and a `check` report when a tool would still touch locked tests (§6.3).
4. **Hygiene rule tests use only the standard library and pytest**, and ship ruff-clean (§6.8).
5. **`prepare-pr.md` says to regenerate `EARNED_SPEC.md`** when a PR approves or supersedes SeamSpec rules (§6.6).
6. **The commit email check also reads `git config user.email`**, so a repository with no commits is caught before its first one (§6.1).

### 0.3 → 0.4

Gaps found by walking through a new project, a mature repository and a monorepo step by step.

1. **No GitHub repository yet:** `init` writes the files, marks the ruleset as waiting, and prints the next steps (commit, `gh repo create --source . --remote origin --private --push`, `swerepo update --only github`) (§12).
2. **The earned spec is written after the first `seamspec review`**, which `init` offers to start; postponing it writes the file with no rules and says how to regenerate (§13).
3. **Existing linters** (black, isort, flake8, pylint) are kept by default, or moved to ruff gradually by checking only the files each PR changes; existing ruff and pytest settings are kept (§6.3, §10).
4. **Warn-only PR rules** in existing repositories (`[pr] enforce = false`), switched on by a commit, never by a date (§10, §15, `--enforce-pr-rules`).
5. **CODEOWNERS lines in a marked block at the end of the file**, since the last matching line wins; `check` reports lines added after it (§6.1).
6. **Monorepo details:** ruff and pytest settings per project (or once at a root that already configures ruff), and every project root outside `ci-ok` named, with its own checks required or recorded as not covered (§11, `--projects`).

### 0.2 → 0.3

1. **Opting out of a progress entry** with the commit trailer `Progress: none` (or a label the workflow passes in), so trivial PRs don't fail `check --base` (§6.5, §9, §15).
2. **An ADR for CI workflow changes**, except changes SWERepo made itself and bot updates; no ADR for `openspec/specs/` changes (§6.5, §6.6, §15).
3. **CODEOWNERS** also covers `/openspec/specs/` (when OpenSpec is set up), `/docs/agents/` and `/docs/EARNED_SPEC.md` (§6.1).
4. **`docs/EARNED_SPEC.md`** in v0.1, written by `seamspec spec --out` and checked in CI with `seamspec spec --check`, both of which SeamSpec already has (§6.8, §13).
5. **Dependency review in CI and build provenance on release**, on public repositories; skipped with an explanation on private ones, where both need a paid GitHub plan (§6.2, §6.9).
6. **Agent runbooks in `docs/agents/`** (`prepare-pr`, `address-review`, `record-adr`) as plain Markdown, and the project's **commands** listed in the AGENTS.md block, instead of editor-specific skills or a justfile (§6.6).

### 0.1 → 0.2

1. **Parallel-safe documents.** Progress is one new file per PR in `docs/progress/` plus a rarely edited `PROGRESS.md` (Now, Next); the ADR index is generated (`swerepo adr index`). New commands `progress` and `adr` (§6.5, §7).
2. **Agent instructions in one place.** The rules live in `AGENTS.md`; `CLAUDE.md` imports it. No copies to keep in sync (§6.6).
3. **Solo and team modes** for the ruleset, with code-owner review and one approval in `team` mode (§12).
4. **Settings as code.** Ruleset and merge settings committed in `.github/swerepo/`; squash-only merging and deleting merged branches added (§6.1, §12).
5. **`copilot-instructions.md`** tuned for review, and resolved threads required where Copilot review is on (§6.1).
6. **CODEOWNERS for governance paths**, with an owner asked for instead of a placeholder (§6.1).
7. **Pull-request rules in CI** through `check --base`: a progress entry per PR, an ADR for every new runtime dependency (§6.5, §15).
8. **`check --ci` no longer fails on `↑`**, and SWERepo is pinned in CI (§15).
9. **Three-way merge in v0.1** through `git merge-file`, with every template version kept and render values recorded; `.swerepo.toml` records `rendered` and `written` hashes (§9, §16).
10. **Normalised hashes** so line endings and end-of-file fixers don't look like edits (§9).
11. **Privacy allowances** for noreply and example addresses, `pyproject.toml` authors, the security contact, placeholder paths, and listed files (§6.4).
12. **CI matrix from `requires-python`**, `workflow-audit` (zizmor) and `governance` jobs, `persist-credentials: false` (§6.2).
13. **`git init` offered** in a folder without git, instead of refusing (§10, §17).
14. **A plain statement of what the rules can and can't stop** (§17).
15. **Prior art named** (§2, §21); `check` built first (§3, §20); principles 9 and 10 added (§5); open questions 1, 7, 10 and 11 added or sharpened (§19).

---

## Appendix B: The BLUEPRINT's ideas

`GOLDENREPO-BLUEPRINT.md` proposed a larger design. This spec takes some of it, defers some and leaves some out.

| Idea | Decision | Why |
|---|---|---|
| Ruleset and repo settings as committed JSON, applied through `gh api` | **Taken** (§12) | Reviewable, diffable, and `check` can compare live settings with them |
| Squash-only merging, delete merged branches | **Taken** (§6.1) | Cheap, and keeps history readable |
| Review threads resolved before merge, with a tuned `copilot-instructions.md` | **Taken** (§6.1) | Makes Copilot review count; the tuning keeps noise from blocking merges |
| Approvals and code-owner review | **Taken as `team` mode** (§12) | As a default, a solo developer could never merge |
| CODEOWNERS on governance paths | **Taken** (§6.1) | A real lock in `team` mode |
| Dependency ADR gate | **Taken** (§6.5, §15) | Cheap to check, directly targets a common agent habit |
| PR threads helper | **Taken as `swerepo threads`** (§7, §12) | As a subcommand, no `just` needed |
| PROGRESS and ADR checks on the PR diff | **Taken** (§6.5, §15), with a `Progress: none` trailer to opt out and an ADR for workflow changes | A label alone can't be seen by a local `check`; the trailer can |
| zizmor workflow audit | **Taken** (§6.2) | Runs through `uvx`, nothing to install |
| `dependency-review-action` | **Taken**, public repositories only (§6.2) | Needs a paid plan on private repositories |
| SHA-pinned actions, `persist-credentials: false` | **Taken** (§6.2) | Standard hardening |
| `ci-ok` aggregator | **Already in 0.1**; skipped-by-design jobs allowed | macOS runs on `main` only |
| Same ~100-line preamble in AGENTS.md and CLAUDE.md, with `golden sync` and a parity check | **Replaced** by AGENTS.md + `@AGENTS.md` import (§6.6) | Cursor and VS Code read AGENTS.md directly; Claude Code expands the import. No copies, no sync |
| Copier for rendering and upgrades | **Not taken** | Built around whole generated projects; SWERepo adds pieces beside existing files and merges per file (§16) |
| `golden` as the command | **Not taken** (§19.1) | Clashes with "golden files" testing |
| TypeScript and polyglot stacks | **Deferred** to v0.4 (§20) | Python first |
| PROGRESS.md updated in every PR | **Changed** to one file per PR (§6.5) | A shared file edited by every PR conflicts across parallel branches |
| `docs/EARNED_SPEC.md` from `seamspec spec`, checked in CI | **Taken** (§6.8, §13) | SeamSpec already has `spec --out` and `spec --check`; one file and one CI step |
| justfile entry points | **Not taken**; commands listed in the AGENTS.md block instead (§6.6) | Another tool to install; listing the `uv run` commands solves "agents guess commands" |
| Cross-editor workflow skills (`/record-adr`, `/prepare-pr`, `/address-review`) | **Taken as plain runbooks** in `docs/agents/` (§6.6); editor wrappers deferred | Every agent can read Markdown; no per-editor formats to maintain |
| Local git hooks (pre-commit, commit-msg, pre-push) with prek, gitleaks, Conventional Commits | **Deferred**, optional (§20), except SWERepo's own pre-push privacy hook (§6.4, ADR-20261123-24e0) | Extra binaries, slower commits; CI is the guard |
| Editor hooks denying risky commands (`.agents/`, `.cursor/`, `.claude/`) | **Deferred**, optional (§17, §20) | Speed bumps only, and four host formats to maintain |
| Architecture layer contracts (import-linter) | **Deferred**, optional (§20) | A new project has no layers yet; generic contracts add little |
| Diff-coverage gate (≥ 85%) | **Deferred**, optional (§20) | Agents can meet a coverage number with tests that check nothing |
| `required_linear_history`, strict status checks | **Not taken** / option (§12) | Linear history follows from squash-only; strict checks force constant rebasing |
| SLSA build provenance on release | **Taken for SWERepo's own releases** (ADR-20261124-4699), not part of the standard | SWERepo sets up no publishing (ADR-20261124-152d) |
| `BRAINDUMP.md`, `docs/ARCHITECTURE.md` | **Not taken** in standard 1 | Not needed by the core process; easy to add later |
| Public showcase repository | **Taken** as SWERepo's own dogfooded repository (§18) | One repository, not two |
