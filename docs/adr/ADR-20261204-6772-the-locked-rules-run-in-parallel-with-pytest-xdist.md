---
id: ADR-20261204-6772
title: The locked rules run in parallel with pytest-xdist
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-04
scopes: ["pyproject.toml", ".seamspec/config.toml", ".seamspec/tests/"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261204-6772: The locked rules run in parallel with pytest-xdist

## Context

SeamSpec stops a run of the locked rules after `[verify] timeout_seconds` (230 seconds here). Its config allows at most 270, under the Stop hook's own 300. The same limit applies to:
- the Stop hook at the end of an agent's turn;
- the git pre-commit hook;
- CI's `seamspec` job (`seamspec verify --all --ci`);
- the release workflow's check at the tag.

Before Phase 9 the whole locked set took 221 seconds on the owner's Mac. Phase 9's two replacement rules (`inv_ebe83d45` for `inv_58e3f45e`, `inv_e2e894f0` for `inv_b5d32550`) brought it to 164 tests in 262 seconds, so every run timed out. Most of the time is in those two rules (125 and 57 seconds), whose tests run `init` and `update` end to end against a fake GitHub.

Running the same 164 tests with pytest-xdist (SeamSpec's own pytest command plus `-n`), measured on 2026-12-04:
- 8 workers (`-n auto` on the owner's Mac): 80 seconds;
- 4 workers: 84 seconds;
- 2 workers: 151 seconds.

Every locked test that writes does so in its own temporary folder (`tmp_path`); the five without one only read the repository. So they are safe to run side by side.

## Decision

1. **`pytest-xdist` is a dev dependency** (`pyproject.toml`, `[dependency-groups] dev`). It isn't a runtime dependency of `swerepo`, and nothing SWERepo writes into other repositories uses it.
2. **SeamSpec runs the locked rules with `-n auto`:** the owner adds `"-n", "auto"` to `[runners.pytest] cmd` in `.seamspec/config.toml` (the owner's file; agents never edit `.seamspec/`). CI's `seamspec` job and the release workflow run `uv sync --locked` first, and SeamSpec's runner uses the project's `.venv`, so they pick it up without a workflow change.
3. **A locked test must be safe to run in parallel:** it writes only inside its own temporary folder, and never edits the repository's files, even to put them back.
4. **Before asking the owner to approve a new or replacement rule,** the agent times the whole locked set with it in place, as SeamSpec runs it, and gives the total and the margin left under the limit.

**Alternatives considered:**
- **Raise the limit.** At most 270 seconds: 8 seconds of margin on the owner's Mac when nothing else is running, likely too little on CI's smaller runners, and a four-and-a-half-minute wait at the end of every turn.
- **Make the two rules' tests faster.** Possible later (share fixture repositories, combine the `init` and `update` cases), but they are locked: it needs replacement rules and another review, for an uncertain gain, and the margin would be thin again with the next rule.
- **Run only the rules whose scope a change touches** (`run_on_stop = "scoped"`). Most changes touch `swerepo/init.py`, `check.py` or `cli.py`, which the two slow rules cover, so it rarely helps; and CI runs all of them anyway.

## Enforced Invariants

None yet. Point 3 could be checked by a hygiene rule (no locked test writes outside `tmp_path`), if a test ever breaks it.

## Consequences

- The Stop hook, the commit hook and CI run the locked set in about a minute and a half instead of timing out.
- A locked test that shares state (a fixed path, the repository's own files, a port) would fail at random in parallel: point 3 rules it out.
- On a 2-core runner the set takes about 150 seconds, so the margin there is about 80 seconds. When the set grows near the limit again, make the slowest harnesses faster rather than raising the limit.
- `pytest-xdist` and `execnet` are in `uv.lock`, kept current by Dependabot like the other dev dependencies.
