---
id: ADR-20261207-b1dd
title: Services keep their own progress, and a repository that grows services is told what to run
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-07
scopes: ["swerepo/init.py", "swerepo/check.py", "swerepo/prrules.py", "swerepo/progress.py", "swerepo/cli.py", "swerepo/standard.py", "swerepo/templates/agents/block/5.md", "swerepo/templates/agents/prepare-pr/5.md"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261207-b1dd: Services keep their own progress, and a repository that grows services is told what to run

## Context

After the multi-service trial (ADR-20261206-408d), the owner asked three questions (spec §11):

1. **Shouldn't each service keep its own progress,** as it keeps its own ADRs and spec? Phase 10 kept one progress folder at the root (ADR-20261204-8a90, point 1): one file per pull request never collides, and a change often spans services. AGENTS.md told an agent where to write a service's decisions and spec, but not to read them first.
2. **What happens when a repository set up with one project moves its code into `services/` and adds more?** A trial on a scratch repository found four gaps:
   - nothing said to run `init` again;
   - `init --projects` kept the old root commands until a later `update` (also review finding P10-T03);
   - the old `swerepo-ci.yml` still installed a root project that was gone, so every pull request would fail, while `check` showed it as present;
   - the root `SPEC.md` still described the one project, and nothing said to move it.
3. **What if nobody runs `check` or `update`?** The `governance` CI job runs `check` on every pull request once SWERepo is released, and its failures fail `ci-ok`. Outdated templates only warn, by design. But an agent moving a project had no rule telling it to run `check`.

## Decision

1. **With service docs on, each listed service keeps its own progress:** `<service>/docs/PROGRESS.md` (Now and Next, a starter, written once) and `<service>/docs/progress/` for one entry per pull request that stays inside the service. A service that keeps its own `PROGRESS.md` at its root is followed, and so is a service that keeps its ADRs outside `docs/` (`doc/decisions`, say): its progress starts at its root, `PROGRESS.md` and `progress/`, because SWERepo adds no `docs/` folder to a service with a layout of its own (locked rule inv_9f582759, which a first version broke). The root keeps the entries for changes that cross services. This replaces ADR-20261204-8a90's "one progress folder stays at the root". Its other points stand.
   - `check` reports each service's progress file (`docs.progress.<service>`). It doesn't ask for the entries folder, which a service's first entry creates.
   - The pull-request rule counts an entry in the own progress folder of a listed service the change touches (outside that folder), as a Markdown file right in the folder, which is what `swerepo progress` reads (review P10-T10); a change made only in that service's folder, a backfilled entry, counts too (P10-T13). An entry in another service's folder doesn't count for this one; the root's counts for any change.
   - `swerepo progress --scope <service>` shows a service's Now, Next and latest entries, refused as `adr --scope` refuses.
2. **AGENTS.md says what to read and where to write** (`agents/block@5`, unreleased; `agents/prepare-pr@5`):
   - rule 1: working in a listed service, also read its progress, spec and ADR index;
   - rule 3: an entry for a change inside one service goes in its own folder, one that crosses services at the root;
   - a new rule 11, for every repository: after adding, moving or removing a project, or a folder of services, run `swerepo check`, follow its Next, and tell the person when it says `init` or `update`.

   Without service docs, rules 1 and 3 read as before. Rule 11 reaches every repository, because a repository with one project is the one that grows services later. So `block@5` no longer renders exactly as `@4` without service docs, which Phase 10 had kept.
3. **A repository that grows services is told what to run:**
   - `check` warns (never fails) when Python projects of the repository's own exist and service docs were never answered: `swerepo init --projects … --service-docs` gives each its own ADRs, spec and progress, and `--no-service-docs` answers it.
   - Each uncovered Python project's fix is the whole `init --projects …` command.
   - `check` fails `swerepo-ci.yml` when its root jobs install a root project that can't be installed any more. The fix is to give the root a project again, or to delete the workflow and run `init --only github`, which drops `ci-ok` (ADR-20261206-408d; review P10-T04).
   - `init --projects` brings the new commands into AGENTS.md and `prepare-pr.md` in the same run (review P10-T03), and an unchanged `dependabot.yml` and pull-request template with them (P10-T09).
   - Once a set-up repository takes v0.3's path without a root project (no `swerepo-ci.yml`, no project of any kind at its root, Python projects below), its listed projects' CI waits for v0.4 as warnings, as on a repository set up that way from the start (P10-T08). An unlisted Python project still fails until it is listed or recorded, and a root with a project of its own isn't that path (P10-T12). Retiring `ci` from the recorded components was the alternative; it would lose the record v0.4 needs to bring the workflow back.
   - When it writes a service's first spec next to a root spec that doesn't link the services, the plan says to move what each service does into its own spec, and that earlier ADRs stay at the root as history.

**Alternatives considered:**
- **Keep one progress folder** (Phase 10's choice). The owner wants each service's history in the service, next to its ADRs and spec. Cross-service changes still have the root.
- **A `PROGRESS.md` for each service with entries at the root.** Now and Next would be split from the history they summarise.
- **An `AGENTS.md` in each service.** Agents that read the nearest one would find it, but it would repeat the root's rules and drift from them. The root's rules point into the service instead.
- **Making the services warning a failure.** Service docs are opt-in. The coverage finding already fails until the services are listed or recorded as not covered.
- **An editor hook that runs `check` when a session starts.** Later, with Phase 11's editor wrappers (§20).

## Enforced Invariants

None yet. `tests/test_services_growth.py` covers each point. Once merged, a service's own progress and the pull-request rule counting its entries could be proposed as SeamSpec rules.

## Consequences

- **Spec:** §6.5 (service docs), §6.6 (the agents' rules), §11, §15 (`check`), §7 (`progress --scope`) and Appendix A record it.
- **Every repository's AGENTS.md** gains rule 11 at its next `update`.
- **Repositories with service docs from before** get each service's `PROGRESS.md` from `swerepo init --only docs`; until then `check` reports it missing.
