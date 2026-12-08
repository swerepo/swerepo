---
id: ADR-20261207-59b5
title: "The trials after PR #41: What's left checks before committing, check says why, a service added later"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-07
scopes: ["swerepo/reminder.py", "swerepo/cli.py", "swerepo/init.py", "swerepo/check.py", "swerepo/ci.py", "swerepo/templates/docs/progress-index/2.md"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261207-59b5: The trials after PR #41: What's left checks before committing, check says why, a service added later

## Context

After PR #41 merged, the owner ran three trials from main, each in their own terminal:

- **A:** services with a root `pyproject.toml`, put on GitHub, with a third service, `receipts`, added later.
- **B:** services and no root project.
- **C:** a plain repository with no `services/`. Its output, diffed against 0.2.0's, differed only where intended.

The standard held in all three, but ten things got in the way (spec §6.6, §11, §15):

1. **Commands glued with commas.** "What's left" joined commands with commas ("uv sync, then seamspec review, then …"), and a paste carried the comma into the shell.
2. **Tools added after the push.** The tools CI runs (`uv add --dev ruff`, and each service's) came after the commit and the push.
3. **"Can't tell" gave the wrong reason.** It said "needs gh, logged in" when gh was logged in and there was simply no GitHub repository yet.
4. **A service's starter progress copied the root's Now:** "Setting up the SWERepo standard".
5. **CONTRIBUTING.md went stale silently.** Listing a third service left its Test step behind with no word, because it is a starter file.
6. **`uv init` made the root a uv workspace.** Run inside `services/`, it added the service as a member and left the root's lock stale, and nothing said so.
7. **The wrong spec note for an added service.** A third service got the note for a single project growing services, when the root spec already lists its services.
8. **The setup pull request's first CI run always failed `ci-ok`.** `dependency-review` needs the dependency graph, which was only turned on after the merge. Check's fix for a missing repository, `gh repo create --source . --push`, pushes the branch checked out, which then becomes GitHub's default.
9. **"Not chosen" for CI nobody declined.** With no root project, `ci` is never written or recorded, so `check` said `ci – not chosen`, as if the person had declined it. Nothing said the services go untested on pull requests.
10. **No step to run anything before committing.** "What's left" never said to run the tests or `swerepo check` before committing; the owner noticed.

## Decision

1. **"What's left" runs in the order the work happens:**
   - what to add (the tools CI runs, a first test, the privacy findings);
   - SeamSpec's rules;
   - **check it works:** the tests and full lint AGENTS.md lists, each project's too, then `swerepo check`, whose GitHub items wait for their step;
   - then commit, push and the pull request.

   A step with several commands shows one a line under it, and `--json` keeps the step as one string with its commands one a line. Notes that need one line (SeamSpec's "Next", "Not verified here") join commands with ` && `. The tools step lists the root's and each project's `uv add` in one step.
2. **With no GitHub repository yet, the steps put it there in order:**
   - create it private (`--public` on GitHub Free, where rulesets need a public repository);
   - push the default branch first, so it stays GitHub's default, then the integration branch, then this one;
   - turn on Dependabot alerts, and with them the dependency graph, with `swerepo init --only github` (`--yes --apply-github` when nothing asks) before CI's first run, where CI has dependency-review;
   - open the pull request, then merge it with Squash and merge.

   With `--path` from another folder, each command runs in that folder, in a subshell. Check's fix for a missing repository pushes the default branch first too.
3. **"Can't tell" says why:** "no GitHub repository yet", "never read with --ci", or "needs gh, logged in".
4. **CI that waits isn't "not chosen".** Where `ci` waits for v0.4 because there is no root project, `check` warns that CI waits, naming every project below the root that nothing tests on pull requests (Rust's too); where a workflow of the repository's own runs pytest, it names that workflow instead. Its fix is to run each project's commands from AGENTS.md, or to name one's own checks under `[github] extra_required_checks`.
5. **A uv workspace member is named.** A Python project that is a member of the root's uv workspace (`[tool.uv.workspace] members`, less `exclude`) is named by init's plan and by a `check` warning (matched as CI's lock-file detection matches members; the folder quoted in the fix), with how to take it out (`uv lock --directory <project>`) or to keep the root's lock current.
6. **Notes for a service added later:**
   - a service's starter `docs/PROGRESS.md` begins "(what this service is working on)", through `docs/progress-index@2`, which renders the root's as before;
   - when the listed projects change and `CONTRIBUTING.md` misses a test command the others now name, the plan names those commands;
   - when the root spec has a `## Services` list, a newly listed service missing from it is named, with the line to add, whether SWERepo writes its spec or the service has its own.

**Alternatives considered:**
- **Rewrite CONTRIBUTING.md when the projects change.** It is a starter file, written once and then the person's (ADR-20261204-8a90). Naming the missing commands keeps that.
- **Record `ci` for a repository without a root project.** It would claim a component nothing installs; the warning says the same without the claim, until v0.4 writes the workflow.
- **Turn the dependency graph on from init when the repository doesn't exist yet.** Nothing to turn on: the step comes once it exists, before CI's first run.

## Enforced Invariants

None yet. Each point has a test in `tests/test_trial_findings.py`. The order of "What's left" (add, check, commit) is a candidate rule once 0.3.0 is out.

## Consequences

- Someone who follows "What's left" runs the tests and `swerepo check` before their first commit, and their setup pull request's first CI run passes.
- "What's left" is longer, one command a line.
- A repository without a root project is told plainly that nothing tests its services on pull requests until v0.4.
