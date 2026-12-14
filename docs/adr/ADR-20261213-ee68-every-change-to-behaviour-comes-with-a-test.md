---
id: ADR-20261213-ee68
title: Every change to behaviour comes with a test
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-13
scopes: ["swerepo/templates/agents/block/7.md"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261213-ee68: Every change to behaviour comes with a test

## Context

SWERepo's CI runs the project's own tests on every pull request, and `ci-ok` is red when they fail. The working rules
in `AGENTS.md` (spec §6.6) tell agents to run the full suite (rule 5) and never to weaken a test (rule 9), but none
asks for a test with a change. `prepare-pr.md` asks for one only when the project has no tests, and only Copilot's
review instructions mention "a change to behaviour without a test that covers it". So an agent can add untested
behaviour, keep CI green and break no rule. The owner asked for the rule (2026-12-13).

## Decision

1. Rule 5 of the `AGENTS.md` block starts with: "Every change to behaviour, bug fixes included, comes with a test that
   covers it." Running the full suite stays in the same rule. It is a new template version, `agents/block@7`; `@6` is
   released and doesn't change.
2. It is an instruction, like the other working rules. Neither `check` nor CI looks for a test in a pull request.

**Alternatives considered:**
- **A rule of its own, number 12.** It would sit far from rule 5, which is also about tests; inserting it in the middle
  would renumber rules the spec and earlier ADRs name by number.
- **A check that a pull request touching code also touches a test.** Refactors, and behaviour an existing test already
  covers, would be flagged, and a warning on each would teach people to ignore warnings (as for the spec,
  ADR-20261124-4d76).
- **A coverage threshold in CI.** It depends on the language and the project, and measures lines, not behaviour.
- **Repeat it in `prepare-pr.md`.** The rules live in one place, and the runbook already sends agents to the tests.

## Enforced Invariants

None. `tests/test_phase10_service_docs.py` checks that `@7` differs from `@6` in rule 5 only. Whether an agent wrote
the test is for the reviewer to judge.

## Consequences

- New repositories get the rule from `swerepo init`; existing ones get it from `swerepo update`. Where a person edited
  the block, `update` leaves it until they agree to the merge (in a terminal, or with `--yes --merge`).
- What agents are told now matches what Copilot is asked to flag.
- An agent may still skip it: the reviewer, not CI, catches that.
