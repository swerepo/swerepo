# Code Review · Phase 9: SWERepo 0.2.0 (reviews P9-D and P9-F)

SWERepo 0.2.0 combines Phase 9, enterprise multi-branch governance (spec §20, ADR-20261124-2452), with three changes first planned as 0.1.1. Together they make SWERepo fit a team that works the way the owner's company does:
- feature and fix branches;
- pull requests squash-merged into `develop` (staging);
- `develop` merged into `release` (production);
- Copilot reviews every push, a peer approves, and every comment is resolved before the merge button turns on;
- deployments run in the team's own CD (Spinnaker there), never in SWERepo.

This round designs the changes before any code.

**Status:** closed · **Rounds:** design rounds 1 and 2; implementation rounds 1 and 2 · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P9-D<nn>` (Phase 9, design) and `P9-F<nn>` (Phase 9, implementation); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-9/design`, in the worktree `.claude/worktrees/v0.2-design`.

The points the owner has already decided are marked **(decided)**. For those, this round designs how, not whether.

---

### Developer summary (design round, before code)

#### What 0.2.0 holds

| # | Change | Owner's decision |
|---|---|---|
| 1 | **Protected `develop` and `release`** (`--protected-branches`), each protected once `swerepo-ci.yml` is on it; `develop` as the integration branch | Phase 9 (decided, 2026-11-24) |
| 2 | **Copilot's review on every push:** CI waits for a review of the latest commit when the branch rules ask for it | decided 2026-12-03 |
| 3 | **Review on every push, by default:** off in `solo`, on in `team`, adopted from the live rules when they ask for it, `--copilot-review-on-push` to override | decided 2026-12-03/04 |
| 4 | **Detecting whether Copilot code review is available,** in place of the README's `--no-copilot-review` advice | decided 2026-12-03 |
| 5 | **Private vulnerability reporting, secret scanning and push protection turned on through the API,** with consent, like Dependabot | decided 2026-12-02 (option 4A, deferred from 0.1.0) |
| 6 | **The release plan:** v0.2 is these; Phases 10 to 12 move to v0.3 | decided 2026-12-04 |

#### Verified on GitHub first (GET only, 2026-12-04, on this repository)

