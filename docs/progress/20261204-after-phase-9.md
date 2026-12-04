# 2026-12-04 · After Phase 9: where 0.2.0 stands

**Branch:** `docs/after-phase-9`

## Done

- **`docs/PROGRESS.md`:** Phase 9 is merged ([PR #33](https://github.com/swerepo/swerepo/pull/33)) and marked done in the phases table; "Now" says v0.2 is built and not yet released; "Next" lists what is left before the 0.2.0 release.
- **The SeamSpec decision ADR-20261204-6669 accepted** by the owner in `seamspec review`: locked tests write only in their own temporary folder, since the locked rules run in parallel (ADR-20261204-6772).
- No code, `docs/adr/` or spec change. The SeamSpec decision ADR-20261201-2b14, made in the main checkout while running `seamspec init` there, is a copy of the committed ADR-20261201-8142 (the same decision, formatted differently), so it isn't added.

## Next

- Before the 0.2.0 release: the GraphQL read of requested reviewers on a real pull request, the security writes on a trial repository, one work repository's `rules/branches/develop`, and `swerepo update` on this repository.
- Then the release pull request and the tag.
