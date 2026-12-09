# 2026-12-08 · Phase 12: Go and Rust projects, and starting a project

**Branch:** `phase-12/design`

## Done

- Designed in `CODE_REVIEW.md` and accepted after Gemini's design review P12-D (five rounds, 25 findings; ADR-20261208-4d3b).
- Go and Rust projects, at the root or listed: CI jobs in `ci/workflow@6`, Cargo workspaces and their listed members, gradual lint on a codebase never linted, `github/dependabot@4`, `security/gitignore@3`, the new-dependency rule on `go.mod` and `Cargo.toml`, their commands in `AGENTS.md`, and `check` by stack.
- SeamSpec without a Python project: `hygiene/ci-tests@3` and `hygiene/privacy@2`, each proposed over a locked earlier version only where needed.
- Starting a project: `--start`, `--go-module`, the start menu in a terminal, starters staged outside the repository, and a new member inserted into a workspace that already exists.
- `swerepo add service` and `[projects] services_folder`.
- Spec 0.28.
- SeamSpec proposals for the owner's review: `inv_c653e050` (replaces `inv_5201541f`, supersede requested), `inv_1817f049`, `inv_dd0b2cab` and `inv_53a5d5ae`.
- Go tried for real (Go 1.27.4): a module joining a `go.work` takes its older version, and `add service` opens its own pull request.
- Gemini's code review P12-F, round 1: seven findings, all fixed. A Go or Rust repository's ruleset requires `ci-ok` from the first run; a start `init` would refuse is refused before anything runs; starter errors name no machine path; three false alarms in the new-dependency rule; `check`, the rootless commands and the gradual-lint note know Go and Rust; `add service` without `docs`; a `go.work`'s version only lowers a module's; a uv workspace settles from the cache first. Stronger proposals `inv_4d1a7e5d`, `inv_e029a9f8` and `inv_3a2cee7d` replace the three earlier ones, for the owner to choose in `seamspec review`.
- Gemini's code review P12-F, round 2: round 1 accepted; four new findings, all fixed. The service-docs flags and question and the macOS job names are checked before any start; the new-dependency rule finds a crate's workspace at each revision and never counts a workspace as its own member; a symlinked `--path` is kept out of starter errors.
- Gemini's code review P12-F, round 3: round 2 accepted; two findings fixed (`--projects core/` read as `core` before any start; a nested Cargo workspace's crate counts for that workspace only).
- Gemini's verdict on round 3: no new findings, ready to merge; the code review is closed.
- SeamSpec's reviewer explained the proposals; four were strengthened as it asked: `inv_9744d166` (the workspace exception, with CRLF and a real `uv.lock` checked without cargo; the supersede of `inv_5201541f` now names it), `inv_5f6d4aff` (refusals name their reason), `inv_bba29144` (the listed services' lint and macOS jobs, no root jobs, required lint, a lock git ignores). The Dependabot wording fix waits: SeamSpec's queue holds ten. The rules to approve add 18 s to the locked set's 71 s.
- The owner's `seamspec review`: `inv_9744d166` (critical), `inv_5f6d4aff`, `inv_bba29144` and `inv_3a2cee7d` are locked and `inv_5201541f` superseded by `inv_9744d166`; the six earlier proposals are rejected. 37 rules are locked; together they take 85 s. `docs/EARNED_SPEC.md` is regenerated.
- Pull request #51: CI green; Copilot's three findings, each reproduced and fixed: a member's path dependency inside a Cargo workspace is a member too (its jobs and the new-dependency rule), the base revision's file list is read NUL-separated so a non-ASCII folder is found, and `hygiene/privacy@2` scans a staged `target/` and skips only Cargo's build folder.
- Checked: 1,654 tests, ruff, `swerepo privacy` and the 37 locked rules.

## Next

- The pull request, Copilot's review, and the 0.5.0 release.