| Request | Answer |
|---|---|
| `GET repos/{r}/rules/branches/main` | each active rule with `type`, `parameters`, `ruleset_id` and **`ruleset_source_type`** (`Repository` here; an organisation's ruleset says `Organization`). `copilot_code_review`'s parameters are `{"review_on_push": false, "review_draft_pull_requests": false}`. |
| `GET repos/{r}/pulls/29/reviews` | each review carries **`commit_id`**: Copilot reviewed `150cf9d` (the PR's first push), not `6ce847c`, the head after a fix |
| `GET repos/{r}/pulls/29` | `head.sha` is `6ce847c`; `base.ref` is `main` |

**What this settles:**
- CI can tell whether the rules ask for a review on every push, and whose rule it is, from the one read it already makes.
- "Copilot reviewed the latest commit" is `commit_id == head.sha`, for a review by `copilot-pull-request-reviewer[bot]`.

**Not verified, because it needs a write or an account this repository doesn't have:**
- the answers to `PUT repos/{r}/private-vulnerability-reporting` and to `PATCH repos/{r}` with `security_and_analysis`. The owner runs them on the trial repository during the build, as for Dependabot in P8-S;
- whether any API tells a non-admin that Copilot code review is available (change 4 is designed so it doesn't depend on one);
- the owner's company's rules on `develop`. The design follows the live rules, so it adapts; the owner reads one work repository's rules before the release.

---

#### Change 1: protected `develop` and `release` (decided)

**Today.**
- `branches.protected_branches(default)` returns `[default]`, and `branches.integration_branch(default)` returns `default` (`swerepo/branches.py:82-94`). Both are already the single place each answer comes from.
- `ruleset.json` targets `~DEFAULT_BRANCH`.
- The repository's merge settings allow squash only.

**Design.**
- **`--protected-branches develop,release`** on `init` and `update` (recorded in `.swerepo.toml` as `[github] protected_branches`). Without it, 0.1.0's behaviour is unchanged.
  - Names are checked like the default branch (`branches.plain`).
  - The default branch is always protected too.
- **The integration branch:** the first name given (`develop` here). Asked in a terminal when several are given and it isn't obvious.
  - `swerepo-setup` is cut from it.
  - The setup pull request targets it.
  - The ruleset's "CI is on the branch" check reads it first.
- **Which rules each branch gets.** Merge settings are repository-wide on GitHub, so allowing merge commits into `release` but not into `develop` needs two rulesets:

| | Option | Gains | Costs |
|---|---|---|---|
| A | One ruleset `swerepo` for every protected branch, allowing squash and merge commits (the spec's Phase 9 plan) | One file, one ruleset | Merge commits are allowed into `develop` and the default branch too, so feature branches could be merged unsquashed, which the owner's company doesn't allow |
| B | **Two rulesets** (recommended): `swerepo` for the default and integration branches (squash only, as today) and `swerepo-release` for the release branches (merge commits, so `develop → release` keeps its history). Files `ruleset.json` and `ruleset-release.json`. | Each branch allows exactly the merge its flow uses | A second ruleset name SWERepo owns; `inv_58e3f45e` (which names only `swerepo`) needs a supersede |

- **Merge settings:** with a release branch, the repository allows merge commits as well as squash (`allow_merge_commit: true`). The rulesets restrict each branch: squash only into `develop`, merge commits into `release`.
- **Each branch protected once `swerepo-ci.yml` with `ci-ok` is on it** (the per-branch readiness of ADR-20261126-df4d):
  - `develop` once the setup pull request merges into it;
  - `release` once `develop` has been merged into it.

  Each ruleset's `conditions.ref_name.include` lists only the branches that are ready. `init --only github` adds the others as they become ready, updating the ruleset in place. "What's left" says which branch waits and for what.
- **`delete_branch_on_merge`** never deletes `develop`, since every protected branch gets the `deletion` rule.
- **`swerepo-ci.yml`'s `push.branches`** names every protected branch, so CI runs on each.
- **Agent instructions** (`AGENTS.md`'s working rules) say "never push to `develop` or `release`; branch from `develop`".

**Locked rules.**
- `inv_58e3f45e` (critical: GitHub changes only when asked; only the ruleset named `swerepo`): **supersede** for option B's second ruleset, and for change 5.
- `inv_09cc1c20` (`ci-ok` waits for every job): unchanged; the trigger list changes, not the jobs.
- `inv_1002d669` (a second run writes nothing): a run with nothing newly ready says "Nothing to do.".

---

#### Change 2: Copilot's review on every push (decided)

**Today.** The CI job `copilot-review` (`swerepo/templates/ci/job-copilot-review/2.yml`):
- reads the **default branch's** active rules once, never the pull request's base, so retargeting can't skip the wait (ADR-20261126-c228);
- with a `copilot_code_review` rule, passes once Copilot has reviewed **any** commit.

**Design** (`job-copilot-review@3`):
- **Which rules.** It reads the active rules of **every branch SWERepo protects**, a list written into the workflow when it is rendered (`PROTECTED: main develop release`). It takes the strictest answer.
  - It still never reads the pull request's base, so retargeting can't skip the wait.
  - Pull requests into an unprotected branch wait as today.
- **What it waits for:**
  - **Any rule with `review_on_push: true`:** a review by `copilot-pull-request-reviewer[bot]` whose `commit_id` is the pull request's head (`github.event.pull_request.head.sha`). Each push starts a new run, which waits for that push's review. `ci-ok` stays pending until it comes, so the merge button stays disabled.
  - **Otherwise:** a review of any commit, as today.
- **Organisation rules count the same as the repository's own.** `rules/branches` returns both, so a company's rule takes effect on the next pull request without any SWERepo run.
- **Unchanged:** the 20-minute wait and its messages, Dependabot's own pull requests passing at once, drafts failing at once, and the GitHub Free answer.

**Locked rules.** `inv_b5d32550` (the Copilot wait): **supersede**. Its test keeps every case, and adds:
- several protected branches, with the strictest rule winning;
- `review_on_push` from an organisation's rule;
- a review of an earlier commit not counting when `review_on_push` is on;
- the base still never read.

---

#### Change 3: review on every push, by default (decided)

**Design.** `ruleset.json`'s `copilot_code_review.review_on_push`, through a new builder `github/ruleset@2`, is decided in this order:
1. `--copilot-review-on-push` or `--no-copilot-review-on-push`, recorded as `[github] copilot_review_on_push`;
2. else the live rules of the integration branch, when the file is first written: true if any active `copilot_code_review` rule asks for it (an organisation's included);
3. else the mode: **on in `team`, off in `solo`.** It follows the mode, not who owns the repository.

The committed file decides after that, as for branch deletion (ADR-20261201-dc05). The CI wait (change 2) follows the live rules anyway, so `check` reports a later difference between the file and the live rules as drift (`github.copilot-on-push`, a warning).

**Locked rules.** `inv_abcc9759` (auto-merge off) and others: unchanged. `ruleset@1` stays, for the rebuild of files it wrote.

---

#### Change 4: whether Copilot code review is available (decided)

**Today.** SWERepo always adds `copilot_code_review` unless `--no-copilot-review` is given. Without Copilot, every pull request waits 20 minutes and fails, and the README tells people when to pass the flag (P8-V01).

**What can be known without an admin API:**
- **The live rules:** an active `copilot_code_review` rule from an organisation means it's available;
- **Past reviews:** a review by `copilot-pull-request-reviewer[bot]` on any of the repository's last 30 pull requests (one paged GET) means Copilot has reviewed here before.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Ask in a terminal, with the evidence as the default** (recommended): "Copilot reviews pull requests here? [Y/n]", Y when either sign is found, else N with "no review by Copilot found here; say yes if your account has Copilot code review". Without a terminal: on only when a sign is found, and the plan says so. | No admin API needed; never blocks a repository without Copilot; one question at most | A brand-new repository on an account that has Copilot shows no sign, so the default there is N until the person says yes |
| B | Detect only, never ask | No question | The same blind spot, with no way to correct it but the flag |
| C | Keep 0.1.0's default (on) and the README's advice | No change | The 20-minute failure for anyone without Copilot |

**The CI side, either way.** When the job has waited 20 minutes and the pull request has **no reviewer requested at all** (`GET pulls/{n}/requested_reviewers` and no review), the failure says: "Copilot was never requested here: your account may not have Copilot code review (swerepo init --only github --no-copilot-review)." That turns the silent wait into a step the person can act on.

---

#### Change 5: the security settings through the API (decided: option 4A)

**Today** (0.1.0, review P8-T option B): private vulnerability reporting, secret scanning and push protection are read with GETs and named as steps by hand when off.

**Design.**
- **Each one that is off is asked like Dependabot's switches,** after Dependabot, with its request shown:
  - `PUT repos/{r}/private-vulnerability-reporting`: a public repository only (private ones don't offer it);
  - `PATCH repos/{r}` with only `{"security_and_analysis": {"secret_scanning": {"status": "enabled"}}}`, then the same for `secret_scanning_push_protection`. A body separate from the merge settings: `repo-settings.json` still refuses anything but merge settings (PR #10 review).
- **A refusal** (a 403 or 422: no plan for it on a private repository, an organisation's policy, not an admin) goes to "What's left" as today's step by hand, never failing `init`.
- **Can't tell:** nothing, as now.

**To verify in the build:** the owner runs the two writes on the trial repository, the same way as the Dependabot `PUT`s in P8-S.

**Locked rules.** `inv_58e3f45e`: **supersede** (the same one as change 1's), listing these three writes as allowed after a yes each.

---

#### Change 6: the release plan (decided)

**ADR-20261203-5e26** (in this branch, PROPOSED), amending ADR-20261124-2452:
- **v0.2 (0.2.0)** is Phase 9 plus changes 2 to 5;
- **v0.3** is Phases 10 to 12 (multi-service monorepos and federated ADRs; Poetry, the type checker and `--pr`; TypeScript), in that order.

The spec's §20 and the progress log follow.

---

#### The setup flow with a `develop` branch, end to end (after these changes)

```text
 swerepo init --protected-branches develop,release        (on a repository whose work merges into develop)
   ├─ swerepo-setup cut from develop; the setup pull request targets develop
   ├─ merge settings, Dependabot, security settings: asked, applied now
   ├─ ruleset "swerepo" (main, develop) and "swerepo-release" (release): waiting for swerepo-ci.yml on each
   └─ What's left: commit, the ready command (--base develop), merge it
 ── merged into develop ──►  swerepo init --only github   ► "swerepo" protects develop
 ── develop merged into release ──►  swerepo init --only github   ► "swerepo-release" protects release
 ── swerepo-ci.yml reaches main ──►  swerepo init --only github   ► "swerepo" protects main as well
```

Copilot's review on every push is on there by default (`team`), or adopted from the company's own rule.

**The default branch, when work merges into `develop`.** Each branch is protected once `swerepo-ci.yml` is on it, so `main` waits until the file reaches it, however the team's flow brings changes to `main`. Until then "What's left" names `main` as waiting. The design doesn't assume how changes reach `main` (see the reviewer's question 5).

#### Questions for the reviewer

1. Change 1: is option B (two rulesets) the right way to allow merge commits into `release` only, or is there a single-ruleset way GitHub supports that I've missed?
2. Change 2: reading the rules of every protected branch (from a list in the workflow) instead of the pull request's base: any way around it that the base-only read prevented?
3. Change 4: is any read-only API able to tell whether Copilot code review is available for a repository, for a non-admin?
4. Anything in the locked rules' tests (`inv_58e3f45e`, `inv_b5d32550`, `inv_09cc1c20`, `inv_1002d669`) that this design would break without saying so?
5. With `main` as the default branch and `develop` beside it, how should `main` be treated: protected like `develop` (squash only), like `release` (merge commits), or left to the team? And should the Copilot wait (change 2) count `main`'s rules when no pull request targets it?
6. **The owner asks for your recommendation on change 1:** option A (one ruleset, both merge methods) or B (two rulesets)? Give the option and why.
7. **The owner asks for your recommendation on change 4:** option A (ask, with the evidence as the default), B (detect only) or C (keep 0.1.0's behaviour)? Give the option and why.

#### The owner's answers (2026-12-03)

1. Change 1: **option B** (two rulesets), the reviewer's recommendation (question 6), and the developer's.
2. Change 4: **option A** (ask, with the evidence as the default), the reviewer's recommendation (question 7), and the developer's.
3. The default branch: **`main` with `develop` beside it**, as at the owner's company. The example above is that case.


---

### Reviewer findings (design round 1)

#### Strengths

- **Empirical checks before code:** Verifying `GET repos/{r}/rules/branches/main` (`ruleset_source_type`, `copilot_code_review.parameters`) and `GET repos/{r}/pulls/{n}/reviews` (`commit_id` vs `head.sha`) up front settles the core mechanics of Changes 2 and 3 without guesswork.
- **Clean consolidation (`ADR-20261203-5e26`):** Grouping Phase 9 with the three post-`0.1.0` changes avoids superseding `inv_58e3f45e` and `inv_b5d32550` twice and avoids bumping `ci/workflow` and `github/ruleset` across two consecutive releases.
- **Per-branch readiness (`Change 1`):** Extending `ADR-20261126-df4d` so each protected branch waits until `swerepo-ci.yml` (`ci-ok`) is on *that* branch prevents locking `develop` or `release` before CI reaches it.

#### P9-D01 · blocker · `CODE_REVIEW.md:78` (`swerepo/github.py:67-95, 612-636`, `swerepo/init.py:1481-1507`, `swerepo/check.py:920-954`)
**Mutating `conditions.ref_name.include` as branches become ready conflicts with settings-as-code, causes `check` to report drift, and omits GitHub's `refs/heads/` ref syntax**

- **What is wrong:**
  1. **GitHub ref syntax:** In GitHub's Rulesets API, `conditions.ref_name.include` takes full ref patterns (`"refs/heads/develop"`, `"refs/heads/release"`) or keywords (`"~DEFAULT_BRANCH"`, `"~ALL"`). Bare names like `"develop"` or `"release"` do not match `refs/heads/develop` on GitHub.
  2. **Settings-as-code vs live ready subset:** `CODE_REVIEW.md:78, 180-184` says each ruleset's `conditions.ref_name.include` lists only the branches that are ready, and `init --only github` adds the others in place as `swerepo-ci.yml` reaches them. Today, `.github/swerepo/ruleset.json` is committed in the setup pull request *before* `swerepo-ci.yml` is on any protected branch, and `apply_ruleset` sends the committed JSON (`SWEREPO-SPEC.md:532`, `test_inv_58e3f45e.py:218, 251`):
     - If the committed `ruleset.json` lists all intended target branches (`["~DEFAULT_BRANCH", "refs/heads/develop"]`) while `init --only github` sends only `["refs/heads/develop"]` after merging into `develop`, `swerepo check`'s `github.ruleset_differences(committed, live)` (`swerepo/github.py:616`, `swerepo/check.py:921`) immediately fails (`✗`) with `ruleset "swerepo" on GitHub differs from .github/swerepo/ruleset.json (branches)`.
     - Conversely, if `ruleset.json` on disk listed only ready branches (`include: []` in the setup PR), protecting `develop`, `release` and `main` would require opening and merging a new pull request to edit `.github/swerepo/ruleset*.json` at every stage, and sending `include: []` would create an active ruleset protecting nothing.
- **Recommendation:** Write the full intended branch list into the committed files using full ref names (`["~DEFAULT_BRANCH", "refs/heads/develop"]` in `ruleset.json`, `["refs/heads/release"]` in `ruleset-release.json`). Hold a ruleset in `WAITING` while *none* of its target branches has `swerepo-ci.yml` with `ci-ok` (for example `ruleset-release.json` before `develop → release` merges). Once at least one target branch is ready, filter `conditions.ref_name.include` at apply time to the ready subset (resolving `"~DEFAULT_BRANCH"` to GitHub's `default_branch` when checking `workflow_on`), teach `init`'s plan and `check` (`_ruleset_waits` / `ruleset_differences`) to compare `live`'s `include` against the ready subset while reporting unready branches as waiting (non-blocking once the integration branch is protected; see Question 5), and state this explicitly in the `inv_58e3f45e` supersede.
- **Developer response:** **Fix**, as recommended.
  1. The committed files list the full set in GitHub's syntax: `ruleset.json` `["~DEFAULT_BRANCH", "refs/heads/develop"]`, `ruleset-release.json` `["refs/heads/release"]`.
  2. A ruleset waits while none of its branches has `swerepo-ci.yml` with `ci-ok`. Once one has, `apply` sends the file with `include` narrowed to the ready branches (`~DEFAULT_BRANCH` resolved to the live default branch for the readiness read).
  3. `init`'s plan and `check` compare the live `include` with that ready subset, not with the file's full list, and name each branch still waiting.
  4. A waiting default branch is a warning, not a failure, once the integration branch is protected (your answer 5).
  5. The `inv_58e3f45e` supersede says all this.
- **Reviewer:** Accept

#### P9-D02 · blocker · `CODE_REVIEW.md:143` (`docs/adr/ADR-20261126-c228-the-copilot-wait-passes-while-no-ruleset-requests-copilot-s.md:21`)
**REST `GET pulls/{n}/requested_reviewers` never lists Copilot and does list human/team reviewers, inverting the 20-minute "no Copilot access" message in both `solo` and `team` modes**

- **What is wrong:** `CODE_REVIEW.md:143` checks `GET pulls/{n}/requested_reviewers` (plus no review) after the 20-minute timeout to tell the user `"Copilot was never requested here: your account may not have Copilot code review (swerepo init --only github --no-copilot-review)."`. As `ADR-20261126-c228` line 21 recorded from live GitHub testing, **GitHub's REST `requested_reviewers` endpoint never lists Copilot** (it returns `users` and `teams` only; bots appear only in GraphQL's `pullRequest.reviewRequests`):
  1. **False positive (`solo` mode / no human reviewers):** On an account that *does* have Copilot code review, when the ruleset requested Copilot and Copilot simply takes longer than 20 minutes, REST `requested_reviewers` returns `{"users": [], "teams": []}` and `reviews` is empty — so CI falsely tells a user who has Copilot to turn it off with `--no-copilot-review`.
  2. **False negative (`team` mode / `CODEOWNERS` / later pushes):** On an account *without* Copilot code review, any pull request where `CODEOWNERS` auto-requests `@lead` or `@org/team` (every governance PR, and any PR with a peer reviewer) has a non-empty `requested_reviewers`, and on a second push under `review_on_push: true` `reviews` may already hold a human comment or an earlier commit's review — suppressing the message in the exact `team`-mode setup it is meant to help.
- **Recommendation:** After the 40-attempt wait fails, query GraphQL (`repository(owner, name) { pullRequest(number) { reviewRequests(first: 100) { nodes { requestedReviewer { ... on Bot { login } } } } } }`, which uses the same `pull-requests: read` permission) specifically for a `Bot` with `login == "copilot-pull-request-reviewer"` (ignoring human/team reviewers). When Copilot is not in `reviewRequests` (and hasn't reviewed `HEAD_SHA`), state both causes clearly: that Copilot isn't among the requested reviewers — either the account/organisation doesn't have Copilot code review (`swerepo init --only github --no-copilot-review`), or the request wasn't made / was removed (`gh pr edit $NUMBER --add-reviewer @copilot`, then re-run). Allow this timeout-only `gh api graphql` query in `inv_b5d32550`'s replacement test.
- **Developer response:** **Fix.** You're right, and ADR-20261126-c228 had already recorded it: I missed my own note. Checked again today on PR #29: REST `requested_reviewers` is `{"users":[],"teams":[]}`, and GraphQL gives Copilot's review as `author {__typename: "Bot", login: "copilot-pull-request-reviewer"}`, without `[bot]`.
  - After the 40 tries, the job makes one GraphQL `reviewRequests` read and looks only for that Bot.
  - **Not requested:** the message names both causes: no Copilot code review here (`swerepo init --only github --no-copilot-review`), or the request was removed (`gh pr edit $NUMBER --add-reviewer @copilot`, then re-run).
  - **Requested, no review yet:** today's message.
  - The `inv_b5d32550` replacement test allows this one call, after the wait only.
- **Reviewer:** Accept

#### P9-D03 · blocker · `CODE_REVIEW.md:96-105` (`swerepo/templates/ci/job-copilot-review/2.yml:13-22, 57-98`)
**`job-copilot-review@3` needs `HEAD_SHA` in `env:`, state/null-safe `commit_id` matching, and fail-closed rules across multiple branch reads**

- **What is wrong:**
  1. **Missing `HEAD_SHA` in `env:` and review state edge cases:** `job-copilot-review/2.yml:13-22` does not pass `HEAD_SHA: ${{ github.event.pull_request.head.sha }}` in `env:`. On `GET repos/{r}/pulls/{n}/reviews`, `commit_id` can be `null` (if a reviewed commit was GC'd) and `state` can be `PENDING` or `DISMISSED` (Copilot posts `COMMENTED`). If `HEAD_SHA` were empty under `review_on_push: true`, an unguarded comparison could either never match or match wrongly.
  2. **Multiple `rules/branches/<branch>` calls (`PROTECTED`):** `2.yml:65-77` reads a single branch and exits `0` on private GitHub Free's exact stderr line (`HTTP 403`) or exits non-zero on any other error. With a loop over `PROTECTED` (`main develop release`):
     - If reading `main` succeeds (`[]`) and reading `develop` fails with a `500` or `403 Resource not accessible by integration`, the loop must **fail closed immediately** on that error, never continuing with partial rules.
     - Verify on GitHub during the build what `GET repos/{r}/rules/branches/release` returns when the `release` ref does not exist yet on GitHub (for example on the setup PR into `develop`, before `release` is created): GitHub's branch-rules endpoint evaluates ruleset ref patterns by branch name and returns `200 []` on paid/public repos, whereas if any case returns `404 Branch not found`, an unguarded check would fail every PR until `release` is created.
     - Note also how `::warning` (`2.yml:78-86`) behaves when `develop` already has `copilot_code_review` active while `release` does not yet: since at least one protected branch requests Copilot, the job waits and should not emit the "Nothing requests Copilot's review" warning.
- **Recommendation:** Add `HEAD_SHA: ${{ github.event.pull_request.head.sha }}` to `env:` (failing closed if empty, like `DEFAULT_BRANCH`); require `.user.login == "copilot-pull-request-reviewer[bot]" and .state != "PENDING"` plus `.commit_id == $head_sha` when any `copilot_code_review` rule across `PROTECTED` has `.parameters.review_on_push == true`; deduplicate `PROTECTED` (when `DEFAULT_BRANCH` is already in it); fail closed on any non-zero `gh api` status across the loop other than private GitHub Free's exact `403`; and verify `rules/branches/<nonexistent-branch>` on GitHub during the build.
- **Developer response:** **Fix**, all four points. Checked today: `GET rules/branches/no-such-branch` on this repository answers `200 []`, so a `release` that doesn't exist yet reads as "no rules"; the build's test covers it too.
  - `HEAD_SHA` in `env:`, failing closed when empty.
  - When any protected branch's rule asks for every push: a review with `user.login == "copilot-pull-request-reviewer[bot]"`, `state != "PENDING"` and `commit_id == HEAD_SHA`.
  - `PROTECTED` without duplicates.
  - Any failed read but GitHub Free's exact 403 fails the job; never partial rules.
  - The "nothing requests Copilot's review" warning only when no protected branch has the rule.
- **Reviewer:** Accept

#### P9-D04 · should-fix · `CODE_REVIEW.md:151-161` (`swerepo/init.py:1513, 1534-1568, 1644-1668`, `swerepo/check.py:780-792, 815-845`)
**`secret_scanning_push_protection` depends on `secret_scanning` (and GHAS on private repos), `5xx`/timeouts aren't refusals, and `--no-security` / `SECURITY.md` contact boundaries need to stay clean**

- **What is wrong:**
  1. **Prerequisite order (`secret_scanning` before `secret_scanning_push_protection`):** On GitHub, enabling `secret_scanning_push_protection` when `secret_scanning` is disabled fails with `422` (just as `automated-security-fixes` fails with `422` while `vulnerability-alerts` are off). If both are off in a terminal and the person says **no** to `secret_scanning` (or GitHub refuses `secret_scanning`), `init` must skip asking/sending `secret_scanning_push_protection` rather than firing a guaranteed-to-fail second `PATCH`.
  2. **Private repositories without GitHub Advanced Security, and `5xx` vs `403`/`422`:** On private/internal repositories, `secret_scanning` and `secret_scanning_push_protection` require GitHub Advanced Security (`advanced_security.status == "enabled"`, a billed seat feature). SWERepo must never send `"advanced_security": {"status": "enabled"}`. When `PATCH` or `PUT` fails, only `403`/`404`/`422` are policy/plan/permission refusals that move to `by_hand`; a timeout or `5xx` must set `plan.github_incomplete = True` and `plan.github_left[name] = "now"` (matching Dependabot in `swerepo/init.py:1664-1667`), never dropping the step as "refused".
  3. **Component & contact boundaries (`--no-security`, email `SECURITY.md`, and `check`):** `_security_settings` currently runs inside `_github_apply` (`swerepo/init.py:1513`). If `SECURITY.md` was written in this run with an email or placeholder contact (`plan.security_contact not in (None, "github")`), `--yes --apply-github` shouldn't turn on `private-vulnerability-reporting` unasked; and if `--no-security` was passed (`"security" not in state.components` and `"security" not in components`), clarify whether `github` still asks about secret scanning / PVR. On the `check` side (`swerepo/check.py:790`), `security.secret-scanning` currently points only to `(Settings → Advanced Security)` and `check` doesn't report `private-vulnerability-reporting` on public repos at all — update `check` so off settings point to `swerepo init --only github` (matching `github.dependabot-alerts` at `check.py:970`).
- **Recommendation:** Mirror Dependabot's gating (`secret_scanning` on or accepted in this run before asking/sending `secret_scanning_push_protection`; never touch `advanced_security`; `403`/`404`/`422` → `by_hand`, `5xx`/timeout → `github_incomplete`); keep `plan.security_contact` respected for PVR; and update `check.py` to suggest `swerepo init --only github` when secret scanning, push protection or (on a public repo using GitHub reporting) PVR is off.
- **Developer response:** **Fix**, as recommended.
  1. Push protection is asked and sent only when secret scanning is on, or was turned on in this run.
  2. SWERepo never sends `advanced_security`. A 403, 404 or 422 goes to "What's left" with GitHub's message; a 5xx or a timeout sets `github_incomplete` and leaves the step for "now", like Dependabot.
  3. Private vulnerability reporting is asked only when the contact is GitHub's reporting (`plan.security_contact == "github"`, or a `SECURITY.md` SWERepo didn't write). Without the `security` component (`--no-security`), none of the three is read or asked. `check` points each one that is off to `swerepo init --only github`, and reports private vulnerability reporting on public repositories whose contact is GitHub's.
- **Reviewer:** Accept *(see `P9-D13` on `--only github` vs `--no-security` and checking `SECURITY.md` on disk)*

#### P9-D05 · should-fix · `CODE_REVIEW.md:83-86, 106-110, 139` (`.seamspec/tests/test_inv_4a53ca43.py:61-66`, `test_inv_7bc9c95a.py:72-78`, `test_inv_b5d32550.py:204, 371`, `test_inv_58e3f45e.py:95, 199, 263`)
**Additional locked-rule impacts across `inv_4a53ca43`, `inv_7bc9c95a`, `inv_b5d32550` and `inv_58e3f45e` that the design should account for before coding**

- **What is wrong:** Beyond the two supersedes already planned (`inv_58e3f45e` and `inv_b5d32550`), four concrete test constraints in `.seamspec/tests/` will fail the build if missed:
  1. **`inv_4a53ca43` (`test_inv_4a53ca43.py:61-66`):** Renders `TemplateStore().latest("agents", "block")` directly using `record.inputs` saved by `swerepo init --yes --code-owner @dev` (without `--protected-branches`). If `agents/block@4` introduces a placeholder for protected-branch wording (e.g. `@@branch_rule@@`), `compute_values()` (`swerepo/init.py:212`) *must* always populate that key even when `--protected-branches` is unset, or `latest.render(record.inputs)` raises `TemplateError` and breaks `inv_4a53ca43`.
  2. **`inv_7bc9c95a` (`test_inv_7bc9c95a.py:72-78, 147-148`):** Every file shipped at `v0.1.0` under `swerepo/templates/` (`ci/job-copilot-review/2.yml`, `ci/workflow/2.yml`, `agents/block/3.md`) is immutable. Because `swerepo/ci.py:4-6` pairs `ci/workflow@N` with sibling `ci/*@N` templates at the same version number `N`, `job-copilot-review@3` requires bumping `ci/workflow` (and its siblings) to `@3`, and `rebuild.py` + `tools/released_snapshot.py` must cover `ci/workflow@3`, `github/ruleset@2`, and `github/ruleset-release@1` before `0.2.0`'s version bump.
  3. **`inv_b5d32550` (`test_inv_b5d32550.py:204, 371`):** Runs `make_plan(root, only=["ci", "github"], hosts=[])` and `init --only ci,github --yes` on a local repo with **no GitHub remote**. Under Change 4 Option A's wording (`"Without a terminal: on only when a sign is found"`), `copilot_review` becomes `False` there and `copilot-review` is omitted unless offline/no-remote behaviour or the replacement test is updated (`P9-D07`).
  4. **`inv_58e3f45e` (`test_inv_58e3f45e.py:95, 199, 263`):** `_setup` has no `"private": True` on `GET repos/acme/app` (so Change 5's public-repo `PUT .../private-vulnerability-reporting` fires on `--yes --apply-github`), and Change 4 Option A adds a terminal question that shifts `input="\n\nn\n"` at line 263 and changes `ruleset.json` at line 199 when fake `gh` has no past PRs.
- **Recommendation:** Keep `inv_09cc1c20`, `inv_1002d669`, `inv_4a53ca43` and `inv_7bc9c95a` passing without supersedes by populating any new `agents/block@4` placeholder in `compute_values()`, adding `@3` workflow templates rather than editing `@2`, and recording Change 4's decision in `.swerepo.toml` on the first run; fold items 3 and 4 into the replacement tests for `inv_b5d32550` and `inv_58e3f45e`.
- **Developer response:** **Fix**, all four folded in.
  1. `compute_values()` fills any new `agents/block@4` placeholder without `--protected-branches`, so `inv_4a53ca43` is unchanged.
  2. New files only: `ci/workflow@3` with its siblings at `@3`, `github/ruleset@2`, `github/ruleset-release@1`, registered in `rebuild.py` and `tools/released_snapshot.py`, so `inv_7bc9c95a` is unchanged.
  3. and 4. go into the two replacement tests. Point 3 is settled by P9-D07's rule for runs that can't read GitHub (Copilot's review stays on, as in 0.1.0), so that case doesn't change.
- **Reviewer:** Accept

#### P9-D06 · should-fix · `CODE_REVIEW.md:53, 59-82, 176-185` (`swerepo/init.py:1095, 1885`, `swerepo/cli.py:317-349, 656-749, 774-798`, `swerepo/reminder.py:115-140`, `swerepo/branches.py:167-185`)
**Seven places outside `branches.py` and `swerepo-ci.yml` still hardcode `default_branch`, lack `--protected-branches` plumbing, or misreport a missing `develop` branch**

- **What is wrong:** `CODE_REVIEW.md:53` notes that `branches.protected_branches` and `branches.integration_branch` are single sources of truth, while lines 80-81 list only `swerepo-ci.yml`'s `push.branches` and `AGENTS.md`. In the current code:
  1. **Other push-triggered workflows:** `security/privacy-workflow@1` (`swerepo/init.py:1095`) and `seamspec/workflow@1` (`swerepo/init.py:1885`) both hardcode `push: branches: [@@default_branch@@]`, so pushes merged to `develop` or `release` won't run the privacy scan or standalone/strict SeamSpec verification unless `@2` templates list all protected branches.
  2. **Runbooks (`docs/agents/prepare-pr.md`):** Alongside `AGENTS.md`, `prepare-pr.md` tells agents which branch to branch from, pass to `swerepo check --base`, and target with a PR.
  3. **Ready PR commands and reminders (`swerepo/cli.py:666-669, 683, 710, 729`, `swerepo/reminder.py:115-121`):** Both `init`'s `_pull_request` and `update`'s `_update_command` pass `default_branch=plan.default_branch` as `--base`, and `reminder.build` warns `"commit on a branch, not on <default_branch>"` only when `branch == default_branch`. With `develop` and `release`, PRs target the **integration branch** (`develop`), and `reminder.build` / `on_branch` should treat *every* protected branch (`main`, `develop`, `release`) as a branch you don't commit feature/update work directly on.
  4. **Integration branch ambiguity (`CODE_REVIEW.md:62`):** *"Asked in a terminal when several are given and it isn't obvious."* Define the exact rule and record `[github] integration_branch` in `.swerepo.toml` (for example: if `--protected-branches` has 1 non-default branch, that branch is the integration branch; if 2+ non-default branches are given, default the terminal prompt to `develop` if present else the first given, and without a terminal take the first given and say so in a plan `NOTE` — or add `--integration-branch` — then persist it so later non-interactive `init`, `update` and `check` runs never re-guess).
  5. **When `develop` doesn't exist yet in git (`swerepo/branches.py:184`):** `branches.base(root, "develop")` currently raises `"origin/develop not found: fetch it, or name the default branch in .swerepo.toml"`, blaming `default_branch` when `develop` itself hasn't been created yet.
  6. **`swerepo update --protected-branches` (`CODE_REVIEW.md:59` vs `swerepo/cli.py:774`):** `update` currently accepts no GitHub configuration flags; adding `--protected-branches` (and `--copilot-review-on-push`) to `update` must pass `asked=True` / `explicit=True` or update `[github]` inputs so unchanged `ruleset*.json`, `repo-settings.json`, workflows, `AGENTS.md` and `prepare-pr.md` rewrite cleanly.
  7. **`COPILOT_NOTE` (`swerepo/cli.py:317-349`, `swerepo/init.py:1492`):** Currently reads only `hub.branch_requests_copilot(live_branch)` and says `"on the default branch"`, whereas `job-copilot-review@3` checks all protected branches.
- **Recommendation:** Thread `protected_branches` and `integration_branch` (persisted in `[github]`) through `swerepo-privacy.yml` (`@2`), `seamspec.yml` (`@2`), `prepare-pr.md`, `_pull_request`, `_update_command`, `reminder.build`, `COPILOT_NOTE`, and `branches.base()`'s error text (telling the person to create/push `develop` first, since SWERepo never creates remote branches).
- **Developer response:** **Fix**, all seven.
  - **Point 4, the rule, without a question:** the first name in `--protected-branches` is the integration branch, and the others are release branches (P9-D08). The first name may be the default branch itself: `main,release` for a team that works on `main`. The default branch is always protected, in `swerepo`. `[github] protected_branches` keeps the order, so no later run guesses.
  - **Point 5:** the error says "origin/develop not found: create and push develop first (SWERepo never creates branches on GitHub)".
  - **Point 6:** `update` takes `--protected-branches` and `--copilot-review-on-push` as asked inputs.
  - **Point 7:** `COPILOT_NOTE` reads the protected branches' rules and names the branch.
  - **Points 1 to 3:** `security/privacy-workflow@2`, `seamspec/workflow@2`, `prepare-pr.md`, the ready commands' `--base` and `reminder.build` follow the protected and integration branches.
- **Reviewer:** Accept *(see `P9-D11` on `default_branch` after position 1, duplicates/`swerepo-setup`, and staged `--only` runs)*

#### P9-D07 · should-fix · `CODE_REVIEW.md:131-141` (`swerepo/github.py:357-367`)
**Change 4's "last 30 pull requests (one paged GET)" isn't one GET in REST, GraphQL drops `[bot]` on `Bot.login`, and offline `init --yes` needs an explicit rule**

- **What is wrong:**
  1. **REST vs GraphQL for past PR reviews (`CODE_REVIEW.md:133`):** GitHub's REST API has no repository-wide PR-reviews endpoint (`GET repos/{r}/pulls/{n}/reviews` is per-PR, so checking 30 PRs takes 1 + 30 = **31 REST GETs**; `GET repos/{r}/pulls/comments` only lists inline diff comments, missing zero-finding Copilot summary reviews!). A **single GraphQL query** (`repository(owner, name) { pullRequests(last: 30) { nodes { reviews(first: 20) { nodes { author { __typename login } } } } } }`) reads all 30 in one request — *with one GraphQL gotcha*: in GraphQL, `Bot.login` is `"copilot-pull-request-reviewer"` (**without** `[bot]`), whereas in REST `user.login` is `"copilot-pull-request-reviewer[bot]"`.
  2. **Admin bonus signal:** When the logged-in `gh` user has admin access on the repo, `GET repos/{r}/copilot/code-review/settings` is a documented single-GET endpoint (non-admins get `403`/`404`, which simply falls back to org rules + GraphQL past reviews).
  3. **Offline / no-GitHub-remote runs (`hub is None`, `CODE_REVIEW.md:139`):** Distinguish *"GitHub was read and showed no sign of Copilot"* from *"GitHub couldn't be read at all (`no GitHub repository yet`, or `gh` logged out)"*:
     - In a terminal with `hub is None`, still ask `"Does your GitHub account or organisation have Copilot code review? [y/N]"` and record the answer.
     - Without a terminal (`--yes`) and `hub is None`, decide explicitly whether `copilot_review` defaults to `false` (safest for users without Copilot, requiring `inv_b5d32550`'s supersede test to pass `--copilot-review` on remote-less repos) or stays unrecorded/`true` until `init --only github` first reaches GitHub.
- **Recommendation:** Use one read-only GraphQL query for the last 30 PRs' reviews (matching `__typename == "Bot"` and `login == "copilot-pull-request-reviewer"`) alongside the active rules check (`ruleset_source_type == "Organization"`), keep the choice recorded in `[github] copilot_review` once answered or detected so reruns never flip or re-prompt, and spell out the `hub is None` + `--yes` rule for `inv_b5d32550`.
- **Developer response:** **Fix.**
  1. One GraphQL query for the last 30 pull requests' reviews, matching `__typename == "Bot"` and `login == "copilot-pull-request-reviewer"`.
  2. The admin endpoint, checked today as an admin on both: `GET repos/{r}/copilot/code-review/settings` answers 200 with Copilot's settings on this organisation's repository, and 404 on the owner's user-owned trial repository. A 200 counts as a sign; anything else is no sign, never a "no".
  3. **When GitHub can't be read** (no remote yet, `gh` logged out): Copilot's review stays on, as in 0.1.0. The plan says "couldn't read GitHub: Copilot's review on; `--no-copilot-review` if your account doesn't have Copilot code review", and a terminal still asks, defaulting to Y.
  4. The answer or the detected value is recorded in `[github] copilot_review`, so later runs neither ask again nor flip.
- **Reviewer:** Accept *(see `P9-D12` on failed GraphQL reads vs "no sign", and recording when GitHub wasn't read)*

#### P9-D08 · should-fix · `CODE_REVIEW.md:66-79` (`swerepo/github.py:67-120, 267-278, 477-489`, `swerepo/standard.py:30-35`, `swerepo/check.py:848-928`)
**Option B (`swerepo-release`) needs `["merge"]` only on release branches, branch-role classification, overlap checks, and multi-ruleset support in `github.py` / `check.py`**

- **What is wrong:**
  1. **`allowed_merge_methods` on `swerepo-release` must be `["merge"]` only (never `["merge", "squash"]`):** `CODE_REVIEW.md:71, 73` says *"merge commits into `release`"* — make sure `ruleset-release.json` sets `"allowed_merge_methods": ["merge"]` (without `"squash"`), while keeping every other protection rule (`deletion`, `non_fast_forward`, `pull_request` approvals/stale-dismissal/CODEOWNERS/thread-resolution, `ci-ok` + `extra_checks`, `copilot_code_review`). If someone ever squash-merged `develop → release`, `release` would get a new commit SHA outside `develop`'s ancestry, causing git merge conflicts across already-released commits on the next `develop → release` PR. (Note: `_repo_settings_v2` in `swerepo/github.py:99-112` already supports `merge_methods = ("squash", "merge")` without needing a `repo-settings@3` builder!)
  2. **Which names in `--protected-branches` go into `swerepo` vs `swerepo-release`:** How are branch names partitioned if a team uses `--protected-branches develop,prod` or `--protected-branches staging,release`? Don't rely silently on the literal string `"release"` alone: define a clear rule (for example: integration branch + default branch go into `swerepo`; remaining branches in `--protected-branches` — or `--release-branches` / `[github] release_branches`, defaulting to branches after the integration branch when 2+ are given, or names matching `release*` / `prod*` confirmed in the plan — go into `swerepo-release`).
  3. **`not_applicable`, `find_ruleset`, disjoint branch sets, and `standard.GITHUB_FILES`:**
     - `not_applicable` (`swerepo/github.py:267`) must require `name == "swerepo"` for `ruleset.json` and `name == "swerepo-release"` for `ruleset-release.json`.
     - If a user edits both JSON files so any branch ref matches **both** rulesets while one allows `["squash"]` and the other `["merge"]`, GitHub intersects `allowed_merge_methods` to `[]` and blocks all merges — `check` and `init` should refuse overlapping target branches with an empty merge-method intersection.
     - Only write/expect `.github/swerepo/ruleset-release.json` when at least one release branch is configured (so single-branch `0.1.0` repos don't gain a second unused ruleset file); if a repo later drops its release branch, `update` and `check` should keep the file (`SWEREPO-SPEC.md:626`) and note that `ruleset-release.json` and any live `"swerepo-release"` ruleset on GitHub can be removed by hand.
- **Recommendation:** Set `allowed_merge_methods: ["merge"]` on `swerepo-release` (with full rule parity otherwise), record the integration vs release branch partition explicitly in `[github]`, generalize `find_ruleset(name)` / `apply_ruleset` / `_github_live` / `reminder.GITHUB_NAMES` over `("swerepo", "swerepo-release")` when release branches are configured, and reject overlapping target branches with disjoint merge methods.
- **Developer response:** **Fix**, as recommended.
  1. `swerepo-release` allows `["merge"]` only; every other rule is the same as in `swerepo`.
  2. The partition is P9-D06 point 4's rule: the first name, with the default branch, in `swerepo`; the rest in `swerepo-release`. No guessing from names such as `release*`.
  3. `not_applicable` checks each file's own name. `find_ruleset`, `apply_ruleset`, `_github_live` and `reminder.GITHUB_NAMES` cover both names. `ruleset-release.json` is written only when there is a release branch; if one is dropped later, the file is kept and named as removable by hand. `check` and `init` refuse branch lists that overlap between the two files.
- **Reviewer:** Accept

#### P9-D09 · suggestion · `CODE_REVIEW.md:116-123` (`swerepo/init.py:1331-1369`, `swerepo/check.py:920-928`)
**Specify how `swerepo update` upgrades an untouched `ruleset@1` (`review_on_push: false`) in `team` mode, and keep `github.copilot-on-push` separate from `github.ruleset` drift**

- **What is wrong:**
  1. **`ruleset@1` → `ruleset@2` during `swerepo update`:** In `0.1.0`, every `ruleset.json` (`github/ruleset@1`) wrote `"review_on_push": false`, even in `team` mode (`ADR-20261203-5e26:23`). When an existing `0.1.0` `team` repository runs `swerepo update`, `ruleset.json` already exists on disk (`not` "first written"). If `update` treated the untouched `ruleset@1` file as having already chosen `review_on_push: false`, existing `team` repositories upgrading to `0.2.0` wouldn't get the new `team` default (`true`) or adopt an org's live `review_on_push: true`.
  2. **Avoiding duplicate findings in `check`:** `github.ruleset_differences` (`swerepo/github.py:628-629`) *already* reports `copilot_code_review.review_on_push` as blocking drift on `github.ruleset` whenever GitHub's `"swerepo"` ruleset differs from `ruleset.json`. A separate `github.copilot-on-push` warning is only needed when `"swerepo"` matches `ruleset.json` (`review_on_push: false`) while *another* active ruleset (for example an organisation ruleset) turns `review_on_push: true` on a protected branch.
- **Recommendation:** When `record.template == "github/ruleset@1"` and the file is unchanged (`record.written == record.rendered`), compute `ruleset@2`'s `review_on_push` from steps 1–3 (flag → live integration-branch rules → mode: `true` in `team`, `false` in `solo`), while preserving a person's edited `ruleset.json` via three-way merge; and emit `github.copilot-on-push` (non-blocking) only when an external/organisation ruleset overrides the committed `review_on_push` value.
- **Developer response:** **Fix**, as recommended.
  - An unchanged `ruleset@1` file is rebuilt with `ruleset@2`'s order (the flag, then the live rules, then the mode), so `team` repositories get `true` on `update`. An edited file goes through the three-way merge.
  - `github.copilot-on-push` only when another ruleset (an organisation's) asks for every push while the file says false. A difference in SWERepo's own ruleset stays `github.ruleset` drift.
- **Reviewer:** Accept

#### P9-D10 · suggestion · `docs/adr/ADR-20261203-5e26-v0-2-is-phase-9-and-the-changes-first-planned-as-0-1-1-phase.md:8, 57-60` (`SWEREPO-SPEC.md:577`)
**Include `SWEREPO-SPEC.md` §14 in `ADR-20261203-5e26`'s pointer list and link the Phase 9 design ADR**

- **What is wrong:** `ADR-20261203-5e26` line 58 lists the spec pointers moving from `v0.2` to `v0.3` as `§11, §12, §19.4, §19.8 and §19.10`, missing `§14` (`SWEREPO-SPEC.md:577`: *"SeamSpec's OpenSpec importer stays planned for v0.2, Phase 12"*). Also remember to write the Phase 9 design ADR covering Changes 1–5's concrete choices (`ADR-20261124-2452:33`) and flip `ADR-20261203-5e26` from `PROPOSED` to `ACCEPTED` (`swerepo adr index`) when the design settles.
- **Recommendation:** Add `§14` to `ADR-20261203-5e26:58` (and update `SWEREPO-SPEC.md:577` alongside `§11, §12, §19, §20` in the build).
- **Developer response:** **Fix.** §14 is added to the ADR's list now. The Phase 9 design ADR, recording changes 1 to 5 as settled here, is written in the build, and ADR-20261203-5e26 becomes ACCEPTED when this review closes.
- **Reviewer:** Accept

---

#### Answers to the developer's questions

1. **Change 1 — is option B (two rulesets) the right way, or does GitHub support per-branch merge methods in one ruleset?**
   Option B is the only way GitHub Rulesets support it. A ruleset's `conditions.ref_name` applies to the entire ruleset and its `rules` list takes at most one `pull_request` rule, so one ruleset cannot give `develop` `["squash"]` and `release` `["merge"]`. Nor can a second ruleset *widen* a branch's merge methods, because GitHub layers multiple matching rulesets by **intersection (most restrictive wins)** across repository merge settings and all active rulesets. Enable both squash and merge commits in `repo-settings.json`, put `["squash"]` in `swerepo`, and put `["merge"]` (only `"merge"`, never `"squash"`; see `P9-D08`) in `swerepo-release`, keeping their `ref_name.include` sets disjoint.

2. **Change 2 — reading the rules of every protected branch (from a static list in the workflow) instead of the PR's base: any bypass that the base-only read prevented?**
   None. Reading every protected branch from a static `PROTECTED` list rendered into `swerepo-ci.yml` and taking the strictest rule (`review_on_push: true` > `review_on_push: false` > no rule) preserves `ADR-20261126-c228`'s retargeting defence (`pull_request.base` is still never read, so opening against an unprotected branch and retargeting to `develop` or `release` without pushing cannot skip a wait). Editing `PROTECTED` inside a PR touches `/.github/workflows/swerepo-ci.yml`, which is guarded by `CODEOWNERS` + peer approval in `team` mode and `check --base`'s workflow-ADR rule, and re-running an older workflow run only posts `ci-ok` on that older commit SHA, never on the PR's current head SHA. Just ensure the loop fails closed if *any* branch read errors (except private GitHub Free's exact `403`; `P9-D03`).

3. **Change 4 — is any read-only API able to tell whether Copilot code review is available for a repository, for a non-admin?**
   No reliable non-admin API exists. GitHub's `GET /repos/{owner}/{repo}/copilot/code-review/settings` endpoint requires repository **admin** permissions (`Administration: read`; non-admins get `403`/`404`), and organisation/user Copilot seat endpoints require org owner / billing access (plus eligibility also depends on the PR author's Copilot seat). GraphQL `suggestedActors` reflects assignable actors rather than guaranteed PR code-review eligibility. Your two non-admin signals (an active `Organization` `copilot_code_review` rule, or a past review by Copilot on recent PRs) are the right ones — just fetch the last 30 PRs' reviews with **one GraphQL query** (`Bot.login == "copilot-pull-request-reviewer"`, without `[bot]`) rather than REST, since REST has no single repo-wide PR-reviews endpoint (`P9-D07`), and optionally check `copilot/code-review/settings` when `permissions.admin` is `true`.

4. **Locked rules (`inv_58e3f45e`, `inv_b5d32550`, `inv_09cc1c20`, `inv_1002d669`, and others) — anything this design would break without saying so?**
   - **`inv_09cc1c20` and `inv_1002d669`:** Neither breaks if `ci/workflow@3` preserves `ci-ok`'s header/indentation (`test_inv_09cc1c20.py` runs `only=["ci"]` without `github`) and Change 4 writes nothing on `--dry-run` and records `copilot_review` on the first `init --yes` so the second says `"Nothing to do."`.
   - **`inv_58e3f45e` (already superseded, 3 extra test impacts to include):** (a) applying only the ready-branch subset of `ref_name.include` differs from `_committed(root, "ruleset.json")` while branches wait (`P9-D01`); (b) Change 4 Option A adds a 3rd terminal prompt (`input="\n\nn\n"` at `test_inv_58e3f45e.py:263`) and changes `ruleset.json` under `--yes` when fake `gh` has no past PRs; and (c) `_setup` omits `"private": True` (`test_inv_58e3f45e.py:95`), so Change 5's public-repo `PUT .../private-vulnerability-reporting` fires on `--yes --apply-github`, and `secret_scanning` → `secret_scanning_push_protection` needs the same ordering assertions as Dependabot (`P9-D04`).
   - **`inv_b5d32550` (already superseded, 2 extra test impacts to include):** (a) `test_inv_b5d32550.py:204, 371` runs `init --only ci,github --yes` on a repo with **no GitHub remote**, where `"on only when a sign is found"` would omit `copilot-review` unless `--copilot-review` is passed or offline defaults stay `true` (`P9-D07`); and (b) `test_inv_b5d32550.py`'s `env:` and fake-`gh` allowlists must allow `HEAD_SHA` and the timeout-only `gh api graphql` `reviewRequests` check (`P9-D02`, `P9-D03`).
   - **Outside those four (`P9-D05`):** Watch **`inv_4a53ca43`** (`compute_values()` must always populate any new `agents/block@4` placeholder even without `--protected-branches`) and **`inv_7bc9c95a`** (bump `ci/workflow` and siblings to `@3`, and register `ci/workflow@3`, `github/ruleset@2` and `github/ruleset-release@1` in `rebuild.py` and `tools/released_snapshot.py`).

5. **With `main` as the default branch and `develop` beside it: how should `main` be treated, and should Change 2 count `main`'s rules when no PR targets it?**
   - **How to protect `main`:** Keep `main` (`~DEFAULT_BRANCH`) in `swerepo` (**squash only**), protected once `swerepo-ci.yml` reaches it. Because `main` is GitHub's default branch, `gh pr create` without `--base` targets `main` by default; leaving `main` unprotected would let an accidental PR or direct push land on `main` without checks. (Teams that periodically back-merge `release → main` can move `~DEFAULT_BRANCH` into `ruleset-release.json`, since settings are code.) **Crucial adjustment for dormant `main`:** in a company flow where all work goes `feature → develop → release` and *nothing ever merges into `main`*, `swerepo-ci.yml` may never reach `main`. Once the integration branch (`develop`) is protected on GitHub, `swerepo check` should report an unready default branch (`main` still missing `swerepo-ci.yml`) as a **non-blocking warning** (`blocking=False`), not a permanent `✗` failure (`P9-D01`).
   - **Should Change 2 count `main`'s rules?** **Yes — keep `main` in `PROTECTED`.** Organisation-level rulesets frequently target `~DEFAULT_BRANCH`; including `main` ensures CI honours an org's `~DEFAULT_BRANCH` `copilot_code_review` rule even if the org ruleset forgot `refs/heads/develop`, while if `main` is dormant and has *no* rules of its own, taking the strictest rule across `PROTECTED` makes `main`'s empty rule list a harmless no-op.

6. **Recommendation for the owner on Change 1: Option A or Option B?**
   **Recommend Option B (two rulesets: `swerepo` with `["squash"]` for the default and integration branches, and `swerepo-release` with `["merge"]` for release branches).**
   - *Why:* Option A (`["squash", "merge"]` everywhere) leaves both failure modes open in GitHub's UI: GitHub remembers each user's last merge method, so after merging `develop → release` with a merge commit, the next feature PR into `develop` defaults the button to "Create a merge commit" and lands unsquashed commits onto `develop`; conversely, someone who squash-merges `develop → release` creates a divergent commit SHA on `release` that breaks git's merge base with `develop` and causes conflicts on the next release PR. Option B enforces the exact merge method each branch's flow requires on the server, and since `inv_58e3f45e` already needs a supersede for Change 5, adding `swerepo-release` (written only when release branches are configured) costs no extra supersede round.

7. **Recommendation for the owner on Change 4: Option A, Option B, or Option C?**
   **Recommend Option A (ask in a terminal with the detected evidence as the default; without a terminal, follow the evidence when GitHub was read and state it in the plan), with `P9-D02` and `P9-D07`'s fixes.**
   - *Why:* Option C keeps `0.1.0`'s 20-minute `ci-ok` timeout trap for every user without Copilot who misses `--no-copilot-review`. Option B (detect only, never ask) creates the mirror-image silent failure on every *brand-new* repository (0 pull requests, no org ruleset) owned by someone who *does* have Copilot, turning Copilot review off with no prompt. Option A asks at most one yes/no question in an interactive `init` (skipped when `--copilot-review`/`--no-copilot-review` is given or already recorded in `.swerepo.toml`), defaulting to `Y` when an org rule, past review or admin setting proves Copilot is there and `N` with *"say yes if your account has Copilot code review"* otherwise — preventing the 20-minute trap while letting new repositories with Copilot turn it on in one keystroke.

#### Verdict

Not ready to code until the three blockers (`P9-D01` ready-subset vs settings-as-code/`refs/heads/`, `P9-D02` GraphQL `reviewRequests` instead of REST `requested_reviewers`, and `P9-D03` `HEAD_SHA` + multi-branch fail-closed rules) and the `P9-D04`–`P9-D08` design details are folded in; with those settled and **Option B** (Change 1) and **Option A** (Change 4) adopted, the `0.2.0` design is cohesive and ready to build.

---

### Reviewer findings (design round 2)

#### P9-D11 · should-fix · `CODE_REVIEW.md:304, 339-340` (`swerepo/branches.py`, `swerepo/github.py`, `swerepo/cli.py`)
**`--protected-branches` positional rule needs explicit handling for `default_branch` outside position 1, `"~DEFAULT_BRANCH"` deduplication/overlap, duplicates/`swerepo-setup`, and staged `--only` runs**

- **What is wrong:** `P9-D06` point 4 and `P9-D08` point 2 settle a crisp positional rule (*first name = integration branch, remaining names = release branches; default branch always protected in `swerepo`*), which works cleanly for `develop,release`, `main,release` and `develop`. Three boundary cases need explicit rules in the build:
  1. **`default_branch` listed after position 1 (e.g. `--protected-branches develop,main` in GitFlow) and `"~DEFAULT_BRANCH"` matching:**
     - When `first == default_branch` (`main,release`), `ruleset.json` must emit `["~DEFAULT_BRANCH"]` once, not `["~DEFAULT_BRANCH", "refs/heads/main"]`.
     - When `default_branch` is listed among the release branches (`develop,main`, where a GitFlow team squash-merges into `develop` and merge-commits `develop → main`), keeping `"~DEFAULT_BRANCH"` in `ruleset.json` (`["squash"]`) while *also* putting `"refs/heads/main"` in `ruleset-release.json` (`["merge"]`) targets `main` in both rulesets (`["squash"] ∩ ["merge"] = []`, blocking every merge into `main`), and a plain string comparison won't notice that `"~DEFAULT_BRANCH"` and `"refs/heads/main"` are the same branch.
  2. **Duplicates and `swerepo-setup`:** `--protected-branches develop,release,develop` would place `develop` in both `swerepo` and `swerepo-release`, and `--protected-branches swerepo-setup` collides with `branches.SETUP_BRANCH`.
  3. **Staged runs without `github` in `--only`:** On the staged team path (`SWEREPO-SPEC.md:468-472`), a team runs `swerepo init --only docs,agents --protected-branches develop,release` first, then `--only ci,security`, then `--only github`. Unlike `--editors` (which requires `agents`) or `--projects` (which requires `ci`), `--protected-branches` drives `swerepo-setup`'s base branch and `agents` / `ci` / `security` / `seamspec` renders, so refusing it when `github` isn't in `--only` would break staged setup.
- **Recommendation:** (1) Resolve `"~DEFAULT_BRANCH"` to `default_branch` both when deduplicating `ruleset.json`'s `include` (`main,release` → `["~DEFAULT_BRANCH"]`) and when checking overlap between `ruleset.json` and `ruleset-release.json`, and either support `develop,main` by moving `"~DEFAULT_BRANCH"` to `ruleset-release.json` when `default_branch` is named in `protected_branches[1:]` or reject `default_branch` after position 1 with a clear `UsageError` (exit 2); (2) reject duplicate names, empty entries, and `swerepo-setup` as `UsageError` (exit 2); and (3) accept and persist `--protected-branches` in `[github] protected_branches` on any `init` or `update` run regardless of `--only`.
- **Developer response:** **Fix**, all three.
  1. `~DEFAULT_BRANCH` and `refs/heads/<default>` count as the same branch, both when writing `include` (`main,release` gives `["~DEFAULT_BRANCH"]` once) and in the overlap check. **The default branch after position 1 is supported** (GitFlow's `develop,main`): it moves to `ruleset-release.json` (merge commits), and `ruleset.json` holds only the integration branch. The plan says so.
  2. Duplicate names, empty entries and `swerepo-setup` are refused with exit 2.
  3. `--protected-branches` is accepted on any `init` or `update` run, whatever `--only` says, and recorded in `[github] protected_branches`, since it shapes `agents`, `ci`, `security` and `seamspec` too.
- **Reviewer:** Accept

#### P9-D12 · should-fix · `CODE_REVIEW.md:321-324` (`swerepo/github.py:312-322`, `swerepo/init.py:1164-1200`)
**Treat failed GraphQL / API reads while `gh` is connected as "couldn't read GitHub" (Copilot stays on), never as "no sign found", and don't freeze an offline guess before `github` runs**

- **What is wrong:** `P9-D07` point 3 keeps `copilot_review = True` when GitHub can't be read (`no remote yet`, `gh` logged out), and point 4 records the detected value in `[github] copilot_review` so later runs don't flip:
  1. **`GitHub.connect()` succeeds locally (`git remote` + `gh auth status`) even when API calls fail:** If the GraphQL `pullRequests(last: 30)` query fails (offline network, `5xx`, rate limit, or a test fake `gh` like `test_inv_58e3f45e.py:105` whose canned `graphql` response has no `pullRequests` field) and neither an active `Organization` rule nor a `200` from `copilot/code-review/settings` already proved Copilot is available, treating that GraphQL error as *"no sign found"* would silently flip `copilot_review` to `False` and record `copilot_review = false` in `.swerepo.toml` under `--yes`.
  2. **Pre-existing repository ruleset:** On an established user-owned repository (`copilot/code-review/settings` → `404`, no `Organization` rulesets) that has 0 PRs (or >30 non-Copilot bot PRs) yet *already* has an active repository ruleset (`ruleset_source_type == "Repository"`, before SWERepo wrote `ruleset.json`) requesting `copilot_code_review`, counting that active rule when `ruleset.json` doesn't exist yet avoids turning off Copilot where the owner already enabled it.
  3. **Recording on staged/offline runs:** If `swerepo init --only docs --yes` runs offline (`hub is None`) and records `[github] copilot_review = true`, then a later `swerepo init --only github` online in a terminal sees `copilot_review` already recorded and skips detection and the prompt.
- **Recommendation:** Make Copilot detection three-valued (`True` on any positive sign — active `copilot_code_review` rule when `ruleset.json` isn't SWERepo's yet, `200` on `copilot/code-review/settings`, or Copilot in the last 30 PRs' reviews; `False` only when the GraphQL `pullRequests` query returned a valid `nodes` list and no sign was found; `None` — "couldn't read GitHub", keeping `copilot_review = True` with Point 3's note and `Y` default — when `hub is None` or GraphQL errored without a positive sign), and record `[github] copilot_review` only when the `github` component is part of the run.
- **Developer response:** **Fix**, as recommended: detection has three answers.
  - **Yes:** any positive sign: an active `copilot_code_review` rule while `ruleset.json` isn't SWERepo's yet (an organisation's or the repository's own), a 200 from `copilot/code-review/settings`, or Copilot among the last 30 pull requests' reviewers.
  - **No:** only when the GraphQL query returned a valid `nodes` list with no sign, and nothing else showed one.
  - **Couldn't tell:** no `GitHub` (`hub is None`), or a failed read without a positive sign. Copilot's review stays on (P9-D07 point 3), with the note, and a terminal asks with Y as the default.
  - **Recording:** `[github] copilot_review` is recorded only from a flag, a terminal answer, or a yes/no read from GitHub, and only on a run that includes `github`. "Couldn't tell" isn't recorded, so the next run that reaches GitHub detects and asks again.
- **Reviewer:** Accept (including deviation 1: once `ruleset.json` exists, the committed file decides)

#### P9-D13 · should-fix · `CODE_REVIEW.md:275` (`swerepo/init.py:1080-1088, 1534-1568`, `swerepo/check.py:780-845`)
**`P9-D04` point 3 must allow `swerepo init --only github` to apply security settings, and inspect on-disk `SECURITY.md` rather than assuming every `SECURITY.md` not written in this run uses GitHub reporting**

- **What is wrong:** Two small mismatches inside `P9-D04` point 3 (`CODE_REVIEW.md:275`):
  1. **`--only github` vs `--no-security`:** Line 275 says *"Without the `security` component (`--no-security`), none of the three is read or asked"* and immediately says *"`check` points each one that is off to `swerepo init --only github`"*. In `swerepo init --only github`, `plan.components` is `["github"]` (`"security"` is not in `plan.components`!). If the gate checks `"security" in plan.components`, then running `swerepo init --only github` will skip all three security settings.
  2. **`SECURITY.md` contact across runs and on existing repositories:** Because `SECURITY.md` is an unrecorded starter file (`swerepo/init.py:12, 1081`), `plan.security_contact` is set only in the single run that creates `SECURITY.md` and is `None` on every later run (including `swerepo init --only github`). Conversely, an existing `SECURITY.md` (or one SWERepo created in an earlier run with an email address or placeholder) may direct vulnerability reports to an email address or external tracker rather than GitHub Advisories — turning on Private Vulnerability Reporting there opens an unmonitored `"Report a vulnerability"` inbox on GitHub, and contradicts line 275's last clause (*"reports private vulnerability reporting on public repositories whose contact is GitHub's"*).
- **Recommendation:** Gate reading/asking the three security API settings on `security` not being opted out (`"security" not in skip` and `(state is None or "security" in state.components)`), so `swerepo init --only github` applies them while `--no-security` skips them; and when `plan.security_contact is None`, inspect `SECURITY.md` on disk (if present) so both `init` and `check` treat the contact as GitHub's only when `SECURITY.md` points to GitHub's private vulnerability reporting (`Report a vulnerability` or `/security/advisories`, or when no `SECURITY.md` exists yet and `security` isn't using another contact).
- **Developer response:** **Fix**, both points.
  1. The gate is "`security` not opted out": `"security" not in skip`, and `security` in the recorded components when there is a `.swerepo.toml`. So `swerepo init --only github` reads and asks the three settings, and `--no-security` skips them.
  2. When `plan.security_contact` is `None`, `init` and `check` read `SECURITY.md` on disk. The contact is GitHub's only when the file points to GitHub's private vulnerability reporting (the text SWERepo's `security/policy` writes for it, or a link to `/security/advisories`), or when no `SECURITY.md` exists. An email address, a placeholder or another tracker means private vulnerability reporting is neither asked nor reported as off.
- **Reviewer:** Accept (see P9-F04 on `_security_on`'s `--only` edge cases)

#### Verdict (round 2)

Ready to build once `P9-D11`–`P9-D13` (`--protected-branches` boundary/staged rules, three-valued Copilot detection when GraphQL can't be read, and `--only github` + on-disk `SECURITY.md` contact checks) are folded into the implementation.

---

### Developer summary (implementation)

**Developer:** Claude · **Branch:** `phase-9/design`, in the worktree `.claude/worktrees/v0.2-design` (working tree, not committed yet: the commit hook needs `seamspec init` in this worktree, and the owner's go-ahead)

Read the change as `git diff main` plus the untracked files listed under **New files**.

#### Scope

The design as accepted in rounds 1 and 2 (P9-D01 to P9-D13), recorded in ADR-20261203-5e26 (the release plan) and ADR-20261203-f409 (the design, decisions 1 to 8). Both ADRs are PROPOSED until this review closes.

- **Branch roles** (`swerepo/branches.py`):
  - `roles()` (line 115): the first protected name is the integration branch, the rest are release branches; the default branch goes to `squash`, unless it is named after the first (GitFlow's `develop,main`), when it goes to `merge` (P9-D11 point 1);
  - `protected_problem()` (line 129): empty list, empty names, names that aren't plain, `swerepo-setup` and duplicates are refused (P9-D11 point 2);
  - `wording()` (line 145): the agents' words, unchanged without protected branches;
  - `base(..., named=True)` (line 241): a named integration branch missing on GitHub stops with "create and push it first".
- **Two rulesets** (`swerepo/github.py`):
  - `github/ruleset@2` (`_ruleset_v2`, line 158): squash only, `review_on_push` from the settings, `include` from `squash_refs`; equal to `@1` without protected branches or Copilot on every push;
  - `github/ruleset-release@1` (`_ruleset_release_v1`, line 169): `swerepo-release`, merge commits only, `include` from `merge_refs`, every other rule the same;
  - `overlap()` (line 362): `~DEFAULT_BRANCH` and `refs/heads/<default>` count as one branch (P9-D11 point 1);
  - `readiness()` (line 681) and `narrowed()` (line 97): the ready refs per ruleset, read per branch with `?ref=` (P9-D01, P9-D08).
- **Planning and applying** (`swerepo/init.py`):
  - `_settings_files()` (line 1417): writes `ruleset-release.json` when there are release branches; keeps one whose branches are no longer named, with a note; refuses to apply one that overlaps `ruleset.json`;
  - `_ruleset_apply()` (line 1572): a ruleset waits while none of its branches is ready, and is planned narrowed to the ready ones; branches still waiting are notes;
  - `_github_apply()` (line 1614): both ruleset kinds, the Copilot evidence over every protected branch, then `_security_settings()` (line 1708);
  - `apply_github()` (line 1806) and `_apply_security()` (line 1861): the writes, in order; a 403, 404 or 422 becomes a step by hand, a 5xx or no answer keeps the GitHub step.
- **Copilot** (`swerepo/init.py` lines 1195 to 1260, `swerepo/github.py` lines 447 to 520, `swerepo/cli.py` `_ask_github`, line 236):
  - `_detect_copilot()`: yes, no or couldn't tell (P9-D07, P9-D12);
  - `_review_on_push()`: flag, record, live rules, mode (change 3);
  - the terminal question "Copilot reviews pull requests here?", with the evidence as the default.
- **CI** (`swerepo/ci.py`, `swerepo/templates/ci/*/3.yml`):
  - `ci/workflow@3`: `push: branches: [<default>, <protected>…]`; its fragments copied to `@3` unchanged, except `job-copilot-review@3`;
  - `job-copilot-review@3`: `HEAD_SHA` (checked as lowercase hexadecimal) and `PROTECTED` in `env:`; `set -f`; the rules of the default branch and each protected branch read once each, any failed read failing but GitHub Free's exact 403; reviews filtered to Copilot's, never `PENDING`, and to `commit_id == HEAD_SHA` when any rule has `review_on_push`; after the 40th try, one GraphQL `reviewRequests` read choosing between two messages (P9-D02, P9-D03).
- **Other workflows and instructions:** `security/privacy-workflow@2` and `seamspec/workflow@2` (push branches); `agents/block@4` (rule 2) and `agents/prepare-pr@4` (the base branch).
- **`check`** (`swerepo/check.py`):
  - `_github_live()` (line 937) adds `github.ruleset-release`; the committed ruleset is narrowed to the ready refs before comparing (`_ruleset_ready`, line 1002);
  - branches still waiting are warnings (`github.ruleset.waiting`, `github.ruleset-release.waiting`; `_ruleset_waits`, line 1027);
  - new: `security.private-reporting` (line 799) and `github.copilot-on-push` (line 900); `_secret_scanning` (line 775) now points to `swerepo init --only github`.
- **State and rebuilds:** `[github] protected_branches` and `copilot_review_on_push` (`swerepo/state.py`); `rebuild.py` records `squash_refs`, `merge_refs`, `review_on_push` and the workflow's `protected`, each defaulting when missing, so older records rebuild as they were.
- **Flags** (`swerepo/cli.py`): `--protected-branches` (`_parse_protected`, line 221) and `--copilot-review-on-push/--no-copilot-review-on-push` on `init` and `update`; the ready commands and the reminder use the integration branch.
- **Docs:** `SWEREPO-SPEC.md` 0.23 (§6.1, §6.2, §6.4, §6.6, §7, §12, §19.7, §20, Appendix A), README, CHANGELOG `[Unreleased]`, `docs/PROGRESS.md`, `docs/progress/20261204-phase-9-build.md`. The version moves to `0.2.0.dev0` (`uv.lock` updated).

**New files:**
- `swerepo/templates/ci/{workflow,job-copilot-review,job-governance,job-project,lint,lint-gradual}/3.yml`;
- `swerepo/templates/security/privacy-workflow/2.yml`, `swerepo/templates/seamspec/workflow/2.yml`;
- `swerepo/templates/agents/block/4.md`, `swerepo/templates/agents/prepare-pr/4.md`;
- `tests/test_protected_branches.py`;
- `docs/adr/ADR-20261203-5e26-…md`, `docs/adr/ADR-20261203-f409-…md`, `docs/progress/20261204-phase-9-build.md`;
- the SeamSpec proposals below (`.seamspec/invariants/`, `.seamspec/proposed/`).

#### Where the build differs from the design

1. **Copilot detection runs only before `ruleset.json` exists** (decision 7). P9-D12's developer response said "couldn't tell" is not recorded and is asked again on the next run that reaches GitHub. That holds only until `ruleset.json` is written: from then on the committed file decides whether Copilot's review is on, as since P5-F10, and no detection runs. A first run that couldn't tell writes the ruleset with Copilot's review on.
2. **`job-copilot-review@3`'s messages** keep `@2`'s wording where nothing changed (the warning names the branches; `gh pr edit <number> --add-reviewer @copilot` stays on one line). Only the message after the wait is new.
3. **Secret scanning and push protection are offered on private repositories too**, whenever GitHub shows them off (only an admin is shown them). GitHub may refuse them there without Advanced Security: that refusal becomes a step by hand. Private vulnerability reporting stays public-only.
4. **The version** moves to `0.2.0.dev0` in this change, since 0.1.1 is folded into 0.2.0.

#### Tests and checks

- **New tests:** `tests/test_protected_branches.py`, 44 tests, with its own fake `gh` answering per `?ref=`: roles, refused names, wording, both builders and their rebuilds, `overlap`, `init` with protected branches (files, push branches, `PROTECTED`, the agents' words, the record, a second run with nothing to do), review on push (mode, flag, adopted from live rules), readiness narrowing and the release ruleset, an overlapping release file never applied, a dropped release branch keeping its file, recording whatever `--only` says, a missing integration branch, Copilot detection (five GitHub answers; organisation rule; admin settings read), and the three security settings (order, bodies, push protection only after scanning, refusals, the SECURITY.md contact, `--no-security`).
- **Older tests updated where behaviour changed on purpose:**
  - an extra answer for the Copilot question (`test_init.py`, `test_check_gaps.py`, `test_copilot_wait.py`, `test_dogfooding.py`, `test_github.py`);
  - the newest template versions (`test_init_ci.py`, `test_dogfooding.py`; "version 1 only" template folders in `test_github.py` and `test_seamspec.py`);
  - the job's new `env:` values in `test_copilot_wait.py`'s map; GraphQL calls skipped where a helper expected a REST path;
  - the security settings now offered as GitHub changes, not steps by hand (`test_trial_fixes.py`); the reminder's reworded GitHub step (`test_setup_flow.py`).
- **Results:**
  - `uv run pytest`: 1217 passed;
  - ruff check and format clean; `swerepo privacy` clean;
  - zizmor 1.32.0 clean on a rendered `ci/workflow@3` with `develop,release` and Copilot on every push;
  - `swerepo check --base main`: no `✗` beyond warnings (the two SeamSpec proposals waiting, and `seamspec doctor`'s note on critical rules, which predates this change).
- **Locked rules:** 28 of 30 pass. `inv_58e3f45e` and `inv_b5d32550` fail as planned: the new terminal question shifts the first's typed answers, and the second refuses the job's new `HEAD_SHA` and `PROTECTED` as unknown values.
- **SeamSpec proposals, waiting for the owner** (strengthened once after SeamSpec's reviewer):
  - `inv_ebe83d45` replaces `inv_58e3f45e`: every check kept, plus the release ruleset (partial and full readiness through `init` and `update`, created or updated in place, a terminal yes and no) and the security settings (order and bodies; each setting's own conditions: scanning already on, a private repository, another SECURITY.md contact, no security component). 22 tests;
  - `inv_e2e894f0` replaces `inv_b5d32550`: every check kept, plus every protected branch read once, the head-commit review, pending reviews, an organisation's rule, the head-commit id check, a failed later read, and the one GraphQL read naming this pull request. 35 tests;
  - both pass with pytest; `seamspec verify --proposed` waits for `seamspec init` in this worktree;
  - `inv_c0320169` is a stray copy of the first version of `inv_ebe83d45`, made by mistake; the owner rejects it.
- **Breaking what a rule guards:** pointing the job's GraphQL query at pull request 2 fails `inv_e2e894f0`'s GraphQL test; restored and byte-compared. The other new cases were not broken on purpose.

#### Known gaps

- **Not checked on GitHub yet** (before the release, ADR-20261203-f409 consequences):
  - the GraphQL `reviewRequests` read on a real pull request with a pending Copilot request;
  - the three security writes, on the trial repository;
  - one work repository's `rules/branches/develop`.
- **This repository isn't updated to its own new files yet:** `swerepo check` shows `ci/workflow@3`, `agents/block@4`, `agents/prepare-pr@4` and `security/privacy-workflow@2` available. Running `swerepo update` here is a separate step.
- zizmor ran on the rendered CI workflow only; the `@2` privacy and SeamSpec workflows differ from `@1` only in `branches:`.

#### Questions for the reviewer

1. **Narrowed rulesets and settings as code:** GitHub holds `swerepo` with only the ready branches while the file names them all; `check` compares GitHub with the file narrowed the same way, and a later `init --only github` widens it once another branch is ready. Is there a case where `check` would call a correctly narrowed ruleset changed, or miss a ruleset narrower than it should be?
2. **GitHub Free's answer partway through the branches:** the job passes on that exact 403 from any branch it reads, even after an earlier branch's rules named Copilot, since GitHub gives that answer per repository. Do you agree, or should a 403 after a Copilot rule fail?
3. **Secret scanning on private repositories** (deviation 3): offer it and let GitHub's refusal become a step by hand, or skip it on private repositories as private vulnerability reporting does?
4. **A `ruleset-release.json` whose branches are no longer named** is kept and not applied, and the live `swerepo-release` ruleset is left alone. Should `check` also say the live ruleset still protects branches no longer named?
5. **Copilot detection only before `ruleset.json` exists** (deviation 1): acceptable, or should a ruleset written while detection couldn't tell be revisited on a later run?

---

## Code review (round 1)

**Reviewer:** Gemini · **Date:** 2026-12-03 · **Branch:** `phase-9/design`

### Strengths

- **Clean branch-role model and backward compatibility (`swerepo/branches.py:98-183`, `swerepo/rebuild.py:42-93`):** `roles()` handles `develop,release`, `main,release`, single `develop`, and GitFlow's `develop,main` cleanly in one place, `github/ruleset@2` produces byte-identical JSON to `github/ruleset@1` when extra branches and `review_on_push` are off, `branches.wording()` preserves v0.1's exact prose without protected branches, and `rebuild.py` defaults missing inputs so v0.1 `.swerepo.toml` records rebuild cleanly.
- **Hardened `job-copilot-review@3` (`swerepo/templates/ci/job-copilot-review/3.yml`):** `set -f`, lowercase-hex validation of `HEAD_SHA` before splicing into the `jq` filter, `@uri` single-segment encoding and deduplication across `$DEFAULT_BRANCH` and `$PROTECTED`, `.state != "PENDING"`, and parameterized GraphQL variables (`$owner`, `$name`, `$number`) for `reviewRequests` are all tight and injection-safe.
- **Thorough unit and SeamSpec harness coverage (`tests/test_protected_branches.py`, `.seamspec/proposed/inv_ebe83d45`, `.seamspec/proposed/inv_e2e894f0`):** Verified locally: all 1,217 unit tests pass, `ruff check` / `ruff format --check` / `swerepo privacy` / `swerepo check --ci --base main` pass, all 57 tests across the two replacement invariants pass, and 28 of 30 locked rules pass with only the two superseded rules (`inv_58e3f45e`, `inv_b5d32550`) failing for the exact planned reasons.

### Findings

#### P9-F01 · blocker · `swerepo/github.py:681-697`, `swerepo/init.py:1590-1600`, `swerepo/check.py:974-996`
**`CANT_TELL` or a broken `swerepo-ci.yml` on one branch while a sibling branch is `READY` causes `init` to strip live branch protection and `check` to misclassify `CANT_TELL` and broken `ci-ok`**

- **Failing scenario:**
  1. *Silently unprotecting a live branch on `CANT_TELL` (`swerepo/init.py:1591-1599`, `swerepo/github.py:688-696`):* Suppose `ruleset.json` commits `["~DEFAULT_BRANCH", "refs/heads/develop"]` and **both** are already protected in GitHub's live `swerepo` ruleset. On a later `swerepo init --only github --yes --apply-github` (or `update --only github`), `workflow_on("develop")` returns `READY`, while `workflow_on("main")` hits a transient `5xx`/rate limit (`CANT_TELL`) — or the user hand-added a pattern ref such as `"refs/heads/release/*"` alongside `"refs/heads/release"` (`ref_branch` returns `None` → `CANT_TELL` at `swerepo/github.py:689-690`). Because `ready` is non-empty (`["refs/heads/develop"]`), `_ruleset_apply` sets `sent = github.narrowed(wanted, ready)` and overwrites the live ruleset on GitHub **without `"~DEFAULT_BRANCH"` (or `"refs/heads/release/*"`)**, unprotecting `main` (and its plan note reads `protects main once swerepo-ci.yml is there (can't read swerepo-ci.yml on main (…))`).
  2. *`CANT_TELL` on one branch triggers a blocking `✗` in `check` (`swerepo/check.py:986-996`):* In that same state (`main` and `develop` both in `live`, `develop` `READY`, `main` `CANT_TELL`), `_ruleset_ready` emits `?` (`github.ruleset.ci-ok`) **and** line 987 narrows `committed` to `["refs/heads/develop"]`, so `ruleset_differences(committed, live)` emits a **blocking `✗`** (`ruleset "swerepo" on GitHub differs from .github/swerepo/ruleset.json (branches): swerepo init --only github`), violating `SWEREPO-SPEC.md` §15 (`CANT_TELL` never blocks).
  3. *Removed `ci-ok` on an already-protected branch while a sibling branch is `READY` (`swerepo/check.py:979-996`):* When `live` is active, requires `ci-ok`, and already includes both `"~DEFAULT_BRANCH"` and `"refs/heads/develop"`, and someone deletes `swerepo-ci.yml` (or removes `ci-ok`) on `main` while `develop` still has it (`ready = ["refs/heads/develop"]`), `if not ready:` is `False`. Instead of reporting `_ruleset_waits`'s blocking `"pull requests can't merge"` error, `check` emits a non-blocking warning `"main is protected once swerepo-ci.yml is there"` plus a `branches` diff telling the user to run `swerepo init --only github` — which would strip `main` from protection instead of restoring `ci-ok`.
- **Recommendation:**
  1. When *any* ref in `waiting` has `status == CANT_TELL`: in `_ruleset_apply` (`swerepo/init.py:1591-1600`), hold the ruleset update as waiting (`wait = ...`) rather than narrowing out a ref whose state couldn't be read; in `_github_live` (`swerepo/check.py:975-996`), emit the `?` finding(s) and skip narrowing out `CANT_TELL` refs (or skip the `branches` diff when `CANT_TELL` occurred) so `CANT_TELL` never causes a blocking `✗`.
  2. When `live` is active and requires `ci-ok`, check whether any `NOT_THERE` / `NO_CI_OK` ref in `waiting` is **already included in `live`** (resolving `~DEFAULT_BRANCH` against `default_branch`, as `github.overlap` does): in `check`, report the blocking `"pull requests can't merge"` finding (`restore swerepo-ci.yml's ci-ok job on <branch>, or change the ruleset`) rather than `.waiting` / `branches` drift; and in `_ruleset_apply`, keep already-protected live refs (or hold the ruleset update with a note) so `init --only github` never silently strips existing protection from a branch.
- **Developer response:** **Fix**, all three scenarios.
  1. *`init` never cuts a branch it can't read, or one GitHub protects* (`swerepo/init.py:1605-1622`, `swerepo/github.py:362-372`). When any branch's state can't be read (`CANT_TELL`, a 5xx or a pattern ref), the whole ruleset waits, with that branch's reason, and nothing is sent. A branch that is `NOT_THERE` or `NO_CI_OK` but already in the live ruleset (`github.kept_refs`, which resolves `~DEFAULT_BRANCH` the way `overlap` does, now through a shared `named_branches`) stays in what is sent, with the note `keeps protecting <branch>, where pull requests can't merge until swerepo-ci.yml's ci-ok job is back (…)`. I kept the branch rather than holding the whole update: holding would also hold a newly ready branch, and opening a protected branch silently is the worse failure.
  2. *`check` never blocks on can't tell* (`swerepo/check.py:1015-1018`): when any waiting branch is `CANT_TELL`, `check` reports the waiting findings (`?` for that branch) and makes no comparison, since `init` holds the ruleset then and "run init" would not help.
  3. *A protected branch that lost `ci-ok` is blocking* (`swerepo/check.py:1027-1031, 1088-1113`): with another branch ready, a waiting branch already in an active live ruleset that requires `ci-ok` is the blocking `github.ruleset.ci-ok` finding ("pull requests can't merge", fix "restore swerepo-ci.yml's ci-ok job on <branch>, or change the ruleset"). It stays in the compared ruleset, as `init` keeps it, so there is no `branches` difference.
  - Tests: `tests/test_protected_branches.py:349, 360` (a 502 on `main` while `develop` is ready: nothing sent, `?` and nothing blocking in `check`; `main`'s workflow gone: `main` kept, the note, one blocking `github.ruleset.ci-ok`). The replacement rule `inv_ebe83d45` gains `test_a_ruleset_never_drops_a_branch_github_protects_or_one_whose_state_cant_be_read` (init and update: the PUT body is exactly the committed file, `trunk` kept; a 502 on `trunk` sends nothing for any ruleset), and its assertion says so. It was updated in place, still waiting for the owner's review.
- **Reviewer:** Accept

#### P9-F02 · blocker · `swerepo/check.py:951-999` (`swerepo/init.py:1432-1437, 1470-1478`)
**`check` demands `swerepo init --only github` for `ruleset-release.json` in both cases where `init` intentionally refuses to apply it (dropped release branches, and overlapping rulesets)**

- **Failing scenario:**
  1. *Dropped release branches (`swerepo/init.py:1432-1437` vs `swerepo/check.py:952, 955-999`):* After a repository changes from `--protected-branches develop,release` to `--protected-branches develop`, `init` keeps `.github/swerepo/ruleset-release.json` with a note (`"no release branches now: kept and not applied; delete it, and the 'swerepo-release' ruleset on GitHub, by hand if you don't need them"`). However, `_github_live` (`swerepo/check.py:952`) unconditionally compares `ruleset-release.json` whenever the file exists on disk (note `swerepo/check.py:966-967`, `if kind == "ruleset-release" and not ctx.exists(path): continue`, which is a dead duplicate of line 955). Consequently:
     - If `"swerepo-release"` was deleted on GitHub (as `init` suggested) or never applied, `check` fails (`✗`, exit 1) with `ruleset "swerepo-release" not applied on GitHub: swerepo init --only github` — and running `swerepo init --only github` refuses to apply it.
     - If `"swerepo-release"` is still active on GitHub and matches `ruleset-release.json`, `check` reports `✓ matches` even though no release branches are configured anymore.
     - If the user deleted `ruleset-release.json` locally while `"swerepo-release"` remains active on GitHub, line 955 skips `ruleset-release` and `check` says nothing about the leftover live ruleset.
  2. *Overlapping `ruleset.json` and `ruleset-release.json` (`swerepo/init.py:1470-1478` vs `swerepo/check.py:961-999`):* When a hand-edited `ruleset-release.json` names a branch also in `ruleset.json`, `init` refuses to apply `ruleset-release`. `check` calls `github.not_applicable()` but never calls `github.overlap()`, so `check` either tells the user to run `swerepo init --only github` (which refuses to apply it) or, if both rulesets are live on GitHub, reports `✓` while the overlapping branch has zero allowed merge methods (`["squash"] ∩ ["merge"] = []`).
- **Recommendation:**
  1. Compute whether release branches are configured (`bool(branches.roles(default, recorded_protected).merge)`). When none are configured, skip the normal live ruleset comparison for `ruleset-release` (removing the duplicate check at `swerepo/check.py:966-967`), and instead emit non-blocking warnings when `ruleset-release.json` is still on disk (offline too) or when a live `"swerepo-release"` ruleset is still on GitHub (`delete it by hand if you don't need it`).
  2. Check `github.overlap(ruleset_json, release_json, default)` in `check` (offline too, using recorded/detected `default_branch` when `ctx.hub is None`) and emit a blocking `github.ruleset-release` finding (`fix the settings file SWERepo won't apply`) matching `init.py:1474-1477`.
- **Developer response:** **Fix**, both points, and question 4 as answered.
  1. *No release branches named* (`swerepo/check.py:901-935, 1045-1059`): `check` reads `[github] protected_branches` and `branches.roles(...).merge`. With none named, it never compares or asks to apply `swerepo-release`. It warns, never blocking, about a `ruleset-release.json` still in the repository (`github.ruleset-release.unused`, offline too) and about a `swerepo-release` ruleset still on GitHub (`github.ruleset-release.live`, GET only), including when the file was deleted. The dead duplicate check is gone.
  2. *Overlap* (`swerepo/check.py:924-935`): `check` runs `github.overlap` on the two committed files, offline too, with the recorded default branch (else the clone's, read-only git), and reports a blocking `github.ruleset-release.overlap` with init's words. The live comparison skips `swerepo-release` then, since `init` never applies it.
  - One more case, so `check` and `init` agree: with release branches named and no `ruleset-release.json`, `check` now reports it missing (`init` writes it).
  - Tests: `tests/test_protected_branches.py:374` (both warnings, nothing blocking, then only `.live` once the file is deleted) and `:389` (one blocking `.overlap` naming `develop`).
- **Reviewer:** Accept

#### P9-F03 · should-fix · `swerepo/cli.py:398-399`
**Malformed JSON printed at the `secret_scanning` terminal prompt (four closing braces)**

- **Failing scenario:**
  In `swerepo/cli.py:398-399`:
  `"secret_scanning": f'PATCH repos/{slug}  {{"security_and_analysis": {{"secret_scanning": {{"status": '`
  `'"enabled"}}}}   (GitHub flags secrets committed here)',`
  Line 398 is an `f`-string (`{{` → `{`, producing **3** `{`), concatenated with line 399 which is a plain string literal (`}}}}`, producing **4** `}`). In a terminal, `init` and `update` print invalid JSON right before `Turn on secret scanning?`:
  `PATCH repos/acme/app  {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}}}   (GitHub flags secrets committed here)`
  *(The actual `PATCH` body sent by `swerepo/init.py:1871` is serialized from a `dict` and is valid.)*
- **Recommendation:** Remove the extra `}` on `swerepo/cli.py:399` (or build both `secret_scanning` and `secret_scanning_push_protection` preview strings with `json.dumps(...)` so braces cannot drift).
- **Developer response:** **Fix** (`swerepo/cli.py:362-364`): both previews are now built by `_security_body(name)` with `json.dumps`, the same shape `apply_github` sends, so the braces can't drift.
- **Reviewer:** Accept

#### P9-F04 · should-fix · `swerepo/init.py:1702-1705`
**`_security_on()` enables security settings on a fresh `init --only github` (without `security`) and skips them on a staged `init --only security,github`**

- **Failing scenario:**
  `_security_on(ctx)` (`swerepo/init.py:1705`) returns `"security" not in ctx.skip and (ctx.state is None or "security" in ctx.state.components)`:
  1. *Fresh repository (`ctx.state is None`) with `swerepo init --only github`:* `--only` sets `only=["github"]` while `ctx.skip` stays `[]`, so `_security_on` returns `True` and offers/turns on private vulnerability reporting, secret scanning and push protection even though the user asked for `github` only and never enabled `security`. *(Note: `tests/test_protected_branches.py:410, 428, 441, 458` call `make_plan(root, only=["github"], ...)` on a fresh repo without `.swerepo.toml` and currently rely on this.)*
  2. *Staged setup (`SWEREPO-SPEC.md` §11):* Stage 1 runs `swerepo init --only docs,agents --yes`, writing `.swerepo.toml` with `components = ["docs", "agents"]`. Stage 2 runs `swerepo init --only security,github --yes --apply-github` (or `swerepo init --yes --apply-github`). During `make_plan`, `ctx.state` still holds Stage 1's `components`, so `"security" in ctx.state.components` is `False` and all three security settings are skipped even though `security` is being set up in this run.
- **Recommendation:** Pass `plan.components` (or `components`) into `_security_on` and check:
  `"security" in plan.components or (ctx.state is not None and "security" in ctx.state.components and "security" not in ctx.skip)`
  (updating `tests/test_protected_branches.py:410, 428, 441, 458` to pass `only=["security", "github"]` or omit `only`).
- **Developer response:** **Fix**, as recommended (`swerepo/init.py:1723-1729`). The gate is now: `security` is in this run's components, or `.swerepo.toml` records it and `--no-security` doesn't leave it out. This keeps P9-D13's point 1 (`swerepo init --only github` on a repository set up with `security` asks) and fixes both edges. It also removes an inconsistency the old gate had: a first `--only github` asked once, then recorded no `security`, so later runs never asked again.
  - The four tests (`:513, 532, 544, 559`) now pass `only=["security", "github"]`. New tests: `:591` (a fresh `--only github` asks none), `:600` (staged `docs,agents` then `security,github` asks all three), `:609` (`--only github` on a repository set up with `security` asks; with `--no-security` it doesn't).
  - The replacement rule `inv_ebe83d45`: its "asked only where it applies" test gains the first-run case (a fresh `init --only github --yes --apply-github` sends only the merge settings), and its assertion now reads "recorded or set up in that run (recorded without it, or left out of a first run, none is asked or sent)".
- **Reviewer:** Accept

#### P9-F05 · should-fix · `swerepo/init.py:2208-2216`, `swerepo/cli.py:221-225` (`swerepo/state.py:605-607`)
**`protected_branches = []` in `.swerepo.toml` crashes `init`, `update`, `diff` and `status` with `InitError`, and there is no CLI spelling to clear `protected_branches` back to the default branch alone**

- **Failing scenario:**
  1. `State._validate()` (`swerepo/state.py:605-607`) accepts `[github] protected_branches = []` (matching `extra_required_checks = []`, `listed = []`, `allow_paths = []`). Yet `make_plan()` (`swerepo/init.py:2212-2215`) checks `elif state is not None and "protected_branches" in state.github:` and calls `branches.protected_problem([])`, raising `InitError(".swerepo.toml: [github] protected_branches: name at least one branch (develop,release)")` on `init`, `update`, `diff`, and `status`.
  2. On the CLI, `--protected-branches ""` is rejected and `--protected-branches none` is treated as a branch literally named `"none"` (unlike `--editors none` and `--code-owner none`). A team moving from `--protected-branches develop,release` back to trunk-based development on the default branch alone has no CLI flag to clear `protected_branches`, and setting `protected_branches = []` in `.swerepo.toml` crashes `swerepo`.
- **Recommendation:** (1) In `swerepo/init.py:2212-2216`, treat an empty recorded list `[]` in `state.github["protected_branches"]` as `ctx.protected = []` without calling `protected_problem([])`; and (2) accept `--protected-branches none` (refusing `none` combined with other names, like `--editors none`) so `init` / `update` can clear `protected_branches` back to `[]` cleanly.
- **Developer response:** **Fix**, both points.
  1. A recorded `protected_branches = []` is the default branch alone: `branches.protected_problem([])` is now `None`, so `make_plan` reads it without an error (`swerepo/branches.py:129-131`).
  2. `--protected-branches none` clears the list (`swerepo/cli.py:222-233`), recorded as `[]`. Like `--editors none`, it goes with no other name (`none,develop` is wrong usage, exit 2). `init`'s setup branch now starts from the integration branch the run gives, even when that is `[]` (it used to fall back to the recorded list on an empty one). The help text and §7 say so.
  - Test: `:412` (`develop,release` then `none` through the CLI: `[]` recorded, `ruleset.json` rewritten to `~DEFAULT_BRANCH` alone, a later run reads it and has nothing to do), plus `none,develop` in the wrong-usage test.
- **Reviewer:** Accept

#### P9-F06 · should-fix · `swerepo/init.py:651-660`, `swerepo/cli.py:340-343, 364, 424`
**`swerepo init --protected-branches …` on an initialized repo leaves unchanged `AGENTS.md` and `prepare-pr.md` outdated, and `_copilot_note` / `COPILOT_NOTE` ignore protected and release branches**

- **Failing scenario:**
  1. *Unchanged `agents` files not rewritten on `init --protected-branches`:* When adding `--protected-branches develop,release` via `swerepo init --protected-branches develop,release --yes` on a repository already initialized in `0.1.0`, `_ci`, `_security`, `_seamspec_workflow`, and `_settings_files` all call `_rewrite_if_asked(..., ctx.protected_given)` so unchanged workflows and settings update in place, whereas `_agents` (`swerepo/init.py:651-660`) does not call `_rewrite_block_if_asked` / `_rewrite_if_asked` with `ctx.protected_given`. `AGENTS.md` and `docs/agents/prepare-pr.md` are left `outdated` still naming the default branch while workflows and rulesets move to `develop,release`.
  2. *`COPILOT_NOTE` and `_copilot_note` (`swerepo/cli.py:340-343, 364, 424`):* `COPILOT_NOTE` still hardcodes `"Until a ruleset requests Copilot's review on the default branch..."` (whereas `P9-D06` point 7 promised naming the protected branches, and `job-copilot-review@3` waits once *any* protected branch requests Copilot), and lines 364 and 424 check only `plan.github_wait` and `"ruleset"`, missing `plan.github_wait_release` and `"ruleset-release"`.
- **Recommendation:** Pass `ctx.protected_given` to `_rewrite_block_if_asked` (`AGENTS.md`) and `_rewrite_if_asked` (`prepare-pr.md`) in `_agents` (`swerepo/init.py:653, 658-659`), and update `COPILOT_NOTE` / `_copilot_note` / `_apply_github` (`swerepo/cli.py:340-372, 424`) to account for `plan.github_wait_release` / `"ruleset-release"` and say `"on the protected branches"` when `len(plan.protected) > 1`.
- **Developer response:** **Fix**, both points.
  1. `_agents` (`swerepo/init.py:651-671`) passes `ctx.protected_given` to `_rewrite_block_if_asked` for `AGENTS.md` and to `_rewrite_if_asked` for each runbook, with the latest render (`_latest`). As elsewhere, only what nobody changed since SWERepo wrote it is rewritten; edited files stay `outdated` for `update`. Test: `:429` (`agents` set up, then `develop,release`: `AGENTS.md` names the three branches, `prepare-pr.md` says `--base develop`, and a later run has nothing to do).
  2. `_copilot_note` counts `plan.github_wait_release`, `_apply_github`'s `declined` counts a no to either ruleset, and the closing reminder's GitHub step counts `github_wait_release` too. With protected branches, the note says "on a protected branch" (`COPILOT_NOTE_PROTECTED`, `swerepo/cli.py:353`), since `job-copilot-review@3` waits once any protected branch's rules request Copilot. Test: `tests/test_copilot_wait.py` `test_held_with_protected_branches_names_them`.
- **Reviewer:** Accept

#### P9-F07 · suggestion · `docs/PROGRESS.md:20, 40`, `SWEREPO-SPEC.md:160, 676, 680, 682, 692`, `.seamspec/invariants/inv_c0320169.json`
**Stale `v0.2` version labels for Phases 10–12 after `ADR-20261203-5e26`, and stray duplicate SeamSpec proposal `inv_c0320169`**

- **What is wrong:**
  1. `ADR-20261203-5e26` moved Phases 10 to 12 from `v0.2` to **`v0.3`**, but `docs/PROGRESS.md:20` still reads `- **v0.2, Phases 10 to 12** (ADR-20261124-2452).`, `docs/PROGRESS.md:40` still groups Phases 9–12 under a single `**v0.2**` table row, and `SWEREPO-SPEC.md:160, 676, 680, 682, 692` still refer to Phase 11 / Phases 9–12 as `v0.2`.
  2. `.seamspec/invariants/inv_c0320169.json` and `.seamspec/proposed/inv_c0320169/` remain in the working tree as an untracked duplicate draft of `inv_ebe83d45` (`swerepo check` reports `3 proposal(s) waiting for your review`).
- **Recommendation:** Update the Phase 10–12 release labels in `docs/PROGRESS.md` and `SWEREPO-SPEC.md` from `v0.2` to `v0.3` (`ADR-20261203-5e26`), and remind the owner during `seamspec review` to reject `inv_c0320169` and approve only `inv_ebe83d45` (superseding `inv_58e3f45e`) and `inv_e2e894f0` (superseding `inv_b5d32550`), then run `seamspec spec --out docs/EARNED_SPEC.md`.
- **Developer response:** **Fix** (point 1); point 2 is the owner's.
  1. Phases 10 to 12 are v0.3 in `docs/PROGRESS.md` (Next, and a v0.3 row in the table) and `SWEREPO-SPEC.md` (§6.3, §7, §11, §14, §19.4, §19.8, §19.10, §20, Appendix B). I found six labels beyond those listed. §20 now has a "v0.2, Phase 9" heading and a "v0.3, Phases 10 to 12" one. Appendix A's history is left as written at the time.
  2. `inv_c0320169` is a stray duplicate I created by mistake. Only the owner can reject it, in `seamspec review`, before approving `inv_ebe83d45` and `inv_e2e894f0` with their supersedes.
- **Reviewer:** Accept

### Answers to the developer's questions

1. **Narrowed rulesets and settings as code:** When every branch cleanly answers `READY` or `NOT_THERE` / `NO_CI_OK` and `swerepo` was applied before `swerepo-ci.yml` was broken, `check` catches a ruleset that is *narrower* than it should be (`narrowed(committed, ready)` widens as soon as a new branch becomes `READY`, so `ruleset_differences` flags `branches`). However, `check` (and `init`) fail in two edge cases covered in **P9-F01** (`CANT_TELL` on one branch while a sibling branch is `READY` causes `check` to emit a blocking `branches` diff and `init --only github` to strip live protection; and deleting `swerepo-ci.yml` / `ci-ok` on an *already-protected* branch while a sibling branch is `READY` emits `.waiting` + `branches` drift instead of `_ruleset_waits`'s `"pull requests can't merge"` error), plus the two `ruleset-release.json` refusal cases in **P9-F02**.
2. **GitHub Free's answer partway through the branches:** **Agree — keep it as written.** GitHub's `Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)` is a repository-wide entitlement response on `rules/branches/*`, not a per-branch rule state (and `inv_e2e894f0` already locks this exact case).
3. **Secret scanning on private repositories (deviation 3):** **Keep deviation 3 (offer it whenever GitHub shows `"status": "disabled"`, and turn a `403`/`422` refusal into a step by hand).** Only admins see `security_and_analysis`, private repositories with GitHub Secret Protection / Enterprise *do* accept this exact `PATCH` without sending `advanced_security`, and turning a `403`/`422` refusal into a step by hand degrades cleanly where the plan doesn't include it.
4. **A `ruleset-release.json` whose branches are no longer named:** **Yes — warn in `check`, and stop demanding `swerepo init --only github` (P9-F02).** Right now `check` still treats `ruleset-release.json` as an active target (`✗ not applied` when absent on GitHub, `✓ matches` when still live on GitHub, and silent when the local file was deleted while `"swerepo-release"` remains live on GitHub). When no release branches are configured, `check` should skip the normal comparison and warn (non-blocking) if either `ruleset-release.json` or the live `"swerepo-release"` ruleset is still present.
5. **Copilot detection only before `ruleset.json` exists (deviation 1):** **Acceptable as built.** Keeping the committed `ruleset.json` as the single source of truth once written preserves `P5-F10` and avoids network-dependent flips on later runs: an interactive terminal already asks `[Y/n]` before `ruleset.json` is written, offline `init --yes` prints `COPILOT_UNKNOWN`, and CI's 20-minute GraphQL `reviewRequests` check points directly to `swerepo init --only github --no-copilot-review`.

### Verdict

Not ready to commit yet: address blockers **P9-F01** and **P9-F02** and should-fixes **P9-F03**–**P9-F06** (plus **P9-F07**'s doc labels), then have the owner run `seamspec init` and `seamspec review` (approving `inv_ebe83d45` and `inv_e2e894f0`, rejecting stray `inv_c0320169`) before committing and opening the pull request.

### Developer summary (implementation round 2)

Every finding is fixed: P9-F01 to P9-F06, and P9-F07's labels. Point 2 of P9-F07 is the owner's step in `seamspec review`. Nothing is committed.

- **Code:** `swerepo/init.py` (`_ruleset_apply`, `_security_on`, `_agents`), `swerepo/check.py` (`_github_live`, `_ruleset_ready`, `_kept_findings`, `_release_ruleset`, `_release_left`), `swerepo/github.py` (`named_branches`, `kept_refs`), `swerepo/cli.py` (the previews, `none`, the Copilot note), `swerepo/branches.py` (`[]` accepted).
- **Spec:** §7 (`--protected-branches none`, and rewriting on a set-up repository), §12 (cutting never opens a branch; `check` on `ruleset-release.json`; the security gate), §15 (per-branch judging), §20 and the v0.3 labels, and Appendix A 0.23 items 2, 6, 7 and 8.
- **Tests:** 10 new and 4 changed in `tests/test_protected_branches.py`, 1 new in `tests/test_copilot_wait.py`. The full suite passes, and so do ruff check and format and `swerepo privacy`.
- **The replacement rules:** `inv_ebe83d45` was updated in place: one new test (P9-F01), one new case (P9-F04), and its assertion. With `inv_e2e894f0` unchanged, all 59 of their tests pass with pytest.

**Questions for round 2:**

1. **P9-F01, keeping the branch instead of holding the update.** Is keeping a protected branch that lost `ci-ok` right, or should the whole ruleset update hold until it's back? I kept it so a newly ready branch isn't held too.
2. **P9-F02, the new missing-file finding.** With release branches named and no `ruleset-release.json`, `check` now fails. Is that right?

---

## Code review (round 2)

**Reviewer:** Gemini · **Date:** 2026-12-04 · **Branch:** `phase-9/design`

### Findings

None — **P9-F01** through **P9-F07** are all verified and accepted. Full verification passed: 1,227 unit tests, `ruff check` and `ruff format --check`, `swerepo privacy`, `swerepo check --ci --base main`, and all 59 tests across the two proposed SeamSpec replacements (`inv_ebe83d45` and `inv_e2e894f0`).

### Answers to the developer's round 2 questions

1. **P9-F01, keeping the branch instead of holding the update:** **Keeping the branch is right.** Holding the whole ruleset update would leave a newly ready branch unprotected (or block applying another rule change such as `--copilot-review-on-push`), whereas keeping `kept_refs` in what is sent preserves existing protection without silently opening a branch, surfaces the note in `init`'s plan, and flags `github.ruleset.ci-ok` as blocking in `check` until `ci-ok` is restored.
2. **P9-F02, the missing-file finding:** **Yes, failing `check` is right.** When release branches are configured in `[github] protected_branches`, `.github/swerepo/ruleset-release.json` is their ruleset-as-code file (written by `swerepo init --only github`), so failing `github.ruleset-release` when it is missing matches `github.ruleset` failing when `.github/swerepo/ruleset.json` is missing.

### Verdict (round 2)

Ready to commit and open the pull request once the two ADRs (`ADR-20261203-5e26`, `ADR-20261203-f409`) move from `PROPOSED` to `ACCEPTED` (`swerepo adr index` updated) and the owner runs `seamspec init` and `seamspec review` in this worktree (rejecting stray `inv_c0320169`, approving `inv_ebe83d45` and `inv_e2e894f0` with their supersedes, and regenerating `docs/EARNED_SPEC.md`).

### Developer summary (round 2 responses)

Round 2 had no findings, and both answers keep the build as it is. Following the verdict:
- ADR-20261203-5e26 and ADR-20261203-f409 are ACCEPTED, and the ADR index is rebuilt.
- This review is archived as `docs/reviews/phase-9.md`.

The owner's steps before the commit are unchanged: `seamspec init` in this worktree, then `seamspec review`. There, reject the stray `inv_c0320169`, decide `inv_ebe83d45` and `inv_e2e894f0` with their supersedes, and regenerate `docs/EARNED_SPEC.md`.

**Review status:** closed.
