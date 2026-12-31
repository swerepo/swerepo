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

None yet. The build proposes rules for Node CI; the owner approves them.

## Consequences

- New template versions: `ci/workflow@8`, `github/dependabot@5`, `security/gitignore@4`, `seamspec/hygiene-ci-tests@4`,
  `seamspec/hygiene-service-boundaries@2`, `seamspec/hygiene-charts@2` and `seamspec/hygiene-privacy@3`. Repositories
  without a Node project keep theirs.
- `inv_9744d166` needs a supersede: `--start` may add a member to an npm workspace too.
- An unlisted member of a workspace has its imports checked by the boundary rule, in Cargo and uv workspaces as well.
- CI is only as thorough as the project's own scripts.
- With SeamSpec's vitest runner, a locked rule can test TypeScript code directly, in a project at the root.
