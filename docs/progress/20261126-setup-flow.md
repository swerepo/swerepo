# 2026-11-26 · init's setup flow: a setup branch, GitHub's settings once CI is on the branch, fewer steps by hand

**Branch:** `phase-8/setup-flow`

## Done

- **Seven gaps, from setting SWERepo up on a second established repository** (ADR-20261126-df4d): the person had to know `--no-seamspec`, allow-list redaction test files by hand, decline the GitHub questions so the ruleset wouldn't lock the repository, turn Dependabot on by hand, remember the settings were never applied, and make a setup branch.
- **Designed first, reviewed by Gemini** (`P8-S01` to `P8-S10`, two rounds, all accepted, in `CODE_REVIEW.md`), agreed by the owner, who decided the setup branch, the wait for CI and Dependabot beforehand and answered the three open questions.
- **The setup branch** (`swerepo/branches.py`): `init` writes on `swerepo-setup`, cut from the default branch fetched with an explicit refspec (so shallow and single-branch clones work), never from the branch checked out. It stops over uncommitted changes, an operation in progress (found through `--git-path`, linked worktrees included) or a `swerepo-setup` elsewhere, never stashes or commits, and never repeats git's messages (one names a worktree's absolute path). Before the first write, a no, Ctrl-C or an error goes back and removes the branch with `update-ref -d` against its base. `update` never switches.
- **One resolver for the default branch** (P8-S08): recorded, else GitHub's (a plain name), else the clone's; `ci.default_branch` falls back to an existing `main` or `master` on a feature branch.
- **GitHub's settings wait** while the ruleset requires `ci-ok` and `swerepo-ci.yml` with its `ci-ok` job isn't on the default branch (the Contents API's JSON, decoded; P8-S01), `--apply-github` included. `check` reports the wait, an active ruleset whose branch lacks `ci-ok` (blocking), and can't tell as `?` (P8-S05, P8-S10).
- **Dependabot alerts and security updates** are part of the GitHub step: read first, asked one by one, two `PUT`s with no body, alerts first; a refusal goes to the reminder. `check` warns (`github.dependabot-alerts`).
- **The owner's `PUT` test** on a private Free-plan repository (2026-11-27): alerts off answer "Vulnerability alerts are disabled." (read as off whoever asks); security updates before alerts answer 422, so they're asked and sent only after alerts; the dependency graph comes on with the alerts, so its hand step went; security updates work on GitHub Free. `tests/fake_gh.py` answers exactly so.
- **"What's left"** (`swerepo/reminder.py`) replaces "Next:", before and after merging, with first-commit steps for a new or empty repository; coloured only in a real terminal; `--json` carries it.
- **The SeamSpec question**, recorded as `[seamspec] declined` (P8-S02); **the privacy offer** for test files, never pytest's `testpaths` or paths with glob characters (P8-S04), asked only when it can change something (P8-S09).
- **`copilot-review`** prints one `::warning` until GitHub's settings are applied, the branch escaped `%` first (P8-S07).
- **`[github] applied`** is no longer written (P8-S06).
- **Spec v0.20** (§6.1, §6.2, §6.4, §7, §8, §9, §10, §12, §13, §15, §20, Appendix A); ADR-20261125-5f22, ADR-20261126-c228, ADR-20261120-fc5a, ADR-20261123-4e40 and ADR-20261124-cd64 amended.
- **Tests:** `tests/test_setup_flow.py` (git for real in throwaway repositories with local bare remotes; a fake `gh`), and the job's warning in `tests/test_copilot_wait.py`. 43 breakages of the build, each caught (two first missed until sharper tests covered them).
- **SeamSpec:** `inv_3f61f61a` (critical) proposed to replace `inv_81872dfe`, keeping all of its checks; its added tests fail against the code before this change and pass after it. Supersede requested; `seamspec verify` needs this clone trusted first, so the tests ran with pytest.

- **SeamSpec, approved by the owner** (30 rules in force; `docs/EARNED_SPEC.md` regenerated): `inv_3f61f61a` (critical) replaces `inv_81872dfe`, keeping every one of its checks. Before approval, SeamSpec's reviewer asked for its test to prove the default branch is the one read (the fixture's default branch is `trunk`) and to cover a ruleset without `ci-ok` for `update` and a terminal yes; both were added. The two existing dead ends were kept.
- **SeamSpec's time limit raised by the owner,** from 120 to 230 seconds (`timeout_seconds` in `.seamspec/config.toml`, under the 240-second overall budget). The locked tests now take about 140 seconds, so the commit hook and CI's `seamspec` job would have timed out. Making the slowest rule tests faster (`inv_3f61f61a`, `inv_b5d32550`) is a follow-up.

## Next

- Gemini's code review; the owner's `seamspec review` for the supersede.
- The pull request.
