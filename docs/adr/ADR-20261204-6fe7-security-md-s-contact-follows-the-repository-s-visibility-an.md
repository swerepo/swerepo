---
id: ADR-20261204-6fe7
title: SECURITY.md's contact follows the repository's visibility and takes a link; the .gitignore block ignores Python's build files
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-04
scopes: ["swerepo/init.py", "swerepo/cli.py", "swerepo/templates/security/gitignore/"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261204-6fe7: SECURITY.md's contact follows the repository's visibility and takes a link; the .gitignore block ignores Python's build files

## Context

The owner's run of SWERepo 0.2 on a trial repository (2026-12-05, before the 0.2.0 release) showed two gaps in the `security` component (spec §6.4):

1. **The security contact.** ADR-20261122-a48e point 1 makes GitHub's private vulnerability reporting the default whenever the repository has a GitHub remote, and the answer can only be `github`, an email address or `placeholder`; anything else silently became the placeholder. GitHub's private reporting exists on public repositories only, and work repositories are usually private: there, `SECURITY.md` would point to a form that doesn't exist. Teams also often publish their process on a page of their own, which couldn't be given.
2. **The `.gitignore` block** (`security/gitignore@1`) lists local secrets and machine files only, expecting the project's own `.gitignore` to cover Python's build files. A project without one (the trial was created with `uv init --vcs none`) committed `__pycache__/*.pyc`. A compiled file keeps its source's full path, home folder included, and the privacy scan reads text files only, so it can't catch it.

## Decision

1. **The default follows GitHub's answer:** `github` when the repository has a GitHub remote and GitHub doesn't say it is private (public, or can't tell: no `gh` or no login, as before), else `placeholder`. Read with one GET (`repos/<owner>/<name>`), only when `SECURITY.md` is to be written. This amends ADR-20261122-a48e point 1.
2. **The answer may be a link:** an `https://` address SECURITY.md cites as "Please report it privately as described at <link>." (no spaces, quotes, brackets or backslashes).
3. **The question asks again** until the answer is `github`, an email address, a link or `placeholder`, and refuses `github` on a private repository, saying why. A `contact` given otherwise (no terminal) that can't be used gets the default instead.
4. **`security/gitignore@2`** adds `__pycache__/`, `*.py[cod]` and `.venv/` to SWERepo's block. `swerepo update` brings it to repositories whose block nobody edited.

**Alternatives considered:**
- **Keep `github` as the default and only warn on a private repository.** People press Enter: the default is what gets written.
- **Ask for an email address on a private repository, with no default.** A team without a decided contact would be stuck; the placeholder says it is still to be decided.
- **Add Python's entries only when init creates `.gitignore` from nothing.** They would then sit outside SWERepo's block, unmanaged, and repositories that already have a `.gitignore` without them would never get them. Duplicates of a project's own entries are harmless.

## Enforced Invariants

None yet. The behaviour is covered by tests in `tests/test_security.py` and `tests/test_protected_branches.py`; a rule could be proposed once it has been used on a real private repository.

## Consequences

- On a private repository, `init --yes` writes the placeholder `SECURITY.md`, and init never offers to turn on private reporting there (already so since review P9-D13).
- The visibility read adds one GET to `init`'s planning when `SECURITY.md` is to be written and `gh` is logged in.
- Every repository's next `swerepo update` rewrites the `.gitignore` block, unless the person edited it (then it is merged or kept, as for any block).
