# 2026-12-26 · After 0.6.0: move to 0.7.0.dev0 and update this repository

**Branch:** `chore/after-0.6.0`

## Done

- 0.6.0 is released, so the version moves to `0.7.0.dev0` in `pyproject.toml`; in `uv.lock` only SWERepo's own line changes.
- `init` refused a TypeScript project with "TypeScript comes in v0.7", which `test_version_promises` stops once the version is 0.7. It now says "TypeScript isn't supported yet", as Go and Rust's message did in 0.5.0.dev0, until Phase 14 adds it. The test that the promises are found reads a package made for it, no longer that message.
- **`swerepo update --yes`** on this repository, after a `--dry-run`:
  - `AGENTS.md`'s block → `agents/block@8`: rule 12 (reuse before adding, the simplest design that meets the spec) and rule 13 (the domain's rules apart from transport and storage), ADR-20261223-8c26.
  - `.github/copilot-instructions.md` → `github/copilot-instructions@3`: Copilot's review looks for the same, for errors dropped or hidden by a retry, and for personal data or secrets in logs and traces.
  - `.swerepo.toml` records both and SWERepo `0.7.0.dev0`.
- `docs/PROGRESS.md`: 0.6.0 is released. Next names two gaps found during the release: `AGENTS.md` doesn't point agents to `docs/OBSERVABILITY.md`, and `copilot-review` passes when Copilot was unable to review.

## Next

- The owner's decision on the two gaps; Dependabot's #12, #56 and #62.
- v0.7: Phase 14, TypeScript and polyglot monorepos, starting with its design.
