---
id: ADR-20261206-d2d7
title: SeamSpec's OpenSpec importer moves from Phase 12 to Later
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-06
scopes: ["SWEREPO-SPEC.md", "docs/PROGRESS.md"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261206-d2d7: SeamSpec's OpenSpec importer moves from Phase 12 to Later

## Context

ADR-20261124-2452 planned SeamSpec's OpenSpec importer for Phase 12, "once SeamSpec ships it", and ADR-20261204-a8d1 moved Phase 12 to v0.4. Spec §14 and §20 say the same.

OpenSpec left standard 1 in v0.1 (ADR-20261124-4d76): its public documentation showed Node.js 22, skills installed in the person's home folder by default, marker blocks removed from `CLAUDE.md` and `AGENTS.md` without asking, and usage statistics on by default. The importer would serve only teams that use OpenSpec on their own, and SeamSpec hasn't shipped it. Phase 12's main work, TypeScript and polyglot monorepos, doesn't depend on it.

After Phase 10 was merged ([PR #40](https://github.com/swerepo/swerepo/pull/40)), the owner decided on 2026-12-06 to keep OpenSpec for a future phase, not the next ones.

## Decision

1. **The OpenSpec importer leaves Phase 12** and is listed under **Later** in spec §20, with no phase or release.
2. **Phase 12 is TypeScript and polyglot monorepos** only, still in v0.4 after Phase 11.
3. **It is planned into a phase only when the owner asks,** and once SeamSpec ships the importer. Until then OpenSpec stays outside standard 1, as ADR-20261124-4d76 decided.

**Alternatives considered:**
- **Keeping it in Phase 12 as "once it ships".** That keeps a dependency on another project's plans inside a scheduled phase, and the owner wants OpenSpec out of the coming phases.
- **Dropping it from the roadmap.** Teams that use OpenSpec may still want SeamSpec's rules from their specs; Later keeps that open without a date.

## Enforced Invariants

None. This is a plan.

## Consequences

- **Where it's recorded:** spec §14 (the OpenSpec note) and §20 (Phase 12 and Later), Appendix A, and `docs/PROGRESS.md`'s phase table.
- **ADR-20261124-2452 and ADR-20261204-a8d1 stay ACCEPTED,** amended by this one only for where the importer sits.
- **To revisit** when SeamSpec ships its OpenSpec importer, or a team using SWERepo asks for it.
