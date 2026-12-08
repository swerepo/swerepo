# 2026-12-05 · SECURITY.md's contact and Python's build files, from the owner's trial

**Branch:** `fix/security-contact-and-gitignore`

## Done

The owner's run of SWERepo 0.2 on a trial repository (before the 0.2.0 release) found two gaps in the `security` component; ADR-20261204-6fe7 fixes both:

- **The security contact** (`swerepo/init.py`, `swerepo/cli.py`):
  - the default is `github` only when GitHub doesn't say the repository is private (one GET), since private vulnerability reporting exists on public repositories only; otherwise `placeholder`;
  - a link (`https://…`) is a contact: "Please report it privately as described at <link>.";
  - the question asks again until the answer is `github`, an email address, a link or `placeholder`, and refuses `github` on a private repository.
- **`security/gitignore@2`:** SWERepo's `.gitignore` block also ignores `__pycache__/`, `*.py[cod]` and `.venv/`. The trial's first commit carried two `.pyc` files, each holding the source's full path; the privacy scan reads text files only, so it couldn't catch them.
- Tests in `tests/test_security.py` and `tests/test_protected_branches.py`; spec §6.4 and Appendix A; the changelog.
- This repository's own `.gitignore` block moved to `@2` (`swerepo update --only security`).

## Trial

The owner's third trial run (a fresh public repository with `develop` and `release`, this branch's SWERepo) passed every check:
- the contact question's help text, and `github` as the default on a public repository;
- `__pycache__/` ignored after the first test run;
- `swerepo-setup` cut from `develop`, CI green on the setup pull request;
- `swerepo` applied on `develop` only, `swerepo-release` on `release` once `develop` was merged into it, merge commits only there;
- private vulnerability reporting, secret scanning and push protection turned on through the API;
- `copilot-review` waiting for Copilot's review and passing when it came (the 20-minute failure wasn't reached: Copilot reviewed within a minute);
- one work repository's rules read: all from the organisation, `develop` the default branch, nothing on `release`, so `swerepo-release` doesn't clash.

## Next

Findings from the trials, for Phases 10 and 11 (the owner's decision, 2026-12-05):
1. **"What's left":** merge the setup pull request with Squash and merge (`gh pr merge <number> --squash`): GitHub's button offers a merge commit first, or the method the person used last.
2. **"What's left", after merging:** the whole command, `git switch <integration branch> && git pull && swerepo init --only github`, for both rulesets.
3. **The first `develop` → `release` pull request** waits 20 minutes for a Copilot review nobody requested (`swerepo-release`, which asks for it, needs that merge first): say to request Copilot on it, or handle it in the job.
4. **The Copilot note after applying a ruleset** still says nothing requests Copilot's review (read before the apply).
5. **`check --only github` fails** while `swerepo-release` waits for the first merge into `release`, and says "merge the setup pull request" after it's merged.
6. **The `copilot-review` warning's wording** ("once this workflow is on main develop release") reads as if every branch needs it first.
7. **`CONTRIBUTING.md`** has no steps after cloning (`swerepo hook install`, `seamspec trust`).
8. **GitHub Free refusing rulesets** on a private repository ends in "Nothing to do.": say that rulesets need a public repository or a paid plan.
9. **Organisations:** say plainly when `gh` isn't authorised for the organisation's single sign-on (a 403), when the person isn't an admin, and when the organisation controls the security settings; read the organisation's own rules so `check` doesn't call them missing; and consider turning on CodeQL where an organisation rule requires code scanning.

Not checked live: `copilot-review`'s 20-minute failure and its GraphQL read of requested reviewers when Copilot isn't requested (tests cover it; on the trial Copilot reviewed before the request could be removed).
