---
id: ADR-20261208-4d3b
title: "Phase 12: Go and Rust projects, and starting a new project"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-08
scopes: [swerepo/ci.py, swerepo/cli.py, swerepo/init.py, swerepo/check.py, swerepo/detect.py, swerepo/github.py, swerepo/prrules.py, swerepo/rebuild.py, swerepo/state.py, swerepo/templates/]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261208-4d3b: Phase 12: Go and Rust projects, and starting a new project

## Context

Spec §20 puts Phase 12 in v0.5: first-class Go (`go.mod`) and Rust (`Cargo.toml`) projects, alone or in monorepos. That means CI generation (`go test` and `golangci-lint`, `cargo test` and `clippy`), `gomod` and `cargo` in Dependabot, matching `AGENTS.md` and `CONTRIBUTING.md` commands, and `--projects` / `--service-docs` on Go and Rust folders. Today `detect` knows both languages only to refuse them: `--projects` rejects them (`init.py` `_listed_projects`), the plan sends them to `[github] extra_required_checks`, and `github/dependabot@3` writes Python ecosystems only.

The owner added one item on 2026-12-08: when the folder holds no project at all, `init` offers to start one, as it offers `git init`. uv is the default, and the development dependencies CI needs are offered too, so the first pull request is green. That changes the spec's rule that SWERepo never edits dependencies, on that one path.

The full design, with what was checked first, is in `CODE_REVIEW.md` (review P12-D), archived to `docs/reviews/phase-12.md` when the phase ends.

## Decision

Accepted after Gemini's design review (P12-D, five rounds), revised after round 1 (P12-D01 to P12-D12), round 2 (P12-D13 to P12-D16, and the owner's decisions on starting a project) and round 3 (P12-D17 to P12-D21) and round 4 (P12-D22, and the owner's decision on workspace members) and round 5 (P12-D23 to P12-D25). The points the owner has decided are marked; the rest are the developer's proposals:

1. **A project has a stack** (`python`, `go` or `rust`), detected from its manifest and recorded with it, `python` when absent so earlier records read as before. The root has one stack or none (Python keeps the root beside another, with a note); each listed project has its own. A Cargo workspace's root is one Rust project, and its members are neither offered nor flagged as uncovered; but any member can be named with `--projects` (or started by `add service`) and then gets its own jobs (`-p <crate>` from the workspace's directory, the workspace's own jobs excluding it) and, with service docs, its own docs, as a uv member does (the owner). A listed member records its crate and its workspace, and the workspace the crates it leaves out, so `rebuild` needs no manifest; the workspace's `cargo fmt` names the packages it still covers (`cargo fmt` has no `--exclude`); one rule decides whether a workspace has jobs of its own, for `init`, `check` and `hygiene/ci-tests@3`, and a virtual workspace listed with all its members is refused; each Go module is its own project, and `go.work` is not a project. `check`, `detect` and `rebuild` are stack-aware throughout (P12-D03, P12-D07, P12-D10).
2. **`ci/workflow@6`:** Go and Rust jobs beside Python's, with the same names and the same `ci-ok`.
   - Go: `actions/setup-go` from the project's `go.mod` (cache only when its `go.sum` exists), `gofmt -l` and `golangci-lint` through its action (with the project's folder as its working directory), `go test ./...`.
   - Rust: a `rustup` step installing the pinned toolchain (or the MSRV leg) with clippy and rustfmt, unless `rust-toolchain.toml` sets one; `cargo fmt --all --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`, with `--locked` only when git lists `Cargo.lock` (committed, or present and not ignored); a matrix of the MSRV (from `[package]` or `[workspace.package]`) and the pin.
   - Every action pinned to a commit; no pip, pipx, poetry, brew or apt (`inv_d60c0b08`).
   - A codebase never linted isn't red on day one (the principle of `inv_197d9002`): Go checks only what changed against a base, on pull requests and pushes alike; Rust's fmt and clippy are advisory. Recording `lint = "strict"` and running `update --only ci,agents` makes them required, as Python records `ruff`.
