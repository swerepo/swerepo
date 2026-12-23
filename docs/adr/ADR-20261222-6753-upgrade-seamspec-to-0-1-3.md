---
id: ADR-20261222-6753
title: Upgrade SeamSpec to 0.1.3
status: ACCEPTED
date: 2026-12-22
scopes: ["pyproject.toml", "uv.lock", ".claude/settings.json", ".agents/agents/seamspec-reviewer.md", ".github/workflows/swerepo-ci.yml", "AGENTS.md", "README.md", "swerepo/ci.py"]
invariants: []
supersedes: null
superseded_by: null
---

# ADR-20261222-6753: Upgrade SeamSpec to 0.1.3

## Context

ADR-20261119-6b94 pins SeamSpec exactly and says to upgrade on purpose; ADR-20261121-eda1 did so for 0.1.2, in every place at once. SeamSpec 0.1.3 (released 2026-12-08) shows a short card for each rule in `seamspec review` instead of the whole test (`--full` brings it back), keeps the commit hook with the folder that set it up, and keeps the hook the other git worktrees share. Its release notes name no change to the format of rules.

The owner's installed SeamSpec was already 0.1.3 while this repository's CI ran 0.1.2, so the commit hook and CI ran different versions. Dependabot's PR #59 moves only `pyproject.toml` and `uv.lock`.

SWERepo also has a default of its own: the version `swerepo init` pins in CI when no SeamSpec is installed and none is recorded (`SEAMSPEC_PIN`), 0.1.2 until now.

## Decision

1. **SeamSpec 0.1.3 everywhere here:** `pyproject.toml` and `uv.lock`, the CI workflow and `.swerepo.toml` (moved by `swerepo update --only seamspec`), the Claude Code plugin at `v0.1.3` in `.claude/settings.json`, and the install command in `README.md` and `AGENTS.md`.
2. **SWERepo's default is 0.1.3** for a new repository without SeamSpec installed. A repository already set up keeps the version it recorded; `swerepo update` moves it only to a newer SeamSpec that is installed, as before.
3. **`seamspec init` was rerun by the owner,** through `swerepo update --only seamspec` in a terminal, since it asks for consent. It changed one tracked file, one line of `.agents/agents/seamspec-reviewer.md`, and SWERepo recorded 0.1.3 as the version it last ran with. The owner answered no to its plugin install, which is a personal one: `.claude/settings.json` already enables the plugin for the project.

**Alternatives considered:**
- **Merge Dependabot's PR #59 as it is.** The development environment would move and CI, the plugin and the instructions wouldn't.
- **Keep 0.1.2 as the default for new repositories.** They would start without the hook fix and the shorter review.

## Enforced Invariants

None new. The rule on the pin (inv_2f78270e: it only moves forward, and every workflow names the same version) keeps passing.

## Consequences

- Contributors run `uv tool install seamspec==0.1.3` (`uv tool upgrade` keeps a tool installed as `seamspec==0.1.2` at 0.1.2), and `claude plugin update seamspec@seamspec --scope project` for the Claude Code plugin.
- New users get the new default from the next SWERepo release.
- Once this is merged, Dependabot's PR #59 has three packages left.
- Earlier records and `tests/released/` keep naming 0.1.2: they describe what was true then.
