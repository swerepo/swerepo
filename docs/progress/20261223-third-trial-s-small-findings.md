# 2026-12-23 · Third trial's small findings

**Branch:** `fix/trial-3-findings`

## Done

- **The six small findings of the owner's third blank-repository trial** (ADR-20261223-1f92): `git init` listed before "Apply?" when a start runs it; the plan's line on SeamSpec; `check`'s `.seamspec` question where only services have linters; the command for the runner's missing `pytest.ini`; GitHub's step in "What's left" after `init --only seamspec`; and the root spec's Services line after `add service`.
- **`swerepo update` advises `uv tool install seamspec@latest`,** since `uv tool upgrade` leaves a SeamSpec installed at an exact version where it is.
- Tests for each in `tests/test_trial_3.py`.

## Next

- Phase 13's design (v0.6), then Gemini's design review.
