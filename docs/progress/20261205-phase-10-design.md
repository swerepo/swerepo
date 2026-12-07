# 2026-12-05 · Phase 10: services in a monorepo, and SWERepo inside an organisation

**Branch:** `phase-10/design`

## Done

- **The v0.3 plan** (ADR-20261204-a8d1, ACCEPTED): v0.3 is Phase 10 plus the twelve findings from the owner's trials of 0.2.0; Phases 11 and 12 move to v0.4. Spec §20 and its pointers, and `docs/PROGRESS.md`, follow.
- **The design for review** (`CODE_REVIEW.md`, now `docs/reviews/phase-10.md`, review P10-D, design round 1), with what was verified on GitHub first (GET only):
  - A: services keep their own ADRs and specs, opt-in (`--service-docs`, `adr new --scope`), with Dependabot and the new-dependency rule covering every listed project; SeamSpec stays one setup per repository;
  - B: the setup flow's steps (the merge method, the whole command after each merge, the first `develop` → `release` pull request, the Copilot note, `check` while the release ruleset waits);
  - C: the `copilot-review` warning's words, `CONTRIBUTING.md`'s steps after cloning, GitHub Free's refusal;
  - D: inside an organisation: single sign-on, admin rights, the organisation's own rules (shown, never managed; a merge-method clash refused), CodeQL's default setup;
  - E: Copilot's review as `required`, `advisory` or `off`, so per-person Copilot billing never blocks a merge.
- **The design's ADR** (ADR-20261204-8a90, ACCEPTED).
- **Design round 1 answered:** Gemini found three blockers, three should-fix and one suggestion (P10-D01 to D07). All are fixed, with two push-backs:
  - Copilot's choice stays `true`/`false` plus `copilot_advisory`, behind the unchanged `[Y/n]` question, so `inv_e2e894f0` needs no supersede;
  - not being an admin warns instead of blocking, since custom roles can edit rules.
  ADR-20261204-8a90 follows.
- **Design round 2:** Gemini accepted all seven answers and the push-backs, and found three more (P10-D08 to D10: advisory in rebuilt records and new ruleset builders, a refused GitHub write mid-run, the timeline event per push); all fixed. Verdict: ready to build.
- **The owner's answer:** question 7, the four-case Copilot default (also proposed to SeamSpec as a decision).
- **Design round 3:** Gemini accepted P10-D08 to D10 and found four more (P10-D11 to D14: the service ADR-index rule as `hygiene-adr-index@2`, CI in a monorepo with no root project, `dependabot@3` built in code, stale v0.3 pointers). D11, D13 and D14 fixed; D12 is for the owner (developer recommends keeping a root project required in 0.3.0).
- **The owner's decisions (2026-12-05):** P10-D12 option B (`swerepo-ci.yml` still needs a root `pyproject.toml` in 0.3.0; monorepo CI without one is v0.4, Phase 11), the design accepted, and v0.5, Phase 13 (Go and Rust) added to the roadmap. Both ADRs are ACCEPTED; spec §11 and §20 record the plan.
- **The build** (changes A to E):
  - A: `--service-docs`, `[projects] service_docs` and `[projects.adopted."<project>"]`; each listed project's `docs/adr/` and `SPEC.md`, the root spec from `docs/spec-system@1`; `adr new --scope` and `adr index [--scope]`; `check` per project; `--projects` with `docs`, `agents` or `github`; Dependabot per folder and ecosystem (`github/dependabot@3`, built in code, `@2` kept for a root-only repository); the new-dependency rule per listed project; `agents/block@5`, `record-adr@2`, `update-spec@2`; `hygiene-adr-index@2`; the CODEOWNERS note;
  - B: Squash and merge before merging, the whole command after each merge, the first pull request into a release branch, the Copilot note after an apply, and the release ruleset's wait as a warning in `check`;
  - C: `job-copilot-review@4`'s warning (with `ci/workflow@4` and its `@4` fragments), `docs/contributing@3`'s "After cloning", GitHub Free's refusal;
  - D: `github.explain`, the not-an-admin note, writes stopped after the first refusal, "Nothing applied: <cause>" and exit 1 only when asked; the organisation's rules shown, the merge-method clash refused; CodeQL's default setup offered after its own yes;
  - E: `copilot_advisory` (flags, record, `github/ruleset@3`, `github/ruleset-release@2`), the four-case detection behind the unchanged question, and `ci/job-copilot-advisory@4`.
  - `tools/released_snapshot.py` covers the new builders and versions (0.3.0's snapshot is written at the release); spec 0.24 and the changelog follow.
- **Code review round 1 answered:** Gemini found two blockers, three should-fix and two suggestions (P10-F01 to F07); all fixed, with one push-back (the advisory job doesn't look for human commits on Dependabot's pull requests, since it never blocks). The listed projects are recorded when no workflow is written; a service's own ADR folder is found, recorded and followed; dependent GitHub questions wait for the setting they need; Dependabot reads uv's workspace as uv does; `--no-service-docs` needs `docs`. `inv_3004a3b8`, `inv_85e2dc65` and `inv_9f582759` were replaced under the same ids with the new cases.
- **Round 2:** Gemini accepted P10-F01 to F07 and the push-back, and found P10-F08 (a held-back GitHub question still left an "apply GitHub's settings" step) and P10-F09 (`adr index` and the root's own unindexed ADR folder); both fixed, after which its verdict was ready for the pull request. The review is archived as `docs/reviews/phase-10.md`.
- **SeamSpec:** the owner had SeamSpec's reviewer explain the pending items; its points were fixed (Copilot detection never answers "off" when a branch's rules couldn't be read; stronger tests in the three proposals; the Copilot decision re-proposed as ADR-20261206-5c9a). The owner then locked `inv_3004a3b8`, `inv_9f582759` and `inv_85e2dc65` (superseding `inv_ebe83d45`) and accepted ADR-20261205-3d59 and ADR-20261206-5c9a; `docs/EARNED_SPEC.md` is regenerated (32 rules in force).
- **Copilot's review of the pull request:** five points, all fixed. CodeQL counts only a step that uses `github/codeql-action/` (a comment naming it no longer does); `adr new` without `--scope` checks only the root's folder; the advisory job's `grep -q` pipelines became `grep >/dev/null`, so a long review list isn't read as none under `pipefail` (and the same in `job-copilot-review@4`); `hygiene-adr-index@2`'s scope adds every Markdown file; a repository whose locked `adr-index` rule is `@1` gets `@2` proposed with a supersede request once a listed project has an index, and `check` says `@1` covers only the root's index.

## Next

- A trial run, one on an organisation's repository (CodeQL's `PATCH` and an organisation's enforced settings are verified there), and the owner's read-only check of a work pull request opened while Copilot credits had run out.
- Then the 0.3.0 release, with the owner's go-ahead.
