# 2026-12-07 · Phase 11's design for review

**Branch:** `phase-11/design`

## Done

- **Phase 11's design** (v0.4) is in `CODE_REVIEW.md` for Gemini's design review P11-D, with ADR-20261207-7a95 (PROPOSED):
  - CI for a monorepo without a root project, and for Poetry and `requirements.txt` projects, with uv as the one installer on the runner;
  - an opt-in type checker, `swerepo progress new`, word-boundary file names, opt-in changelog fragments and editor commands around the runbooks;
  - the owner's choices: `--pr` is not built, and 0.4.0 is Phase 11 alone.
- **Gemini's design review P11-D** took two rounds: 3 blockers, 8 should-fix and 2 suggestions, all fixed in the design (one premise pushed back, P11-D07 point 3; one simpler route, P11-D04). Design accepted; ADR-20261207-7a95 is ACCEPTED.
- Checked first on this machine: `uv pip install -r requirements.txt` with `uv run --no-project`, `uvx poetry@2.2.1`, and a virtual uv workspace member installed with `uv sync --locked --directory`.
- `docs/PROGRESS.md`: #31 is merged; #12 needs Dependabot to recreate it.

## Next

- The build, then Gemini's code review (P11-F).
