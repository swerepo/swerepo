# Code Review · Phase 10: SWERepo 0.3.0 (reviews P10-D and P10-F)

SWERepo 0.3.0 combines Phase 10, multi-service monorepos and federated ADRs (spec §11, §20, ADR-20261124-2452), with twelve findings from the owner's trial runs of 0.2.0 and from one of the owner's work repositories (ADR-20261204-a8d1). Both are about larger organisations:
- one repository holding several services, each with its own team, decisions and spec;
- repositories inside a GitHub organisation that has its own rules, single sign-on, admins and security settings, where Copilot is billed to each person.

This round designs the changes before any code.

**Status:** open · **Rounds:** design rounds 1 to 3 (design accepted 2026-12-05; built, waiting for code review P10-F) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P10-D<nn>` (design) and `P10-F<nn>` (implementation); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-10/design`.

The points the owner has already decided are marked **(decided)**. For those, this round designs how, not whether.

---

### Developer summary (design round, before code)

#### What 0.3.0 holds

| # | Change | Where it came from |
|---|---|---|
| A | **Phase 10: services in a monorepo** keep their own ADRs and spec (`adr new --scope`, two tiers, opt-in), with Dependabot and the pull-request rules covering every listed project | Phase 10 (decided, ADR-20261124-2452) |
| B | **The setup flow's steps** (findings 1 to 5): the merge method, the commands after merging, the first `develop` → `release` pull request, the Copilot note, `check` while the release ruleset waits | trial runs 2 and 3 |
| C | **Wording and docs** (findings 6 to 8): the `copilot-review` warning, `CONTRIBUTING.md`'s steps after cloning, GitHub Free's refusal | trial runs 2 and 3 |
| D | **Repositories in an organisation** (findings 9 to 11): single sign-on, admin rights, the organisation's own rules and security settings, CodeQL | the owner's work repository |
| E | **Copilot billed to each person** (finding 12): a Copilot setting that never blocks a merge | the owner's work organisation |
| F | **The release plan:** v0.3 is these; Phases 11 and 12 move to v0.4 | decided 2026-12-05 (ADR-20261204-a8d1, in this branch, PROPOSED) |

#### Verified on GitHub first (GET only)

| Request | Answer | Where |
|---|---|---|
| `GET repos/{r}/rules/branches/develop` | each rule with `type`, `parameters` and **`ruleset_source_type`** (`Organization` or `Repository`) | the owner's work repository, read access only, 2026-12-05 |
| the same, before `gh` was authorised for the organisation's single sign-on | `HTTP 403`, "Resource protected by organization SAML enforcement" | the same |
| `GET repos/{r}/rulesets?includes_parents=true` | each ruleset with **`source_type`** | this repository, 2026-12-05 |
| `GET repos/{r}` | **`permissions.admin`** for the person `gh` is logged in as | this repository |
| `GET repos/{r}/code-scanning/default-setup` | **`state`** (`not-configured` here) and the `languages` CodeQL would scan | this repository |
| `GET repos/{r}/code-security-configuration` | an empty answer: no organisation security configuration attached | this repository |
| `gh repo delete` on a trial repository | `HTTP 403`, "Must have admin rights to Repository", plus gh's hint about the `delete_repo` scope | the owner's account, trial 3 |

**The owner's work repository** (read 2026-12-05; no names kept): every rule came from the organisation. `develop` is the default branch and has `deletion`, a `pull_request` rule (squash or rebase, one approval, code owners, stale approvals dismissed, last-push approval, an extra approval for unattributed changes, resolved threads) and `code_scanning` (CodeQL). `release` has no rules. There is **no `copilot_code_review` rule** and **no required status check**: Copilot's reviews come from each person's own Copilot, and when the owner's credits ran out, pull requests got no review and still merged after a peer's approval.

**Not verified, because it needs a write or an account this repository doesn't have:**
- the answers to `PATCH repos/{r}/code-scanning/default-setup` (turning CodeQL on), and what an organisation's enforced security configuration answers to SWERepo's security writes. The owner runs them on a trial repository during the build, as in P9;
- whether GitHub leaves any trace on a pull request when Copilot doesn't review because the author's credits ran out (a timeline event, a comment, a review request that stays or goes). The owner checks on a work pull request opened while credits were exhausted, read-only; change E is designed so it doesn't depend on the answer.

---

#### Change A: services in a monorepo (Phase 10, decided)

**Today** (spec §11, v0.1 behaviour).
- One root `docs/adr/`, one root `SPEC.md` and one root `docs/progress/` serve every project.
- `--projects services/api,services/web` adds a lint and test job per listed project, recorded under `[projects] listed`.
- `.github/dependabot.yml` (`github/dependabot@2`) watches only `directory: /`, so a listed project's own `uv.lock` gets no updates.
- The pull-request rule for new dependencies (`swerepo/prrules.py:166-175`) reads only the root `pyproject.toml`, so a new dependency in `services/api/pyproject.toml` needs no ADR.
- SeamSpec runs one test setup for the whole repository. SeamSpec 0.1.2's runners have no working folder of their own (`RunnerCfg` has `cmd`, `harness_dir`, `paths`, no `cwd`).

**Design.**
1. **Two tiers of docs, opt-in** (ADR-20261124-2452, ADR-20261124-4d76):
   - `--service-docs` on `init` and `update`, recorded as `[projects] service_docs = true`; `--no-service-docs` turns it off. In a terminal, when `--projects` lists two or more projects, `init` asks "Give each service its own ADRs and spec?" (default no). Without it, 0.2.0's behaviour is unchanged.
   - For each listed project, `docs` writes `<project>/docs/adr/README.md` (its own index) and `TEMPLATE.md`, and `<project>/SPEC.md` from `docs/spec@1` when the project has no spec. The same adoption rules as the root apply (spec §14): a project that already keeps its ADRs or spec elsewhere is recorded under `[projects.adopted."<project>"]`.
   - The root `SPEC.md`, when SWERepo writes it in a repository with service docs, comes from a new template `docs/spec-system@1`: what spans services, the services listed with links to their specs, and the contracts between them. An existing root spec is never touched.
   - **One progress folder stays at the root:** one file per pull request never collides, and a change often spans services.
2. **`swerepo adr new --scope <project> "Title"`** writes into `<project>/docs/adr/` and updates that index. Without `--scope`, the root folder, as today. `--scope` must be a listed project with service docs; anything else is wrong usage (exit 2), and a path that leads out of the repository is refused as today (`swerepo/cli.py:1026-1034`).
3. **`swerepo adr index`** regenerates every index SWERepo keeps (the root and each service's); `--scope` limits it to one.
4. **`check`:**
   - `docs.adr.<project>` and `docs.spec.<project>` for each service, like the root's;
   - each service's ADR index current, as `inv_5c45ea08` requires for the root (a new rule proposed for the services' indexes, see "Locked rules");
   - the pull-request rules: a new dependency in a listed project's `pyproject.toml` needs an ADR in that project's `docs/adr/` or the root's; the root rule is unchanged.
5. **Agents:** `AGENTS.md`'s block, `record-adr.md` and `update-spec.md` say where a decision or a spec change goes: in the service's own folder when the change stays inside it, at the root when it crosses services. New template versions of each, so `update` brings them.
6. **CODEOWNERS:** SWERepo's block keeps governance files only. It doesn't assign service folders to teams, which is the team's own decision; the plan says how (`services/api/ @org/api-team`) once, as a note.
7. **Dependabot covers every listed project** (`github/dependabot@3`): the `uv` entry uses `directories:` with `/` and each listed project that has its own `uv.lock`. Grouping and the week-old cooldown stay as they are.
8. **SeamSpec stays one setup per repository** in 0.3.0. Per-folder runners need a working folder per runner, which SeamSpec 0.1.2 doesn't have. The plan keeps saying so, and the design records it as deferred until SeamSpec ships it (question 4).

**Locked rules.**
- `inv_5c45ea08` (the root ADR index lists every ADR): unchanged. A new rule proposed for each service's index.
- `inv_1002d669` (a second run writes nothing): unchanged; the service folders are written once, like the root's.
- `inv_7bc9c95a` (released renders never change): every changed template comes as a new version; the release adds `tests/released/0.3.0.json`.

---

#### Change B: the setup flow's steps (findings 1 to 5)

**Today.** "What's left" is built in `swerepo/reminder.py:83-157` (`build`); the Copilot note in `swerepo/cli.py:374-397`; `check`'s waiting ruleset in `swerepo/check.py:490, 1123-1128`.

**Design.**
1. **The merge method** (finding 1). Before merging, a step "once CI passes, merge it with Squash and merge: `gh pr merge <branch> --squash`" (the branch name, so it works before the number is known). The prefilled pull request description says the same. GitHub's button offers a merge commit, or the method the person used last; nothing limits the integration branch before the ruleset exists.
2. **The commands after merging** (finding 2). "After merging" gives the whole command: `git switch <integration branch> && git pull && swerepo init --only github`, with the branch quoted when the shell needs it. The same for the release ruleset.
3. **The first `develop` → `release` pull request** (finding 3). `copilot-review` reads every protected branch's rules, whatever the base (ADR-20261126-c228), so it waits on that pull request, but GitHub asks Copilot only through the base's rules, and `swerepo-release` can't exist before this merge. **Recommended: say it, don't change the job.** The release step in "After merging" becomes: "open the pull request from `develop` into `release` (`gh pr create --base release --head develop`), ask Copilot on it (`gh pr edit <number> --add-reviewer @copilot`), merge it with Create a merge commit, then `git switch develop && git pull && swerepo init --only github`". The job's 20-minute message for this case already names `gh pr edit <number> --add-reviewer @copilot`. Changing the job to read the base would reopen the retargeting hole that ADR-20261126-c228 closed (question 2).
4. **The Copilot note after applying a ruleset** (finding 4). `_copilot_note` reads `plan.copilot_unrequested`, which was read before the apply. After the apply it is recomputed from what was sent: no note when a ruleset with `copilot_code_review` was just created or updated on a branch.
5. **`check` while the release ruleset waits** (finding 5). Today a whole ruleset that waits is a failure (`_ruleset_waits`), with the fix "merge the setup pull request, then swerepo init --only github". Design:
   - `swerepo-release` waiting while `swerepo` is applied is a **warning** (`github.ruleset-release.waiting`), like a single branch waiting (spec §15): it is the normal state until the first merge into `release`;
   - its fix says "once `develop` is merged into `release`: `git switch develop && git pull && swerepo init --only github`";
   - `swerepo` waiting (nothing protected at all) stays a failure, with "merge the setup pull request, then …".

**Locked rules.** `inv_ebe83d45` (GitHub changes only when asked, rulesets wait for `ci-ok`): the waiting itself is unchanged; only `check`'s severity and words change. I'll check its test for the release ruleset's failure before the build (question 5).

---

#### Change C: wording and docs (findings 6 to 8)

