---
id: ADR-20261204-a8d1
title: "v0.3 is Phase 10 and the trial findings; Phases 11 and 12 move to v0.4"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-04
scopes: ["SWEREPO-SPEC.md", "docs/PROGRESS.md"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261204-a8d1: v0.3 is Phase 10 and the trial findings; Phases 11 and 12 move to v0.4

## Context

ADR-20261203-5e26 planned v0.3 as Phases 10, 11 and 12:
- Phase 10: multi-service monorepos and federated ADRs;
- Phase 11: broader Python and ergonomics for agents;
- Phase 12: TypeScript and polyglot monorepos.

swerepo 0.2.0 was released on 2026-12-05. The owner's trial runs before it, and a read of one of the owner's work repositories, left twelve findings ([the list](../progress/20261205-security-contact-and-gitignore.md#next), and the Phase 10 design). They fall into two groups:
- **Items 1 to 8:** small fixes to flows 0.2.0 already has (the setup pull request's merge method, the steps after merging, the first `develop` → `release` pull request, `check` while the release ruleset waits, wording, `CONTRIBUTING.md`'s steps after cloning, GitHub Free's refusal).
- **Items 9 to 12:** repositories in an organisation (single sign-on, admin rights, the organisation's own rules and security settings, CodeQL, and Copilot billed to each person).

Phase 10 is about larger organisations too: many services and teams in one repository. Items 1 to 8 touch the code Phase 10 changes anyway (`init`'s GitHub steps, "What's left", `check`'s GitHub findings).

## Decision

1. **v0.3 (released as 0.3.0) is Phase 10 plus the twelve trial findings,** designed together in the Phase 10 design review (P10-D) and reviewed together (P10-F).
2. **Phases 11 and 12 move to v0.4,** in that order, with the scope ADR-20261124-2452 gives them.
3. **No 0.2.1 is planned.** A real fix to 0.2.0 found before 0.3.0 can still be released as 0.2.1 from a branch, as ADR-20261203-5e26 point 2 allows for 0.1.x.

**Alternatives considered:**
- **Items 1 to 8 as 0.2.1 first, then Phase 10 and items 9 to 12 as 0.3.0:** the fixes reach people sooner, but two design rounds and two releases change the same files (`swerepo/reminder.py`, `swerepo/check.py`'s GitHub findings, `init`'s GitHub steps). The owner chose one release.
- **Keeping Phases 10 to 12 in v0.3:** it would hold the organisation work back behind Poetry, the type checker and TypeScript, which the owner's work repositories don't need first.

## Enforced Invariants

None. This is a plan. The Phase 10 design names the locked rules it supersedes and the ones it proposes.

## Consequences

- **Where it's recorded:**
  - spec §20 lists v0.3 as Phase 10 and the findings, and v0.4 as Phases 11 and 12;
  - the pointers to Phase 11 and 12 in §7, §11, §14, §19.4, §19.8 and §19.10 say v0.4, and §6.3 no longer promises per-project gradual linting in v0.3;
  - `docs/PROGRESS.md`'s Next lists 0.3.0's work.
- **Later additions to the plan** (the owner, 2026-12-05, with the Phase 10 design):
  - monorepo CI without a root `pyproject.toml` joins Phase 11 in v0.4 (P10-D12, ADR-20261204-8a90);
  - **v0.5, Phase 13: Go and Rust stacks** (CI, Dependabot, agents' and contributors' commands, `--projects` and `--service-docs` on Go and Rust folders), recorded in spec §20.
- **ADR-20261124-2452 and ADR-20261203-5e26 stay ACCEPTED,** amended by this one only for which release holds which phase. The scope of each phase is unchanged.