3. **`github/dependabot@4`:** `gomod` and `cargo` entries beside `uv` and `pip`, each with the week-long cooldown (`inv_abcc9759`) and grouped minor and patch updates, written only when a Go or Rust project exists; Python-only repositories keep `@2` or `@3`.
4. **The new-dependency rule** covers `go.mod` (direct requirements, read block-aware) and `Cargo.toml` (`[dependencies]`, target-specific and workspace dependencies, and `[build-dependencies]`, across a workspace's members, by the crate's real name, internal `path` entries left out); development-only ones (`[dev-dependencies]`, Go `tool` lines) don't need an ADR. A line that can't be read is reported by its number only. A listed workspace member is checked on its own (`pr.dependencies.<member>`), not again in its workspace's check, and its `{ workspace = true }` entries are read through the workspace's `[workspace.dependencies]` at the same revision.
5. **Commands** for Go and Rust in `AGENTS.md`'s block and `CONTRIBUTING.md`, for the root and each listed project, and `--projects` / `--service-docs` accept Go and Rust folders.
6. **Starting a new project** (the owner, 2026-12-08), `--start python|go|rust|none` for the root and `--start <folder>=<stack>` (repeatable) for a folder:
   - asked in a terminal (the owner), so no one has to remember the flag: before a repository is set up, with `ci` in the run, when no project is found and nothing is listed, a menu offers one project, a monorepo with services, or nothing yet (the default with commits, so Enter changes nothing there); then a language per project, and for a monorepo where services live and a loop of service names, and service docs (yes by default). Languages whose tools are missing are shown as such. The questions only fill in the flags' inputs: one plan, one `Apply?`, and the command the answers equal printed.
   - `--yes` alone never starts one (the owner's choice: a stack is a choice, not a yes) and its plan names the `--start` forms; `--yes --start …` runs what it names.
   - `--start` works on any repository. A place that already holds a project of the named stack has nothing to start (so the same command picks up after a failure); another stack there, or a file the starter would create, is refused.
   - each started folder is listed as if named with `--projects`, so a monorepo starts from an empty folder (CI without a root project, as in 0.4) and grows a service at a time. Each Python service gets its own `uv.lock`, and each Go module its path under the repository's (or under `--go-module`). A start inside a Cargo workspace, a uv workspace or a `go.work` that existed before the run is allowed (the owner): SWERepo inserts the folder as one `members` item (or one `use` line in `go.work`) when the members don't already cover it, every other byte kept, and updates the lockfile, when there is one, without upgrading anything, so it only gains the new member's entries; the edit is checked before anything moves, and a manifest it can't edit that way refuses the start with nothing written. `inv_5201541f` is superseded in the build to allow exactly that.
   - nothing runs before `Apply?` and the setup branch; `--dry-run` previews the step and the components that follow, without notes about the folder as it is now; then `init` plans against the real projects, and the summary lists the starters it ran.
   - Python by default: `uv init --package --no-readme --vcs none --no-workspace`, then `uv add --dev pytest ruff` and one starter test importing the module uv created. Go: `go mod init` (the module path from `origin`, else asked once or given with `--go-module`, the folder's name made safe under `--yes`), `main.go` and `main_test.go`. Rust: `cargo init --vcs none` and `cargo generate-lockfile`.
   - each starter runs whole in a temporary folder and its files are moved in only once it finished, so a starter that fails leaves nothing in its folder; `init` stops before SWERepo writes anything and reports what the earlier starters made, with the repository's path taken out of the error.
   - the development dependencies are offered (the owner), on this path only: the spec's "never edits dependencies" gains that one exception, and a workspace's lockfile gaining the new member's entries.
7. **`swerepo add service [NAME] [--lang …] [--folder …]`** (the owner): adds a service to a set-up repository later, as `init --start <folder>=<stack>` does, asking in a terminal what wasn't given; without a terminal the name (or `--folder`, the whole path) and the language are required. It runs the components recorded, offers a branch of its own only on the default or a protected branch, and asks about service docs when it adds the first service. The services' folder, asked once by `init` (`.` for the top level), is recorded for it.
8. **SeamSpec in a repository with no Python project:** the `seamspec` job and `seamspec.yml` run as they do without a root project (a root virtual environment with pytest); `hygiene/ci-tests@3` accepts each stack's test runner, `hygiene/privacy@2` allows `Cargo.toml`'s authors, and each is proposed over a locked earlier version only where it's needed (P12-D01, P12-D09). Rules about Go or Rust behaviour test it from outside, through the built program. Per-service SeamSpec setups follow SeamSpec's own support for services.

**Alternatives considered:**
- **Leave Go and Rust to their own workflows, named under `extra_required_checks`.** It works today, but each team writes and maintains CI that SWERepo could keep current.
- **`dtolnay/rust-toolchain` or `actions-rs` for Rust.** One more third-party action to pin and trust; `rustup` is on every GitHub-hosted runner.
- **Add `gomod` and `cargo` to `dependabot@3`.** Its header comment says "Python dependencies": a released template's text would change for new inputs.
- **`--start` for the root only in 0.5, folders later.** A monorepo would still be made by hand, and the flag would gain a second form after its release.
- **Refusing a start inside a workspace that existed before the run** (round 3's first answer), naming the commands to run by hand: it kept `inv_5201541f` as it is, but the owner wants adding a service to be one step in every layout.
- **A chain of yes/no questions** ("a monorepo?", then "add services?") instead of one menu: two questions for one decision.
- **`init` asking to add a service on every run:** tiresome, and a set-up repository should keep having nothing to do.
- **`--yes` alone starting a Python project, as it runs `git init`.** `git init` has one answer; a project needs a stack, and a script or agent that wanted Go, Rust or no code would have files to delete.
- **`uv init --bare` for a new project.** It writes no package, so the starter test has nothing to import and pytest exits 5 ("no tests ran").

## As built

Built on `phase-12/design` after the design commit 76a557d, one commit per change; `CODE_REVIEW.md` (code review P12-F) has the details. Where the build differs from the design:
- **The questions with `--start` in a terminal:** the components' own questions (editors, code owner, SeamSpec) are asked on the plan made before the starters run, and one `Apply?` covers the starters and the components; the plan is made again afterwards against the projects now there.
- **`[projects] services_folder` has no flag:** the command the menu's answers equal leaves it out; `swerepo add service --folder` gives a whole path instead.
- **The workspace's manifest** is read as bytes, so a CRLF manifest keeps its line endings, and one edited while a starter runs stops the start before anything moves in (found by the replacement rule's test).

## Enforced Invariants

`inv_5201541f` (init never edits a file it didn't write) is superseded in the build by a rule with one more exception: an explicit start inside a workspace that existed before the run may insert one `members` item (or one `members` line where the table had none, or one `go.work` `use` line) and add the new member's entries to the lockfile, changing nothing already locked. The build proposed `inv_c653e050` as that replacement (supersede requested), and for: each stack's CI commands (beside `inv_d60c0b08`), Dependabot's new ecosystems keeping the cooldown, and the new-project step (offered only with no project, nothing under `--dry-run`, a second `init` with nothing to do): `inv_1817f049`, `inv_dd0b2cab` and `inv_53a5d5ae`. After the code review (P12-F07) each of those three has a stronger replacement proposed beside it: `inv_e029a9f8` (a listed Cargo member's jobs), `inv_3a2cee7d` (one Dependabot entry per Cargo workspace) and `inv_4d1a7e5d` (every component but SeamSpec, `ci-ok` required). After SeamSpec's reviewer read them, three were strengthened again: `inv_9744d166` (replacing `inv_c653e050`, and named in the supersede request), `inv_5f6d4aff` and `inv_bba29144`. The owner locked `inv_9744d166`, `inv_5f6d4aff`, `inv_bba29144` and `inv_3a2cee7d` in `seamspec review`, superseding `inv_5201541f`, and rejected the other six.

## Consequences

- Go and Rust repositories, and monorepos mixing them with Python, get SWERepo's CI, Dependabot and commands, and `ci-ok` covers them.
- A project or a monorepo's services can be started from an empty folder by answering a few questions, or with one command, green from the first pull request; `swerepo add service` adds one later.
- More template versions (`ci/workflow@6`, `github/dependabot@4`, `security/gitignore@3`, `agents/prepare-pr@7`, `hygiene/ci-tests@3`, `hygiene/privacy@2`) for `update` to offer; Python-only repositories see only the ones that apply to them.
- SWERepo edits dependencies in exactly one case: a project it started itself, with the person's yes.
