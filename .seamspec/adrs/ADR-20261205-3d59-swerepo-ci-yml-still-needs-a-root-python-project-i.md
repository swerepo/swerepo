---
id: ADR-20261205-3d59
title: "swerepo-ci.yml still needs a root Python project in 0.3.0; rootless monorepo CI is v0.4, Phase 11"
status: ACCEPTED
date: 2026-12-05
scopes: ["swerepo/init.py", "swerepo/ci.py", "swerepo/rebuild.py", "swerepo/templates/ci/"]
invariants: []
supersedes: null
superseded_by: null
---

# ADR-20261205-3d59: swerepo-ci.yml still needs a root Python project in 0.3.0; rootless monorepo CI is v0.4, Phase 11

## Context
Phase 10 design review, P10-D12: a monorepo can have Python services under sub-folders and no root pyproject.toml. Today _ci writes no swerepo-ci.yml when the root has no installable project, and the ruff/pytest settings block, the agents' commands, CONTRIBUTING.md's install steps and hygiene-ci-tests all assume a root project too.

From braindump item `ADR-20261204-8a90`: Owner, 2026-12-05: "Go with Option B on P10-D12 for 0.3.0, and accept the Phase 10 design."

## Decision
Option B, the owner's answer (2026-12-05): in 0.3.0 swerepo-ci.yml still expects a root Python project, and the plan says so when there is none. Service docs, adr new --scope, Dependabot for each listed project and the per-project new-dependency rule work without a root project. Monorepo CI without a root pyproject.toml is v0.4, Phase 11 (broader Python).

## Enforced Invariants
None.

## Consequences
* Don't add root-less job layouts to ci/workflow@4 in 0.3.0; Phase 11 designs it with the settings block, agents' commands, CONTRIBUTING.md and hygiene-ci-tests together.
* github/dependabot@3 lists / only when the root has Python files, so a rootless monorepo still gets Dependabot for its services.
* The plan's note for a missing root project stays, and names v0.4 for rootless CI.
