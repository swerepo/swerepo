# 2026-12-02 · What a fresh repository showed: SeamSpec's runner, the earned spec, update's pull request, security steps

**Branch:** `phase-8/trial-fixes`

## Done

- **Five fixes from setting a fresh established repository up end to end** with #27 (review P8-T). The flow worked; these were the rough edges a first-time user hit.
- **Designed first, reviewed by Gemini** (`P8-T01` to `P8-T06`, all fixed); the owner chose option B for the security settings.
- **SeamSpec's runner** (`ssc.runner_found`, as SeamSpec 0.1.2 looks it up): without `pytest`, no verify and no review is offered; "What's left" starts with what installs it (`uv sync`, `uv add --dev pytest` first when needed, or the project's own way).
- **The earned spec after a later review:** `seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`, before committing, in "What's left" (only in a run with SeamSpec) and in `check`'s warning.
- **`update`'s ready pull-request command,** with its description on the command line; `update` now resolves the default branch as `init` does.
- **Security steps read from GitHub** (GET only): private vulnerability reporting (public repositories), and secret scanning and push protection, named only when off.
- **Wording:** the dependency-graph note; the pull request's SeamSpec line.
- **Spec v0.22** (§7, §12, §13, Appendix A); ADR-20261201-dc05's "As built" note.
- **Tests:** `tests/test_trial_fixes.py`.

## Next

- Gemini's code review, then the pull request; then the `0.1.0` release PR.
