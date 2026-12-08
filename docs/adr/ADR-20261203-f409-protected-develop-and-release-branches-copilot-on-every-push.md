---
id: ADR-20261203-f409
title: Protected develop and release branches, Copilot on every push, and the security settings through the API
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-03
scopes: ["swerepo/branches.py", "swerepo/github.py", "swerepo/init.py", "swerepo/check.py", "swerepo/cli.py", "swerepo/templates/ci/", "swerepo/templates/agents/", "swerepo/templates/security/privacy-workflow/", "swerepo/templates/seamspec/workflow/"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261203-f409: Protected develop and release branches, Copilot on every push, and the security settings through the API

## Context

ADR-20261203-5e26 makes v0.2 (0.2.0) Phase 9 plus three changes first planned as 0.1.1. The design was reviewed as P9-D over two rounds; every finding was fixed and accepted. The reviewer recommended option B for change 1 and option A for change 4, and the owner took both.

Phase 9 serves teams that work like this:
- feature branches are squash-merged into `develop`, which deploys to staging;
- `develop` is merged into `release`, which deploys to production;
- Copilot reviews every push, and the merge button stays disabled until it has.

Facts read on GitHub before the design (GET only):
- `rules/branches/<branch>` lists each active rule with `ruleset_source_type`, an organisation's included, and `copilot_code_review`'s `review_on_push`.
- It answers `200 []` for a branch that doesn't exist.
- Each pull-request review carries the `commit_id` it reviewed.
- REST `requested_reviewers` never lists Copilot; GraphQL's `reviewRequests` and `reviews` do, with the login `copilot-pull-request-reviewer` (no `[bot]`).
- `copilot/code-review/settings` answers 200 for an admin where Copilot code review is set up, and 404 elsewhere.

## Decision

1. **Protected branches (change 1, option B).**
   - `--protected-branches develop,release` on `init` and `update`, recorded in `[github] protected_branches` whatever `--only` says.
   - The first name is the integration branch: `swerepo-setup` is cut from it, and pull requests target it. It may be the default branch itself (`main,release`).
   - The other names are release branches. The default branch is always protected.
   - Duplicates, empty names and `swerepo-setup` are refused.
2. **Two rulesets.**
   - `swerepo` (`github/ruleset@2`) protects the default and integration branches, squash merges only.
   - `swerepo-release` (`github/ruleset-release@1`, `.github/swerepo/ruleset-release.json`) protects the release branches, merge commits only, with every other rule the same.
   - GitHub intersects rulesets' merge methods, so one ruleset can't allow both per branch. The repository's merge settings allow merge commits once there is a release branch.
   - The default branch named after the first name (GitFlow's `develop,main`) moves to `swerepo-release`. Two files naming one branch are refused.
3. **Each branch is protected once `swerepo-ci.yml` with `ci-ok` is on it.**
   - The committed files list every branch (`~DEFAULT_BRANCH`, `refs/heads/develop`).
   - A ruleset waits while none of its branches is ready. Once one is, it is sent with its branches cut to the ready ones, and `check` compares GitHub with that.
   - A branch still waiting is a note in `init`'s plan and a warning in `check`, never a failure: in some teams' flow nothing ever merges into the default branch.
4. **Every workflow SWERepo writes runs on pushes to every protected branch:**
   - `ci/workflow@3`, with its fragments at `@3`;
   - `security/privacy-workflow@2`;
   - `seamspec/workflow@2`.

   The agents' rule (`agents/block@4`) and `prepare-pr.md` (`agents/prepare-pr@4`) name the protected and integration branches. Their words are unchanged without protected branches.
5. **Copilot's review on every push (change 2, `ci/job-copilot-review@3`).**
   - The job reads the active rules of the default branch and of the other protected branches, which are written into the workflow. It never reads the pull request's base, so retargeting can't skip the wait.
   - When any rule asks for every push, it waits for a review by Copilot of the head commit (`commit_id == HEAD_SHA`, never a pending one). Otherwise it waits for a review of any commit.
   - Any failed read fails the job, except private GitHub Free's exact 403.
   - After the 20-minute wait, one GraphQL read says whether Copilot was requested at all. If it wasn't, the message names both causes: no Copilot code review, or a removed request.
6. **Whether Copilot reviews every push, by default (change 3, `github/ruleset@2`).** In order:
   - the flag `--copilot-review-on-push` or `--no-copilot-review-on-push`;
   - else the value recorded from the committed ruleset (`[github] copilot_review_on_push`);
   - else the live rules on the protected branches, when `ruleset.json` is first written or `update` rebuilds it;
   - else the mode: on in `team`, off in `solo`.

   `check` warns (`github.copilot-on-push`) when another ruleset asks for every push while the file says not.
7. **Whether Copilot code review is available (change 4, option A).** Before `ruleset.json` exists, when no flag or record decides it:
   - **Yes:** an active `copilot_code_review` rule, a 200 from the admin settings read, or Copilot among the reviewers of the last 30 pull requests (one GraphQL query).
   - **No:** only when GitHub listed the pull requests and none of these showed.
   - **Couldn't tell:** keeps 0.1.0's default (on).

   The plan says which, and a terminal asks "Copilot reviews pull requests here?" with that as the default. Once `ruleset.json` exists, it decides, as before (P5-F10).
8. **The security settings through the API (change 5).** Each one that is off is asked like Dependabot's switches and sent only after its own yes:
   - private vulnerability reporting: `PUT repos/<repo>/private-vulnerability-reporting`, on a public repository whose `SECURITY.md` sends reports to GitHub (or has none);
   - secret scanning: `PATCH repos/<repo>` with that one setting;
   - push protection: the same, only once secret scanning is on.

   SWERepo never sends `advanced_security`. A 403, 404 or 422 becomes a step by hand; no answer or a 5xx keeps the GitHub step. `--no-security` leaves all three alone, and `init --only github` asks them.

**Alternatives considered:**
- **One ruleset allowing both merge methods (option A):** GitHub remembers each person's last merge method, so merge commits would land in `develop` and squashes in `release`.
- **Detecting Copilot without asking (option B), or keeping 0.1.0's default (option C):**
  - option B turns Copilot off silently on a new repository of someone who has it;
  - option C keeps the 20-minute failure for everyone who hasn't.
- **Waiting until every branch is ready before protecting any:** the integration branch would stay unprotected for as long as nothing reaches `release`.

## Enforced Invariants

To supersede, with replacement rules proposed in the same pull request:
- `inv_58e3f45e`: the second ruleset, the ready branches, and the three security writes after a yes each;
- `inv_b5d32550`: the Copilot wait across protected branches and on the head commit.

`inv_09cc1c20`, `inv_1002d669`, `inv_4a53ca43` and `inv_7bc9c95a` stay as they are.

## Consequences

- **What existing repositories see:** `update` moves `swerepo-ci.yml` to `@3`, and the other files to their new versions. An unchanged `ruleset.json` written by `@1` is rebuilt by `@2`, so a `team` repository gets Copilot on every push unless the flag says otherwise.
- **The CI job's GraphQL read of requested reviewers was checked on GitHub only for reviews, not for a pending request.** It is confirmed on a real pull request before the release.
- **To verify by the owner before the release:**
  - the security writes on the trial repository;
  - one work repository's `rules/branches/develop`.
