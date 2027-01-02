---
id: ADR-20261226-1e88
title: "TypeScript and JavaScript projects: npm and pnpm, their own scripts first, workspaces as one project"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-26
scopes: [swerepo/ci.py, swerepo/detect.py, swerepo/start.py, swerepo/prrules.py, swerepo/boundaries.py]   # files or folders this decision governs
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261226-1e88: TypeScript and JavaScript projects: npm and pnpm, their own scripts first, workspaces as one project

## Context

Phase 14 (spec §20, 0.7.0) gives TypeScript and JavaScript projects what Python, Go and Rust projects have. Their
tools differ in ways that matter here: a team's options live in `package.json` scripts, tests pass with type errors in
the code, and most monorepos are workspaces whose packages must be built before the ones that use them. The checks behind
this are in `CODE_REVIEW.md` (review P14-D), which holds the full design.

## Decision

Accepted after Gemini's design review (P14-D, two rounds: P14-D01 to D15) and the owner's three choices, marked below:

1. **One stack, `node`,** for both languages: a folder with a `package.json`, except a root one that only holds tools
   such as prettier. npm and pnpm are supported; yarn and bun are named as not supported
   (the owner's choice).
2. **The project's own scripts first,** then the tools it depends on: `test`, `lint`, a format check and a type check.
   A script that changes files isn't used. SWERepo never adds a dependency to an existing project, and CI never
   downloads a tool the project doesn't have, except a pinned biome for a codebase with no linter.
3. **Types are checked in the `lint` job,** as advice until the project is strict, unless it has a script for it (the
   owner's choice).
4. **A workspace is one project,** as a Cargo workspace is. A listed member has its own jobs, which install the whole
   workspace at its root and first build the workspace packages the member uses.
5. **The Node versions tested** are the supported lines the project declares, else the newest LTS, pinned.
6. **A project SWERepo starts** uses npm, vitest and biome, with no build step (the owner's choice). Inside a pnpm workspace it
   uses pnpm.
7. **No new third-party action:** pnpm is installed with npm, at the version the project names.
8. **A project with no test fails its test job,** as a Python project does. A workspace member nobody listed is only named,
   as long as another such member has tests.
9. **Where Prettier is used, SWERepo adds its own files to `.prettierignore`,** in a marked block, so its setup doesn't
   turn `prettier --check .` red.

**Alternatives considered:**
- **Always run the tools directly.** It ignores the options a team keeps in its scripts, and turns working projects red.
- **ESLint and Prettier for a new project.** ESLint's TypeScript rules don't accept TypeScript 7 yet.
- **`pnpm/action-setup`.** It brings a cache, and one more third-party action that some enterprises refuse.
- **Installing only the listed member.** It leaves out the tools the workspace's root shares.
- **Every workspace package a project of its own.** Dozens of jobs for one lock file, most with nothing to run.

## Enforced Invariants

Approved by the owner in `seamspec review` on 2026-12-31:

- `inv_8eff8dbe`: a Node project's test job runs the Node versions it declares.
- `inv_11f4c024`: its jobs run its own scripts and tools; only pnpm and one pinned linter are downloaded besides.
- `inv_8ac24419`: existing code isn't checked whole for what the project never set up.
- `inv_3e2d3610`: a listed workspace package is checked with the packages it uses built first.
- `inv_e57f67c7`: where CI runs Prettier, the files SWERepo writes are left out of it.
- `inv_8436cbe6`, in place of `inv_9744d166`: `init` edits no file it didn't write, but for the exceptions it names.

## Consequences

- New template versions: `ci/workflow@8`, `github/dependabot@5`, `security/gitignore@4`, `seamspec/hygiene-ci-tests@4`,
  `seamspec/hygiene-service-boundaries@2`, `seamspec/hygiene-charts@2` and `seamspec/hygiene-privacy@3`. Repositories
  without a Node project keep theirs.
- `inv_9744d166` needed a supersede: `--start` may add a member to an npm workspace too.
- An unlisted member of a workspace has its imports checked by the boundary rule, in Cargo and uv workspaces as well.
- CI is only as thorough as the project's own scripts.
- With SeamSpec's vitest runner, a locked rule can test TypeScript code directly, in a project at the root.

## As built

What the build added to the design, or does differently:

- Only a workspace with no tested member fails its test job; an untested one beside tested ones is named (P14-D12).
- A pnpm workspace that doesn't name a started project's folder refuses it, with the line to add: SWERepo has no YAML
  parser to edit `pnpm-workspace.yaml` with.
- The starter's `biome.json` keeps to code and JSON. Biome 2.6 also checks YAML and Markdown, SWERepo's own files among
  them. An existing project is told the entry to add.
- pnpm's pin is a version at least 7 days old, as Dependabot's wait asks of everyone else.
- Listing a workspace package later makes the strict or gradual choice again, unless a person or a new repository had
  chosen strict: the other packages' old code was never held to it.
- Settings kept in a folder around a project (a `tsconfig.json` every package extends) aren't a use of another's code.
- `agents/prepare-pr@8` and `github/copilot-instructions@4` came with step 7, the second with the owner's line on
  needless complexity.
- A dependency on a workspace's package by a plain version is the repository's own in npm, and in pnpm only where its
  settings link members or `packageManager` names a pnpm before 9 (P14-F04).
- A workspace whose members are all listed or not covered has no jobs, and the locked rule refuses a job that tests
  nothing (P14-F03).
- Files SWERepo starts and leaves to the team aren't in `.prettierignore`: the plan gives the command that formats them
  (P14-F07).
- The trial on GitHub: a deprecation message npm or pnpm copies into a lock file is its package's, so an address in it is
  nobody's here; and `check --ci` doesn't ask for the tools `AGENTS.md`'s commands need, which its job never runs. The `seamspec`
  job builds the workspace packages that others use, as the packages' own jobs do: a rule about one failed without. And
  where a workspace's listed packages have the jobs, the root's own lint script counts for what formatters leave alone.
  SeamSpec keeps rules written in TypeScript in the root's `tests/seamspec/`, so the boundaries pass over them: a rule
  about a listed package isn't the root using it. And the pinned biome keeps to the nearest `biome.json`, which holds
  the team's choices, rather than to settings of SWERepo's own: where that file leaves a service out, the job, the plan
  and `check` say nothing is linted, with the way out.
- Review P14-T, each tried with biome 2.6.12: a service's own `biome.json` holds `{}`, not `"root": false`, which goes
  by the settings above and is left out with them. Where those don't name its folder, `"!<folder>"` goes in them too. A
  started project says `"root": false` only where the settings above read its folder. The `seamspec` job builds a
  package recorded as not covered only where a covered one uses it.
- `tools/released_snapshot.py` covers `ci/workflow@8` and `github/dependabot@5`, for the snapshot of 0.7.0.
