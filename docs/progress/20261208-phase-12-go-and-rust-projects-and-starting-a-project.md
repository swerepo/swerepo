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
- Checked: 1,637 tests, ruff, `swerepo privacy`, the 34 locked rules (68 s) and the seven proposals (21 s).

## Next

- Gemini's code review P12-F round 2; the owner's `seamspec review`; then the pull request, Copilot's review, and the 0.5.0 release.
