---
id: ADR-20261207-a962
title: The sdist may carry uv_build's original pyproject.toml
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-07
scopes: ["pyproject.toml", "swerepo/"]  # files or folders this decision governs
invariants: ["inv_a3c73b26"]  # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261207-a962: The sdist may carry uv_build's original pyproject.toml

## Context

ADR-20261124-41e9 rule 1, enforced by `inv_3f05e701`, keeps the shipped package free of anything but SWERepo itself: the sdist holds nothing but `swerepo/`, `PKG-INFO`, `pyproject.toml`, `README.md` and `LICENSE`.

Dependabot's [#31](https://github.com/swerepo/swerepo/pull/31) moves the build backend, `uv_build`, from 0.9 to 0.13. Built with 0.13, the sdist's `pyproject.toml` is rewritten (reformatted, its comments dropped), and the file as written is kept beside it as `pyproject.toml.orig`. That one file fails `inv_3f05e701`: built from main with `uv_build` 0.13.13, nothing else in the sdist changes. The upgrade waited until after the 0.3.0 release (the owner, 2026-12-06).

## Decision

1. **The rule is superseded, not worked around** (the owner, 2026-12-07). `inv_a3c73b26` replaces `inv_3f05e701` and keeps everything it guards: the wheel holds only `swerepo/` and its `.dist-info`, no file under `swerepo/` names a publishing tool, there is no `release` component, and `uv_build` is the backend.
2. **The sdist may also carry `pyproject.toml.orig`,** where the backend keeps it, and only as this repository's own `pyproject.toml`, byte for byte. Nothing else can travel under that name, and with `uv_build` 0.9, which keeps no such file, the rule passes as before.
3. With the supersede approved, #31 is rebased once this lands, and merges as Dependabot opened it.

**Alternatives considered:**
- **Keep `pyproject.toml.orig` out of the sdist** (the backend's `source-exclude`). It keeps the locked rule as written, but it fights what the build backend does on purpose, and has to be kept up with each backend release. The file is the repository's public `pyproject.toml`, so it ships nothing new.
- **Pin `uv_build` below 0.13.** It only puts the decision off.

## Enforced Invariants

- `inv_a3c73b26` (locked, critical; the owner approved it and the supersede of `inv_3f05e701` on 2026-12-07): the shipped package has no publishing footprint, with the sdist's `pyproject.toml.orig` allowed only as the repository's own `pyproject.toml`. Checked under `uv_build` 0.9 (no `.orig`) and 0.13 (with it).

## Consequences

- The build backend can move to 0.13 and later 0.x releases that keep the same behaviour.
- Someone reading the sdist sees two `pyproject.toml` files; the `.orig` is the one in the repository.
- A later backend that adds another file to the sdist fails the rule again, as it should: that is a new decision.
