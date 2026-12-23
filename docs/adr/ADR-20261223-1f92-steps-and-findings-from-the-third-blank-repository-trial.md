---
id: ADR-20261223-1f92
title: Steps and findings from the third blank-repository trial
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-23
scopes: ["swerepo/cli.py", "swerepo/init.py", "swerepo/check.py", "swerepo/reminder.py"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261223-1f92: Steps and findings from the third blank-repository trial

## Context

The owner's third trial of a blank repository (2026-12-09: a monorepo of Python, Go and Rust services with nothing at
the root, spec §10 and §11) worked end to end. These places left a step out or gave advice nobody could follow:

1. Starting projects ran `git init` after "Apply?" without having listed it.
2. The plan's last line named the components without `seamspec`, which `.swerepo.toml` then recorded.
3. `check` said "? no linter found to check for .seamspec", though each service's linter runs in the service's own
   folder and never reads the root's `.seamspec`.
4. With SeamSpec's pytest runner just turned on by hand, `check` said "fix what seamspec doctor reports". The fix is
   `swerepo init --only seamspec`, since only `seamspec init` writes `.seamspec/pytest.ini`.
5. "What's left" after `swerepo init --only seamspec` left out GitHub's settings, so a person following the latest
   list alone never applied the rulesets.
6. `add service` said only in the plan that the root spec's Services list needs the new service.

Found while upgrading SeamSpec (ADR-20261222-6753): `swerepo update` advised `uv tool upgrade seamspec`, which changes
nothing for a tool installed at an exact version, as the README's `seamspec==…` is.

## Decision

1. The start's list begins with "git init (not a git repository yet)" when it will run, with `--dry-run` and in
   `--json`'s `start` too.
2. Where SeamSpec is set up in the run, the plan's line ends ", and seamspec once it is set up". It stays out of
   `.swerepo.toml` until then, since its setup can be refused or fail.
3. With listed projects, no Python project at the root and no linter found there, `ci.seamspec-excluded` is ✓. A
   linter configured at the root is still checked, and a root Python project without one is still `?`, also one CI
   can't install, such as a `Pipfile`'s.
4. When the doctor's error is its runner check and `.seamspec/pytest.ini` is missing, `check` reports
   `seamspec.pytest-ini`, blocking as the doctor's error was, with the command that writes the file. The doctor's other
   errors are still reported under `seamspec.doctor`.
5. A run without the `github` component keeps GitHub's step in "What's left" when the component is recorded and the
   repository isn't on GitHub yet: no remote, or a GitHub remote and no commit. Once it is pushed, that run hasn't
   looked at GitHub and says nothing; `check` does.
6. "What's left" gives the lines to add to the root spec's Services list, each linked to the service's own spec where
   it is, from the root spec's own folder (`../services/…` in `docs/SPEC.md`). The spec stays the person's: SWERepo doesn't edit it.
7. The advice is `uv tool install seamspec@latest`, which upgrades a pinned install and an unpinned one (tried with
   uv 0.9.28).

**Alternatives considered:**
- **Add the service to the root spec's list itself.** The file is the person's, and SWERepo never edits those (§5).
- **Read GitHub in every run, to say exactly what is left.** A network call in runs that need none.

## Enforced Invariants

None yet: these are messages and steps, covered by `tests/test_trial_3.py`.

## Consequences

- The latest "What's left" can be followed alone before the first push.
- `check --json` has a new item, `seamspec.pytest-ini`; the exit code for that state doesn't change.
