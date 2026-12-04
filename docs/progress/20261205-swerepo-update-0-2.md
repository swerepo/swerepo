# 2026-12-05 · This repository brought up to date with SWERepo 0.2's templates

**Branch:** `chore/swerepo-update-0.2`

## Done

- **`swerepo update --yes --only agents,ci,security`** (after a `--dry-run` showing nothing to change on GitHub), one of the steps before the 0.2.0 release:
  - `.github/workflows/swerepo-ci.yml` moves to `ci/workflow@3`: the `copilot-review` job reads the rules of every protected branch (here `main` alone), waits for a review of the head commit when a rule asks Copilot to review every push, never counts a pending review, and after the wait reads once, through GraphQL, whether Copilot was requested;
  - `AGENTS.md`'s block (`agents/block@4`), `docs/agents/prepare-pr.md` (`agents/prepare-pr@4`) and `.github/workflows/swerepo-privacy.yml` (`security/privacy-workflow@2`): with no protected branches named, they render the same text as before, so only their records in `.swerepo.toml` move;
  - `.swerepo.toml` records the new template versions and SWERepo `0.2.0.dev0`.
- This pull request's own CI runs the new `copilot-review` job.

## Next

- The other checks before the 0.2.0 release: the GraphQL read of requested reviewers on a pull request where Copilot's review doesn't come, the security writes on a trial repository, and one work repository's `rules/branches/develop`.
- Then the release pull request and the tag.
