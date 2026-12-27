---
id: ADR-20261226-c09a
title: AGENTS.md tells agents to follow docs/OBSERVABILITY.md where the repository keeps one
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-26
scopes: [swerepo/init.py]   # files or folders this decision governs
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261226-c09a: AGENTS.md tells agents to follow docs/OBSERVABILITY.md where the repository keeps one

## Context

`--observability` writes `docs/OBSERVABILITY.md`, the repository's telemetry contract, and a debugging runbook
(ADR-20261223-8c26, spec §6.5). The owner expected an agent building a service to wire its telemetry in from that
contract. Nothing told it to: `AGENTS.md` only lists `debug-and-trace.md` among the runbooks, "read when needed", and
that runbook is about failures. The owner asked for the rule (2026-12-26, after 0.6.0).

## Decision

1. Where observability is on, and only there, the `AGENTS.md` block has one more rule: "When you build a service, or
   add an endpoint, a queue consumer, a scheduled job or a call to another service, wire in the telemetry
   `docs/OBSERVABILITY.md` describes in the same pull request, and log nothing it forbids."
2. It is the block's last rule: 14, or 15 where the services rule is 14. Rules 1 to 14 keep their numbers.
3. `agents/block@8` stays the latest. The rule goes where the services rule already does, a value that depends on the
   repository, like the runbooks' list. `--observability` and `--no-observability` add and remove it in the same run,
   and `swerepo update` brings it to a repository that turned observability on with 0.6.0.
4. It is an instruction, like the other working rules. SWERepo still adds no telemetry package, and neither `check` nor
   CI looks for telemetry in a pull request.

**Alternatives considered:**
- **A new version, `agents/block@9`.** `check` would call every repository's block outdated, for a text that changes only
  where observability is on.
- **A rule for every repository.** It would name a file most of them don't have.
- **A line in the runbooks' list or in `prepare-pr.md`.** Read when needed, or at the end: too late for the setup a new
  service starts from.
- **Say it in each service's `SPEC.md`.** Those files are the team's once written, so existing ones would never get it.

## Enforced Invariants

None. `tests/test_phase13_observability.py` checks when the rule is there, its number, and that `update` brings it.

## Consequences

- An agent wires telemetry in without being asked each time. Adding the OpenTelemetry libraries still needs an ADR
  (rule 4).
- The parts of the contract in brackets are the team's to fill in: an agent can only follow what is written there.
- `check` doesn't tell a repository set up with 0.6.0 and `--observability` that the rule is missing; its next
  `swerepo update` brings it.
