---
id: ADR-20261204-6669
title: "Locked rules run in parallel, so each locked test writes only in its own temporary folder"
status: ACCEPTED
date: 2026-12-04
scopes: [".seamspec/tests/", "pyproject.toml"]
invariants: []
supersedes: null
superseded_by: null
---

# ADR-20261204-6669: Locked rules run in parallel, so each locked test writes only in its own temporary folder

## Context
SeamSpec stops a locked-rule run after 230 seconds (the Stop hook, the pre-commit hook, CI and the release check). Phase 9's two replacement rules brought the whole set to 262 seconds; with pytest-xdist (`-n auto`) it takes 80 seconds on 8 cores and 151 on 2.

From braindump item `ADR-20261204-6772`: Owner, 2026-12-04: "ok go ahead with pytest-xdist and I add -n auto", after every locked rule timed out at 262 seconds.

## Decision
The locked rules run with pytest-xdist (`-n auto` in `[runners.pytest] cmd`; `pytest-xdist` in the dev dependencies), per ADR-20261204-6772. So a locked test must be safe to run beside the others: it writes only inside its own temporary folder (`tmp_path`) and never edits the repository's own files, even to put them back. Before asking for approval of a new or replacement rule, time the whole locked set with it in place, as SeamSpec runs it, and give the total and the margin under the limit.

## Enforced Invariants
None.

## Consequences
* A harness that shares state (a fixed path, the repository's files, a port) fails at random: write it against a temporary copy instead
* When the set nears the limit again, make the slowest harnesses faster rather than raising the limit (270 seconds at most)
* Raising the limit alone and running only scoped rules were weighed and set aside (ADR-20261204-6772)
