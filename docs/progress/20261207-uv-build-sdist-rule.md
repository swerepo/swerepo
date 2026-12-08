# 2026-12-07 · The sdist may carry uv_build's original pyproject.toml

**Branch:** `deps/uv-build-sdist-rule`

## Done

- **Dependabot's [#31](https://github.com/swerepo/swerepo/pull/31)** moves `uv_build` to 0.13. Built from main with 0.13.13, the sdist's `pyproject.toml` is rewritten (reformatted, comments dropped) and the original is kept as `pyproject.toml.orig`, the one file `inv_3f05e701` refuses.
- **The owner chose to supersede the rule** (ADR-20261207-a962) and approved it in `seamspec review`: `inv_a3c73b26` (critical) replaces `inv_3f05e701`, so 32 rules stay locked, and `docs/EARNED_SPEC.md` is regenerated:
  - it keeps everything the old rule guards: the wheel, the publishing tools, no `release` component, `uv_build` as the backend;
  - the sdist may also carry `pyproject.toml.orig`, only as the repository's own `pyproject.toml`, byte for byte;
  - checked under `uv_build` 0.9 (no `.orig`) and 0.13 (with it): both pass, where the old test fails under 0.13 on that file alone. Its self-check builds archives with no `.orig`, a matching one and a changed one.

## Next

- Once merged: `@dependabot rebase` on #31, and on #12.
