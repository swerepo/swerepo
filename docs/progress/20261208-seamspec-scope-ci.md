# 2026-12-08 · Widen a services rule's scope to the CI code

**Branch:** `seamspec-scope-ci`

## Done

- **`inv_406a6a60` replaces `inv_a512fc6f`** ("Services keep their own ADRs and specs when asked, and each is checked"): the same assertion and the same test, byte for byte, with `swerepo/ci.py` and `swerepo/templates/ci/` added to its scope. The test checks the `swerepo-ci.yml` that `init` writes for a monorepo without a root project, which those files build; without them in the scope, a change to them alone didn't bring the rule up (`seamspec context swerepo/ci.py` didn't list it).
- **The owner approved it in `seamspec review`:** `inv_406a6a60` is locked and `inv_a512fc6f` superseded, its test kept under `.seamspec/retired/`. `docs/EARNED_SPEC.md` is regenerated: 34 rules in force, 17 retired.
- No ADR: no behaviour, spec or process changes, only where SeamSpec applies a rule already locked under ADR-20261207-7a95.

## Next

- A trial on an organisation's repository; Dependabot's #12 (recreated by Dependabot).
- v0.5: Phase 12, Go and Rust, with a step that starts a new project (`uv init` and its development dependencies offered).
