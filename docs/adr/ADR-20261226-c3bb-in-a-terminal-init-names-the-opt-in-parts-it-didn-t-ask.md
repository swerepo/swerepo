---
id: ADR-20261226-c3bb
title: In a terminal, init names the opt-in parts it didn't ask about
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-26
scopes: [swerepo/init.py, swerepo/cli.py]   # files or folders this decision governs
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261226-c3bb: In a terminal, init names the opt-in parts it didn't ask about

## Context

Observability and Helm are opt-in (ADR-20261223-8c26). `init` asks about observability only where service docs are on,
and about Helm only in the start menu, after a new monorepo's services. In a repository that already has code, or with
one project, neither is ever mentioned: the person has to find the flags in the README. The owner asked for a mention
where there is no question (2026-12-26).

## Decision

1. In a terminal, a whole `init` whose plan has something to do shows, after the plan, "Also available, once this is applied:"
   with `swerepo init --observability` and `swerepo init --deploy`, one line each saying what it brings. "Once this is applied",
   because `--deploy` needs the `ci` component set up first.
2. A part is named only while nobody has said yes or no to it: not with its flag (`--no-observability`,
   `--no-deploy`), a recorded choice or an answer in the same run. Helm is named only with a project to deploy.
3. It asks nothing and changes nothing. `--yes`, `--dry-run`, `--json`, `--only`, `update`, `add service` and a run with
   nothing to do don't show it, so scripts and a repository already set up hear nothing new.

**Alternatives considered:**
- **Ask both questions everywhere.** Two more questions for every repository, when many use neither; Helm also adds a CI
  job and files.
- **Name them in "What's left".** That list is what the setup still needs; these aren't needed.
- **`check` names them.** `check` reports what a repository chose and misses, and stays quiet about what it didn't choose
  (ADR-20261223-8c26).

## Enforced Invariants

None new. `inv_7152ab34` still holds: a repository that never asked for `deploy` gets nothing of it in its files.
`tests/test_init_offers.py` checks when each part is named.

## Consequences

- A person who sets up a repository learns of both parts before `Apply?`, and can add either afterwards.
- After a new project is started, the line comes with the plan made for it, once `Apply?` was answered.
- A later opt-in part needs its line in `OFFERS` and its condition in `_offers`.
