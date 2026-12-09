# 2026-12-09 · The first push of a new repository uses the branch checked out

**Branch:** `fix/first-push-branch`

## Done

- Found in the owner's first trial on an organisation's repository with 0.5.0. The repository on GitHub was empty and reported the organisation's default name, `master`; `git init` here had made `main`. What's left said to commit on `master` and `git push -u origin master`, which failed ("src refspec master does not match any"), and `swerepo-ci.yml` would have checked pushes to `master` (finding h).
- `branches.default_branch`, the one resolver every caller uses, now takes the branch checked out while the repository has no commit yet: the first push creates that branch and makes it GitHub's default. The plan says so when GitHub's name or the recorded one differs. Once there is a commit, nothing changes: recorded, else GitHub's, else the clone's.
- `check`'s step to create the GitHub repository, with nothing committed yet, now says to commit first and then `gh repo create … --push`, as What's left does, instead of a push with nothing to push (finding d of the third blank-repository trial).
- "No commit yet" means no commit on any branch, tag or remote branch, not only HEAD: on an orphan branch (`git switch --orphan docs`) in a repository with commits, the default branch stays as before (Copilot on PR #54).
- Seven tests in `tests/test_first_push_branch.py`; five fail on 0.5.0, and the orphan-branch one fails on the first version of this fix. Spec revision 0.29 (§7, Appendix A) and the changelog.

## Next

- Release 0.5.1 with this fix.
- A repository already set up while GitHub said `master` keeps what it recorded; the owner's work repository is checked by hand.
- Later: a setting for enterprises that allow only GitHub's own actions (finding j), and checking that a code-owner team exists (finding i).
