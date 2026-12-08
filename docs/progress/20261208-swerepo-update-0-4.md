# 2026-12-08 · Bring this repository up to SWERepo 0.4's templates

**Branch:** `swerepo-update-0-4`

## Done

- **`swerepo update --yes`**, after a `--dry-run` that showed nothing to change on GitHub, as after 0.2.0 ([PR #36](https://github.com/swerepo/swerepo/pull/36)).
- **`.github/workflows/swerepo-ci.yml` → `ci/workflow@5`,** merged around its newer action pins: `ci-ok` names its macOS jobs by an exact list, `copilot-review` names the branches it read as a list and no longer pipes into `grep -q` under `pipefail`, and its warning names the branch a pull request merges into. This pull request's own CI runs it.
- **`AGENTS.md`'s block → `agents/block@6`:** rule 3 names `swerepo progress new`, and a new rule 11 says to run `swerepo check` after adding, moving or removing a project. **`docs/agents/prepare-pr.md` → `agents/prepare-pr@6`:** its progress step names `swerepo progress new`. `record-adr@2` and `update-spec@2` render the same text here, so only their records move.
- **Editor commands** for the four runbooks: `.claude/commands/swerepo/` (Claude Code) and `.agents/skills/swerepo-*/` (Antigravity), each pointing to its runbook.
- **`.swerepo.toml`:** the new template versions and SWERepo `0.5.0.dev0`. `swerepo check` now reports no file outdated and no editor command missing.
- This entry was written with `swerepo progress new`; its file name was shortened by hand, since the title's "0.4's" gave the slug `0-4-s`.

## Next

- Widen `inv_a512fc6f`'s scope to `swerepo/ci.py` and `swerepo/templates/ci/` (a replacement for the owner to approve).
- A trial on an organisation's repository; Dependabot's #12 (recreated by Dependabot).
- v0.5: Phase 12, Go and Rust.