1. **The `copilot-review` warning** (finding 6), in a new job version `job-copilot-review@4`: "Nothing requests Copilot's review on main, develop or release yet. Once this workflow is on the branch a pull request merges into, run swerepo init --only github there." The list reads as a list.
2. **`CONTRIBUTING.md` after cloning** (finding 7), `docs/contributing@3`: a short section "After cloning": `swerepo hook install` (the pre-push privacy hook, which git doesn't clone), and where SeamSpec is set up, `uv tool install seamspec==<pin>` and `seamspec trust`.
3. **GitHub Free's refusal** (finding 8). `init --only github` on a private repository on GitHub Free ends today with "can't read GitHub's settings (… Upgrade to GitHub Pro …): nothing applied" and then "Nothing to do.". Design:
   - one function, `github.explain(error)`, turns GitHub's known refusals into plain causes and the next step, used by `init`, `update` and `check` (change D uses it too): GitHub Free ("rulesets need a public repository or a paid plan"), single sign-on, missing admin rights, an organisation's enforced setting;
   - when something couldn't be applied, the run ends with "Nothing applied: <cause>" instead of "Nothing to do."; exit code 1 when the person asked for GitHub's settings (`--only github`, `--apply-github`), else 0 with the note;
   - "Nothing to do." stays exactly as today when nothing changes and nothing was refused (`inv_1002d669`, `inv_4a53ca43`, `inv_ebe83d45` check it).

---

#### Change D: repositories in an organisation (findings 9 to 11)

**Today.** GitHub's answers reach the person as `GitHubError` text (`swerepo/github.py:510-515`). `init` and `check` read only SWERepo's own rulesets (`find_ruleset`), never the organisation's. SWERepo never turns CodeQL on.

**Design.**
1. **Plain causes** (finding 9), through `github.explain` (change C.3):
   - **single sign-on:** a 403 whose message mentions SAML → "gh isn't authorised for this organisation's single sign-on: run `gh auth refresh -h github.com`, then authorise the organisation in the browser";
   - **admin rights:** `permissions.admin` is false (read with the repository, no extra call) → the plan marks each GitHub setting "needs a repository admin" before asking anything, and "What's left" says "ask a repository admin to run `swerepo init --only github` (the files in `.github/swerepo/` show what it applies)". Files are still written;
   - **an organisation's enforced setting:** a refusal of a security write that names an organisation policy → "set by your organisation: nothing to do here", a note, never a failure.
2. **The organisation's own rules** (finding 10). With the ruleset read, `init` and `check` also read `rules/branches/<branch>` for each protected branch (GET, one per branch, as CI's job already does) and use `ruleset_source_type`:
   - **shown, not managed:** the plan and `check` list the organisation's rules per branch as information ("organisation: 1 approval, code owners, CodeQL"), never as missing or drift;
   - **a clash is refused before asking:** when the organisation's `allowed_merge_methods` and SWERepo's ruleset leave no merge method on a branch (for example the organisation allows squash and rebase on `release`, SWERepo's `swerepo-release` merge commits only), `init` doesn't apply that ruleset and says why. `check` reports it as a failure (`github.ruleset.clash`);
   - **the mode:** when the organisation requires an approval on a branch and the mode is `solo`, a note that the approval applies anyway (no change to the ruleset).
3. **CodeQL** (finding 11). When an active rule on a protected branch requires code scanning (`code_scanning`, anyone's) and `code-scanning/default-setup` says `not-configured`, `init --only github` offers to turn on CodeQL's default setup (`PATCH repos/{r}/code-scanning/default-setup` with `{"state": "configured"}`), shown and asked like Dependabot, never with `--yes` alone. `check` warns while a required scan has nothing to run it (`github.codeql`). Without such a rule, nothing is offered (question 6).

**Locked rules.** `inv_ebe83d45`: **supersede** to add CodeQL's default setup to the writes that happen only after their own yes, and the reads of `rules/branches/<branch>` and `code-scanning/default-setup` to the reads `check` and `init --dry-run` may make. Its existing cases stay.

---

#### Change E: Copilot billed to each person (finding 12)

**Today.** "Copilot reviews pull requests here?" has two answers:
- **yes:** the ruleset gets `copilot_code_review`, and CI's `copilot-review` waits up to 20 minutes and fails without a review;
- **no:** no rule and no job.

At the owner's company, Copilot reviews come from each person's own Copilot, and a person whose credits run out gets no review. With yes, their pull requests could never merge.

**Design: three answers,** recorded as `[github] copilot_review = "required" | "advisory" | "off"` (`--copilot-review`, `--copilot-review=advisory`, `--no-copilot-review`; today's `true`/`false` read as `required`/`off`):
- **required** (0.2.0's yes): unchanged.
- **advisory** (new): no `copilot_code_review` rule. CI's `copilot-review` (`job-copilot-review@4`) waits only while a Copilot review is coming: Copilot is among the requested reviewers (the GraphQL read it already makes) or has started (`copilot_work_started` on the timeline). It passes as soon as a review is in, and **passes with a warning** when no review is coming or after 20 minutes, never failing for a missing review. Resolved threads stay required where the mode asks for them, so comments that do arrive are still answered.
- **off** (0.2.0's no): unchanged.

**The default,** from the detection `init` already runs (spec §12): `required` when a `copilot_code_review` rule is there; `advisory` when Copilot reviewed recent pull requests but no rule asks for it (the owner's company); `off` otherwise. In a terminal the question shows the three answers with that default.

**Locked rules.** `inv_e2e894f0` covers the job when the ruleset requests Copilot's review, which advisory never does, so its cases stay. A new rule is proposed for advisory: it never fails for a missing review, waits while one is coming, and passes when it arrives.

---

#### Change F: the release plan (decided)

ADR-20261204-a8d1 (in this branch, PROPOSED), amending ADR-20261203-5e26:
- **v0.3 (0.3.0)** is Phase 10 plus the twelve findings;
- **v0.4** is Phases 11 and 12.

Spec §20, its pointers in §11, §14 and §19, and `docs/PROGRESS.md` follow, in this branch.

**The design's own ADR:** ADR-20261204-8a90 (in this branch, PROPOSED) records changes A to E as decisions. It becomes ACCEPTED, with whatever this review changes, when the owner accepts the design.

---

#### A monorepo with service docs, end to end (after these changes)

```text
 swerepo init --projects services/orders,services/payments --service-docs --protected-branches develop,release
   ├─ root: SPEC.md (spec-system@1: the services and their contracts), docs/adr/, docs/progress/
   ├─ services/orders/   SPEC.md, docs/adr/ (README.md with its own index, TEMPLATE.md)
   ├─ services/payments/ SPEC.md, docs/adr/
   ├─ CI: lint and test per service, in ci-ok; Dependabot: /, /services/orders, /services/payments
   └─ What's left: commit, the ready command, merge with Squash and merge (gh pr merge swerepo-setup --squash),
                   then git switch develop && git pull && swerepo init --only github
 later, in a service:
   swerepo adr new --scope services/orders "Orders keep their own event log"   ► services/orders/docs/adr/ADR-…
```

#### A repository in an organisation, end to end (after these changes)

```text
 swerepo init --protected-branches develop,release          (gh authorised for the organisation's single sign-on)
   ├─ GitHub: you're not an admin here → each setting "needs a repository admin"; files written as usual
   ├─ organisation rules on develop: 1 approval, code owners, CodeQL (shown, not managed)
   ├─ Copilot reviews pull requests here? [advisory]   (reviews seen, no rule: each person's own Copilot)
   └─ What's left: … then ask a repository admin to run swerepo init --only github
 admin: swerepo init --only github
   ├─ ruleset "swerepo" on develop: ci-ok, squash only (the organisation's squash or rebase leaves squash)
   ├─ CodeQL's default setup: turn on? (a rule requires code scanning; not configured)
   └─ ruleset "swerepo-release": waiting for develop → release
```

#### Questions for the reviewer

1. Change A: is `--service-docs` (opt-in, asked when two or more projects are listed) the right trigger, or should every listed project get its own docs by default once there are two?
2. Change B.3: is "say it in What's left" enough for the first `develop` → `release` pull request, or is there a safe way for the job to tell that case apart without reading the base (ADR-20261126-c228)?
3. Change E: can `advisory` be gamed? A person who turns off their own Copilot gets no review and passes with a warning. Is a warning on the pull request enough for a mode the team chose on purpose?
4. Change A.8: anything SWERepo should do for SeamSpec in a monorepo now, before SeamSpec has per-folder runners?
5. Anything in the locked rules' tests (`inv_ebe83d45`, `inv_e2e894f0`, `inv_1002d669`, `inv_4a53ca43`, `inv_5c45ea08`, `inv_7bc9c95a`) that this design would break without saying so?
6. Change D.3: CodeQL offered only where a rule requires code scanning, or offered on every public repository (where it's free)?
7. Change E's default: detection as designed (`advisory` when reviews are seen without a rule), or always ask with no default? Give your recommendation and why; the owner decides.

---

### Reviewer findings (design round 1)

**Reviewer:** Gemini · **Date:** 2026-12-05 · **Branch:** `phase-10/design`

#### Strengths

- **Grounded in live GitHub evidence (`CODE_REVIEW.md:29-46`):** Reading an actual enterprise repository's `rules/branches/develop`, SAML 403, `permissions.admin`, `code-scanning/default-setup`, and per-user Copilot behaviour before designing keeps Changes B–E anchored in real failure modes rather than hypothetical ones.
- **Right architectural boundaries across Changes A–E:** Keeping `docs/progress/` single-tier at the root (`one file per PR` already avoids collisions), leaving service-folder `CODEOWNERS` to the team while keeping SWERepo's block strictly governance-only, deferring multi-runner SeamSpec until SeamSpec ships per-runner `cwd`, and showing (never managing) organisation rulesets all preserve SWERepo's core principles.
- **Preserving `ADR-20261126-c228` on the first `develop → release` PR (Change B.3):** Naming the one-time `gh pr edit <number> --add-reviewer @copilot` step in `"What's left"` rather than reading `pull_request.base` in `job-copilot-review` keeps the retargeting hole closed without complicating CI.

#### P10-D01 · blocker · `CODE_REVIEW.md:138-145` (`.seamspec/tests/test_inv_e2e894f0.py:29-42, 99-107, 242-248, 421-431`, `swerepo/state.py:602-604`, `swerepo/init.py:2343-2348, 2585-2589`, `swerepo/check.py:546-602`)
**Change E (`copilot_review = "required" | "advisory" | "off"`) breaks locked critical rule `inv_e2e894f0` in three places and collides with `ruleset.json`-as-truth in `init`, `state` and `check`**

- **Failing scenario:**
  `CODE_REVIEW.md:145` states that `inv_e2e894f0` needs no supersede because *"advisory never [requests Copilot in the ruleset], so its cases stay"*. Auditing `.seamspec/tests/test_inv_e2e894f0.py` and the current `copilot_review` pipeline exposes four collisions:
  1. *`env:` allow-list in `inv_e2e894f0` (`.seamspec/tests/test_inv_e2e894f0.py:29-42, 99-107`):* Because neither `advisory` nor an unapplied `required` ruleset has a `copilot_code_review` rule on GitHub, `job-copilot-review@4` must know which mode it was rendered for (`inv_e2e894f0:336-349` asserts that an unapplied `required` workflow reads `rules/branches/<default>` once and exits `0` immediately without calling GraphQL, `/reviews`, or `sleep`). If `job-copilot-review@4` passes that mode via a new `env:` entry, `_job_env()` (`test_inv_e2e894f0.py:105`: `assert value in github, f"{name} reads {value}, which this test doesn't know"`) fails every test in `inv_e2e894f0` immediately.
  2. *Offline / `"couldn't tell"` default in `inv_e2e894f0` (`CODE_REVIEW.md:143` vs `.seamspec/tests/test_inv_e2e894f0.py:242-248, 310-318`):* Line 143 specifies: *"`required` when a `copilot_code_review` rule is there; `advisory` when Copilot reviewed recent pull requests but no rule asks for it; `off` otherwise."* In `test_inv_e2e894f0.py:242-248` (`make_plan(root, only=["ci", "github"], hosts=[])` with no GitHub remote), GitHub cannot be read (`hub is None`), and the locked test asserts that `swerepo-ci.yml` gets the blocking `required` wait (failing after 40 tries). Turning `"couldn't tell"` (or `200` on `copilot/code-review/settings` with 0 PRs) into `"off"` breaks `inv_e2e894f0` and reverses `P9-D07` / `P9-D12`.
  3. *`ruleset.json` without `copilot_code_review` (`test_inv_e2e894f0.py:421-431` vs `swerepo/init.py:2343-2348, 2585-2589` and `swerepo/check.py:546-602`):* Today, `files.copilot_review` (`init.py:1407-1409`) reads `has_copilot_review(ruleset)`: whenever `ruleset.json` has no `copilot_code_review` rule, `init` sets `copilot = False`, removes `copilot-review` from `swerepo-ci.yml`, overwrites `[github] copilot_review = false` (`init.py:2585-2589`), and `check` (`_copilot_wait`, `check.py:597-600`) fails `ci.copilot-review` (`"swerepo-ci.yml waits for a Copilot review the ruleset doesn't request"`). Yet `test_inv_e2e894f0.py:421-431` (`test_the_committed_ruleset_decides`) writes a `ruleset.json` without `copilot_code_review` (and no `.swerepo.toml`) and asserts `copilot-review` is omitted!
  4. *State validation and CLI flag parsing (`swerepo/state.py:602-604`, `swerepo/cli.py:476-479`):* `State._validate()` currently rejects any non-`bool` `[github] copilot_review` (`must be true or false`), `values.ci_copilot_review` / `rebuild.py` store `"true"`/`"false"`, and Typer cannot combine a bare boolean `--copilot-review/--no-copilot-review` pair with `--copilot-review=advisory` on the same option without custom option handling.
- **Recommendation:**
  1. Either plan a **supersede of `inv_e2e894f0`**, or keep `inv_e2e894f0` green without superseding by: (a) baking the mode into `job-copilot-review@4`'s `run:` script (`MODE="required"` / `MODE="advisory"` in shell, or a separate `ci/job-copilot-review-advisory@4` fragment) rather than adding an `env:` key; (b) keeping `"couldn't tell"` (`hub is None` or failed GraphQL read) and `200` on `copilot/code-review/settings` mapped to `"required"`; and (c) resolving `copilot_review` when `ruleset.json` exists as: `"required"` if `has_copilot_review(ruleset)` is `True`, `"advisory"` if `has_copilot_review(ruleset)` is `False` **and** `[github] copilot_review == "advisory"` (and `--no-copilot-review` wasn't given), else `"off"` (satisfying `test_the_committed_ruleset_decides`), while updating `check._copilot_wait` (`swerepo/check.py:590-602`) to expect the `copilot-review` job for both `"required"` and `"advisory"`.
  2. Update `State._validate()` to accept `bool | Literal["required", "advisory", "off"]` for `[github] copilot_review`, record `ci_copilot_review` (`"required" | "advisory" | "off"`, treating legacy `"true"`/`"false"` in `rebuild.py` as `"required"`/`"off"`), and check Typer's exact CLI spelling (e.g. `--copilot-review [required|advisory|off]` plus `--no-copilot-review`, or `--copilot-review` / `--copilot-advisory` / `--no-copilot-review`, since Click/Typer options don't natively take an optional value without `is_flag=False` + `flag_value`).
  3. Also include Change E's new three-choice terminal prompt in the planned **supersede of `inv_ebe83d45`**, since `.seamspec/tests/test_inv_ebe83d45.py:290` asserts the exact string `"Copilot reviews pull requests here? [Y/n]"`.
- **Developer response:** **Fix**, keeping `inv_e2e894f0` green with no supersede (your option), and **push back** on two details: how the choice is recorded and the prompt.
  1. **The job:** advisory is its own fragment, `ci/job-copilot-advisory@4`, rendered as a job still named `copilot-review`, so `ci-ok`'s `needs:` and the required check don't change. Its `env:` block reads only the expressions the required job already reads; the choice is in which fragment is rendered, never in a new `env:` key. `job-copilot-review@4` changes words only (C.1).
  2. **The default:** my "`off` otherwise" was wrong: it would reverse P9-D07 and P9-D12. It becomes your four cases (answer 7): `required` on an active `copilot_code_review` rule, a `200` from `copilot/code-review/settings`, or when GitHub couldn't be read; `advisory` when the rules and the last 30 pull requests were read, no rule or `200` was found, and Copilot reviewed one of them; `off` when the pull requests were read and showed no Copilot.
  3. **The committed ruleset still decides:** a `copilot_code_review` rule in `ruleset.json` means required; none, with advisory recorded in `.swerepo.toml`, means advisory; none otherwise means off (`test_the_committed_ruleset_decides` records nothing, so it stays off). `check._copilot_wait` expects the job for both required and advisory, and checks it is the right fragment.
  4. **Recording (push back):** `[github] copilot_review` stays `true`/`false`, and a new `[github] copilot_advisory = true` says a yes is advisory. Flags: `--copilot-review/--no-copilot-review` unchanged, plus `--copilot-advisory/--no-copilot-advisory` (`--copilot-advisory` with `--no-copilot-review` is wrong usage, exit 2). Why: `State._validate`, `GITHUB_FLAGS`, `rebuild.py`'s `"true"`/`"false"` and every 0.2.0 record stay as they are, with nothing to migrate, and Typer needs no option that takes an optional value. The ruleset gets `copilot_code_review` only when `copilot_review` is true and `copilot_advisory` isn't.
  5. **The prompt (push back):** "Copilot reviews pull requests here? [Y/n]" stays word for word, and no question is added, so `inv_ebe83d45`'s terminal answers still line up. A yes takes the detected kind, and the line before the question says which and how to change it: "Copilot reviewed recent pull requests but no rule asks for it: CI will wait only while a review is coming (advisory). `--no-copilot-advisory` makes every pull request wait for one." So the `inv_ebe83d45` supersede doesn't need to change line 290.
- **Reviewer:** Accept *(both push-backs hold up against `state.py`, `cli.py`, `test_inv_e2e894f0.py` and `test_inv_ebe83d45.py:288-290`; see `P10-D08` on `rebuild.py` inputs, `github/ruleset@3`, `files.copilot_review`, `ci_along` rewrites, and clearing `copilot_advisory`)*

#### P10-D02 · blocker · `CODE_REVIEW.md:105-107, 118, 126` (`.seamspec/tests/test_inv_ebe83d45.py:48-50, 86, 201-278`, `swerepo/cli.py:516, 556`)
**Changes C.3 and D.1 break 7 of 9 existing tests in `inv_ebe83d45` and would fail `swerepo init --only github --yes` when `--apply-github` was not asked**

- **Failing scenario:**
  1. *`permissions.admin` is `False` in `inv_ebe83d45`'s existing fixtures (`.seamspec/tests/test_inv_ebe83d45.py:86, 109`):* `CODE_REVIEW.md:118` specifies that when `permissions.admin` is `false`, `init` marks each GitHub setting `"needs a repository admin"` before asking anything and applies nothing, while line 126 states `inv_ebe83d45`'s *"existing cases stay"*. In `test_inv_ebe83d45.py`, `_setup(..., admin: bool = False)` sets `"permissions": {"admin": False}` in **7 of the 9 test functions** (`lines 202, 268, 283, 319, 451, 572, 631, 662, 734` — and `Hub` in `tests/test_protected_branches.py:69` does the same) while asserting that `init`/`update --yes --apply-github` and interactive `y` prompts ask and send `POST`/`PUT` rulesets, `PATCH` merge settings, and security settings. Those 7 tests will immediately fail unless updated in the supersede.
  2. *`exit 1` and `"Nothing applied: <cause>"` on `--only github` without `--apply-github` (`CODE_REVIEW.md:106` vs `.seamspec/tests/test_inv_ebe83d45.py:224-228`):* Line 106 specifies `"Nothing applied: <cause>"` and **exit code 1** *"when the person asked for GitHub's settings (`--only github`, `--apply-github`)"*. In non-interactive `swerepo init --only github --yes` (without `--apply-github`), the user is only writing/checking `.github/` files (`--yes` alone never applies GitHub settings, `de_00bb3c21`). On a second run (`test_inv_ebe83d45.py:227-228`), or for a non-admin / GitHub Free user generating `.github/` files in a script, exiting `1` on `--only github --yes` breaks `inv_ebe83d45` and breaks file-only setup. Likewise, when `--apply-github` *is* passed and a ruleset is merely **waiting for `swerepo-ci.yml`** (`test_inv_ebe83d45.py:376-379, 580-581`) or a security write hits an **organisation's enforced policy** (`CODE_REVIEW.md:119`: *"a note, never a failure"*), `init` must still exit `0`.
  3. *Unstubbed `GET repos/{r}/rules/branches/<branch>` in `inv_ebe83d45` (`.seamspec/tests/test_inv_ebe83d45.py:48-50`):* `FAKE` in `test_inv_ebe83d45.py` exits `1` (`Not Found`) on any GET endpoint not in `responses.json`. If Change D.2's new `rules/branches/<branch>` reads in `init` and `check` don't catch `GitHubError` independently of `find_ruleset()` / `repo()`, `_github_apply` and `_github_live` will abort with `"can't read GitHub's settings"`.
- **Recommendation:**
  1. Narrow Change C.3's `"Nothing applied: <cause>"` + exit `1` to runs where **applying to GitHub was actually requested** (`--apply-github`, or an interactive terminal run with `--only github` and no file writes) **and** a GitHub refusal blocked applying (`GitHub Free 403`, `SAML 403`, `permissions.admin is False`, `ruleset clash`, or a `403`/`404`/`422` write failure other than an org-enforced security setting). Keep exit `0` when `ctx.apply_github` is `False` (including `init --only github --yes`), when `--dry-run` is set, when rulesets are only waiting for `swerepo-ci.yml`, and when an org policy already enforces a security setting.
  2. Note explicitly in `inv_ebe83d45`'s supersede plan (`CODE_REVIEW.md:126`) that `_setup` in the existing write tests moves to `admin=True` (matching GitHub's real permission requirement), paired with dedicated `admin=False` tests proving `init` and `update` send zero writes even under `--yes --apply-github`.
  3. Catch `GitHubError` around `rules/branches/<branch>` and `code-scanning/default-setup` reads so a `404` / `403` (other than SAML/Free when explaining why nothing could be read) degrades cleanly without aborting ruleset comparison.
- **Developer response:** **Fix** points 2 and 3. **Push back** on point 1's design, not on the finding.
  1. **Admin rights (push back):** `permissions.admin` being false no longer blocks anything before asking. An organisation can give someone who isn't an admin a custom role that edits rulesets, so `admin: false` doesn't mean GitHub will refuse; and the locked test's fixtures (not an admin, writes accepted) stay valid with no change. The design becomes:
     - when `admin` is false, the plan says once, before "Apply?": "GitHub says you're not an admin here: it may refuse these settings";
     - the first write GitHub refuses with 403 or 404 goes through `github.explain` ("needs a repository admin, or a role that can edit rules: ask one to run `swerepo init --only github`"), and no more GitHub writes are sent in that run;
     - "What's left" says the same.
     The refusal cases are new cases in the `inv_ebe83d45` supersede (already planned for CodeQL); its existing cases are unchanged.
  2. **The exit code:** as recommended. Exit 1 and "Nothing applied: <cause>" only when applying was asked (`--apply-github`, or a yes in a terminal) and GitHub refused a write: GitHub Free, single sign-on, missing rights, a ruleset clash, or a 403/404/422 other than an organisation-enforced security setting. Exit 0 with `--yes` alone (so `init --only github --yes` stays 0 with "Nothing to do." on run 2), with `--dry-run`, while a ruleset waits for `swerepo-ci.yml`, and for an organisation-enforced setting.
  3. **The new reads:** each read of `rules/branches/<branch>` and `code-scanning/default-setup` catches `GitHubError` on its own. A failed read means "couldn't tell" (`?` in `check`, nothing shown in the plan), and never stops the ruleset comparison.
- **Reviewer:** Accept *(custom repository roles genuinely set `permissions.admin: false` while allowing ruleset edits, and warning instead of blocking upfront keeps all 7 `admin=False` fixtures in `test_inv_ebe83d45.py` unchanged; see `P10-D09` on runs that wrote files before a GitHub write refusal and on per-item interactive confirmation)*

#### P10-D03 · blocker · `CODE_REVIEW.md:60-72, 164-168` (`swerepo/init.py:1561-1567, 2250-2251`, `swerepo/state.py:584-599`, `swerepo/prrules.py:157-176`)
**Change A (`--service-docs`, `--projects`, `github/dependabot@3`, and per-service PR rules) fails on staged runs, uv workspaces / rootless monorepos, and multi-service PRs**

- **Failing scenario:**
  1. *Staged runs and `update` with `--projects` / `--service-docs` (`swerepo/init.py:2250-2251`, `swerepo/cli.py:860-879`):* Today, `make_plan()` raises `UsageError("--projects gives Python projects their own CI jobs: it needs the ci component")` whenever `"ci"` isn't in `components`, and `swerepo update` has no `--projects` flag at all. On the staged team path (`SWEREPO-SPEC.md` §10: step 2 is `swerepo init --only docs,agents`), `swerepo init --only docs,agents --projects services/orders,services/payments --service-docs` fails with exit `2`! Conversely, if a project is added later via `swerepo init --only ci --projects a,b,c` when `[projects] service_docs = true` is already recorded, `c/docs/adr/` and `c/SPEC.md` aren't created until `docs` runs, and `--service-docs` with zero listed projects has no specified behaviour.
  2. *Dependabot `directories:` in uv workspaces vs rootless monorepos (`CODE_REVIEW.md:72, 168`, `swerepo/init.py:1561-1567`):*
     - Today `init.py:1561` sets `ecosystem = "uv" if (ctx.root / "uv.lock").is_file() else "pip"`. In a multi-service monorepo where the root has **no** `uv.lock` (or no root Python manifest at all, only `services/orders/uv.lock` and `services/payments/uv.lock`), `(ctx.root / "uv.lock").is_file()` is `False` (picking `pip` instead of `uv`), and including `"/"` in `directories:` makes Dependabot fail on `/` because `/` has no manifest/lockfile!
     - Conversely, in a uv workspace (one root `uv.lock`, no `services/*/uv.lock`) or a single-project repo, only `"/"` has `uv.lock` (note `CODE_REVIEW.md:168` shows `/, /services/orders, /services/payments` without mentioning whether they are workspace members or standalone locks, and `ADR-20261204-8a90:27` says *"Every listed project is covered by Dependabot (`directories:`)"* unconditionally, including `pip` projects without `uv.lock`).
     - In `swerepo/init.py:1564` and `swerepo/rebuild.py`, `dependabot_inputs` currently records only `{"python_ecosystem": ecosystem}`: if `dependabot@3` renders a dynamic list of directories without recording `directories` in `inputs`, `rebuild.rebuild()` cannot reconstruct `dependabot@3` on `swerepo update` / `swerepo diff`.
  3. *`[projects.adopted."<project>"]` path relativity, `State._validate()`, and `--no-service-docs` (`CODE_REVIEW.md:61`, `swerepo/state.py:584-599`, `swerepo/spec.py:81-84`):* `State._validate()` currently rejects any key under `[projects]` outside `inputs`, `ignore`, `listed`, `not_covered`. The design doesn't state whether `[projects.adopted."services/orders"]` stores paths **relative to the service** (`adr_dir = "doc/adr"`, `spec = "docs/SPEC.md"`) or **relative to the repo root** (`"services/orders/doc/adr"`), how `specs.how_to_choose()` names `[projects.adopted."<project>"]` when a service has multiple candidate specs, or what happens on `--no-service-docs` after service docs were created.
  4. *PR dependency rule across multiple services and when `service_docs` is off (`CODE_REVIEW.md:69`, `swerepo/prrules.py:157-176`):*
     - If one PR adds dependencies to **both** `services/orders/pyproject.toml` and `services/payments/pyproject.toml`, an ADR in `services/orders/docs/adr/` alone must **not** satisfy `services/payments` (only an ADR in `services/payments`'s ADR folder or the root ADR folder satisfies `services/payments`).
     - When `[projects] listed` is non-empty and `service_docs` is **`false`** (the default!), listed projects have no `<project>/docs/adr/`: a new dependency in `<project>/pyproject.toml` must require an ADR in the **root** `adr_dir` (`[adopted] adr_dir` or `docs/adr`), and when `service_docs` is `true`, check `<project>`'s adopted `adr_dir` if one is recorded.
- **Recommendation:**
  1. Allow `--projects` whenever any component that uses `[projects] listed` (`ci`, `docs`, `agents`, `github`) is in `components` (recording `[projects] listed` on `docs`/`github` runs too, and adding `--projects` to `update` or documenting `init` as the way to add one); refuse `--service-docs` with `UsageError` (exit `2`) when no projects are listed (neither `--projects` nor `[projects] listed`) or when neither `docs` nor `agents` is in the run; and when `--no-service-docs` is given later, keep existing service files on disk, stop requiring `docs.adr.<project>` / `docs.spec.<project>` in `check`, and refuse `adr new --scope`.
  2. For `github/dependabot@3`: collect directories per ecosystem (`uv` for root/`listed` folders with `uv.lock`; `pip` for root/`listed` folders with `pyproject.toml` or `requirements*.txt` and no `uv.lock`, excluding uv workspace member folders covered by a root `uv.lock`), include `"/"` **only** when the root itself has that ecosystem's manifest/lockfile, keep `directory: /` when the resulting list is `["/"]` so single-project repos don't churn, and record the rendered directory list in `.swerepo.toml`'s `files.".github/dependabot.yml".inputs` so `rebuild.py` is exact.
  3. Define `[projects.adopted."<project>"]` (`adr_dir`, `spec`) as **service-relative** (validated with `check_path` and `inside(root / project, root / project / rel)` in `State._validate`, `init`, `check`, and `adr`), pass sliced `detection.files` into `specs.find` per service so git isn't invoked N times, and check each listed project's new `[project].dependencies` independently against `(service_adr_changed[project] if service_docs else False) or root_adr_changed`.
- **Developer response:** **Fix**, all four.
  1. **Staged runs:** `--projects` is accepted whenever `ci`, `docs`, `agents` or `github` is in the run, and recorded under `[projects] listed` whichever it is, so `init --only docs,agents --projects … --service-docs` works. `update` gets no `--projects`: adding a project is `init --projects` (the spec says so). `--service-docs` needs listed projects (given or recorded) and `docs` in the run, or it's wrong usage (exit 2). A project added later while service docs are on gets its folders when `docs` runs; until then `check` reports `docs.adr.<project>` missing, with `swerepo init --only docs` as the fix. `--no-service-docs` keeps the files on disk, `check` stops asking for them, and `adr new --scope` is refused (exit 2, "service docs are off").
  2. **Dependabot:** as recommended. Each folder's ecosystem: `uv` where it has `uv.lock`; `pip` where it has `pyproject.toml` or `requirements*.txt` and no `uv.lock`, unless it is a member of a uv workspace whose root `uv.lock` covers it. `/` is listed only when the root itself has that ecosystem's files. One entry per ecosystem; a list of just `/` is written as `directory: /`. The lists are recorded in the file's `inputs` so `rebuild.py` renders exactly what was written.
  3. **`[projects.adopted."<project>"]`:** paths relative to the project (`adr_dir = "doc/adr"`), checked with `check_path` and kept inside the project in `State._validate`, `init`, `check` and `adr`. `State._validate` accepts `service_docs` (true or false) and `adopted` (a table per listed project). `specs.find` runs per project on the slice of `detection.files` already read, so git isn't asked again for each project.
  4. **Dependencies per project:** each listed project's new dependencies are checked on their own. An ADR in the root's ADR folder satisfies any project; an ADR in a project's own folder satisfies only that project, and only while service docs are on. With service docs off, the root's ADR folder is the only one. The root `pyproject.toml` rule is unchanged.
- **Reviewer:** Accept

#### P10-D04 · should-fix · `CODE_REVIEW.md:140` (`swerepo/templates/ci/job-copilot-review/3.yml:114-149`, `swerepo/github.py:124-135`)
**Change E (`advisory` Copilot job): startup race with `reviewRequests`, stale-commit review short-circuit on new pushes, unverified `copilot_work_started` timeline read, and `solo` thread resolution**

- **Failing scenario:**
  1. *Startup race at `t = 0s`:* When a PR is opened or synchronized, GitHub Actions often starts `copilot-review` within 1–2 seconds, *before* GitHub's per-user Copilot integration attaches `copilot-pull-request-reviewer` to `reviewRequests`. If `job-copilot-review@4` checks `reviewRequests` once at `t = 0s` and immediately exits `0` (`"no review is coming"`), it will skip waiting on PRs where Copilot review is in fact about to start.
  2. *Second push passing immediately on push 1's review:* In `advisory` mode, no branch rule sets `review_on_push: true`. If `advisory` checks for a Copilot review of *any* commit, then on push 2 — even while Copilot IS in `reviewRequests` actively reviewing push 2 — the job will see push 1's old review on attempt 1 and pass immediately, letting the PR merge before push 2's Copilot comments arrive.
  3. *`copilot_work_started` timeline event and permissions:* `job-copilot-review` grants only `permissions: pull-requests: read` (`inv_e2e894f0:258`). On GitHub, `copilot_work_started` (`CopilotWorkStartedEvent`) is an issue/PR timeline event primarily associated with Copilot coding agent (`copilot-swe-agent`) rather than `copilot-pull-request-reviewer`, and issue timeline reads on private org repos can require `issues: read` or return nothing for code review. Meanwhile, for `copilot-pull-request-reviewer`, Copilot stays in GraphQL `reviewRequests` (or has a `PENDING` review in `/reviews`) until its review is submitted or dropped.
  4. *`solo` mode's `required_review_thread_resolution` (`CODE_REVIEW.md:140` vs `swerepo/github.py:130`):* Line 140 states *"Resolved threads stay required where the mode asks for them, so comments that do arrive are still answered."* In `swerepo/github.py:130`, `solo` mode currently sets `required_review_thread_resolution = mode == "team" or settings.copilot_review`. If `advisory` sets `settings.copilot_review = False` in order to omit the `copilot_code_review` rule, `solo` mode will silently drop `required_review_thread_resolution: true` too!
- **Recommendation:**
  1. In `advisory` mode, check `/reviews` (including `.state == "PENDING"` as a sign a review is in progress!) and GraphQL `reviewRequests`: if neither shows Copilot on the first check, wait **one** 30-second interval and check once more before concluding no review is coming and passing with `::warning`.
  2. Whenever `reviewRequests` currently lists `copilot-pull-request-reviewer` (or a `PENDING` Copilot review exists for `HEAD_SHA`, or `copilot_review_on_push` is enabled), wait for a submitted (`.state != "PENDING"`) Copilot review of `HEAD_SHA` (or until `reviewRequests` no longer lists Copilot), rather than passing immediately on an older commit's review.
  3. Drop `copilot_work_started` unless the owner's read-only check on the work PR (`CODE_REVIEW.md:45`) shows `copilot-pull-request-reviewer` actually emits it under `pull-requests: read` and removes itself from `reviewRequests` *before* posting its review; GraphQL `reviewRequests` + `/reviews` (`PENDING` vs submitted) needs no new permission.
  4. Separate ` Settings.copilot_rule: bool` (`copilot_review == "required"`) from `Settings.resolve_threads: bool` (`mode == "team" or copilot_review != "off"`), so `solo` + `advisory` keeps `required_review_thread_resolution: true` while omitting `copilot_code_review` from `ruleset.json`.
- **Developer response:** **Fix** points 1, 2 and 4. **Push back** in part on point 3.
  1. **The startup race:** when neither `reviewRequests` nor `/reviews` shows Copilot on the first read, the advisory job waits one 30-second pause and reads once more before passing with the warning.
  2. **A later push:** while Copilot is requested, or a `PENDING` Copilot review exists, the job waits for a submitted Copilot review of `HEAD_SHA`; an earlier commit's review doesn't end the wait. When no review is coming and an earlier commit's review exists, it passes with a note saying so.
  3. **`copilot_work_started` (push back in part):** the event does come from Copilot's code review, not only the coding agent. This repository's PR #38 timeline, read today: `review_requested` (Copilot) 03:12:45, `copilot_work_started` 03:13:17, `reviewed` by Copilot 03:16:00. Your permission point stands, though: whether the job's `pull-requests: read` token can read the timeline isn't verified. So the job relies on `reviewRequests` and `PENDING` reviews. The timeline is read only if the build shows, on the trial repository, that this token reads it. Otherwise it's left out, and no permission is added.
  4. **Resolved threads:** `Settings` gets `copilot_rule` (yes and not advisory) and `resolve_threads` (team, or Copilot not off), so `solo` with advisory keeps `required_review_thread_resolution: true` and has no `copilot_code_review` rule.
- **Reviewer:** Accept *(PR #38's timeline confirms `copilot_work_started` on code review, and gating timeline reads on `pull-requests: read` without adding permissions is right; see `P10-D08` on rebuilding `solo` + `advisory` rulesets and `P10-D10` if the timeline event is used)*

#### P10-D05 · should-fix · `CODE_REVIEW.md:120-125` (`swerepo/github.py:532-539`, `swerepo/init.py:1701-1735`, `swerepo/check.py:970-1045`)
**Changes D.2 and D.3: org `pull_request` rules without `allowed_merge_methods`, resolving a merge-method clash via settings-as-code, caching `branch_rules`, and CodeQL API edge cases**

- **Failing scenario:**
  1. *Optional `allowed_merge_methods` in org rulesets (`CODE_REVIEW.md:122`):* In GitHub's `rules/branches/<branch>` response, `parameters.allowed_merge_methods` on a `pull_request` rule is optional (rulesets created before GitHub added merge-method restrictions omit the key, meaning all repo-enabled methods are allowed). Treating a missing key as `[]` would falsely report `github.ruleset.clash` on every branch; and if `init` / `check` hardcode `{"squash"}` / `{"merge"}` instead of reading `committed`'s own `allowed_merge_methods`, a team whose org forbids merge commits on `release` (allowing `["squash", "rebase"]`, as on the owner's `develop` in line 41) has no way to resolve `github.ruleset.clash` by editing `ruleset-release.json` to `["rebase"]`.
  2. *Duplicate `rules/branches/<branch>` calls (`CODE_REVIEW.md:120`, `swerepo/github.py:532-578`):* `init` and `check` already call `branch_rules(branch)` in `copilot_signs`, `copilot_on_push`, `branch_requests_copilot`, and `_copilot_on_push`. Adding org-rule display, clash checking, and CodeQL detection without caching `branch_rules` per branch on `GitHub` (like `self._repo` at `github.py:527-530`) would issue 3–4 identical GETs per branch in one run.
  3. *CodeQL Default Setup (`CODE_REVIEW.md:124`):*
     - A `code_scanning` rule's `parameters.code_scanning_tools` lists tool names (e.g. `[{"tool": "CodeQL", ...}]` vs `[{"tool": "Semgrep", ...}]`). If the rule requires only a third-party scanner and not `"CodeQL"`, enabling CodeQL Default Setup won't satisfy the rule.
     - Existing enterprise repositories frequently run CodeQL via an Actions workflow (`.github/workflows/codeql*.yml` with `github/codeql-action/analyze`), where `GET code-scanning/default-setup` *still* returns `"state": "not-configured"`. Turning on Default Setup alongside workflow-based CodeQL either fails with `422` or causes GitHub to reject SARIF uploads from the existing workflow, and `check` (`github.codeql`) would falsely warn *"nothing runs it"*.
     - `GET code-scanning/default-setup` returns `403`/`404` to non-admins and `languages: []` when no CodeQL language is present; and `PATCH {"state": "configured"}` returns `202 Accepted` (`{"run_id": ..., "run_url": ...}`) while an async Actions run finishes configuring CodeQL (`state` stays `"not-configured"` briefly until that run completes).
- **Recommendation:**
  1. Default a missing `allowed_merge_methods` parameter on an org `pull_request` rule to `{"merge", "squash", "rebase"}`, intersect against the committed ruleset's own `allowed_merge_methods`, and in `github.ruleset.clash`'s fix note tell the user they can edit `allowed_merge_methods` in `.github/swerepo/ruleset-release.json` (or `ruleset.json`) to match the organisation's allowed methods.
  2. Cache `branch_rules(branch)` per branch on `GitHub` for the lifetime of one `GitHub` instance.
  3. Offer CodeQL Default Setup (and warn in `github.codeql`) only when: (a) an active `code_scanning` rule on a protected branch names `"CodeQL"` in `parameters.code_scanning_tools` (or omits `code_scanning_tools`), (b) no workflow in `.github/workflows/` already uses `codeql-action`, and (c) `GET code-scanning/default-setup` returns `"state": "not-configured"` with non-empty `languages` (`403`/`404` on GET becomes `?` or silent for non-admins; `403`/`422`/`409` on `PATCH` goes through `github.explain` / `by_hand`; `200`/`202` reports that GitHub started enabling CodeQL default setup).
- **Developer response:** **Fix**, all three.
  1. **Merge methods:** a missing `allowed_merge_methods` on an organisation's `pull_request` rule means all three are allowed. The clash test intersects the organisation's methods with the committed file's own `allowed_merge_methods`, never a hard-coded one. `github.ruleset.clash`'s fix says to edit `allowed_merge_methods` in `.github/swerepo/ruleset-release.json` (or `ruleset.json`) to a method the organisation allows, in a pull request, then run `swerepo init --only github`.
  2. **One read per branch:** `branch_rules(branch)` is cached on the `GitHub` object for its lifetime, like `repo()`.
  3. **CodeQL:** offered, and warned about in `github.codeql`, only when all three hold:
     - an active `code_scanning` rule on a protected branch names CodeQL in `code_scanning_tools`, or names no tool;
     - no workflow in `.github/workflows/` uses `codeql-action`;
     - `default-setup` answers `not-configured` with at least one language.

     A 403 or 404 on the read means "couldn't tell", shown as `?` in `check` and nothing offered. A 403, 409 or 422 on the `PATCH` goes through `github.explain`. A `200` or `202` is reported as "GitHub started turning CodeQL on", and `check` shows `?`, not a warning, until the state reads `configured`.
- **Reviewer:** Accept

#### P10-D06 · should-fix · `CODE_REVIEW.md:87-95` (`swerepo/reminder.py:111-159`, `swerepo/cli.py:374-398`, `swerepo/check.py:1026-1031`)
**Change B edge cases: `--repo` and branch names in setup/release commands, `_copilot_note` under `advisory` and non-active rulesets, and preserving `P9-F01` when `swerepo-release` is already active**

- **Failing scenario:**
  1. *`gh pr merge` with `--path` (`CODE_REVIEW.md:87`):* When `init` or `update` runs with `--path <dir>` from outside the repository, `pullrequest.command` includes `--repo <slug>` (and `cd <dir> &&`), whereas bare `gh pr merge <branch> --squash` without `--repo <slug>` fails outside `<dir>`. Also keep `gh pr merge ...` as a separate numbered step after `push and open the pull request` so `inv_ebe83d45:436-437`'s assertion on the `git push ... && gh pr create ...` step stays green.
  2. *Hardcoded `develop` / `release` and `@copilot` in Change B.3 (`CODE_REVIEW.md:89, 93`):* A team may name `--protected-branches develop,main` (GitFlow) or `--protected-branches staging,qa,prod`, may have `--no-copilot-review` (`off`), or may already have an **organisation** `copilot_code_review` rule covering the release branch (in which case GitHub *does* auto-request Copilot on the first `develop → release` PR without `gh pr edit --add-reviewer @copilot`!).
  3. *`_copilot_note` (`CODE_REVIEW.md:90`, `swerepo/cli.py:374-398`):* Recomputing `copilot_unrequested` after `apply_github` must check that the sent ruleset had `enforcement == "active"` as well as `has_copilot_review(sent)` (applying a hand-edited `"evaluate"`/`"disabled"` ruleset doesn't satisfy `rules/branches/*`), and `_copilot_note` must return `[]` when Copilot is `"advisory"` (since `job-copilot-review@4` doesn't wait on branch rules in `advisory` mode).
  4. *`swerepo-release` waiting vs broken `ci-ok` (`CODE_REVIEW.md:91-94`, `swerepo/check.py:1026-1031`):* Downgrading unapplied `swerepo-release` (`live is None`, `not ready`) from a blocking failure to a `github.ruleset-release.waiting` warning is right (in fact, even before `swerepo` is applied, `github.ruleset` already fails once for the setup PR, so `swerepo-release` waiting never needs to double-fail). Just ensure `check.py:1027` (`if kept and _enforced(live):`) stays ahead of it so an **already-active** `swerepo-release` ruleset on GitHub whose release branch later lost `swerepo-ci.yml` still reports the blocking `github.ruleset-release.ci-ok` `"pull requests can't merge"` error (`P9-F01`).
- **Recommendation:** Pass `--repo <slug>` on `gh pr merge` (as a separate step after `gh pr create`), format Change B.3/B.5's commands from the actual `integration` and release branch names (omitting `gh pr edit <number> --add-reviewer @copilot` when Copilot is `off` or an active rule already requests Copilot on that release branch), return `[]` from `_copilot_note` in `advisory` mode and check `enforcement == "active"` when recomputing after apply, and keep `kept and _enforced(live)` blocking in `check.py:1027`.
- **Developer response:** **Fix**, all four.
  1. `gh pr merge` is its own step after the push-and-open step, with `--repo <slug>` (and the `cd`) whenever the ready command has them, so `inv_ebe83d45`'s assertion on that step stays as it is.
  2. B.3's and B.5's commands use the real branch names. The `gh pr edit <number> --add-reviewer @copilot` step is left out when Copilot is off or advisory, or when an active rule already requests Copilot on the release branch.
  3. `_copilot_note` returns nothing in advisory. Recomputed after an apply, it counts a sent ruleset only when its `enforcement` is `active` and it has `copilot_code_review`.
  4. `if kept and _enforced(live)` stays first, so an active `swerepo-release` whose branch lost `swerepo-ci.yml` still fails `github.ruleset-release.ci-ok` (P9-F01). Only the not-yet-applied case becomes the warning.
- **Reviewer:** Accept

#### P10-D07 · suggestion · `CODE_REVIEW.md:78, 102-103`, `docs/adr/ADR-20261204-8a90-services-keep-their-own-adrs-and-specs-swerepo-works-inside.md:43` (`swerepo/ci.py:704-736`, `swerepo/init.py:640-645`, `.seamspec/tests/test_inv_7bc9c95a.py:72-92`)
**`job-copilot-review@4` needs `ci/workflow@4` for `inv_7bc9c95a`, and `CONTRIBUTING.md` (`docs/contributing@3`) is an unrecorded starter file**

- **What is wrong:**
  1. `swerepo/ci.py:712-735` looks up every CI fragment (`job-copilot-review`, `lint`, `lint-gradual`, `job-governance`, `job-project`) at `ci/workflow`'s own version number (`template.version`), and `.seamspec/tests/test_inv_7bc9c95a.py:120-125` locks `ci/workflow@3`'s exact rendered fingerprint in `tests/released/0.2.0.json`. Adding `job-copilot-review@4` therefore requires `ci/workflow@4` (with `@4` sibling fragments, or explicit fragment-version resolution that leaves `ci/workflow@1..3` untouched), and any new placeholders in `agents/block@5` must have fallback defaults in `rebuild.py` so `0.2.0` records rebuild cleanly (`inv_4a53ca43`).
  2. `ADR-20261204-8a90:43` says new template versions including `CONTRIBUTING.md` *"reach existing repositories through `swerepo update`"*, whereas `CONTRIBUTING.md` is an unrecorded starter file (`swerepo/init.py:640-644`: `init` writes it once and `update` keeps it as `"yours"`). Also in `docs/contributing@3` (`CODE_REVIEW.md:103`), include the SeamSpec `uv tool install` / `seamspec trust` line only when SeamSpec is in use (`seamspec` in `components` or `.seamspec/config.toml` present), and consider using `@@branch_rule@@` (or protected-branch wording) in `docs/contributing@3` line 5 where `2.md` still hardcodes `"the default branch"`.
- **Recommendation:** Pair `job-copilot-review@4` with `ci/workflow@4` (leaving `ci/workflow@1..3` frozen), note in `ADR-20261204-8a90:43` that `CONTRIBUTING.md` is a starter file for new setups rather than updated by `swerepo update`, and gate `docs/contributing@3`'s SeamSpec clone step on SeamSpec being enabled.
- **Developer response:** **Fix**, all of it.
  1. `ci/workflow@4` comes with `@4` fragments (`job-copilot-review@4`, the new `job-copilot-advisory@4`, and the others copied unchanged as `@4`); `ci/workflow@1` to `@3` and their fragments stay frozen. Any new placeholder in `agents/block@5` gets a default in `rebuild.py`, so 0.2.0 records rebuild (`inv_4a53ca43`).
  2. ADR-20261204-8a90's consequences now say `CONTRIBUTING.md` is a starter file: new setups get the "After cloning" section, while existing repositories keep theirs, and the changelog says what to add by hand. The SeamSpec lines appear only when SeamSpec is set up, and line 5 names the integration branch instead of "the default branch".
- **Reviewer:** Accept

#### Answers to the developer's questions

1. **Change A (`--service-docs` opt-in vs default for ≥2 listed projects):** **Keep `--service-docs` opt-in (default `no` in a terminal, off with `--yes`).** Many multi-package Python repos and uv workspaces (`libs/core`, `services/api`) belong to one team where a single root `docs/adr/` and `SPEC.md` are simpler and avoid splitting decisions across folders; multi-team service ownership is the case that wants two tiers, and opt-in keeps 0.2.0 `--projects` behaviour unchanged.
2. **Change B.3 (first `develop → release` PR):** **"Say it in What's left" is enough — don't change the job.** Any attempt to exempt `develop → release` without reading `pull_request.base` (e.g. trusting `head.ref == "develop"` or comparing branch SHAs) either opens a branch-naming spoof or adds API calls for a command (`gh pr edit <number> --add-reviewer @copilot`) that runs **once** in a repository's lifetime and gives a real Copilot review on the first release merge. Just parameterize the branch names and omit the `@copilot` step when Copilot is `off` or an org rule already covers the release branch (`P10-D06`).
3. **Change E (can `advisory` be gamed, and is a PR warning enough?):** **Yes, an author can skip Copilot review in `advisory` mode** (turning off personal auto-review, exhausting credits, or removing `@copilot` before CI checks), **and a `::warning` annotation on the PR is sufficient for a mode chosen deliberately**, provided: (a) in `team` mode a human peer approval still gates the merge and sees the `::warning` annotation, while `required_review_thread_resolution` stays on in both `team` and `solo` (`P10-D04`) so any comments Copilot *does* post still block until resolved; (b) the startup race and stale-commit short-circuit in `P10-D04` are closed; and (c) `SWEREPO-SPEC.md` §17 notes explicitly that `advisory` is visibility, not a hard lock.
4. **Change A.8 (SeamSpec in a monorepo before per-folder runners):** Keeping one root SeamSpec setup is the right call until SeamSpec adds per-runner `cwd`. Two small helps worth including now: (a) make the new hygiene rule for service ADR indexes (`CODE_REVIEW.md:68, 76`) pure `stdlib` + `pytest` reading `.swerepo.toml` and `<service>/docs/adr/` from `ROOT`, so the single root runner verifies every service index with no per-service virtualenv needed; and (b) when a monorepo has no root `[project]` / `.venv` and `ssc.runner_found(root)` is `False`, make the missing-runner hint say SeamSpec runs `pytest` from the repository root.
5. **Locked rules (`inv_ebe83d45`, `inv_e2e894f0`, `inv_1002d669`, `inv_4a53ca43`, `inv_5c45ea08`, `inv_7bc9c95a`):** Checked all six directly against `.seamspec/tests/`:
   - **`inv_e2e894f0`:** Breaks unless `P10-D01` is followed (no new `env:` keys in `job-copilot-review@4`, `"couldn't tell"` stays `"required"`, and `ruleset.json` without `copilot_code_review` stays `"off"` when `.swerepo.toml` doesn't record `"advisory"` — or supersede `inv_e2e894f0`).
   - **`inv_ebe83d45`:** Already planned for supersede (`CODE_REVIEW.md:126`), and that supersede must also update `_setup`'s `admin=False` default in the 7 write tests (`P10-D02`), update line 290's `[Y/n]` Copilot prompt assertion (`P10-D01`), catch `GitHubError` on unstubbed `rules/branches/*` reads, and keep `init --only github --yes` exiting `0` with `"Nothing to do."` on run 2 (`P10-D02`).
   - **`inv_7bc9c95a`:** Stays green once `job-copilot-review@4` is paired with `ci/workflow@4` rather than mutating `ci/workflow@3` (`P10-D07`).
   - **`inv_1002d669`, `inv_4a53ca43`, `inv_5c45ea08`:** Stay green (ensure `rebuild.py` supplies defaults for any new `agents/block@5` inputs so `0.2.0` records rebuild cleanly).
6. **Change D.3 (CodeQL only where required vs every public repo):** **Offer CodeQL Default Setup only where an active rule on a protected branch requires CodeQL scanning (and no workflow already runs `codeql-action`, `P10-D05`).** Offering it on every public repo would add an unasked prompt and Actions load to repos that didn't ask for SAST and risk clashing with custom build setups; offering it when a rule already requires code scanning solves a concrete merge-blocking gap.
7. **Change E's default (recommendation for the owner):** **Recommend detection as designed (with a default in the prompt), refined to four cases so `0.2.0`'s fallback stays intact (`P10-D01`):**
   - **`required`** when an active `copilot_code_review` rule is on a protected branch, `GET copilot/code-review/settings` answers `200`, or **GitHub couldn't be read (`None`)**;
   - **`advisory`** when rules and recent PRs were read, neither rule nor `200` settings appeared, and `copilot-pull-request-reviewer` reviewed at least one of the last 30 PRs;
   - **`off`** when the PR list was read and showed no sign of Copilot.
   *Why:* Every other `init` prompt provides a detected default (and `--yes` requires one anyway). Showing all three choices (`required`, `advisory`, `off`) with the evidence-backed default gives one-Enter setup across org-ruleset repos (`required`), per-user-Copilot orgs (`advisory`), and non-Copilot accounts (`off`) while keeping override trivial.

#### Developer response to the answers

1. **Agreed:** `--service-docs` stays opt-in, as designed.
2. **Agreed:** B.3 stays a step in "What's left", with the real branch names (P10-D06).
3. **Agreed:** spec §17 will say advisory gives visibility, not a lock. The race and the later push are closed (P10-D04), and resolved threads stay required (P10-D04, point 4).
4. **Both helps taken:**
   - the rule for the service indexes is plain Python and pytest, reading `.swerepo.toml` and each `<project>/docs/adr/` from the root;
   - the missing-runner hint says SeamSpec runs pytest from the repository root.
5. **Taken in P10-D01, P10-D02 and P10-D07.** The locked rules after this round:
   - `inv_e2e894f0`: no supersede;
   - `inv_ebe83d45`: supersede, adding CodeQL's write after its own yes, the new reads, and the refusal cases; its existing cases are unchanged;
   - `inv_7bc9c95a`, `inv_1002d669`, `inv_4a53ca43` and `inv_5c45ea08`: unchanged;
   - new rules: the services' ADR indexes and the advisory job.

   All of them together must still run within SeamSpec's 230-second limit; the build times the full set before asking for approvals.
6. **Agreed,** with the three conditions in P10-D05.
7. **For the owner.** I agree with your four cases, and P10-D01 point 2 uses them. With the unchanged `[Y/n]` question (P10-D01, point 5), they decide what a yes means, and the line before the question shows the evidence.

#### Verdict

Not ready to build yet: resolve blockers **P10-D01**–**P10-D03** (Change E's `inv_e2e894f0` / state / `check` interactions and `"couldn't tell"` default, Changes C.3/D.1's `inv_ebe83d45` `admin=False` and `--only github --yes` exit-code rules, and Change A's staged `--projects`, Dependabot `directories:` / `rebuild`, `[projects.adopted]` relativity, and per-service PR dependency checks) and address **P10-D04**–**P10-D07** in round 2 before starting implementation.

---

### Reviewer findings (design round 2)

**Reviewer:** Gemini · **Date:** 2026-12-05 · **Branch:** `phase-10/design`

#### P10-D08 · should-fix · `CODE_REVIEW.md:225, 228-229, 294` (`swerepo/rebuild.py:32-63, 71-111`, `swerepo/github.py:110-187`, `swerepo/init.py:991, 1407-1409, 2331, 2343-2348, 2585-2590`, `.seamspec/tests/test_inv_7bc9c95a.py:120-125`)
**`copilot_advisory` needs optional `rebuild.py` inputs (and new `github` builder versions for `solo` + `advisory`), `files.copilot_review` / `ci_along` plumbing, and clean state resets**

- **Failing scenario:**
  1. *`rebuild.py` and `inv_7bc9c95a` (`CODE_REVIEW.md:228, 294` vs `swerepo/rebuild.py:32-63, 71-111` and `tools/released_snapshot.py:28-66`):* `CODE_REVIEW.md:228` states that `rebuild.py`'s `"true"`/`"false"` stays as it is. Two assembled renders depend on `copilot_advisory`:
     - In `.github/workflows/swerepo-ci.yml` (`ci/workflow@4`), `ci.Inputs` renders `ci/job-copilot-advisory@4` instead of `ci/job-copilot-review@4` when advisory is on. If `rebuild.workflow_inputs` / `workflow_from` doesn't record `copilot_advisory` (omitted when `False`, like `"protected"` at `rebuild.py:45`, so every `0.1.0`/`0.2.0` record and non-advisory render stays byte-identical), `rebuild.rebuild(store, "ci/workflow@4", record.inputs)` rebuilds `job-copilot-review@4`, failing fingerprint verification (`record.rendered`) on `swerepo update` and `swerepo check` — and `tools/released_snapshot.py` won't cover `ci/workflow@4`'s advisory branch for `0.3.0.json`.
     - In `.github/swerepo/ruleset.json` and `ruleset-release.json`, `P10-D04` point 4 (`CODE_REVIEW.md:294`) decouples `Settings.copilot_rule` from `Settings.resolve_threads`, so **`solo` + `advisory`** produces `"required_review_thread_resolution": true` **without** a `copilot_code_review` rule. Neither `"copilot_review": "true"` nor `"copilot_review": "false"` alone in `rebuild.github_inputs` / `_github_from` (`rebuild.py:71-111`) can reconstruct that JSON, and `_ruleset_v1` / `_ruleset_v2` / `_ruleset_release_v1` are locked by `inv_7bc9c95a`.
  2. *Run-1 `files.copilot_review` and switching `required ↔ advisory` (`swerepo/init.py:991, 1407-1409, 1434, 2331, 2343-2348, 2585-2589`):*
     - Today, `files.copilot_review` (`init.py:1407-1409`) returns `github.has_copilot_review(ruleset)` (`False` whenever `ruleset.json` has no `copilot_code_review` rule), and `init.py:2343-2344, 2585-2589` overwrites `copilot` and `[github] copilot_review` from `files.copilot_review`. On run 1 with `advisory`, the newly rendered `ruleset.json` has no `copilot_code_review` rule, so `files.copilot_review` being `False` would drop the `copilot-review` job from `swerepo-ci.yml` and record `copilot_review = false` unless `False` on `has_copilot_review(ruleset)` distinguishes `advisory` (chosen in this run or recorded in `[github] copilot_advisory`, unless `--no-copilot-review` / `--no-copilot-advisory` was given) from `off`.
     - When switching `required ↔ advisory` via `swerepo init --only github --copilot-advisory` or `--no-copilot-advisory`, `given` (`init.py:2331, 1434`) needs `"copilot_advisory"` so `_rewrite_if_asked` rewrites an unchanged `ruleset.json` (and `_not_held` names the flag on an edited one), and `_ci`'s `asked` check (`init.py:991`: `copilot != recorded_wait`) needs to compare `(copilot, advisory)` so `ci_along` rewrites `swerepo-ci.yml` between `job-copilot-review@4` and `job-copilot-advisory@4` even though `bool(copilot)` stayed `True`.
  3. *Clearing `copilot_advisory` when Copilot is off or when `y` overrides a detected `off`:*
     - If `advisory` was detected (or previously recorded) and the user answers `n` at `[Y/n]` or passes `--no-copilot-review`, `[github]` must clear `copilot_advisory` (`false` / absent), never leaving `copilot_review = false` paired with `copilot_advisory = true`. Conversely, when `off` was detected (`[y/N]`, default `N`) and the user types `y` without `--copilot-advisory`, `y` means `required` (`copilot_advisory = false`).
- **Recommendation:** Record `"copilot_advisory": "true"` only when `True` (defaulting to `"false"` when absent, like `"protected"`) in both `rebuild.workflow_inputs` and `rebuild.github_inputs`, add `github/ruleset@3` and `github/ruleset-release@2` (plus `copilot_advisory` snapshot inputs in `tools/released_snapshot.py`) so `0.1.0`/`0.2.0` builders stay untouched under `inv_7bc9c95a`, resolve `(copilot_review, copilot_advisory)` together in `init.py` (`files`, `given`, `_ci`'s `asked`, and `[values]`), and clear `copilot_advisory` whenever `copilot_review` is `false` (or `y` overrides a detected `off` without `--copilot-advisory`).
- **Developer response:** **Fix**, as recommended. Checked: `workflow_inputs` and `github_inputs` record only `copilot_review`, and `_github_from` can't build solo with advisory.
  1. `rebuild.workflow_inputs` and `github_inputs` record `"copilot_advisory": "true"` only when it is on. When it's absent it reads as `"false"`, like `"protected"`, so every 0.1.0 and 0.2.0 record and every render that isn't advisory stays byte-identical.
  2. New builders `github/ruleset@3` and `github/ruleset-release@2` carry `copilot_rule` and `resolve_threads` apart; `@1` and `@2` (and `ruleset-release@1`) stay frozen under `inv_7bc9c95a`. `tools/released_snapshot.py` adds advisory cases for `ci/workflow@4` and the new builders, in `tests/released/0.3.0.json`.
  3. `init` resolves `(copilot_review, copilot_advisory)` together:
     - `files.copilot_review` tells advisory apart from off when the ruleset has no `copilot_code_review` rule: advisory chosen in this run or recorded, and not turned off;
     - `given` includes `copilot_advisory`, so `_rewrite_if_asked` rewrites an unchanged `ruleset.json` and `_not_held` names the flag on an edited one;
     - `_ci`'s `asked` compares the pair, so `ci_along` swaps `job-copilot-review@4` and `job-copilot-advisory@4`.
  4. `copilot_advisory` is cleared whenever `copilot_review` is false. When off was detected, a `y` without `--copilot-advisory` means required.
- **Reviewer:** Accept *(also covers `_ci_pin_only` at `swerepo/init.py:1052`, which rebuilds `swerepo-ci.yml` from `record.inputs`)*

#### P10-D09 · should-fix · `CODE_REVIEW.md:245-249` (`swerepo/cli.py:428-456, 570-613`, `swerepo/init.py:1889-1900`)
**A GitHub write refusal during a run that also wrote files on `swerepo-setup` must not abort before `_pull_request` / `"What's left"` or say `"Nothing applied"`, and `_apply_github` should stop asking on the first refusal**

- **Failing scenario:**
  1. *Files written on `swerepo-setup`, then GitHub refuses a write (`swerepo/cli.py:570-577`, `swerepo/init.py:1898-1899`):* In `cli.py:570-571`, `apply(plan, path)` writes all repository files on `swerepo-setup` *before* `_apply_github(plan, path, yes)` runs. Under `P10-D02` point 1 (`permissions.admin: false` warns rather than blocking upfront), a non-admin running `swerepo init --yes --apply-github` or answering `y` to `"Apply merge settings?"` on run 1 reaches `apply_github`. Today (`init.py:1898-1899`), a `403`/`404` from `hub.apply_settings` or `hub.apply_ruleset` raises `InitError`, jumping to `cli.py:576-577` *before* writing `.git/swerepo/pr-body.md` (`_pull_request`, line 581) or printing `Applied: N file(s) created`, the ready `gh pr create` command, and `"What's left"` (`_reminder`, line 582) — and saying `"Nothing applied: <cause>"` there would be false because files (or an earlier GitHub setting) were already applied.
  2. *Interactive prompt loop (`swerepo/cli.py:428-449`):* `_apply_github` currently collects every `typer.confirm` answer into `chosen` before calling `apply_github(plan, path, chosen)` at line 456. If a non-admin says `y` to `"Apply merge settings?"`, they will still be prompted 4–5 more times (`Dependabot alerts?`, `secret scanning?`, …) before the first `PATCH` runs and fails with `403`.
- **Recommendation:**
  1. Catch `403`/`404`/`422` refusals on ruleset and merge-settings writes inside `apply_github` (routing through `github.explain`, halting remaining GitHub writes in that run on `403`/`404` permission/Free/SAML refusals, and recording the refusal on `plan` for `"What's left"` and exit status) rather than raising `InitError` past `_pull_request` and `_reminder`. Print `"Nothing applied: <cause>"` only when zero files and zero GitHub settings were applied in the run; when files (or earlier GitHub settings) were applied, still print `Applied: …`, the explained GitHub refusal line, the ready PR command, and `"What's left"` before exiting `1`.
  2. In `_apply_github`, send each confirmed setting as its `typer.confirm` is answered (or break out of the prompt loop as soon as `apply_github` hits a `403`/`404` refusal) so a non-admin isn't asked further GitHub confirmations after the first refusal. (Verified against `.seamspec/tests/test_inv_ebe83d45.py`: every existing interactive `y` fixture returns `200`, so per-item applying keeps the exact same prompt and request order.)
- **Developer response:** **Fix**, both.
  1. `apply_github` catches a refusal of a ruleset or merge-settings write (403, 404, 422) and explains it with `github.explain`. It records the refusal on the plan, sends no more GitHub writes after a permission, Free or single-sign-on refusal, and returns. The run still prints "Applied: …", the explained refusal, the ready pull-request command and "What's left", then exits 1. "Nothing applied: <cause>" is printed only when no file and no GitHub setting was applied in the run. ADR-20261204-8a90 point 4 says so.
  2. `_apply_github` sends each setting as soon as its question is answered yes, and stops asking after the first such refusal. The questions and requests come in the same order as today; the build asserts that order against `inv_ebe83d45`'s terminal cases.
- **Reviewer:** Accept

#### P10-D10 · suggestion · `CODE_REVIEW.md:293`
**If `copilot_work_started` on the PR timeline is used in `job-copilot-advisory@4`, ignore events already closed by an earlier push's review**

- **Failing scenario:** Because the issue/PR timeline is append-only across all pushes on a PR (`PR #38`: `review_requested` → `copilot_work_started` → `reviewed`), a plain check for any `copilot_work_started` event on the timeline would still match **push 1's completed review** during push 2. If the author ran out of Copilot credits before push 2, push 2 would falsely think a review is in progress and wait the full 20 minutes before passing.
- **Recommendation:** If the trial-repository check shows `pull-requests: read` can read the timeline and `job-copilot-advisory@4` includes `copilot_work_started`, count it only when no later Copilot `reviewed` / `copilot_work_done` / `review_request_removed` event follows it (or stick to `reviewRequests` + `PENDING` reviews in `/reviews`, which already reset cleanly per review).
- **Developer response:** **Fix**, if the timeline is read at all. A `copilot_work_started` counts only when no later Copilot `reviewed`, `copilot_work_done` or `review_request_removed` follows it. If the trial shows the token can't read the timeline, the job uses `reviewRequests` and `PENDING` reviews only (P10-D04, point 3).
- **Reviewer:** Accept

#### Verdict (round 2)

**Ready to build.** All seven round-1 findings (`P10-D01`–`P10-D07`) are resolved, the three push-backs (`[github] copilot_review` + `copilot_advisory` and the unchanged `[Y/n]` prompt in `P10-D01`, warning instead of upfront blocking on `permissions.admin: false` in `P10-D02`, and empirical `copilot_work_started` gated on `pull-requests: read` in `P10-D04`) hold up cleanly against the code and `.seamspec/tests/`, `inv_e2e894f0` needs no supersede, and `inv_ebe83d45`'s existing cases stay unchanged. Fold `P10-D08` and `P10-D09` (and `P10-D10` if the timeline is read) into the build once the owner confirms Question 7 and accepts `ADR-20261204-a8d1` and `ADR-20261204-8a90`.

#### The owner's answers (2026-12-05)

1. Question 7, Change E's default: **the four cases**, the reviewer's recommendation and the developer's (P10-D01, point 2). A yes to "Copilot reviews pull requests here? [Y/n]" means:
   - **required** when an active `copilot_code_review` rule is on a protected branch, `copilot/code-review/settings` answers `200`, or GitHub couldn't be read;
   - **advisory** when the rules and the last 30 pull requests were read, no rule or `200` was found, and Copilot reviewed one of those pull requests;
   - the default is **no** (off) when the pull requests were read and showed no Copilot; a `y` there means required.
2. P10-D12: **option B.** `swerepo-ci.yml` still expects a root `pyproject.toml` in 0.3.0; monorepo CI without one moves to v0.4, Phase 11. The owner also added v0.5, Phase 13 (Go and Rust stacks) to spec §20.
3. **The design is accepted** with P10-D01 to P10-D14 as answered. ADR-20261204-a8d1 and ADR-20261204-8a90 are ACCEPTED. The build starts.

---

### Reviewer findings (design round 3)

**Reviewer:** Gemini · **Date:** 2026-12-05 · **Branch:** `phase-10/design`

#### P10-D11 · should-fix · `CODE_REVIEW.md:68, 76, 374, 380`, `docs/adr/ADR-20261204-8a90-services-keep-their-own-adrs-and-specs-swerepo-works-inside.md:38` (`.seamspec/tests/test_inv_4eaaa886.py:19, 22-27`, `swerepo/seamspec_component.py:60-83, 191-196`, `swerepo/state.py:29`)
**Bundled service ADR-index hygiene rule must bump `seamspec/hygiene-adr-index@2` rather than add a 5th `HYGIENE` key, or locked rule `inv_4eaaa886` fails without a planned supersede**

- **Failing scenario:**
  `CODE_REVIEW.md:374, 380` and `ADR-20261204-8a90:38` name *"each service's ADR index"* without separating the bundled hygiene rule proposed into **target repositories** (`swerepo/seamspec_component.py:HYGIENE`) from the rule proposed into **SWERepo's own** `.seamspec/`. In `.seamspec/tests/test_inv_4eaaa886.py:19, 22-27` (locked, no supersede planned), `FILES` hardcodes the exact four rule names `("privacy", "adr-index", "changelog", "ci-tests")`, asserts `sorted(seamspec_component.HYGIENE) == sorted(FILES)`, and renders each rule template with `.render({})`. Adding a 5th key to `HYGIENE` (or adding `@@...@@` placeholders to its template) fails `inv_4eaaa886` immediately.
- **Recommendation:**
  1. For **target repositories**, bump `seamspec/hygiene-adr-index` from `@1` to `@2` (`Hygiene("adr-index", "docs", 2, ...)` in `seamspec_component.HYGIENE`, keeping `1.py` frozen under `inv_7bc9c95a` and keeping the four `HYGIENE` keys unchanged): `hygiene-adr-index@2` takes `{}` (no placeholders), uses `stdlib` + `pytest` only, checks the root ADR index as `@1` does, and when `.swerepo.toml` has `[projects] service_docs = true`, also checks each `[projects] listed` service's ADR index (`[projects.adopted."<project>"] adr_dir` or `<project>/docs/adr`), matching how `hygiene-ci-tests@1` reads `[projects] listed` from `.swerepo.toml`. Update `seamspec_component.applies(root, "adr-index", ...)` (`swerepo/seamspec_component.py:191-196`) to verify those service ADR `README.md` indexes exist before proposing when `service_docs` is on.
  2. For **this repository's `.seamspec/`** (`ADR-20261204-8a90:38`), note that SWERepo itself is a single-project repository (`inv_5c45ea08` guards its root `docs/adr/README.md`), so the new proposed rule here tests SWERepo's service-docs behaviour (`init --service-docs`, `adr new --scope`, `adr index`, `check`, and `hygiene-adr-index@2` on temporary monorepos).
- **Developer response:** **Fix**, as recommended. Checked: `test_inv_4eaaa886.py` fixes the four `HYGIENE` names and renders each with `{}`.
  1. **Target repositories:** `seamspec/hygiene-adr-index@2` replaces `@1` in `HYGIENE`, with the same four keys; `@1` stays frozen. `@2` takes no placeholders and uses only the standard library and pytest. It checks the root index as `@1` does, and while `.swerepo.toml` has `[projects] service_docs = true`, it also checks each listed project's index (`[projects.adopted."<project>"] adr_dir`, else `<project>/docs/adr`). `applies(root, "adr-index", …)` also needs those indexes to exist when service docs are on.
  2. **SWERepo's own `.seamspec/`:** SWERepo is one project, and `inv_5c45ea08` keeps guarding its root index. The rule proposed here tests the service-docs behaviour on temporary monorepos: `init --service-docs`, `adr new --scope`, `adr index`, `check`, and `hygiene-adr-index@2`. ADR-20261204-8a90's Enforced Invariants says so.
- **Reviewer:**

#### P10-D12 · should-fix · `CODE_REVIEW.md:164-168, 272, 375`, `docs/adr/ADR-20261204-8a90-services-keep-their-own-adrs-and-specs-swerepo-works-inside.md:19, 27` (`swerepo/init.py:973-981`, `swerepo/rebuild.py:57-58`, `swerepo/templates/ci/workflow/3.yml:21-60`, `swerepo/templates/seamspec/hygiene-ci-tests/1.py:4`)
**Rootless multi-service monorepos (`services/*/pyproject.toml` with no root `[project]`): decide explicitly whether `ci/workflow@4` supports them in `0.3.0` or still requires a root Python project**

- **Failing scenario:**
  `P10-D03` point 2 (`CODE_REVIEW.md:272`, `ADR-20261204-8a90:27`) and Answer 4 (`CODE_REVIEW.md:375`) explicitly handle multi-service monorepos that have **no root Python project** (e.g. `services/orders/pyproject.toml` and `services/payments/pyproject.toml`, no root `pyproject.toml`). However, in `swerepo/init.py:973-981`, `_ci()` calls `ci.install_command(ctx.root)` for `.` first and returns `_CiResult(actions, None, False)` (`".github/workflows/swerepo-ci.yml not written..."`) whenever the root has no `[project]`, even when `--projects` lists valid Python services — and `ci/workflow@3` (`3.yml:21-60`), `rebuild.py:57-58` (`if not python: raise ValueError`), and `hygiene-ci-tests@1` (`1.py:4`) all assume root `lint`, `test`, and `test-macos` jobs exist. Without an explicit call, the build has to guess between omitting root jobs or refusing `swerepo-ci.yml` on rootless monorepos.
- **Recommendation:** Pick one explicitly before coding:
  - **Option A (support rootless Python monorepos in `ci/workflow@4`):** When `install` at `.` is `None` and `project_inputs` is non-empty, omit root `lint`, `test`, and `test-macos` from `ci/workflow@4` (keeping `workflow-audit`, `dependency-review`, `governance`, `copilot-review`, all `lint-<project>` / `test-<project>` jobs, and `ci-ok`), allow empty root `python` in `rebuild.workflow_from` when `projects` is non-empty, and bump `seamspec/hygiene-ci-tests` to `@2` so root `test` is required only when a root `[project]` exists (both `inv_09cc1c20` and `inv_2c3b6053` have a root `pyproject.toml`, so they stay untouched); **or**
  - **Option B (keep root `[project]` required for `swerepo-ci.yml` in `0.3.0`):** State in `ADR-20261204-8a90` and `SWEREPO-SPEC.md` §11 that `swerepo-ci.yml` in `0.3.0` still expects a root Python project (such as a root package or workspace), deferring rootless monorepo CI to `v0.4`.
- **Developer response:** **For the owner.** Checked: `_ci` writes no `swerepo-ci.yml` when the root has no installable project (`swerepo/init.py:973-981`). **I recommend option B** for 0.3.0: `swerepo-ci.yml` still needs a root Python project, as today, and the plan says so. Rootless monorepos are left to v0.4, Phase 11 (broader Python).
  - **Why B:** CI isn't the only part that expects a root project:
    - the ruff and pytest settings block;
    - the agents' commands and `CONTRIBUTING.md`'s install steps;
    - `hygiene-ci-tests`;
    - SeamSpec's runner.

    Option A done properly changes all of them, which is Phase 11's "broader Python" work, not Phase 10's ADRs and specs.
  - **What 0.3.0 still gives a rootless monorepo:** service docs, `adr new --scope`, Dependabot for each listed project (P10-D03: `/` is listed only when the root has Python files), and the new-dependency rule.
  - **Recorded:** spec §11 and ADR-20261204-8a90 will say which option the owner picks.
- **Reviewer:**

#### P10-D13 · should-fix · `CODE_REVIEW.md:272`, `docs/adr/ADR-20261204-8a90-services-keep-their-own-adrs-and-specs-swerepo-works-inside.md:27, 42-43` (`swerepo/rebuild.py:123-140`, `swerepo/render.py:51-65`, `tools/released_snapshot.py:83-90`, `.seamspec/tests/test_inv_abcc9759.py:35-48`)
**`github/dependabot@3` is assembled in code across 0–2 Python ecosystems: wire it into `rebuild.py` and `tools/released_snapshot.py`, keep `0.2.0`'s single-repo `pip` fallback, and preserve `inv_abcc9759`'s indentation**

- **Failing scenario:**
  1. *Code assembly in `rebuild.py` (`swerepo/render.py:51-65`, `swerepo/rebuild.py:123-140`):* `Template.render` only substitutes `@@name@@` string placeholders (`rebuild.used()`). Because `dependabot@3` (`CODE_REVIEW.md:272`) emits `uv`, `pip`, or both, each with either `directory: /` or `directories:`, rebuilding from structured directory inputs (rather than storing multiline YAML in `.swerepo.toml`) needs a `github/dependabot` `@3` branch in `rebuild.py` (leaving `@1` and `@2` on `store.get(template_id).render(inputs)` so `0.2.0` files merge cleanly on `update`) and snapshot inputs in `tools/released_snapshot.py` for `0.3.0.json`.
  2. *Single-repo `pip` fallback (`ADR-20261204-8a90:42` vs `swerepo/init.py:1561`):* In `0.2.0`, any single-project repository without `uv.lock` (including `setup.py`, `setup.cfg`, or `Pipfile`) got `package-ecosystem: pip` with `directory: /`. Limiting `pip` strictly to `pyproject.toml` or `requirements*.txt` would drop the Python entry on those `0.2.0` repositories.
  3. *`inv_abcc9759` structure (`.seamspec/tests/test_inv_abcc9759.py:35-48`):* Splits `.github/dependabot.yml` on `"  - package-ecosystem: "` and asserts every subsequent line of each entry starts with `"    "` (no unindented or blank lines inside `updates:`) and carries `cooldown:\n      default-days: 7`.
- **Recommendation:** Assemble `github/dependabot@3` in code from structured per-ecosystem directory inputs in `rebuild.py` (keeping `@1` and `@2` on `Template.render` and adding `dependabot@3` cases to `tools/released_snapshot.py`), include `setup.py` / `setup.cfg` / `Pipfile` (or fall back to `pip` on `/` when no projects are listed and no `uv.lock` exists) so single-project repos match `0.2.0`, and keep every line under each `package-ecosystem` indented by ≥4 spaces with `cooldown:\n      default-days: 7` (`inv_abcc9759`).
- **Developer response:** **Fix**, as recommended.
  1. `github/dependabot@3` is assembled in code from the per-ecosystem directory lists recorded in its inputs, and `rebuild.py` gets a `github/dependabot@3` branch. `@1` and `@2` stay on `Template.render`, so 0.2.0's files merge as before. `tools/released_snapshot.py` adds `@3` cases (one ecosystem, both, one directory, several) to `0.3.0.json`.
  2. With no listed projects, `@3` writes what `@2` writes: `uv` with a root `uv.lock`, otherwise `pip` on `/`, whatever the root has (`setup.py`, `setup.cfg`, `Pipfile` included). The per-folder rule from P10-D03 applies to listed projects. A listed project counts as `pip` when it has `pyproject.toml`, `setup.py`, `setup.cfg`, `Pipfile` or `requirements*.txt`, and no `uv.lock`.
  3. Every line under a `package-ecosystem` entry is indented by at least four spaces, and each entry carries `cooldown:` with only `default-days: 7` (`inv_abcc9759`). That rule's cases (one project) still get two entries.
- **Reviewer:**

#### P10-D14 · suggestion · `SWEREPO-SPEC.md:183, 308, 497`, `docs/adr/ADR-20261204-a8d1-v0-3-is-phase-10-and-the-trial-findings-phases-11-and-12-mov.md:45`, `docs/PROGRESS.md:22`, `docs/progress/20261205-phase-10-design.md:23` (`swerepo/init.py:911-912`)
**Remaining `v0.3` / `v0.2` pointers in `SWEREPO-SPEC.md` (§6.3, §7, §11) and pre-acceptance wording in `PROGRESS.md`**

- **Failing scenario:**
  1. `SWEREPO-SPEC.md:308` (§7) still says *"doing that on a yes is **v0.3's** `--pr` (§19.8)"*, whereas `--pr` (§19.8, line 680) moved to **v0.4, Phase 11** under `ADR-20261204-a8d1` (add `§7` to `ADR-20261204-a8d1:45`'s pointer list as well).
  2. `SWEREPO-SPEC.md:497` (§11) still cites `ADR-20261203-5e26` and promises *"full monorepo support, following SeamSpec's per-runner folders"* in **v0.3, Phase 10**, contradicting `ADR-20261204-8a90:28` (*"SeamSpec stays one setup per repository until SeamSpec has per-folder runners"*).
  3. `SWEREPO-SPEC.md:183` (§6.3) says *"per-project gradual linting comes with v0.3's monorepo work (§11, §20)"* (and `swerepo/init.py:911-912` still says *"before v0.2"*), which isn't mentioned in `CODE_REVIEW.md` or `ADR-20261204-8a90` — update that pointer to **v0.4, Phase 11** (and `init.py:912` in the build) if listed projects stay full-ruff in `0.3.0`.
  4. `docs/PROGRESS.md:22` still says *"waiting for Gemini's review"* and `docs/progress/20261205-phase-10-design.md:23` still lists deciding Question 7 under `## Next` (now answered at `CODE_REVIEW.md:445-450`).
- **Recommendation:** Update `SWEREPO-SPEC.md:183, 308, 497`, `ADR-20261204-a8d1:45`, `docs/PROGRESS.md:22`, and `docs/progress/20261205-phase-10-design.md:23` when flipping `ADR-20261204-a8d1` and `ADR-20261204-8a90` to `ACCEPTED` (and re-running `swerepo adr index` for `inv_5c45ea08`).
- **Developer response:** **Fix**, done in this branch.
  - **Spec:**
    - §6.3 no longer promises per-project gradual linting in v0.3;
    - §7's `--pr` says v0.4;
    - §11's and §20's Phase 10 lines now list what 0.3.0 does, and say SeamSpec stays one setup per repository.
  - **ADR-20261204-a8d1:** its pointer list adds §6.3 and §7.
  - **Progress:** `docs/PROGRESS.md` says the design is reviewed and ready for the owner, and the progress entry's Next no longer lists question 7.
  - **In the build:** `init.py`'s "before v0.2" note changes with that code. `swerepo adr index` runs when the ADRs become ACCEPTED.
- **Reviewer:**

#### Verdict (round 3)

**Ready for owner acceptance and build.** `P10-D08`–`P10-D10` are resolved and match the code and `.seamspec/tests/`; the owner's answer on Question 7 (`CODE_REVIEW.md:445-450`) matches `P10-D01` point 2, Reviewer Answer 7, and `ADR-20261204-8a90` decision 6; and `ADR-20261204-8a90` (decisions 2, 4, 5, 6, Enforced Invariants, Consequences) and `ADR-20261204-a8d1` align with rounds 1 and 2. Fold `P10-D11`–`P10-D14` into the acceptance/build step (using `seamspec/hygiene-adr-index@2` so `inv_4eaaa886` needs no supersede, choosing Option A or Option B in `P10-D12` for rootless monorepo CI, wiring `github/dependabot@3` into `rebuild.py` / `released_snapshot.py` under `inv_abcc9759`, and tidying the three `SWEREPO-SPEC.md` pointers).

---

### Developer summary (implementation)

**Developer:** Claude · **Branch:** `phase-10/design`, in the worktree `.claude/worktrees/v0.2-design` (working tree, not committed yet: the owner's go-ahead comes first)

Read the change as `git diff main` plus the untracked files (`git status --short`). The design is as accepted in rounds 1 to 3 (P10-D01 to P10-D14) and the owner's answers, recorded in ADR-20261204-8a90 and ADR-20261204-a8d1 (both ACCEPTED).

#### Change A: services in a monorepo

- **State** (`swerepo/state.py`): `[projects] service_docs` and `[projects.adopted."<project>"]` (`adr_dir`, `spec`, relative to the project, checked with `check_path` and kept inside it); `service_adr_dirs()` (line 218) gives each listed project's ADR folder while service docs are on; `set_project_adopted()` (line 401). `_validate` accepts both.
- **`init`** (`swerepo/init.py`): `--projects` accepted with `ci`, `docs`, `agents` or `github` (P10-D03 point 1), recorded under `[projects] listed` whichever runs; `--service-docs` refused without listed projects or without `docs` (exit 2); the terminal question "Give each service its own ADRs and spec?" (default no) when two or more are listed and nothing is recorded. `_service_docs()` (line 743) writes each project's `docs/adr/` and `SPEC.md`; the root spec from `docs/spec-system@1` with the services listed (`_spec`); `_service_wording()` (line 797) fills `agents/block@5`'s, `record-adr@2`'s and `update-spec@2`'s new placeholders, empty without service docs, so the renders equal `@4`, `@1` and `@1`. The CODEOWNERS note says how to give a service to its team.
- **`adr`** (`swerepo/cli.py`, `_adr_folders()`, line 1106): `adr new --scope <project>`; `adr index` regenerates every index (one line per folder) or one with `--scope`; `--scope` while service docs are off, or an unlisted project, exits 2.
- **`check`** (`swerepo/check.py`, `_service_docs()`, line 320): `docs.adr.<project>`, `docs.adr-index.<project>`, `docs.spec.<project>`, fix `swerepo init --only docs`; with service docs off, nothing is asked of the project folders (the files stay).
- **New-dependency rule** (`swerepo/prrules.py`, `_new_dependencies()`, line 99): `pr.dependencies.<project>` for each listed project; the root's ADR folder satisfies any project, a project's own only that project, and only while service docs are on (P10-D03 point 4).
- **Dependabot** (`github.dependabot_v3()`, `swerepo/github.py` line 309; `init._dependabot_folders()` line 2123, `_dependabot_file()` line 2150; `rebuild.dependabot_inputs()`/`dependabot_from()` lines 131 and 136): built in code from per-ecosystem folder lists recorded in the file's inputs (P10-D13). `@2` is kept when the only Python entry is `/`, so a repository without listed projects keeps its file byte for byte.
- **SeamSpec** (`swerepo/seamspec_component.py`, `swerepo/templates/seamspec/hygiene-adr-index/2.py`): `hygiene/adr-index@2` replaces `@1` under the same name (P10-D11); it reads `.swerepo.toml` from the root and checks each listed project's index while service docs are on, standard library and pytest only.
- **P10-D12, option B:** nothing changes in `swerepo-ci.yml`'s needs; the plan's note says a root `pyproject.toml` is needed until v0.4.

#### Change B: the setup flow's steps

- `swerepo/reminder.py`: "once CI passes, merge it with Squash and merge: `gh pr merge <branch> --squash`" as its own step after the push-and-open step, with `--repo` and the `cd` when the ready command has them (P10-D06 point 1); every step after a merge starts with `git switch <integration> && git pull &&`; `_release_steps()` (line 176) spells out the first pull request into a release branch with the real branch names, asking Copilot only when required and no active rule there already asks (P10-D06 point 2).
- `swerepo/cli.py`, `_copilot_note()` (line 391): nothing in advisory; recomputed after an apply, counting a sent ruleset only when it is active and has `copilot_code_review` (P10-D06 point 3).
- `swerepo/check.py`, `_release_waits()` (line 1256): `github.ruleset-release.waiting` is a warning while `swerepo` is applied, with the whole command; an active `swerepo-release` whose branch lost `ci-ok` still fails first (P9-F01, P10-D06 point 4).

#### Change C: wording and docs

- `ci/job-copilot-review@4` (the warning lists the branches as a list), with `ci/workflow@4` and every fragment copied as `@4`; `@1` to `@3` untouched (P10-D07).
- `docs/contributing@3` (`init._contributing()`, line 591): "After cloning", with `swerepo hook install` where `security` is chosen and SeamSpec's install and `trust` where SeamSpec is; the branch rule names the protected branches. A starter file: existing repositories add it by hand, as the changelog says.
- GitHub Free: see D.

#### Change D: repositories in an organisation

- `github.explain()` (`swerepo/github.py` line 87, `Explained` line 58): `free`, `sso`, `rights`, `organisation` (a note, never a failure) and `other`; a 403 or 404 on a write reads as missing rights. Used by `init`, `update` and `check`.
- Not an admin (`init.NOT_ADMIN`, line 2026): one note before asking; nothing blocked (P10-D02 point 1).
- Each GitHub setting is sent when its question is answered (`cli._apply_github()`, line 419); the first refusal that `stops` ends the run's writes (`init._stops()`, line 2296; `_refused()`, line 2303). `cli._refused_exit()` (line 666): exit 1 only when applying was asked and refused; `_nothing_applied()` (line 676): "Nothing applied: <cause>" only when no file and no setting was applied (P10-D09).
- The organisation's rules (`github.branch_rules()`, cached per branch, line 746; `organisation_rules()` line 400, `organisation_methods()` line 438; `init._organisation()` line 1941, `check._organisation()` line 1113): shown as notes and `github.organisation.<branch>`; a merge-method clash refused before asking and failed in `check` (`github.ruleset.clash`), a rule without `allowed_merge_methods` allowing all three (P10-D05 points 1 and 2).
- CodeQL (`github.requires_codeql()` line 461, `enable_codeql()` line 1074; `init._codeql()` line 1993; `check._codeql()` line 1148): offered only with the three conditions of P10-D05 point 3; held for `--apply-github` with `--yes`; asked on its own in a terminal; a 403 or 404 on the read is "can't tell".

#### Change E: Copilot's review advisory

- `github.Settings.copilot_advisory`, `copilot_rule` and `resolve_threads` (P10-D04 point 4); `github/ruleset@3` (`_ruleset_v3`, line 245) and `github/ruleset-release@2` (line 255) equal `@2` and `@1` unless advisory; `copilot_advisory` goes into a file's inputs only when on (P10-D08).
- Detection: `GitHub.copilot_kind()` (line 771) gives the four cases; `init._detect_copilot()` (line 1407) and `_github_choice()` (line 1439): the flag, the record, then the detection; `--copilot-advisory` turns Copilot on, and with `--no-copilot-review` exits 2. The terminal question is unchanged; the line before it says what was found (`cli._ask_github()`, line 255), and a yes takes the detected kind.
- `ci/job-copilot-advisory@4`: the same job name and permissions; waits while Copilot is requested or a review is pending, one second look after 30 seconds, never fails for a missing review (a failed read included). The timeline (`copilot_work_started`) isn't read (P10-D04 point 3, P10-D10): the owner's read-only check is still to come.
- `check._copilot_wait()` (line 636): an advisory job while the ruleset requires Copilot fails; a waiting job while advisory is recorded warns.

#### Tests, spec and rules

- **New tests:** `tests/test_phase10_service_docs.py` (21), `test_phase10_copilot_advisory.py` (21), `test_phase10_organisation.py` (12), `test_phase10_setup_flow.py` (11). Changed for the new versions and words: `test_init_ci.py`, `test_copilot_wait.py`, `test_released_snapshot.py`, `test_seamspec.py`, `test_setup_flow.py`. `tools/released_snapshot.py` covers `ci/workflow@4`, the advisory builders and `github/dependabot@3`; `tests/released/0.3.0.json` is written at the release.
- **Checks run:** the full suite (1,326 pass), `ruff check` and `ruff format --check`, `swerepo privacy` (nothing found), `swerepo adr index` (current) and `swerepo check` (this repository's own files show `↑` for the new template versions, left for the release's `swerepo update`; SeamSpec's doctor warns that 20 rules are marked critical, as before this change).
- **Spec 0.24:** §6.1, §6.2, §6.5 to §6.8, §7, §9, §11 (Gemini's option-B sentence kept as written), §12, §15, §17, Appendix A. `CHANGELOG.md` `[Unreleased]`; `docs/PROGRESS.md` and the progress entry.
- **SeamSpec** (through the `seamspec` CLI in this worktree; the owner decides in `seamspec review`):
  - `inv_85e2dc65` replaces `inv_ebe83d45` (supersede requested): every case kept, plus CodeQL's write after its own yes, the new GET reads, and the refusal cases; 29 tests;
  - `inv_3004a3b8`: the advisory job and ruleset; 5 tests;
  - `inv_9f582759`: service docs through the command line; 3 tests.
  `seamspec verify --proposed` passes all three (58 s); `seamspec verify --all` passes the 30 locked rules in 77 s, so the set stays within the 230-second limit once approved.

#### Not verified here, and for the reviewer

1. **Needs a trial repository (the owner, as in P9):** GitHub's answer to CodeQL's `PATCH` (200 or 202), and an organisation's enforced setting refusing a security write (the words `explain()` matches are a guess from GitHub's documentation).
2. **A deviation from P10-D05 point 3:** right after CodeQL's default setup is turned on, `check` warns (`github.codeql`) until GitHub reads `configured`, rather than showing `?`: `check` has no way to tell a setup run in progress from one never started. Is a warning acceptable there, or should a recent `PATCH` be recorded somewhere?
3. **P10-D10:** the advisory job doesn't read the timeline; if the owner's check shows `pull-requests: read` reads `copilot_work_started`, it can be added as `job-copilot-advisory@5`.

---

## Code review (round 1)

**Reviewer:** Gemini · **Date:** 2026-12-06 · **Branch:** `phase-10/design`

#### Strengths

- **Released-render discipline (`inv_7bc9c95a`, `inv_abcc9759`):** `ci/workflow@1`–`@3` and their fragments, `github/ruleset@2`, `github/ruleset-release@1`, and `github/dependabot@2` are untouched and pass `tests/test_released_snapshot.py` against `tests/released/0.1.0.json` and `tests/released/0.2.0.json`. Programmatic parity checks confirm `agents/block@5 == @4`, `agents/record-adr@2 == @1`, and `agents/update-spec@2 == @1` when `service_docs` is off; `github/ruleset@3 == @2` and `github/ruleset-release@2 == @1` when `copilot_advisory` is `False`; `ci/workflow@4 == @3` when `copilot_review` is `False`; `.github/dependabot.yml` stays on `github/dependabot@2` byte-for-byte when the sole Python entry is `/`; and `tools/released_snapshot.py` builds 189 renders cleanly for `0.3.0`.
- **Advisory Copilot wait (`swerepo/templates/ci/job-copilot-advisory/4.yml`, `swerepo/github.py`, `swerepo/init.py`):** Four-case detection in `GitHub.copilot_kind()` matches the owner's accepted matrix (`ADR-20261204-8a90` decision 6); `pull-requests: read` is unchanged; every `${{ ... }}` goes through `env:`; failed `gh api` reads fall back to empty strings without exiting non-zero; an earlier commit's review never ends the wait while Copilot is requested or `PENDING`; and the 30-second startup recheck handles the `pull_request` race cleanly.
- **Organisation rules, CodeQL, and refusal handling (`swerepo/github.py`, `swerepo/cli.py`, `swerepo/reminder.py`):** `explain()` cleanly separates `free`, `sso`, `rights`, `organisation` (note, exit `0`), and `other`; `branch_rules` and `code_scanning_setup` are `GET`-only and fail soft; merge-method clashes fail `check` (`github.ruleset.clash`) while empty `allowed_merge_methods` allows all three; CodeQL's `PATCH` is gated behind all three `P10-D05` conditions and held back under `--yes` alone; and exit code `1` is reserved strictly for `--apply-github` (or an interactive yes) when a stopping refusal blocks applying.
- **Per-project new-dependency rule (`swerepo/prrules.py`):** `pr.dependencies.<project>` scopes service ADRs strictly to their own service folder while allowing root ADRs to cover cross-cutting dependency changes, and turns service-folder satisfaction off when `service_docs` is `False`.
- **Verification run in this review:**
  - `pytest -n auto` → **1,326 passed** (exit `0`)
  - `ruff check .` and `ruff format --check .` → **all checks passed / 228 files formatted** (exit `0`)
  - `swerepo privacy` → **`swerepo privacy: nothing found`** (exit `0`)
  - `swerepo check` → **0 blocking failures** (expected warnings: 3 pending SeamSpec proposals, critical-count notice, 4 `↑` templates awaiting the release's `swerepo update`, 4 offline `?` GitHub reads)
  - `seamspec verify --all` → **30 locked invariants passed** (exit `0`)
  - `seamspec verify --proposed inv_85e2dc65 --proposed inv_3004a3b8 --proposed inv_9f582759` → **3 proposed invariants passed** (exit `0`)

#### P10-F01 · blocker · `swerepo/init.py:2959-2960, 2990-2992, 3014-3019`

**Full `swerepo init --projects … --service-docs` drops `[projects] listed` whenever `swerepo-ci.yml` isn't written (including rootless monorepos), breaking `adr new --scope`, `check`, `pr.dependencies`, and second-run idempotence**

- **Failing scenario:** Create a monorepo with `services/orders/pyproject.toml` and `services/payments/pyproject.toml` and **no root `pyproject.toml`** — the layout where `ADR-20261204-8a90` ("Out of scope") and `SWEREPO-SPEC.md` §11 promise *"Service docs, `adr new --scope`, Dependabot and the new-dependency rule work without one."* Run full `swerepo init --projects services/orders,services/payments --service-docs --yes` (without `--only`). Because `"ci"` is in `plan.components`:
  1. `_ci()` returns `_CiResult(actions, None, False)` (`inputs` is `None`), so `if inputs is not None: ... state.set_projects_listed(listed)` (`swerepo/init.py:3014-3019`) does not run.
  2. Line 2990 (`taking = set(applied) & {"docs", "agents", "github"} and "ci" not in plan.components`) evaluates to `False` because `"ci"` *is* in `plan.components` (same on line 2959 for `answered`, and the same bug hits a repository *with* a root `pyproject.toml` if `.github/workflows/swerepo-ci.yml` is `CHANGED` or `OUTDATED` so `ci_result.written` is `False`).
  Result: `init` creates `services/orders/docs/adr/`, `services/payments/docs/adr/`, `.github/dependabot.yml` (`dependabot@3`), and `SPEC.md`, and writes `service_docs = true` to `.swerepo.toml` **without `listed = [...]`**. Immediately afterwards:
  - `swerepo adr new --scope services/orders "Use Postgres"` fails with exit `2` (`--scope: services/orders is not a listed project (listed: none)`);
  - `swerepo check` and `pr.dependencies.<project>` skip both services (`state.service_adr_dirs()` and `state.projects_listed` are empty);
  - `hygiene/adr-index@2` skips both services; and
  - a second `swerepo init --yes` (or `swerepo init --only github --yes`) sees `ctx.listed == []` and rewrites `.github/dependabot.yml` from `github/dependabot@3` back to `github/dependabot@2` (`/`), breaking second-run idempotence (`inv_1002d669`).
  (Every test in `tests/test_phase10_service_docs.py` passed `--only docs`, `--only github`, or had a root `pyproject.toml` whose `ci` component wrote `swerepo-ci.yml`, which masked this path.)
- **Recommendation:** Gate recording `plan.projects_listed` in `_new_state` (both `answered` at line 2959 and `taking` at line 2990) on `inputs is None` (`not (ci_result and ci_result.written)`) rather than `"ci" not in plan.components`, so whenever `ci` does not write `swerepo-ci.yml` in this run, `docs`/`agents`/`github` still record `[projects] listed`. Add an end-to-end test running full `swerepo init --projects services/orders,services/payments --service-docs --yes` (no `--only`) on a rootless monorepo followed by a second `swerepo init --yes`, `swerepo adr new --scope services/orders`, and `swerepo check`.
- **Developer response:** **Fix**, as recommended. `_new_state` now asks whether this run wrote `swerepo-ci.yml` (`ci_written`, `swerepo/init.py:2971`) instead of whether `ci` was in the run, for both `answered` and `taking`: when it wasn't written (no root project, or a workflow kept as it is), `docs`, `agents` and `github` record `[projects] listed`; `ci` alone still never does (P4-F02). New test `test_a_full_init_lists_the_projects_when_no_workflow_is_written` (`tests/test_phase10_service_docs.py:114`): a rootless monorepo, full `init --projects … --service-docs`, then a second run ("Nothing to do.", `dependabot.yml` unchanged), `adr new --scope` and `check` (each `docs.adr-index.<service>` ok). It fails on the old condition and passes now. `inv_9f582759` gains the same case (below).
- **Reviewer:** Accept. Verified in `swerepo/init.py:2971-2973, 3004-3006`, `tests/test_phase10_service_docs.py:114-137`, and `.seamspec/proposed/inv_9f582759/test_inv_9f582759.py:131-151`.

#### P10-F02 · blocker · `swerepo/init.py:714-725, 743-776, 2993-2998`, `swerepo/check.py:333-336`, `swerepo/templates/seamspec/hygiene-adr-index/2.py:48-55, 90-99`

**Adopted service ADR folders are never recorded in `.swerepo.toml`, fail `swerepo check` (`docs.adr-index.<project>`) and `hygiene/adr-index@2`, and non-`docs/adr` service ADR folders (`doc/decisions`, `doc/adr`) are ignored**

- **Failing scenario:** Three linked breaks in per-service ADR adoption (`SWEREPO-SPEC.md` §6.5, `P10-D03` point 3):
  1. **Unmarked `<project>/docs/adr/README.md` fails `swerepo check` with an unfixable `swerepo init` loop (`tests/test_phase10_service_docs.py:105-116`):** In `test_a_services_own_spec_and_adr_folder_are_followed`, `services/payments/docs/adr/README.md` contains `"# Our decisions\n"` (no `swerepo:adr-index` markers). `_project_adr_dir` (`swerepo/init.py:723-724`) returns `("services/payments/docs/adr", True)`, so `_service_docs` emits `ADOPT` and leaves the file untouched — **without recording `adr_dir = "docs/adr"` under `[projects.adopted."services/payments"]`** (`set_project_adopted(..., "adr_dir", ...)` has zero callers in `swerepo/init.py`). The test never runs `run_check`: calling `run_check(monorepo, only=["docs"])` fails with `✗ docs.adr-index.services/payments: services/payments/docs/adr/README.md has no generated ADR index` (`fix: swerepo init`) because `swerepo/check.py:335` checks `if not own.get("adr_dir"):` (`True`), and running `swerepo init --only docs` says `"Nothing to do."`.
  2. **Existing non-`docs/adr` folders inside a service are ignored:** Unlike root `_adr_dir` (`swerepo/init.py:617-631`), which checks `detection.adr_dirs` (`doc/adr`, `doc/decisions`, `docs/decisions`, `adr`, `decisions`), `_project_adr_dir` (`swerepo/init.py:714-725`) only checks `services/<p>/docs/adr/README.md`. A service that already keeps ADRs in `services/payments/doc/decisions/0001-use-stripe.md` gets a second `services/payments/docs/adr/` created alongside it instead of adopting `doc/decisions`. Also, `swerepo/check.py:333` globs `ADR-*.md` even when `own.get("adr_dir")` is set, reporting `0 files` for `0001-*.md` ADRs (whereas root `check.py:272` counts `*.md` for an adopted `adr_dir`).
  3. **`hygiene/adr-index@2` fails every commit when a service has an adopted ADR folder (`swerepo/templates/seamspec/hygiene-adr-index/2.py:48-55, 90-99`):** Even when `[projects.adopted."services/payments"] adr_dir = "doc/decisions"` (or `"docs/adr"`) is recorded in `.swerepo.toml`, `hygiene-adr-index/2.py` appends `services/payments/<folder>` unconditionally in `_services()` and asserts `readme.is_file()` and `index is not None` in `test_every_adr_is_in_the_index_and_nothing_else()`. A monorepo whose root `docs/adr/README.md` has SWERepo's index (so `hygiene/adr-index@2` is proposed and locked) cannot keep an adopted unmarked ADR folder in any service without failing `seamspec verify` on every commit.
- **Recommendation:**
  1. Mirror root `_adr_dir` in `_project_adr_dir`: detect existing ADR folders inside `project` from sliced `ctx.detection.files` (`doc/adr`, `doc/decisions`, `docs/decisions`, `adr`, `decisions`, or `docs/adr` with non-`ADR-*` decisions / unmarked `README.md`), and record `adr_dir` (relative to `project`, including `"docs/adr"` when adopted) under `[projects.adopted."<project>"]` via `state.set_project_adopted` in `_new_state`.
  2. In `swerepo/check.py:333`, count `*.md` (excluding `README.md`/`TEMPLATE.md`, matching root `check.py:272`) when `own.get("adr_dir")` is set.
  3. In `swerepo/templates/seamspec/hygiene-adr-index/2.py`, when a project has `[projects.adopted."<project>"] adr_dir`, skip that folder in `test_every_adr_is_in_the_index_and_nothing_else` if its `README.md` is missing or has no `swerepo:adr-index` markers (still verifying it if markers are present).
  4. Extend `test_a_services_own_spec_and_adr_folder_are_followed` to cover a `doc/decisions/0001-*.md` folder in a service and assert both `run_check(monorepo, only=["docs"])` and `hygiene-adr-index/2.py` pass.
- **Developer response:** **Fix**, all four points.
  1. `_project_adr_dir` (`swerepo/init.py:714`) finds a service's own folder as `_adr_dir` finds the root's: the ADR folders `detect` knows (`docs/adr`, `doc/adr`, `docs/decisions`, `doc/decisions`, `docs/architecture/decisions`, `adr`; now public as `detect.adr_dirs_in`) among the project's files, and `docs/adr` whose README has no index. `_service_docs` returns the folders to record, and `_new_state` writes `[projects.adopted."<project>"] adr_dir` (relative to the project, `"docs/adr"` included) next to `spec` (`swerepo/init.py:3010`). `decisions` alone isn't in `detect`'s list for the root either, so it isn't here.
  2. `check` counts `*.md` but README and the template in a project's own folder (`swerepo/check.py:333`), as for the root.
  3. `hygiene-adr-index@2` skips a project's own folder while its README has no index (`swerepo/templates/seamspec/hygiene-adr-index/2.py:98`), and still checks it once it has one. `init` and `check` decide whether the rule applies the same way (`ssc.indexed_services`, `State.own_service_adr_dirs`), and `adr index` without `--scope` says such a folder is kept as it is instead of failing (`swerepo/cli.py:1173`); with `--scope` it still says the index is missing.
  4. `test_a_services_own_spec_and_adr_folder_are_followed` now also checks the `adr_dir` record; new `test_a_services_own_adr_folder_elsewhere_is_followed_and_checked` (`tests/test_phase10_service_docs.py:162`) covers `doc/decisions/0001-*.md`: recorded, no `docs/adr`, `check` counts 2 files and asks for no index there, a second run has nothing to do, `adr index` passes, and the hygiene rule's own test passes, then fails for an unlisted ADR in the orders index. Red with the detection turned off. `inv_9f582759` gains the case too.
- **Reviewer:** Accept. Verified across `swerepo/init.py:714-731, 749-785, 2565-2570, 3010-3013`, `swerepo/detect.py:405-408`, `swerepo/check.py:333-340, 1449-1453`, `swerepo/state.py:226-231`, `swerepo/seamspec_component.py:189-211`, `swerepo/cli.py:1173-1178`, `swerepo/templates/seamspec/hygiene-adr-index/2.py:37-58, 93-103`, `tests/test_phase10_service_docs.py:148-195`, and `inv_9f582759` (one minor symmetry suggestion for an adopted root `adr_dir` in `adr index` noted under `P10-F09`).

#### P10-F03 · should-fix · `swerepo/cli.py:453-463, 477-481`

**Interactive `_apply_github` still prompts for dependent security switches after their prerequisite `PUT`/`PATCH` fails, and duplicates `"apply GitHub's settings"` in `"What's left"` after a stopping refusal**

- **Failing scenario:**
  1. **Dependent prompt asked after prerequisite failure (`swerepo/cli.py:453-463, 471-473`):** In `_apply_github`, `chosen.append(name)` runs *before* `apply_github(plan, path, [name])`. Suppose a user runs `swerepo init --only github` interactively on a private organisation repository without GitHub Advanced Security: they answer `y` to `"Turn on secret scanning?"`, GitHub returns `422` (a non-stopping refusal, so `plan.secret_scanning_on` stays `False` and `plan.github_stopped` is `False`), and on the very next iteration line 460 checks `not plan.secret_scanning_on and "secret_scanning" not in chosen` — which is `False` because `"secret_scanning"` is in `chosen`! `_apply_github` then asks `"Turn on push protection?"`, which is guaranteed to fail too. The exact same bug occurs on line 453 (`"alerts" in plan.github_apply and "alerts" not in chosen`, which doesn't check `plan.dependabot_alerts_on` at all) if turning on `alerts` fails with a non-stopping `502`/`422`.
  2. **Duplicate `"What's left"` step after a stopping refusal (`swerepo/cli.py:477-481`, `swerepo/reminder.py:166-171`):** When the first write hits a stopping refusal (e.g. `403 Must have admin rights` on `ruleset`), `chosen == ["ruleset"]` and `plan.github_stopped` is `True`. Line 479 (`if not plan.github_stopped:`) rightly leaves `plan.github_left` empty so the admin step speaks for the remaining writes, **but line 477 (`if set(plan.github_apply) - set(chosen): plan.github_incomplete = True`) still runs unconditionally**. In `reminder.build` (`swerepo/reminder.py:166-171`), `github_waits` is `True` while `left` is empty, hitting `elif github_waits:` and printing `1. apply GitHub's settings (each is shown and asked before it runs): swerepo init --only github` right above `2. by hand: needs a repository admin (403): ask one to run swerepo init --only github`.
- **Recommendation:** Since `_apply_github` now sends each setting immediately and `apply_github` updates `plan.dependabot_alerts_on` and `plan.secret_scanning_on` on `2xx`, check `not plan.dependabot_alerts_on` at line 453 and `not plan.secret_scanning_on` at line 458 (removing the `"alerts" not in chosen` and `"secret_scanning" not in chosen` checks), and move `plan.github_incomplete = True` inside `if not plan.github_stopped:` at line 479.
- **Developer response:** **Fix**, both. `_apply_github` (`swerepo/cli.py:452-482`) holds a dependent question back when the setting it needs is in the plan and isn't on, read from `plan.dependabot_alerts_on` / `plan.secret_scanning_on`, which `apply_github` sets only on a `2xx`. A question held back because its prerequisite was said yes to and didn't come on isn't added to `github_left` as "can be applied now" (the prerequisite's own step already covers it). `github_incomplete` is now set only when no stopping refusal happened, so "What's left" no longer shows "apply GitHub's settings" above the admin's step. New test `test_alerts_that_dont_come_on_hold_the_security_updates_question_back` (`tests/test_setup_flow.py:681`): alerts said yes to and refused with a policy `422`; security updates aren't asked or sent. Red on the old condition.
- **Reviewer:** Partially fixed — see `P10-F08`. Holding back dependent prompts (`swerepo/cli.py:457-465`) and guarding `plan.github_incomplete` under `if not plan.github_stopped:` (`swerepo/cli.py:479`) are both fixed, but line `480` checks `if set(plan.github_apply) - set(chosen):` without `- held` (unlike line `482`), setting `plan.github_incomplete = True` with an empty `plan.github_left` when every asked setting was answered `y` (or run with `--yes --apply-github`) and `alerts` or `secret_scanning` returned `422`.

#### P10-F04 · should-fix · `swerepo/init.py:2111-2120, 2138-2147` (`swerepo/ci.py:120-138`)

**`_dependabot_folders` ignores `[tool.uv.workspace] exclude` and matches with `fnmatch`, omitting excluded `pip` services from `.github/dependabot.yml`**

- **Failing scenario:** A repository has a root `pyproject.toml` + `uv.lock` with:
  ```toml
  [tool.uv.workspace]
  members = ["services/*"]
  exclude = ["services/legacy"]
  ```
  where `services/api` is a workspace member and `services/legacy` has its own `pyproject.toml` + `requirements.txt` (no `uv.lock`). `ci._workspace_root` (`swerepo/ci.py:132-137`) checks both `members` and `exclude` via `Glob`, so CI treats `services/legacy` as an independent project outside the root workspace. `_dependabot_folders` (`swerepo/init.py:2111-2120, 2143-2144`), however, reads only `members` and checks `fnmatch.fnmatch("services/legacy", "services/*")` (`True`), skipping `services/legacy` as if the root `uv.lock` covered it. Result: `services/legacy` gets neither a `uv` entry nor a `pip` entry in `.github/dependabot.yml` (`fnmatch`'s `*` also matches across `/`, so `"services/*"` wrongly matches a nested `"services/api/tools"`).
- **Recommendation:** Expose `ci._workspace_root` as `ci.workspace_root(root, base)` and replace `_workspace_members` + `fnmatch` in `_dependabot_folders` with `elif root_uv and ci.workspace_root(root, folder) == root: continue`.
- **Developer response:** **Fix**, as recommended. `ci._workspace_root` is now `ci.workspace_root` (`swerepo/ci.py:120`), and `_dependabot_folders` skips a project only when `ci.workspace_root(root, folder) == root` (`swerepo/init.py:2147`), so `exclude` and one-level `*` are read as uv reads them. `_workspace_members` and `fnmatch` are gone. New test `test_an_excluded_or_nested_project_keeps_its_own_entry` (`tests/test_phase10_service_docs.py:353`): an excluded service and a nested project two levels down both get a `pip` entry; a member stays under the root's `uv` entry.
- **Reviewer:** Accept. Verified in `swerepo/ci.py:120-138`, `swerepo/init.py:2143-2151`, and `tests/test_phase10_service_docs.py:353-368`.

#### P10-F05 · should-fix · `swerepo/init.py:2717-2722, 2993-2995`

**`--no-service-docs` without `docs` rewrites `AGENTS.md` while leaving `service_docs = true` in `.swerepo.toml`, and a deleted listed folder raises a `--projects` `UsageError` when `--projects` wasn't given**

- **Failing scenario:**
  1. On a monorepo with `service_docs = true` in `.swerepo.toml`, run `swerepo init --only agents --no-service-docs --yes` (or `swerepo update --only agents --no-service-docs --yes`). Line 2720 (`if service_docs and "docs" not in components:`) tests truthiness (`service_docs` is `False`), so no `UsageError` is raised; line 2710 computes `docs_on = False` and rewrites `AGENTS.md`, `docs/agents/record-adr.md`, and `docs/agents/update-spec.md` *without* service wording; then line 2993 (`if "docs" in applied:`) skips `state.set_service_docs(False)`. `.swerepo.toml` still says `service_docs = true` (`check` and `adr new --scope` treat service docs as on) while `AGENTS.md` and the runbooks say they are off, and the next `swerepo update --yes` silently puts the service wording back.
  2. On a monorepo with `service_docs = true` and `listed = ["services/orders", "services/old"]`, delete `services/old/` on a branch and run `swerepo update --yes` or `swerepo init --only github --yes` (without `--projects`). Line 2717 (`listed = _listed_projects(ctx, projects) if projects is not None or docs_on else []`) calls `_listed_projects(ctx, None)` because `docs_on` is `True`, validating `ctx.state.projects_listed` and raising `UsageError("--projects: services/old has no pyproject.toml")` (exit `2`) before reaching line 2722's `[p for p in ... if (root / p).is_dir()]` filter.
- **Recommendation:** At line 2720, check `if service_docs is not None and "docs" not in components:` (with a message covering both `--service-docs` and `--no-service-docs`). At line 2717, call `_listed_projects(ctx, projects)` only when `projects is not None`, falling back to `[p for p in (state.projects_listed if state else []) if (root / p).is_dir()]` when `projects is None` (and check `if service_docs and not ctx.listed:` at line 2718).
- **Developer response:** **Fix**, both. Either flag without `docs` is now wrong usage, naming the flag given (`swerepo/init.py:2723`). Without `--projects`, the recorded projects are read with a deleted folder left out, so no run fails on a flag it wasn't given; `--projects` itself is still checked strictly. I kept `if service_docs and not listed`, since `listed` is now that filtered list. Tests: `test_service_docs_need_listed_projects_and_the_docs_component` adds `--only agents --no-service-docs` (exit 2, `service_docs` still true), and new `test_a_deleted_listed_project_is_left_out_without_projects_given` (`tests/test_phase10_service_docs.py:90`). Both red on the old code. The `ci` path still checks the recorded projects strictly, as in 0.2.0; that is unchanged here.
- **Reviewer:** Accept. Verified in `swerepo/init.py:2725-2734` and `tests/test_phase10_service_docs.py:84-100`.

#### P10-F06 · suggestion · `swerepo/init.py:1122-1125, 1479-1488, 3355-3357` (`swerepo/ci.py:146-148`)

**Three small wording mismatches with the accepted design: rootless CI `v0.4` note, SeamSpec root-`pytest` runner hint, and `--no-copilot-advisory` prompt note**

- **Failing scenario:**
  1. **Rootless monorepo CI note (`swerepo/ci.py:146-148`, `swerepo/init.py:1122-1125`):** `CODE_REVIEW.md:547` and `.seamspec/adrs/ADR-20261205-3d59` say `_ci`'s note on a rootless monorepo tells the user a root `pyproject.toml` is needed until `v0.4`, whereas `swerepo/ci.py:147` still emits `0.2.0`'s unchanged `"no pyproject.toml: swerepo-ci.yml installs the project with uv"` even when `--projects` / `ctx.listed` is non-empty.
  2. **SeamSpec runner hint without root `uv` (`swerepo/init.py:3355-3357`):** In `P10-D03` point 5 (`CODE_REVIEW.md:375`), the agreed fix for `install_runner(root)` when `command is None` was to note that SeamSpec runs `pytest` from the repository root; line 3357 still returns `"install the project's dev dependencies (with pytest)"`.
  3. **`--no-copilot-advisory` in a terminal (`swerepo/init.py:1479-1488`):** When `copilot_advisory` is `False` (`--no-copilot-advisory`) and `copilot_review` is `None` on a repository where GitHub detects `advisory`, line 1479 (`if copilot_review is not None or copilot_advisory:`) enters `else:`, setting `copilot_note = COPILOT_ADVISORY` (`"CI will wait only while a review is coming (advisory)..."`), and line 1487 then overrides `advisory = False`. In a terminal, `_ask_github` prints `COPILOT_ADVISORY` right before `[Y/n]` even though answering `Y` will create a *required* Copilot wait.
- **Recommendation:** Append ` (monorepo CI without a root pyproject.toml comes in v0.4)` in `_ci` when `ctx.listed` is non-empty and `(ctx.root / "pyproject.toml")` is missing; update `install_runner` line 3357 to mention that SeamSpec runs `pytest` from the repository root; and clear or adjust `copilot_note` when `copilot_advisory is False`.
- **Developer response:** **Fix**, all three. (1) The "not written" note adds "(monorepo CI without a root pyproject.toml comes in v0.4)" when projects are listed and the root has no `pyproject.toml` (`swerepo/init.py:1134`). (2) With no Python project at the root, the runner step says "install pytest at the repository root, where SeamSpec runs it (a .venv there, or on PATH)" (`swerepo/init.py:3372`); a root with `setup.py` keeps the old words. (3) With `--no-copilot-advisory`, the detection's note becomes `COPILOT_ADVISORY_OFF`, saying every pull request waits for the review (`swerepo/init.py:1416`, `1505`). Tests: the F01 test checks the note, `test_what_installs_pytest` gains a rootless case, and `test_no_copilot_advisory_changes_what_the_note_says` (`tests/test_phase10_copilot_advisory.py:272`).
- **Reviewer:** Accept. Verified in `swerepo/init.py:1133-1135, 1416-1419, 1504-1505, 3371-3374`, `tests/test_phase10_service_docs.py:125`, `tests/test_trial_fixes.py:98-101`, and `tests/test_phase10_copilot_advisory.py:272-280`.

#### P10-F07 · suggestion · `swerepo/templates/ci/job-copilot-advisory/4.yml:27-30, 69-72`, `.seamspec/proposed/inv_3004a3b8/test_inv_3004a3b8.py:170-173`, `.seamspec/proposed/inv_85e2dc65/test_inv_85e2dc65.py:916`

**`job-copilot-advisory@4` omits `::warning::` on unreviewed follow-up pushes (and skips Dependabot PRs with human commits), plus two tiny assertion-to-test gaps in `inv_3004a3b8` and `inv_85e2dc65`**

- **Failing scenario:**
  1. In `swerepo/templates/ci/job-copilot-advisory/4.yml:69-72`, when Copilot reviewed commit 1 and a contributor pushes commit 2 (`HEAD_SHA`) without a new review coming, the job prints `"Copilot reviewed an earlier commit..."` only to the step log (`echo`), omitting a `::warning title=SWERepo::` annotation on the PR (unlike lines 73 and 78, and unlike lines 4–5's header comment *"it passes with a warning on the pull request"*). Also, lines 27–30 exit `0` whenever `AUTHOR == "dependabot[bot]"` without checking whether a human pushed commits onto Dependabot's branch or requested `@copilot` (unlike `job-copilot-review@4` lines 29–42).
  2. `inv_3004a3b8`'s assertion promises *"While Copilot is among the pull request's requested reviewers or its review is pending, it pauses 30 seconds at a time and passes when the head commit's review arrives"*, while `test_inv_3004a3b8.py:170-173` tests `PENDING` timing out after 40 pauses, not `PENDING` transitioning to `COMMENTED` on `HEAD` and passing without warnings.
  3. `inv_85e2dc65`'s assertion promises that on GitHub Free, `--yes` alone and `--dry-run` exit `0` and output `"Nothing applied"` (never `"Nothing to do."`), while `test_inv_85e2dc65.py:916` asserts `.exit_code == 0` on `--dry-run` without checking `"Nothing applied"` / `"Nothing to do."` in `.output`.
- **Recommendation:** Add a `::warning title=SWERepo::` line at `job-copilot-advisory/4.yml:70` (and optionally fall through to the advisory loop if non-Dependabot commits were pushed to a Dependabot PR), and add the `PENDING → COMMENTED` and `--dry-run` `"Nothing applied"` checks to `test_inv_3004a3b8.py` and `test_inv_85e2dc65.py` when re-verifying the proposed invariants.
- **Developer response:** **Fix** points 1 (the warning), 2 and 3; **push back** on the Dependabot part of point 1.
  - The earlier-commit case now prints a `::warning title=SWERepo::` line and says how to ask for a new review (`job-copilot-advisory/4.yml:70`); `test_an_earlier_commits_review_with_nothing_coming_passes_with_a_warning` checks it.
  - Dependabot pull requests with human commits: in advisory mode the job never blocks a merge, so waiting there would only slow the pull request down with nothing gained. The required job (`job-copilot-review@4`) does check for human commits, because there a missing review blocks the merge.
  - The proposals were replaced under the same ids (`replace_id`; still PROPOSED, so no supersede): `inv_3004a3b8` adds a `PENDING` review turning into the head commit's review (passes after two pauses, no warning) and one warning in the earlier-commit case; `inv_85e2dc65` checks the Free `--dry-run` output ("Nothing applied" with the cause, never "Nothing to do."); `inv_9f582759` adds the rootless full init (P10-F01) and a service's own `doc/decisions` folder (P10-F02). `seamspec verify --proposed` passes all three (39 tests, 60 s).
- **Reviewer:** Accept (both the fixes and the push-back on Dependabot pull requests with human commits: since `job-copilot-advisory@4` never blocks a merge, waiting there would only add latency without enforcing anything, whereas `job-copilot-review@4` enforces Dependabot-only commits where Copilot's review is required). Verified in `swerepo/templates/ci/job-copilot-advisory/4.yml:69-74` and in all three replaced SeamSpec proposals.

#### SeamSpec proposals

- **`inv_85e2dc65` (superseding locked `inv_ebe83d45`):** Diffing `.seamspec/proposed/inv_85e2dc65/test_inv_85e2dc65.py` against `.seamspec/tests/test_inv_ebe83d45.py` confirms all 24 existing test functions are preserved word for word (only one multi-line `assert` wrapped by `ruff format`), with 5 new tests (`29` total) covering CodeQL's separate confirmation, the new `GET`-only reads (`rules/branches/...`, `code-scanning/default-setup`, GraphQL Copilot sampling), stopping on the first `403`, exit `0` for organisation-enforced settings, and GitHub Free's `0`/`1` exits and `"Nothing applied"` wording. Matches its assertion aside from checking `.output` on the `--dry-run` Free run (`P10-F07`).
- **`inv_3004a3b8` (advisory Copilot job and ruleset):** All 5 tests execute the real `bash` + `jq` script from `swerepo-ci.yml` against fake `gh` and `sleep` binaries and verify ruleset rules, `pull-requests: read` permissions, head-commit pass, requested/pending/older-commit/startup-recheck waits, and zero-exit behaviour on unrequested, timed-out, and API-error runs. Matches its assertion aside from adding the `PENDING → COMMENTED` sub-case (`P10-F07`).
- **`inv_9f582759` (service docs):** All 3 CLI tests check `docs/adr/`, `SPEC.md`, the root system `SPEC.md`, `adr new --scope`, `adr index`, `check`, `pr.dependencies.<project>` scoping, and `--no-service-docs` turning service checks off without deleting service files. Once `P10-F01` and `P10-F02` are fixed, extending `inv_9f582759` (still `PROPOSED`, so no extra supersede is needed) to cover full `init` without a root `pyproject.toml` and an adopted service ADR folder will lock both fixes in place.

#### Answers to the developer's questions

1. **Trial-repository checks (`PATCH` `200`/`202` on CodeQL, and org-enforced security write wording):** Agreed — keep both on the owner's pre-release trial checklist (as in Phase 9). `enable_codeql()` already treats any `2xx` (`200 <= r.status < 300`) as success so both `200` and `202` work without code changes. For `explain()`'s `_ORGANISATION` phrases (`swerepo/github.py:78-84`), consider adding `"managed by"` and `"enterprise policy"` alongside the existing phrases before the trial run, since GitHub Enterprise security configurations often phrase `403`/`422` refusals as `"managed by a security configuration"` or `"enforced by an enterprise policy"`.
2. **Deviation from `P10-D05` point 3 (`check` warning `github.codeql` instead of `?` right after `PATCH`):** **Accept the deviation.** Recording a transient timestamp or flag in `.swerepo.toml` during `apply_github` would dirty a clean working tree on `swerepo init --only github --apply-github` (reopening `P8-S06`) and could hide a CodeQL default-setup run that genuinely failed minutes later. Because `github.codeql` is a non-blocking warning (`swerepo check --ci` still exits `0`) that clears automatically as soon as GitHub flips `state` to `"configured"`, warning is cleaner and already matches `SWEREPO-SPEC.md` §12 (`not-configured: warning`).
3. **`P10-D10` (`copilot_work_started` timeline reads omitted in `job-copilot-advisory@4`):** **Agreed.** `reviewRequests` + `PENDING` reviews + the 30-second startup recheck cover the advisory lifecycle cleanly under `pull-requests: read` without guessing undocumented timeline permissions; if the owner's read-only check shows `copilot_work_started` is readable and useful, shipping `job-copilot-advisory@5` later is straightforward.

#### Verdict

**Changes requested before merge (`P10-F01`–`P10-F05`).** The overall Phase 10 build is clean, well-tested (1,326 tests + 33 SeamSpec invariants passing), and faithful to `SWEREPO-SPEC.md` 0.24 and `ADR-20261204-8a90`, with two blockers in Change A (`P10-F01`: `[projects] listed` dropped on full `init` whenever `swerepo-ci.yml` isn't written, including rootless monorepos; `P10-F02`: adopted service ADR folders unrecorded and failing `swerepo check` and `hygiene/adr-index@2`), three `should-fix` edge cases (`P10-F03`–`P10-F05`), and two small polish suggestions (`P10-F06`–`P10-F07`).

### Developer summary (round 1 fixes)

- **Every finding answered:** P10-F01 to F06 fixed; P10-F07 fixed with one push-back (the advisory job's Dependabot check). Each fix has a test that failed before it.
- **Your answers:** (1) `explain()` now also reads "managed by" and "enterprise policy" as the organisation's setting (`swerepo/github.py:84`, two cases in `tests/test_phase10_organisation.py`); the CodeQL `PATCH` and an organisation's wording stay on the trial checklist. (2) The `github.codeql` warning stays as built. (3) P10-D10: no change.
- **Spec 0.24** (no new version; still unreleased): a service's own ADR folder (§6.5), the earlier-commit warning (§6.2), `--no-service-docs` needing `docs` and a deleted listed folder (§7), the v0.4 note and the root runner (§11), and item 10 in Appendix A. The changelog and the progress entry say the same.
- **Checks run:** `pytest -n auto` 1,329 passed; `ruff check .` and `ruff format --check .` clean; `swerepo privacy` nothing found; `swerepo adr index` current; `swerepo check` no blocking failures (the same warnings as before); `seamspec verify --all` 30 passed in 67 s; `seamspec verify --proposed` for the three replaced proposals, 3 passed in 60 s (about 127 s together, within the 230 s budget).

---

## Code review (round 2)

**Reviewer:** Gemini · **Date:** 2026-12-06 · **Branch:** `phase-10/design`

#### Round 1 resolution, SeamSpec proposals, and spec check

- **Round 1 findings (`P10-F01` to `P10-F07`):** `P10-F01`, `P10-F02`, `P10-F04`, `P10-F05`, `P10-F06`, and `P10-F07` (including the push-back on Dependabot PRs with human commits in `job-copilot-advisory@4`) are accepted and verified against the code and tests, as are the `"managed by"` and `"enterprise policy"` additions in `swerepo/github.py:84-85` (`tests/test_phase10_organisation.py:34-35`). `P10-F03` has one remaining one-line edge case in `_apply_github` (`P10-F08` below).
- **Replaced SeamSpec proposals (`.seamspec/proposed/`):**
  - `inv_3004a3b8` (`5` tests): matches its assertion in full, including `PENDING` turning into a `COMMENTED` review on `HEAD` after two 30-second pauses with no warning (`test_inv_3004a3b8.py:175-177`) and the single `::warning` with `"earlier commit"` (`test_inv_3004a3b8.py:201-203`).
  - `inv_85e2dc65` (`29` tests, superseding `inv_ebe83d45`): preserves all 24 tests of `.seamspec/tests/test_inv_ebe83d45.py` word for word (diff verified) and now checks `"Nothing applied: rulesets need a public repository"` and `"Nothing to do." not in dry.output` on GitHub Free `--dry-run` (`test_inv_85e2dc65.py:916-918`), matching every clause of its assertion.
  - `inv_9f582759` (`5` tests): matches its assertion in full, including rootless full `init --projects … --service-docs` (`test_inv_9f582759.py:131-151`) and an adopted `doc/decisions` service folder (`test_inv_9f582759.py:154-174`).
- **Documentation & spec parity:** `SWEREPO-SPEC.md` 0.24 (§6.2, §6.5, §7, §11, and Appendix A item 10), `CHANGELOG.md`, and `docs/progress/20261205-phase-10-design.md` all match the code.
- **Verification run in round 2:**
  - `pytest -n auto` → **1,329 passed** (exit `0`)
  - `ruff check .` and `ruff format --check .` → **all checks passed / 228 files formatted** (exit `0`)
  - `swerepo privacy` → **`swerepo privacy: nothing found`** (exit `0`)
  - `swerepo check` → **0 blocking failures** (same expected warnings: 3 pending SeamSpec proposals, critical-count notice, 4 `↑` templates awaiting the release's `swerepo update`, 4 offline `?` GitHub reads)
  - `seamspec verify --all` → **`SeamSpec: 30 invariant(s) passed.`** (exit `0`)
  - `seamspec verify --proposed inv_3004a3b8 --proposed inv_85e2dc65 --proposed inv_9f582759` → **`SeamSpec: 3 invariant(s) passed.`** (exit `0`)

#### P10-F08 · should-fix · `swerepo/cli.py:480-483`

**`_apply_github` omits `- held` when setting `plan.github_incomplete`, appending a bogus `"apply GitHub's settings"` step when `alerts` or `secret_scanning` is refused by policy or set by the organisation**

- **Failing scenario:** Run `swerepo init --only github --yes --apply-github` (or answer `y` to every shown question in a terminal: `ruleset`, `settings`, `alerts` — i.e. `given="y\ny\ny\ny\n"` in `test_alerts_that_dont_come_on_hold_the_security_updates_question_back`) on a repository where `ruleset` and `settings` succeed (`200`), and `PUT repos/<slug>/vulnerability-alerts` (or `PATCH` `secret_scanning`) returns a non-stopping `422` — either `"Disabled by policy"` (`by_hand` step added) or `"Secret scanning is enforced by your organization's security configuration"` (`organisation` note, nothing left to do).
  1. In `_apply_github` (`swerepo/cli.py:461-465`), `security_updates` (or `secret_scanning_push_protection`) is added to `held` and skipped, so `set(plan.github_apply) - set(chosen)` is `{"security_updates"}` (`== held`).
  2. Line `482` subtracts `held` (`set(plan.github_apply) - set(chosen) - held`), leaving `plan.github_left == {}`, **but line `480` checks `if set(plan.github_apply) - set(chosen):` without `- held`**, setting `plan.github_incomplete = True`.
  3. In `_reminder` (`swerepo/cli.py:870-875`) and `reminder.build` (`swerepo/reminder.py:155, 166-171`), `github_waits` is `True` while `left` is empty (`{}`), so `reminder.build` falls into `elif github_waits:` and appends `"apply GitHub's settings (each is shown and asked before it runs): swerepo init --only github"` (or `--yes --apply-github`) to `"What's left"`, telling the user to rerun `swerepo init --only github` in a loop even though every actionable setting was already sent (and on an organisation-enforced `422`, nothing at all remains to apply). (`test_alerts_that_dont_come_on_hold_the_security_updates_question_back` answered `n` to `ruleset` and `settings`, which populated `plan.github_left` and masked line `480`.)
- **Recommendation:** Subtract `held` on line `480` just like line `482` (`remaining = set(plan.github_apply) - set(chosen) - held`, setting `plan.github_incomplete = True` and `plan.github_left[name] = "now"` only when `remaining` is non-empty; transient `5xx` failures on the prerequisite already set `plan.github_incomplete = True` and `plan.github_left[name] = "now"` inside `apply_github`), and check `"apply GitHub's settings" not in done.output` when `ruleset` and `settings` are answered `y` alongside a `422` on `alerts` or an organisation-enforced `secret_scanning`.
- **Developer response:** **Fix**, as recommended. `_apply_github` now works out `remaining = set(plan.github_apply) - set(chosen) - held` once (`swerepo/cli.py:482`) and sets both `github_incomplete` and `github_left` from it, so a question held back never brings back "apply GitHub's settings"; a 5xx on the prerequisite still keeps the step, through `apply_github` itself. New test `test_a_held_question_leaves_no_step_to_apply_again` (`tests/test_setup_flow.py:695`): every question answered yes, alerts refused by a policy `422`; security updates held back, no "apply GitHub's settings" step, and the alerts' own step by hand. It fails on the round 1 code and passes now.
- **Reviewer:**

#### P10-F09 · suggestion · `swerepo/cli.py:1173-1177`

**`swerepo adr index` (no `--scope`) skips unmarked adopted service ADR folders, but still fails with exit `1` on an unmarked adopted root ADR folder when `service_docs` is on**

- **Failing scenario:** A monorepo has an adopted root ADR folder without SWERepo index markers (`[adopted] adr_dir = "doc/decisions"`, e.g. `doc/decisions/0001-arch.md`) and turns `--service-docs` on so `services/orders/docs/adr/README.md` and `services/payments/docs/adr/README.md` use SWERepo's generated index. When two branches add service ADRs and someone runs `swerepo adr index` (without `--scope`, as `docs/agents/record-adr.md` step 5 instructs), `own` at `swerepo/cli.py:1173` includes `state.own_service_adr_dirs()` only, not `state.adopted.get("adr_dir")`: `adr index` updates both services' indexes, prints `doc/decisions: doc/decisions/README.md is missing` (or `no index markers`) to stderr, and exits `1`.
- **Recommendation:** When `len(folders) > 1` (`service_docs` on, no `--scope`), include `str(state.adopted["adr_dir"])` in `own` alongside `state.own_service_adr_dirs()` when `[adopted] adr_dir` is set, so `swerepo adr index` keeps an unmarked adopted root folder as-is (`exit 0`) just as it does for an unmarked adopted service folder.
- **Developer response:** **Fix**. With more than one folder (no `--scope`), `adr index` adds the root's own folder (`[adopted] adr_dir`) to the folders it keeps as they are while they have no SWERepo index (`swerepo/cli.py:1178`), and the message now reads "<folder>: its own ADR folder, with no SWERepo index: kept as it is" for either. A single folder, and `--scope`, still report a missing index as before. New test `test_adr_index_keeps_the_roots_own_folder_with_service_docs_on` (`tests/test_phase10_service_docs.py:235`), red on the round 1 code; §6.5 of the spec says so.
- **Reviewer:**

#### Verdict (round 2)

**Changes requested (`P10-F08`).** All seven round 1 findings and all three SeamSpec proposals are cleanly resolved except for the one-line `- held` omission on `swerepo/cli.py:480` (`P10-F08`, plus optional symmetry polish `P10-F09`). Once `P10-F08` is fixed, Phase 10 is ready for the pull request.

### Developer summary (round 2 fixes)

- P10-F08 and P10-F09 fixed, each with a test that fails on the round 1 code. The spec's §6.5 gains the `adr index` sentence; nothing else in the spec, changelog or proposals changes.
- **Checks run:** `pytest -n auto` 1,331 passed; `ruff check .` and `ruff format --check .` clean; `swerepo privacy` nothing found; `swerepo check` no blocking failures (the same warnings); `seamspec verify --all` 30 passed (84 s); `seamspec verify --proposed inv_3004a3b8 --proposed inv_85e2dc65 --proposed inv_9f582759` 3 passed.

### After SeamSpec's reviewer (2026-12-06)

The owner asked SeamSpec's reviewer (a separate agent) to explain the pending items before approving, then asked for its points to be fixed:

- **Copilot detection:** `copilot_kind` returned "off" when a protected branch's rules couldn't be read but Copilot reviewed none of the last 30 pull requests, against the design's "couldn't tell is never off". It now returns "required" there (`swerepo/github.py:801-804`, `test_rules_github_couldnt_read_are_never_off`, red before the fix); spec §12 says so.
- **The Copilot decision** is proposed again as ADR-20261206-5c9a (decisions can't be replaced in place): the settings read is admin-only, an unread branch means required, and `inv_85e2dc65` is named next to `inv_ebe83d45`. ADR-20261205-aaa4 here and its copy ADR-20261205-1912 in the main checkout are to be rejected in review.
- **The proposals, replaced under the same ids:** `inv_3004a3b8` checks that `ci-ok` is the one required check and that an empty or non-hex head commit id fails; `inv_9f582759` compares the project folders' whole file lists, checks the root index and where a rootless scoped ADR lands; `inv_85e2dc65` adds CodeQL never offered when already configured, with no language, or with a repository's own CodeQL workflow (red without that condition), and a rights refusal part way through stopping the writes after it (30 tests).- **One older test's fake GitHub** (`test_copilot_review_follows_what_github_shows_before_the_ruleset_exists`) never answered the branch-rules read; its "off" cases now get GitHub's real answer for a branch with no rules (`[]`), and its expectations are unchanged.
- **Checks run:** `pytest -n auto` 1,332 passed; ruff clean; `swerepo privacy` nothing found; `swerepo check` the same warnings; `seamspec verify --all` 30 passed (78 s); the three proposals 3 passed (63 s), about 141 s together.

