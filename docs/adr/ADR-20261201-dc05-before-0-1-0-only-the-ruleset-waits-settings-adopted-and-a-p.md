---
id: ADR-20261201-dc05
title: "Before 0.1.0: only the ruleset waits, settings adopted, and a prefilled setup pull request"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-01
scopes: ["SWEREPO-SPEC.md", "swerepo/init.py", "swerepo/cli.py", "swerepo/github.py", "swerepo/check.py", "swerepo/reminder.py", "swerepo/rebuild.py", "swerepo/ci.py", "swerepo/pullrequest.py", "swerepo/templates/github/dependabot/"]
invariants: ["inv_58e3f45e", "inv_5201541f"]
supersedes: null
superseded_by: null
---

# ADR-20261201-dc05: Before 0.1.0: only the ruleset waits, settings adopted, and a prefilled setup pull request

## Context

Setting an established repository up end to end with the setup flow of ADR-20261126-df4d worked: `init`, the setup pull request, CI, the merge, and `init --only github`. But it took four steps by hand, one prompt went wrong, and the merge started a burst of Dependabot pull requests:
- Dependabot alerts had to be turned on by hand before merging: the setup pull request's own `dependency-review` needs the dependency graph, and `init` held every GitHub change until after the merge;
- `repo-settings.json` had to be edited to keep merged branches (the owner's work teams keep them), and `check` then reported it as "changed by you" on every run;
- `".seamspec"` had to be added to the project's own `[tool.ruff]` by hand, so ruff never touches locked tests;
- `check`'s "Next:" named the GitHub step twice, one saying it waits and one saying it doesn't;
- the editors question called Gemini CLI `gemini` and had no `all`;
- an organisation's repository had no code-owner default;
- `gh pr create`'s title and body prompts left the setup pull request with an empty description, after an accidental editor exit;
- the merge opened nine Dependabot version-update pull requests at once.

The design was reviewed by Gemini in two rounds (review P8-R, `P8-R01` to `P8-R12`, archived in `docs/reviews/phase-8.md`). The owner had decided all eight changes beforehand and chose the options on 2026-12-01: change 3 option A, change 6 option A, change 7 option C, change 8 Python only.

## Decision

1. **Only the ruleset waits** for `swerepo-ci.yml` with `ci-ok` on the default branch. Merge settings and Dependabot alerts and security updates can't block a pull request, so `init` and `update` offer them in the same run, each shown and asked (or with `--yes --apply-github`). This amends point 3 of ADR-20261126-df4d. The closing reminder puts what can be applied now before merging, and only a waiting ruleset after.
2. **`delete_branch_on_merge` is taken from the live repository** when `repo-settings.json` is first written (GitHub's `false` for a new repository, or without `gh`), through a new builder, `github/repo-settings@2`. The committed file decides from then on. `update` moves an `@1` file the person already made match `@2` to `@2` without writing it, so the "changed by you" report goes away.
3. **`.seamspec` is added to the project's own ruff settings, never asked**, where SeamSpec is set up: after SeamSpec's setup, only if still missing, as one inserted line or one array item with every other byte kept, checked by parsing before and after. Anything else is a step by hand. This is the one exception to "add beside, don't edit" (spec §5 Principle 3) and needs `inv_8314036c` superseded. Kept linters (black, isort, flake8, pylint) aren't edited.
4. **`check`'s "Next:" names GitHub's step once:** what can be applied now, and the ruleset after the merge, in one step.
5. **The editors question takes `all`** and shows each editor's real name with the word to type; `--editors all` too.
6. **An organisation's repository gets a code-owner default** in a terminal: its one admin or maintain team (secret teams left out), else the `gh` login when GitHub confirms its write access, else none. The question lists the teams with write access. Never from git config.
7. **The setup pull request is prefilled, and SWERepo still never commits, pushes or opens it** (option C; ADR-20261201-8142). `init` writes the description from the repository's template and what it did into git's own folder (`git rev-parse --git-path swerepo/pr-body.md`), shows the title and the first two sentences with "(description prefilled from a template)", and gives one ready command with `--repo`, `--base`, `--head`, `--title` and `--body-file`, so `gh` asks nothing. Only `init`, only after it wrote files, only with commits and a GitHub remote.
8. **Dependabot groups Python's minor and patch updates** into one pull request (`github/dependabot@2`). Each major version, and each GitHub Actions update, stays a pull request of its own, since an action's update moves a pinned commit that runs in CI with a token.

**Alternatives considered:**
- **Change 7, option A: Enter commits, pushes and opens the pull request.** It breaks spec §5 Principle 4 ("Nothing is ever committed, pushed, published or merged by SWERepo") and §17. The review showed how much guarding it needs: untracked files carried onto the setup branch, a personal git email, privacy findings, typed-ahead input, the remote to open it on. It stays v0.2's `--pr` (§19.8).
- **Change 3 as a marked block at the end of `pyproject.toml`.** TOML can't reopen `[tool.ruff]` after the person's table.
- **Change 3 with tomlkit.** It rewrites more than the one entry on CRLF files, super-tables and inline tables (P8-R03).
- **Change 8 grouping GitHub Actions too.** One pull request fewer a week, at the cost of reviewing each action's new commit on its own.

## Enforced Invariants

Locked by the owner on 2026-12-02, after SeamSpec's reviewer asked for tighter tests:
- `inv_58e3f45e` (critical) replaces `inv_3f61f61a`: GitHub changes only when asked; the ruleset alone waits; `init` never opens a pull request (no `gh pr` call, no commit on any branch, no push);
- `inv_5201541f` (critical) replaces `inv_8314036c`: a file SWERepo didn't write is unchanged, or gains SWERepo's block at its end and, for the ruff settings ruff reads first, the one `.seamspec` entry.

Decision ADR-20261201-8142 (accepted) records change 7's option C.

`inv_abcc9759` (Dependabot waits a week) holds unchanged with the grouped template.

## Consequences

- A first setup needs the person only for the merge and one command after it.
- The setup pull request's CI finds the dependency graph on.
- `check` and `init` read ruff's settings through one function (`ci.ruff_seamspec`), so they can't disagree.
- Once a SeamSpec release adds the exclusion itself, SWERepo finds it there and adds nothing.
- Revisit: v0.2's `--pr`, with the guards from P8-R01, P8-R02 and P8-R06.
- **As built after a fresh repository's setup (review P8-T, 2026-12-02):** four follow-ups to this decision, with no new decision of their own:
  - SeamSpec's review is offered only where its test runner (`pytest`) is found, looked up as SeamSpec 0.1.2 does; otherwise "What's left" starts with what installs it;
  - the earned spec is refreshed after a later review: `seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`, in "What's left" and in `check`'s warning;
  - `update` gives a ready pull-request command, with its description on the command line;
  - private vulnerability reporting, secret scanning and push protection are read from GitHub and named when off. Turning them on through the API waits for 0.1.x (the owner's choice, option B).
