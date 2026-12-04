# 2026-12-04 · Phase 9 built: protected develop and release branches, Copilot on every push, the security settings

**Branch:** `phase-9/design`

## Done

- **The design** (review P9-D, two rounds, every finding fixed and accepted): ADR-20261203-5e26 makes v0.2 (0.2.0) Phase 9 plus the changes first planned as 0.1.1; ADR-20261203-f409 records the design. The owner took the reviewer's option B (two rulesets) and option A (ask, with the evidence as the default).
- **Protected branches** (`--protected-branches develop,release`, recorded in `[github] protected_branches`):
  - `branches.roles()` names the integration and release branches; `protected_problem()` refuses empty, duplicate and unusable names and `swerepo-setup`;
  - two rulesets: `github/ruleset@2` (`swerepo`, squash only) and `github/ruleset-release@1` (`swerepo-release`, merge commits only); `repo-settings.json` allows merge commits once there is a release branch;
  - each ruleset is sent with only the branches `swerepo-ci.yml` with `ci-ok` is on, and waits while none has it; `check` compares GitHub with that and warns about the branches still waiting;
  - `swerepo-setup` is cut from the integration branch, and the ready pull-request commands target it.
- **Workflows and instructions:** `ci/workflow@3` (with its fragments at `@3`), `security/privacy-workflow@2` and `seamspec/workflow@2` run on pushes to every protected branch; `agents/block@4` and `agents/prepare-pr@4` name the protected and integration branches, with v0.1's words when there are none.
- **Copilot:**
  - `ci/job-copilot-review@3` reads the rules of every protected branch; with `review_on_push` on any of them it waits for the head commit's review; a pending review never counts; after the wait, one GraphQL read says whether Copilot was asked at all;
  - `--copilot-review-on-push`: flag, record, the live rules when the ruleset is first written, else the mode; `check` warns (`github.copilot-on-push`) when another ruleset asks for it while the file says not;
  - detection before `ruleset.json` exists (rules, the admin settings read, recent reviews), asked in a terminal with the evidence as the default.
- **The security settings through the API:** private vulnerability reporting, secret scanning and push protection, each asked like Dependabot's switches and sent after its own yes; a refusal becomes a step by hand.
- **Tests:** `tests/test_protected_branches.py` (53 tests, with a fake `gh` that answers per branch); older tests updated where the behaviour changed on purpose (the new Copilot question, the new template versions, the security settings offered rather than left by hand).
- **SeamSpec:** replacements proposed for `inv_58e3f45e` (`inv_ebe83d45`) and `inv_b5d32550` (`inv_e2e894f0`), each keeping every check and adding tests; supersede requests filed.
- **`SWEREPO-SPEC.md` 0.23**, the README, the changelog, and the version `0.2.0.dev0`.
- **Gemini's code review, round 1** (`docs/reviews/phase-9.md`, P9-F01 to P9-F07), every finding fixed:
  - a ruleset is never sent without a branch GitHub already protects, nor while a branch's state can't be read; `check` matches (`?` never blocks, a protected branch that lost `ci-ok` is the "can't merge" failure);
  - `check` follows `init` on `ruleset-release.json`: warnings once no release branches are named, a failure for a missing file or one naming a `swerepo` branch;
  - the security settings are asked where `security` is set up or recorded (no longer on a first `--only github`);
  - `--protected-branches none`, and `protected_branches = []` read as the default branch alone;
  - `--protected-branches` rewrites `AGENTS.md`'s block and the runbooks nobody changed, and the Copilot note counts the release ruleset;
  - the secret-scanning preview prints valid JSON; Phases 10 to 12 are labelled v0.3;
  - `inv_ebe83d45` updated in place with the new cases.
- **Round 2:** no findings; the review is closed and archived as `docs/reviews/phase-9.md`, and ADR-20261203-5e26 and ADR-20261203-f409 are ACCEPTED.
- **SeamSpec's review:** the owner approved `inv_ebe83d45` and `inv_e2e894f0`, superseding `inv_58e3f45e` and `inv_b5d32550`, and rejected the stray proposal `inv_c0320169`; `docs/EARNED_SPEC.md` regenerated (30 rules in force, 12 retired, 2 tried and failed).
- **The locked rules in parallel** (ADR-20261204-6772): after the owner approved the two replacements, the whole locked set took 262 seconds, past SeamSpec's 230-second limit, so every run timed out. `pytest-xdist` is now a dev dependency, and the owner added `-n auto` to SeamSpec's runner command in `.seamspec/config.toml`: `seamspec verify --all` now passes all 30 rules in 68 seconds here (151 seconds measured on 2 workers). A SeamSpec decision (ADR-20261204-6669, proposed) asks that locked tests write only in their own temporary folder.
- **Copilot's review of the pull request (#33),** three findings, each fixed:
  - a branch the live ruleset protects through a pattern (`~ALL`, a glob, less its `exclude`) is kept like a named one, and a pattern that can't be read holds the ruleset;
  - while no branch is ready, `check` names the branch GitHub really protects in its blocking finding, warns about the others, and compares nothing, since `init` holds the ruleset;
  - a branch name YAML would misread (`null`, `on`, `1.0`) is quoted in the workflows' `branches:` lists.

## Next

- Every review thread on the pull request answered.
- The owner reviews the proposed decision ADR-20261204-6669 in `seamspec review`.
- Before the release: the GraphQL read on a real pull request, the security writes on a trial repository, one work repository's `rules/branches/develop`, and `swerepo update` on this repository (four templates have new versions).
