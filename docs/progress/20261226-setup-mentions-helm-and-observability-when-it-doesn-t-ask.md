# 2026-12-26 · Setup mentions Helm and observability when it doesn't ask

**Branch:** `feat/mention-options`

## Done

- **In a terminal, `swerepo init` names the opt-in parts it didn't ask about** (ADR-20261226-c3bb): after the plan, "Also available, once this is applied:" with `--observability` and `--deploy`, each only while nobody has said yes or no to it, and Helm only with a project to deploy. It asks nothing; `--yes`, `--dry-run`, `--json`, `--only`, `update`, `add service` and a run with nothing to do don't show it.
- The start menu's no to "Deploy them with Helm?" counts as an answer.
- `tests/test_init_offers.py`; spec §7 (0.35) and changelog.
- **The README caught up with 0.5 and 0.6:** the command that creates a new repository on GitHub had no visibility, which `gh` refuses; TypeScript was promised for 0.7; `swerepo add service`, the fifth runbook, when setup asks about observability and Helm, and how to upgrade were missing; and it now says what happens when a person's Copilot quota runs out.

## Next

- The owner's decision on `copilot-review` passing when Copilot was unable to review; v0.7's design, Phase 14.
