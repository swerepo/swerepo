# 2026-12-01 · Before 0.1.0: only the ruleset waits, settings adopted, and a prefilled setup pull request

**Branch:** `phase-8/pre-release`

## Done

- **Eight changes, from setting an established repository up end to end** with the setup flow (ADR-20261201-dc05): `init`, the setup pull request, CI, the merge, and `init --only github`. It took four steps by hand, one prompt went wrong, and the merge opened nine Dependabot pull requests at once.
- **Designed first, reviewed by Gemini** (`P8-R01` to `P8-R12`, two rounds, all accepted, in `CODE_REVIEW.md`). The owner had decided the eight changes beforehand, and chose change 3 option A, change 6 option A, change 7 option C and change 8 Python only.
- **Only the ruleset waits** for `swerepo-ci.yml` with `ci-ok` (`swerepo/init.py`, `_held`): merge settings and Dependabot are offered in the same run. The closing reminder places each GitHub step before or after merging (`plan.github_left`, `swerepo/reminder.py`).
- **Merged branches as the repository has them:** `github/repo-settings@2` takes `delete_branch_on_merge` from the live repository when the file is first written. `update` moves an `@1` file the person already made match to `@2` without writing it.
- **`.seamspec` in the project's own ruff settings** (`swerepo/ci.py`: `ruff_seamspec`, `exclude_seamspec`; `init.apply_exclusion`): after SeamSpec's setup, only if still missing, one inserted line or array item, checked by parsing before and after. `check` reads ruff's settings through the same function.
- **`check`'s "Next:"** names GitHub's step once.
- **Editors:** `all`, and real names in the question.
- **An organisation's code-owner default** (`GitHub.code_owner_suggestions`): its one admin or maintain team, else the `gh` login with write access confirmed, read only when the question is asked.
- **The setup pull request** (`swerepo/pullrequest.py`): the description is written into git's own folder from the template and what `init` did; `init` shows the title and its first two sentences, and the reminder gives one ready command. SWERepo never commits, pushes or opens it (SeamSpec decision ADR-20261201-8142).
- **Dependabot:** `github/dependabot@2` groups Python's minor and patch updates; majors and actions stay one each.
- **Spec v0.21** (§5, §6.1, §6.3, §7, §8, §12, §15, Appendix A).
- **Tests:** `tests/test_pre_release.py`, and the earlier tests that encoded "every GitHub change waits" and "merged branches deleted", updated to the new behaviour.
- **Gemini's code review** (`P8-R13` to `P8-R17`, two rounds, all accepted): the ruff step planned once and only with `ci`, the ruff file's bytes checked before writing, "After merging" for a waiting ruleset, the pull-request template found wherever GitHub reads it, and the proposed rules refreshed. The review is archived in `docs/reviews/phase-8.md`.
- **SeamSpec, approved by the owner** (30 rules in force, all passing under `seamspec verify`; `docs/EARNED_SPEC.md` regenerated). SeamSpec's reviewer first asked for tighter tests, which were added:
  - `inv_58e3f45e` replaces `inv_3f61f61a`, and checks no commit on any branch, no push and the exact ready command;
  - `inv_5201541f` replaces `inv_8314036c`, and checks that only the file ruff reads first is edited, CRLF throughout, and SeamSpec set up in the same run.

  Decision ADR-20261201-8142 is accepted.
- **Copilot on PR #27:** the ready command goes to the repository `--path` names first; ruff's files are read in ruff's own order (`.ruff.toml` before `ruff.toml`); the description names only what GitHub accepted.
- **This repository** moved to `github/dependabot@2` and `github/repo-settings@2` (`swerepo update --only github`, files only).

## Next

- The pull request, then the `0.1.0` release PR.
