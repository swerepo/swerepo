---
id: ADR-20261208-445f
title: Without SeamSpec's pytest runner, init and check say why and give the steps
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-08
scopes: ["swerepo/init.py", "swerepo/check.py", "swerepo/seamspec_component.py", "swerepo/reminder.py"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261208-445f: Without SeamSpec's pytest runner, init and check say why and give the steps

## Context

The owner's second blank-repository trial of 0.5.0.dev0 (2026-12-09) started a monorepo from `init`'s menu: two Python
services, one Go and one Rust, nothing at the root. Every service's tests and linters passed, and CI was green, but
SeamSpec held no rules:

- `seamspec init` (0.1.3) sets its pytest runner up only when the **root** has a `pyproject.toml`, `setup.py`,
  `setup.cfg` or `requirements*.txt`. Otherwise it leaves `[runners.pytest]` commented out in `.seamspec/config.toml`,
  and it has no option to ask for one.
- Every SWERepo hygiene rule is a pytest test, so `seamspec propose` refused each one ("unknown runner 'pytest';
  configured: none"). `init` printed four "not proposed (seamspec propose failed)" lines without the reason.
- `swerepo check` then suggested `swerepo init --only seamspec`, which fails again the same way, and `runner_found`
  treated a missing runner table as fine.
- SWEREPO-SPEC §6.8 and §13 (v0.5) say the rules "still run with pytest, in the root `.venv`". That holds for CI's
  `seamspec` job, but nothing gives SeamSpec the runner. Phase 12's tests missed it because their fake `seamspec`
  wrote a config SeamSpec would not write, and accepted any proposal.

This affects every repository with no Python project at the root: a monorepo of services in any language (Python
services included, since SeamSpec looks only at the root), and a single Go or Rust project. It probably affects 0.4's
monorepos without a root project too; that wasn't checked.

## Decision

1. **SWERepo never edits `.seamspec/config.toml`.** SeamSpec fingerprints it, and adding a runner is a change the
   person approves in `seamspec review`. SWERepo says what to do instead.
2. **`init`** reads the config before proposing. With no `[runners.pytest]` and no Python project at the root (by
   SeamSpec's own test for one, the case it skips), it proposes nothing and says so once:
   `Not proposed (hygiene/…): SeamSpec has no pytest runner (it sets one up only for a Python project at the
   repository's root). To add them: …`. "What's left" lists the same steps, under "give SeamSpec its pytest runner,
   then propose its hygiene rules".
3. **The steps**, checked by hand in a copy of the trial repository (the four rules then proposed, and their 22 tests
   passed with no root project):
   1. onto `swerepo-setup`, when the repository has commits and isn't already on it (`init` always writes there, and
      carries on when it's checked out): `git switch swerepo-setup` when it exists, else `git switch -c swerepo-setup`
      from the integration branch (`origin/<it>` when the clone has it), never from the branch checked out (review
      P12-T03). On a branch of the person's own with uncommitted work (`add service`'s), git would carry that work
      onto `swerepo-setup`, so the steps wait until the branch is merged and start with `git switch <integration
      branch> && git pull` (Copilot on PR #52);
   2. uncomment the `[runners.pytest]` table in `.seamspec/config.toml`;
   3. `uv venv` and `uv pip install pytest==<pin> pytest-xdist==<pin>`, unless SeamSpec would already find `pytest`
      (looking past `.venv` while another virtualenv is activated, as SeamSpec does);
   4. `swerepo init --only seamspec`, in a terminal: it reruns `seamspec init` whenever `[runners.pytest]` names
      `.seamspec/pytest.ini` and the file isn't there (only `seamspec init` writes it; review P12-T01), then proposes
      the rules.
4. **`check`** says "not proposed: SeamSpec has no pytest runner" for each hygiene rule, and gives the steps once, in
   a new warning `seamspec.runner`. It no longer suggests `swerepo init --only seamspec` while there's no runner.
5. **Any refused proposal shows SeamSpec's own reason** (the `message` of its JSON answer, else its last
   `seamspec:` line, else its last line; no machine path, at most 200 characters; review P12-T06):
   `not proposed (seamspec propose failed: <reason>)`.
6. **A root Python project without the runner** is someone's own edit of the config, not SeamSpec's gap: SWERepo
   proposes as before, and SeamSpec's refusal says why (point 5). Two locked rules (`inv_c45b7540`, `inv_022998a0`)
   set SeamSpec up that way with their own fake, and keep passing.
7. **The tests' fake `seamspec`** writes `[runners.pytest]` only for a Python project at the root and refuses a
   proposal for a runner it doesn't have, as SeamSpec 0.1.3 does. Two tests run the real `seamspec init` (skipped where
   it isn't installed) to keep the fake honest.

**Alternatives considered:**
- **SWERepo uncomments the runner itself.** One step fewer, but it edits SeamSpec's fingerprinted config, which
  `AGENTS.md` and SeamSpec's own rules reserve for the person and SeamSpec's review.
- **SWERepo creates a root `pyproject.toml` so SeamSpec detects pytest.** It would add a project nobody asked for,
  and change what CI, Dependabot and `check` see at the root.
- **Wait for SeamSpec.** The real fix is in SeamSpec (detect Python projects below the root, or a
  `seamspec init --runner pytest` option, and a runner that needs no root `.venv`, such as `uvx --with pytest`), and
  the owner is building monorepo support there. 0.5.0 shouldn't wait for it, nor ship silent failures meanwhile. Once
  SeamSpec has the option, SWERepo passes it and these steps go away.

## Enforced Invariants

None yet. Once this ships, a rule could lock it: in a repository with no Python project at the root and a `seamspec`
that sets no runner, `init` proposes nothing and `check` reports `seamspec.runner` with the steps.

## Consequences

- Repositories without a root Python project still need a person to do four steps to get SWERepo's hygiene rules.
- The fake `seamspec` is closer to the real one; tests that set SeamSpec up by hand now include the runner table, as
  SeamSpec writes it for a Python project.
- Revisit when SeamSpec can set up a runner without a root project (its monorepo work), and pass the option from
  `init`.
