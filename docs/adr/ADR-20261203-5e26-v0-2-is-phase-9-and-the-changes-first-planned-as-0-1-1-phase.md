---
id: ADR-20261203-5e26
title: v0.2 is Phase 9 and the changes first planned as 0.1.1; Phases 10 to 12 move to v0.3
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-03
scopes: ["SWEREPO-SPEC.md", "docs/PROGRESS.md"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261203-5e26: v0.2 is Phase 9 and the changes first planned as 0.1.1; Phases 10 to 12 move to v0.3

## Context

ADR-20261124-2452 planned v0.2 as Phases 9 to 12:
- Phase 9: enterprise multi-branch governance (`develop` and `release`);
- Phase 10: multi-service monorepos and federated ADRs;
- Phase 11: broader Python and ergonomics for agents;
- Phase 12: TypeScript.

swerepo 0.1.0 was released on 2026-12-03. Using it on established repositories and on a fresh one left three changes planned as a 0.1.1:
- **Copilot's review on every push.** CI's `copilot-review` job passes once Copilot has reviewed any commit, so a merge right after a push can skip that push's review. `ruleset.json` always writes `review_on_push: false`.
- **Detecting whether Copilot code review is available.** Without it, every pull request waits 20 minutes and fails, unless the person passed `--no-copilot-review` (review P8-V01).
- **Private vulnerability reporting, secret scanning and push protection through the API,** with consent, like Dependabot (option 4A of review P8-T, deferred).

The owner's company works the way Phase 9 describes:
- pull requests squash-merged into `develop`, which deploys to staging;
- `develop` merged into `release`, which deploys to production;
- Copilot reviews every push, and the merge button stays disabled until it has.

Phase 9 and the three changes touch the same files: the ruleset, the merge settings, the Copilot wait in CI, and `init`'s GitHub steps. They also need the same supersedes of locked rules (`inv_58e3f45e`, `inv_b5d32550`). The owner chose to combine them into one release.

## Decision

1. **v0.2 (released as 0.2.0) is Phase 9 plus the three changes first planned as 0.1.1:**
   - Phase 9 as ADR-20261124-2452 describes it, with its details decided in the Phase 9 design review (P9-D);
   - CI waits for Copilot's review of the latest commit when the branch rules ask for a review on every push;
   - `ruleset.json`'s `review_on_push`: adopted from the live rules when the file is first written, else on in `team` mode and off in `solo`, with a flag to choose;
   - detecting whether Copilot code review is available;
   - the security settings turned on through the API, each after a yes.
2. **No 0.1.1 is released.** These are new flags and new behaviour, not fixes, so they go in a minor release. A real fix to 0.1.0 found before 0.2.0 can still be released as 0.1.1 from a branch.
3. **v0.3 is Phases 10, 11 and 12,** in that order, with the scope ADR-20261124-2452 gives them. Each still starts with its own design review.

**Alternatives considered:**
- **0.1.1 first, then Phase 9 as 0.2.0:** two design rounds and two releases over the same files, and the Copilot wait would change twice (first for the default branch, then for every protected branch).
- **Phase 9 alone as 0.2.0:** the owner's own flow needs Copilot's review on every push, so Phase 9 without it doesn't serve the teams it is for.
- **Keeping Phases 10 to 12 in v0.2:** it would hold back the changes above for three more phases.

## Enforced Invariants

None. This is a plan. The Phase 9 design names the locked rules it supersedes and the ones it proposes.

## Consequences

- **Where it's recorded:**
  - spec §20 lists v0.2 as Phase 9 and these changes, and v0.3 as Phases 10 to 12;
  - the pointers in §11, §12, §14, §19.4, §19.8 and §19.10 follow;
  - `docs/PROGRESS.md`'s Next lists 0.2.0's work.
- **ADR-20261124-2452 stays ACCEPTED,** amended by this one only for which release holds which phase. The scope of each phase is unchanged.
- **The review of the 0.2.0 design** is archived as `docs/reviews/phase-9.md` when it closes.
