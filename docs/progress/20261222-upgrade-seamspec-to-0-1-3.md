# 2026-12-22 · Upgrade SeamSpec to 0.1.3

**Branch:** `chore/seamspec-0-1-3`

## Done

- **SeamSpec 0.1.3 everywhere in this repository** (ADR-20261222-6753): `pyproject.toml`, `uv.lock` (SeamSpec's lines only), CI and `.swerepo.toml` through `swerepo update --only seamspec`, the Claude Code plugin setting, `README.md` and `AGENTS.md`.
- **SWERepo's default is 0.1.3:** `swerepo init` pins it in CI when no SeamSpec is installed. A repository already set up keeps its version. Two tests cover this.
- **The owner reran `seamspec init`:** it updated one line of the Antigravity reviewer's instructions.
- The SeamSpec tests' shared repository is now set up at 0.1.2 explicitly, so a new default changes no test.

## Next

- Dependabot's #59 should then hold only pytest-xdist, ruff and uv-build; #56 is ready and #12 needs Dependabot to recreate it.
- The small findings of the third trial, then Phase 13's design.
