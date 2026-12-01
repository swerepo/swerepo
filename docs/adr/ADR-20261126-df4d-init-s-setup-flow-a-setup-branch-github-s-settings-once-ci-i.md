---
id: ADR-20261126-df4d
title: "init's setup flow: a setup branch, GitHub's settings once CI is on the branch, and fewer steps by hand"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-11-26
scopes: ["SWEREPO-SPEC.md", "swerepo/cli.py", "swerepo/init.py", "swerepo/github.py", "swerepo/check.py", "swerepo/branches.py", "swerepo/reminder.py", "swerepo/privacy.py", "swerepo/state.py", "swerepo/ci.py", "swerepo/templates/ci/job-copilot-review/"]
invariants: ["inv_3f61f61a"]  # proposed, to replace inv_81872dfe once the owner approves
supersedes: null
superseded_by: null
---

# ADR-20261126-df4d: init's setup flow: a setup branch, GitHub's settings once CI is on the branch, and fewer steps by hand

## Context

Setting SWERepo up on a second established repository took more steps and more hand-holding than it should have. The person had to:
- know `--no-seamspec` to leave SeamSpec out;
- add `[privacy] allow_paths` to `.swerepo.toml` by hand for fake keys in redaction tests (a `.jsonl` file can't take a `swerepo: allow-privacy` comment);
- decline the GitHub questions on the first run, because applying the ruleset before `swerepo-ci.yml` is on the default branch locks the repository: `ci-ok` is required, with no bypass, and nothing else reports it;
- turn on Dependabot alerts and security updates in GitHub's settings by hand;
- remember that GitHub's settings were never applied;
- make and switch to a setup branch by hand.

The design was reviewed by Gemini in two rounds (review P8-S, `P8-S01` to `P8-S10`) and agreed by the owner on 2026-11-26, who had decided points 3, 4 and 6 beforehand and answered the three open questions ("ok to all 3").

Read-only GETs on GitHub settled what the code relies on (2026-11-26):
- `GET repos/{r}/vulnerability-alerts` answers 204 when on and 404 when off, but also 404 to anyone who isn't an admin; `automated-security-fixes` answers `{"enabled", "paused"}` or 404 the same way.
- The Contents API answers `{"type": "file", "encoding": "base64", "content": …}` with the default media type, and 404 for a missing file or ref.

The owner then ran the `PUT`s on a throwaway private repository on GitHub Free, as an admin (2026-11-27):
- **Before:** alerts off answer 404 "Vulnerability alerts are disabled." (an outsider gets "Not Found"); security updates off answer `{"enabled": false, "paused": false}`; `security_and_analysis` is null there, before and after.
- **Security updates before the alerts** answer 422 "Vulnerability alerts must be enabled to configure automated security fixes."
- **Turning on the alerts** answers 204, and the dependency graph comes on with them (the SBOM answers 200 afterwards).
- **Turning on security updates after the alerts** answers 204, so it works on a private Free-plan repository.

Git's behaviour was tried in throwaway repositories (git 2.50): a shallow single-branch clone needs an explicit refspec to get `origin/<branch>`; `git branch -d` refuses an unmerged branch while `git update-ref -d <ref> <old>` deletes it and refuses a moved one; `git rev-parse --git-path` finds `MERGE_HEAD` in a linked worktree; and git's message for a branch checked out elsewhere names that worktree's absolute path.

## Decision

1. **A SeamSpec question (change 1).** In a terminal, when SeamSpec comes in by default and isn't set up or chosen, `init` asks "Set SeamSpec up too?". A yes is today's flow. A no is recorded as `[seamspec] declined = true`, so `init` leaves it out from then on, with a note, until `--only seamspec` (or `--seamspec`) sets it up and clears the record (review P8-S02). Without a terminal nothing is recorded: SeamSpec stays in the run and waits, and the plan says "on by default; --no-seamspec leaves it out". Amends ADR-20261124-cd64.
2. **Test files and the privacy scan (change 2).** In a terminal, when every finding is in a test file, `init` offers to list exactly those files under `[privacy] allow_paths`, default no, naming the files and the count of each kind, never what was found (spec §6.4).
   - **A test file:** one in a `tests`, `test` or `testing` folder, or named as pytest names tests (`test_*.py`, `*_test.py`, `conftest.py`). Not pytest's `testpaths`, which can name `.` or `src` (review P8-S04).
   - **Never offered** for a path with a glob character, a control character or an undecodable byte, which `allow_paths` would read as a pattern or can't hold (review P8-S04).
   - **Asked** only when `security` is set up in this run, named, or other changes are there anyway, so a second run with nothing to do still says "Nothing to do." (review P8-S09).
   - **It softens review P8-G04 in this one case**, keys included: a real key added later to an allowed file isn't caught by SWERepo's scan or pre-push hook. GitHub's push protection still is, where it's on. The question says so.
3. **GitHub's settings once `swerepo-ci.yml` is on the branch (change 3, decided).** While the committed ruleset requires `ci-ok` and `swerepo-ci.yml` with a `ci-ok` job isn't on the default branch on GitHub, the whole GitHub step waits, `--apply-github` included: nothing is asked or sent, and the plan says why.
   - **Read:** one GET of the Contents API's JSON, decoded from base64 (review P8-S01). A 404 or a workflow without `ci-ok` is "not there"; any other failure is "can't tell", and both wait.
   - **The check's name decides, not the job's id** (Copilot on PR #26). A job reports its `name:` when it has one, else its id, and a matrix job adds its values. So the workflow is ready only when a job reports exactly `ci-ok`: `jobs.ci-ok` with `name: aggregate` isn't. A name with an expression, or a matrix on a job that would be `ci-ok`, can't be told, so it waits.
   - **A ruleset that requires no `ci-ok`** is applied as before (review P8-S05).
   - **`check`** says the ruleset waits while GitHub has none, or has one not enforced or not requiring `ci-ok` yet; reports an enforced ruleset requiring `ci-ok` on a branch without it as blocking; and gives `?` under its own item when it can't tell (review P8-S05, P8-S10, P8-S15).
   - **The closing reminder** ("What's left") replaces "Next:". It lists the steps before merging (commit, push and open the pull request, add the tools CI runs, write a first test, clear privacy findings) and after (`swerepo init --only github`, with `--yes --apply-github` when run without a terminal, and what only a person can do). A new repository gets first-commit steps instead; an empty GitHub repository already set as `origin` gets `git push -u origin <branch>` (review P8-S05). Each line is a fixed phrase. A run that wrote nothing suggests no commit or pull request, and a GitHub change said no to, skipped or not answered keeps the GitHub step (review P8-S11). `--json` carries it as `next`, for `init` and `update` alike (P8-S12).
   - **Colour** only in a real terminal, for the reminder's headings and commands; never with `NO_COLOR`, `--json`, `TERM=dumb` or no terminal. Amends ADR-20261120-fc5a point 6, which keeps everything else plain.
4. **Dependabot alerts and security updates (change 4, decided).** Part of the GitHub step, read first and asked one by one like the ruleset: exactly `PUT repos/<repo>/vulnerability-alerts` and `PUT repos/<repo>/automated-security-fixes`, with no body.
   - **Read:** a 204 or `enabled: true` is trusted from anyone; GitHub's "Vulnerability alerts are disabled." is off whoever asks; a plain 404 means off only for an admin, else "can't tell", and the reminder asks an admin to do it.
   - **Security updates only once alerts are known on** (Copilot on PR #26): when the alerts' read fails, security updates that are off wait for them, never sent on a guess, and `apply_github` sends them only when the alerts were read as on or turned on in that run.
   - **Alerts first, then security updates,** since GitHub refuses security updates while alerts are off (422). In a terminal, security updates are asked only once alerts are on or turned on in that run. They are never sent after the alerts' `PUT` was refused, and GitHub's 422 "must be enabled" is said as "alerts first", not as a refusal.
   - **The dependency graph comes on with the alerts,** so there is no separate step for it where the alerts' `PUT` is planned; the plan says so. The Settings path stays for a refused `PUT`.
   - **A refusal** (403, 404, 422) doesn't stop `init`: it's said, and the reminder names the Settings path. No answer (a timeout, a 5xx) says to run it again.
   - **`check`** reports them as `github.dependabot-alerts`, a warning that never fails.
   - Amends ADR-20261123-4e40, whose `PUT`s were the ruleset's and the merge settings' only.
5. **A CI warning (change 5).** `ci/job-copilot-review@2`, unreleased and changed in place as in ADR-20261126-c228 point 6, prints one `::warning` when no rule requests Copilot's review, using the read it already makes. The branch is escaped as annotations need, `%` first (review P8-S07). There's no warning on GitHub Free's answer for a private repository, where rulesets don't exist. Amends ADR-20261126-c228.
6. **The setup branch (change 6, decided).** When the plan writes in a repository with commits, `init` writes on `swerepo-setup`, cut from the integration branch freshly fetched with an explicit refspec, never from the branch checked out. It is made before the questions, so the plan is of the tree it writes to. In detail:
   - **A new repository** (no commits) stays put.
   - **On `swerepo-setup`**, a later stage carries on there.
   - **`swerepo-setup` existing elsewhere** stops `init`. So do uncommitted changes to tracked files, and a merge, rebase, cherry-pick or revert in progress (found through `--git-path`; a rebase keeps the lowercase folders `rebase-merge` and `rebase-apply`, one per backend, compared exactly, since some disks ignore case). `init` never stashes, never commits, and never repeats git's own messages.
   - **Files git doesn't track** (Copilot on PR #26): git refuses to replace an untracked file but replaces an ignored one without a word. So `init` checks first. It stops when the base tracks a file that exists here untracked or ignored. It doesn't go back when the starting commit tracks a file made on `swerepo-setup` while the prompt waited: it keeps the branch and says so.
   - **The repository's hooks never run** (Copilot on PR #26): every git call `init` makes for the setup branch (the fetch, the switch, the rollback) runs with `core.hooksPath=/dev/null`, so no project code runs before "Apply?". A switch that reports a failure after switching is undone at once.
   - **A clean tree:** a terminal offers the switch (a no writes on the current branch); `--yes` makes it and says so.
   - **Offline:** the local copy, said so.
   - **Rollback:** until the first write, a no at "Apply?", nothing to do, Ctrl-C or an error switches back (or back to the detached commit) and removes the branch with `git update-ref -d` against its base, which refuses a moved branch. "The first write" means the moment `apply` starts writing, after its own checks: a file that appears while "Apply?" waits stops `init` and still goes back, keeping that file (Copilot on PR #26).
   - **"Writes"** means any change but applying on GitHub (review P8-S03 point 5). An answer that adds a write after a plan with nothing to write takes the branch step then (review P8-S09).
   - **`update`** never switches (the owner, 2026-11-26).
7. **Branches, ready for Phase 9 (change 7).** One resolver gives the default branch: the recorded `[values] default_branch`, else GitHub's when `gh` can read it and the name is plain, else the clone's (review P8-S08). `ci.default_branch` now falls back to an existing `main` or `master` when a feature or setup branch is checked out. `branches.integration_branch()` and `branches.protected_branches()` return the default branch in v0.1. The GitHub step checks each protected branch's workflow, and the repository-wide settings wait for the integration branch's, so Phase 9 only adds branches.
8. **`[github] applied` is no longer written (review P8-S06).** GitHub's own answer says what is applied, read by the plan and `check` each time. The step after merging then leaves the default branch clean. One already recorded is kept as it is and ignored. `check` reports "no GitHub repository yet" when `github` is set up and there's no GitHub remote. Amends ADR-20261125-5f22 point 5, which said `applied` stays false.

**Alternatives considered:**
- **Asking about SeamSpec without recording a no.** `init` plans every component whatever `.swerepo.toml` records, so it would ask on every run (review P8-S02).
- **A new `[privacy] allow_test_data` that still reports keys.** SeamSpec's `hygiene/privacy` rule doesn't scan keys, so `check` would still fail on the fake keys that started this.
- **Reading the workflow from the local clone** (`origin/<default>`). Stale until fetched, and a dry run must not fetch.
- **Letting `--apply-github` override the wait.** Forcing it is exactly the lock the owner decided against; `gh api` remains for anyone who means it.
- **Dependabot's switches in `repo-settings.json`.** They aren't merge settings, so `PATCH repos/{r}` can't send them, and a new builder version would move every repository's render.
- **A git hook for the reminder.** Rejected by the owner: it would call GitHub on every commit, on one machine only.
- **`git branch -d` for the rollback.** It refuses when `origin/main` is ahead of the starting branch, leaving the branch behind.
- **The setup branch for `update` too.** People run `update` with their own edits in progress, and `inv_60788941` runs it on a dirty `main`.

## Enforced Invariants

- **`inv_3f61f61a`** (critical, proposed), "init and update change GitHub only when asked, only once ci-ok's workflow is on the branch; Dependabot alerts first", to replace `inv_81872dfe` (supersede requested). It keeps every check of `inv_81872dfe` and adds:
  - **The wait:** while the committed ruleset requires `ci-ok` and `swerepo-ci.yml` with a `ci-ok` job isn't on the default branch GitHub names, nothing changes on GitHub or is asked, with `--yes --apply-github` or a terminal's yes, for `init` and `update`.
  - **Can't tell also waits:** the file can't be read or parsed, or GitHub's default branch isn't usable.
  - **Which branch is proven:** the fixture's default branch is `trunk`, and the workflow is answered only for `?ref=trunk`.
  - **Without `ci-ok`:** a ruleset that requires no `ci-ok` is applied by `init` and `update`, with flags and in a terminal.
  - **Dependabot:** the two `PUT`s, alerts first, each after its own yes. Security updates are asked only once alerts are on or turned on in that run.

  Tightened after SeamSpec's reviewer (2026-11-30). Its added tests fail against the code before this change and pass after it. Six breakages the earlier version missed now fail it. `seamspec verify` needs this clone trusted first, so it was run with pytest. The owner approves the swap in `seamspec review`.
- **Every other locked rule passes unchanged,** among them `inv_1002d669` (a dry run never fetches or switches), `inv_8314036c`, `inv_60788941`, `inv_197d9002` and `inv_b5d32550` (the warning keeps its exit codes and calls).

## Consequences

- A first `init` on an established repository writes on `swerepo-setup`, asks nothing about GitHub, and ends with what's left. After the setup pull request merges, `swerepo init --only github` on the default branch asks about the ruleset, merge settings and Dependabot, and leaves nothing to commit.
- Every pull request warns until GitHub's settings are applied, including in a repository that chooses never to apply them.
- A real key added later to an allowed test file isn't caught by SWERepo, only by GitHub's push protection.
- Repositories set up before this keep their `[github] applied`, ignored.
