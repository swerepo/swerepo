# 2026-12-08 · Phase 12 design

**Branch:** `phase-12/design`

## Done

- **Phase 12's design, for Gemini's review P12-D** (`CODE_REVIEW.md`, ADR-20261208-4d3b, now ACCEPTED): a project's stack (Python, Go or Rust); Go and Rust CI in `ci/workflow@6`; `gomod` and `cargo` in `github/dependabot@4`; the new-dependency rule for `go.mod` and `Cargo.toml`; commands, `--projects` and `--service-docs` for Go and Rust; starting a new project, with its development dependencies offered (the owner, 2026-12-08); SeamSpec in a repository with no Python project.
- Checked first, on this machine: `cargo init`, `cargo test` / `clippy` / `fmt` with and without `Cargo.lock`, and `uv init --package` with `uv add --dev pytest ruff` and a starter test (green end to end). Go isn't installed here, so its commands are checked in the build.

## Next

- Gemini's design review round 1 (P12-D01 to P12-D12: three blockers, six should-fix, three suggestions) is answered: eleven fixed as suggested, two points pushed back with simpler alternatives; ADR-20261208-4d3b revised to match.
- Round 2 (P12-D13 to P12-D16, four implementation guards) is answered, all fixed; Gemini's verdict was ready to build.
- The owner decided: `--yes` alone starts no project (a terminal asks which stack), and `--start <folder>=<stack>` starts services in a monorepo, in Phase 12.
- The owner added: questions in a terminal instead of remembered flags (a menu, a language per project, a loop of services, where services live), and `swerepo add service` for adding one later.
- Round 3 (P12-D17 to P12-D21) is answered, all fixed; one in a simpler way (service docs asked with the first service). The owner chose to allow starting a service inside an existing Cargo or uv workspace or `go.work`: one inserted `members` item and a lock that only gains entries, with `inv_5201541f` superseded in the build. Gemini's verdict was ready to build again.
- Round 4 (P12-D22: lockfiles, `exclude` and editing the workspace's manifest safely) is answered, all fixed. The owner decided that a Cargo workspace's members can be listed too, with their own jobs (`-p <crate>`) and docs, as uv members can.
- Round 5 (P12-D23 to P12-D25: `cargo fmt` has no `--exclude`, what a listed member records for `rebuild`, workspaces whose members are all listed, the dependency rule for members) is answered, all fixed. Gemini's verdict has been ready to build since round 2.
- The owner froze the design (2026-12-08): ADR-20261208-4d3b is ACCEPTED, committed with every round on `phase-12/design`.
- Next: the build; Gemini's Accept or Maintain on P12-D23 to D25 opens code review P12-F.
- Once the design is accepted: the build, then Gemini's code review (P12-F).
